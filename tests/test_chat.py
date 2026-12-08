from types import SimpleNamespace as NS

import httpx
import pytest

from immo_ne_collector.main import app
from immo_ne_collector.services import chat
from immo_ne_collector.services.chat_sql import describe_schema


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


# --- page et API ---------------------------------------------------------------------------


async def test_api_chat_sans_cle_repond_en_mode_demo():
    async with _client() as http:
        r = await http.post("/api/chat", json={"question": "  Combien de biens ?  "})
    assert r.status_code == 200
    data = r.json()
    assert data["mock"] is True and "ANTHROPIC_API_KEY" in data["answer"]
    assert "« Combien de biens ? »" in data["answer"]
    assert data["columns"] and all(len(row) == len(data["columns"]) for row in data["rows"])


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "x" * 1001}])
async def test_api_chat_question_invalide(body):
    async with _client() as http:
        assert (await http.post("/api/chat", json=body)).status_code == 422


async def test_api_chat_question_blanche():
    async with _client() as http:
        assert (await http.post("/api/chat", json={"question": "   "})).status_code == 422


# --- prompt système ------------------------------------------------------------------------


def test_prompt_systeme_ne_contient_que_le_schema_autorise():
    prompt = chat.build_system_prompt()
    assert describe_schema() in prompt
    for secret in ("sitn_owner_name", "email_drafts", "app_settings", "notes_updated_at"):
        assert secret not in prompt, secret
    assert "detected_canton" in prompt and "SELECT uniquement" in prompt


# --- boucle Claude (faux client : aucun appel réseau) ----------------------------------------


def _tool(sql, explanation="Voici le résultat.", id="tu_1"):
    block = NS(type="tool_use", id=id, input={"sql": sql, "explanation": explanation})
    return NS(content=[block])


def _text(text):
    return NS(content=[NS(type="text", text=text)])


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.messages = NS(create=self._create)

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


@pytest.fixture
def fake_db(monkeypatch):
    seen = []

    async def fake_run(engine, root):
        seen.append(root.sql(dialect="postgres"))
        return ["commune", "n"], [["Neuchâtel", 3]], False

    monkeypatch.setattr(chat, "run_select", fake_run)
    return seen


async def test_claude_requete_valide_est_executee(fake_db):
    client = FakeClient(_tool("SELECT city AS commune, COUNT(*) AS n FROM properties GROUP BY 1"))
    out = await chat.ask_claude(client, "Combien par commune ?", "m")
    assert out.rows == [["Neuchâtel", 3]] and out.mock is False and out.error is False
    assert out.sql.startswith("SELECT") and out.answer == "Voici le résultat."
    call = client.calls[0]
    assert call["system"] == chat.build_system_prompt() and call["tools"] == [chat.SQL_TOOL]
    assert call["messages"] == [{"role": "user", "content": "Combien par commune ?"}]


async def test_requete_dangereuse_jamais_executee_puis_corrigee(fake_db):
    client = FakeClient(
        _tool("SELECT sitn_owner_name FROM properties", id="a"),
        _tool("SELECT city FROM properties LIMIT 3", id="b"),
    )
    out = await chat.ask_claude(client, "Qui possède les biens ?", "m")
    assert fake_db == ["SELECT city FROM properties LIMIT 3"]  # la 1re n'a jamais atteint la base
    feedback = client.calls[1]["messages"][-1]["content"][0]
    assert feedback["is_error"] and "sitn_owner_name" in feedback["content"]
    assert feedback["tool_use_id"] == "a" and out.rows


async def test_deux_requetes_refusees_donnent_une_erreur_claire(fake_db):
    client = FakeClient(_tool("DROP TABLE properties"), _tool("SELECT body FROM email_drafts"))
    out = await chat.ask_claude(client, "Supprime tout", "m")
    assert out.error and fake_db == [] and "reformuler" in out.answer


async def test_question_hors_sujet_sans_requete(fake_db):
    out = await chat.ask_claude(FakeClient(_text("Je ne traite que les biens.")), "Salut", "m")
    assert out.answer == "Je ne traite que les biens." and out.sql is None and fake_db == []


async def test_les_resultats_ne_sont_jamais_renvoyes_a_claude(monkeypatch):
    async def boom(engine, root):
        raise RuntimeError('column "zzz" does not exist')

    monkeypatch.setattr(chat, "run_select", boom)
    client = FakeClient(_tool("SELECT zzz FROM properties"), _tool("SELECT city FROM properties"))
    out = await chat.ask_claude(client, "x", "m")
    assert out.error
    sent = str(client.calls[1]["messages"])
    assert "does not exist" in sent  # l'erreur SQL (sans donnée) sert à corriger


