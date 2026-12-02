import httpx
import pytest

from immo_ne_collector.main import app


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_page_chat_interface():
    async with _client() as http:
        html = (await http.get("/chat")).text
    assert 'id="chat-log"' in html and 'id="chat-input"' in html and 'id="chat-send"' in html
    assert "chat.js" in html and 'href="/chat"' in html  # onglet visible dans la navigation


async def test_api_chat_reponse_simulee():
    async with _client() as http:
        r = await http.post("/api/chat", json={"question": "  Combien de biens ?  "})
    assert r.status_code == 200
    data = r.json()
    assert data["mock"] is True and "« Combien de biens ? »" in data["answer"]
    assert data["sql"].startswith("SELECT")
    assert data["columns"] and all(len(row) == len(data["columns"]) for row in data["rows"])


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "x" * 1001}])
async def test_api_chat_question_invalide(body):
    async with _client() as http:
        assert (await http.post("/api/chat", json=body)).status_code == 422


async def test_api_chat_question_blanche():
    async with _client() as http:
        assert (await http.post("/api/chat", json={"question": "   "})).status_code == 422