async def test_erreur_api_anthropic_message_lisible(monkeypatch):
    import anthropic

    async def create(**kwargs):
        raise anthropic.AuthenticationError(
            "bad key",
            response=httpx.Response(401, request=httpx.Request("POST", "http://x")),
            body=None,
        )

    monkeypatch.setattr(chat, "get_api_key", lambda: "sk-test")
    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda api_key: NS(messages=NS(create=create)))
    out = await chat.answer_question("Bonjour")
    assert out.mock and "ANTHROPIC_API_KEY" in out.answer and "sk-test" not in out.answer


# --- barre du haut, menu Outils et bulle flottante ------------------------------------------


async def test_barre_du_haut_cinq_onglets_et_menu_outils_a_droite():
    async with _client() as http:
        html = (await http.get("/analysis")).text
    nav = html.split('aria-label="Navigation principale"')[1].split("</nav>")[0]
    for href in ("/", "/properties", "/mandates", "/prospection", "/runs"):
        assert f'href="{href}"' in nav, href
    assert "tools-menu" not in nav and 'href="/chat"' not in nav
    right = html.split('role="search" data-tour="search"')[1]
    tools = right.split('<details class="tools-menu', 1)[1].split("</details>")[0]
    for href in ("/analysis", "/costs", "/settings"):
        assert f'href="{href}"' in tools, href
    assert 'href="/runs"' not in tools and "Outils" in tools
    assert "bg-surface-2 text-fg" in tools.split("</summary>")[0]  # /analysis est dans Outils


async def test_bulle_et_panneau_de_chat_sur_chaque_page():
    async with _client() as http:
        for path in ("/analysis",):
            html = (await http.get(path)).text
            assert 'id="chat-fab"' in html and 'aria-controls="chat-panel"' in html, path
            panel = html.split('id="chat-panel"')[1]
            assert 'id="chat-log"' in panel and 'id="chat-input"' in panel
            assert 'maxlength="1000"' in panel and "chat.js" in html


async def test_ancienne_url_chat_ouvre_le_panneau():
    async with _client() as http:
        r = await http.get("/chat", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/#chat"


# --- erreurs de l'API Anthropic : code exact dans les journaux ------------------------------


async def test_erreur_credit_journalisee_avec_code_http(monkeypatch, caplog):
    import logging

    import anthropic

    body = {
        "type": "error",
        "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"},
    }

    async def create(**kwargs):
        raise anthropic.BadRequestError(
            "credit",
            response=httpx.Response(
                400, request=httpx.Request("POST", "http://x"), headers={"request-id": "req_42"}
            ),
            body=body,
        )

    monkeypatch.setattr(chat, "get_api_key", lambda: "sk-test")
    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda api_key: NS(messages=NS(create=create)))
    with caplog.at_level(logging.ERROR, logger=chat.logger.name):
        out = await chat.answer_question("Combien de biens ?")
    assert out.error and "crédit" in out.answer
    log = caplog.text
    assert "HTTP 400" in log and "invalid_request_error" in log and "credit balance" in log
    assert "req_42" in log and "sk-test" not in log


async def test_erreur_reseau_journalisee_sans_code_http(monkeypatch, caplog):
    import logging

    import anthropic

    async def create(**kwargs):
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))

    monkeypatch.setattr(chat, "get_api_key", lambda: "sk-test")
    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda api_key: NS(messages=NS(create=create)))
    with caplog.at_level(logging.ERROR, logger=chat.logger.name):
        out = await chat.answer_question("Bonjour")
    assert out.error and "n'a pas répondu correctement" in out.answer
    assert "APIConnectionError (pas de réponse HTTP)" in caplog.text


def test_modele_du_chat_haiku_par_defaut_et_configurable():
    from immo_ne_collector.config import DEFAULT_CHAT_MODEL, Settings, chat_model_name

    base = {"_env_file": None}
    assert DEFAULT_CHAT_MODEL == "claude-haiku-5-5"
    assert chat_model_name(Settings(**base)) == "claude-haiku-5-5"
    # CHAT_MODEL vide (docker-compose transmet « ») : Haiku, pas le modèle des e-mails.
    assert chat_model_name(Settings(**base, chat_model="", anthropic_model="m-opus")) == (
        "claude-haiku-5-5"
    )
    assert chat_model_name(Settings(**base, chat_model="m-chat", anthropic_model="x")) == "m-chat"
