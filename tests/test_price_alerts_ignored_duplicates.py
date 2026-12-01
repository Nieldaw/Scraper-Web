"""V2 : badge de variation de prix dans l'historique, paires de doublons ignorées."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import unescape
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select

from immo_ne_collector.main import app
from immo_ne_collector.models import IgnoredDuplicate, Property, PropertyHistory
from immo_ne_collector.services.duplicates import find_duplicate_pairs_in, pair_key
from immo_ne_collector.services.property_history import format_chf, price_change

NOW = datetime.now(UTC)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


# --- Variation de prix ------------------------------------------------------------------------


def _h(field, old, new):
    return SimpleNamespace(field=field, old_value=old, new_value=new)


def test_variation_de_prix():
    down = price_change(_h("price", "850000", "835000"))
    assert down.direction == "down" and down.label == "-15'000 CHF"
    assert down.percent_label == "-1,8 %"
    up = price_change(_h("price", "500000", "520000"))
    assert up.direction == "up" and up.label == "+20'000 CHF" and up.percent_label == "+4,0 %"
    # Pas de badge : autre champ, prix apparu ou retiré, valeur illisible.
    assert price_change(_h("title", "A", "B")) is None
    assert price_change(_h("price", None, "500000")) is None
    assert price_change(_h("price", "500000", None)) is None
    assert price_change(_h("price", "sur demande", "500000")) is None
    assert format_chf("1250000") == "1'250'000 CHF" and format_chf(None) is None


@pytest.mark.db
async def test_badges_de_prix_dans_l_historique_de_la_fiche():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        prop = Property(title="Villa", city="Bevaix", raw_data={}, first_seen_at=NOW)
        session.add(prop)
        await session.flush()
        session.add_all([
            PropertyHistory(property_id=prop.id, field="price", old_value="850000",
                            new_value="835000", changed_at=NOW - timedelta(days=2)),
            PropertyHistory(property_id=prop.id, field="price", old_value="835000",
                            new_value="840000", changed_at=NOW - timedelta(days=1)),
            PropertyHistory(property_id=prop.id, field="title", old_value="Maison",
                            new_value="Villa", changed_at=NOW),
        ])  # fmt: skip
        await session.commit()
    async with _client() as http:
        html = (await http.get(f"/properties/{prop.id}")).text
    timeline = unescape(html.split('class="timeline')[1].split("</ol>")[0])
    rows = timeline.split("<li")[1:]
    assert "price-change" not in rows[0]  # titre : pas de badge
    assert "price-up" in rows[1] and "+5'000 CHF" in rows[1] and "text-success" in rows[1]
    assert "price-down" in rows[2] and "-15'000 CHF" in rows[2] and "text-danger" in rows[2]
    assert "850'000 CHF" in rows[2] and "835'000 CHF" in rows[2]  # prix lisibles


# --- Ignorer une paire ------------------------------------------------------------------------


def _prop(**kwargs) -> Property:
    values = {
        "id": uuid.uuid4(), "title": "Attique de standing", "city": "Neuchâtel",
        "property_type": "apartment", "price_chf": Decimal("850000"), "rooms": Decimal("4.5"),
        "living_area_m2": Decimal("110"), "address_full": "Rue des Parcs 12",
        "first_seen_at": NOW - timedelta(days=2), "raw_data": {"detected_canton": "NE"}, **kwargs,
    }  # fmt: skip
    return Property(**values)


def test_paire_ignoree_ecartee_dans_les_deux_sens():
    a, b = _prop(), _prop(price_chf=Decimal("855000"))
    assert find_duplicate_pairs_in([a, b])[1] == 1
    assert pair_key(a.id, b.id) == pair_key(b.id, a.id)
    assert find_duplicate_pairs_in([a, b], ignored={pair_key(b.id, a.id)}) == ([], 0)


@pytest.mark.db
async def test_ignorer_puis_retablir_une_paire():
    from immo_ne_collector.db import AsyncSessionLocal

    a, b = _prop(), _prop(price_chf=Decimal("855000"))
    async with AsyncSessionLocal() as session:
        session.add_all([a, b])
        await session.commit()

    async with _client() as http:
        page = (await http.get("/doublons")).text
        assert page.count('class="dup-pair') == 1 and "Ignorer cette paire" in page
        assert "Paires ignorées" not in page
        form = {"first": str(b.id), "second": str(a.id), "score": "97", "seuil": "85"}
        r = await http.post("/doublons/ignorer", data=form)
        assert r.status_code == 303 and r.headers["location"] == "/doublons?seuil=85&done=ignored"
        await http.post("/doublons/ignorer", data=form)  # deuxième clic : sans effet
        page = (await http.get(r.headers["location"])).text
        assert 'class="dup-pair' not in page and "Paire ignorée" in page
        assert "Paires ignorées (1)" in page and f"/properties/{a.id}" in page

        async with AsyncSessionLocal() as session:
            row = (await session.execute(select(IgnoredDuplicate))).scalar_one()
        assert (row.property_a_id, row.property_b_id) == pair_key(a.id, b.id)
        assert row.score == 97

        r = await http.post("/doublons/retablir", data={"ignored_id": str(row.id)})
        page = (await http.get(r.headers["location"])).text
        assert page.count('class="dup-pair') == 1 and "Paire rétablie" in page
        assert "Paires ignorées" not in page

        r = await http.post(
            "/doublons/ignorer", data={"first": str(a.id), "second": str(uuid.uuid4())}
        )
        assert "n%27existe+plus" in r.headers["location"] or "existe" in r.headers["location"]


@pytest.mark.db
async def test_paire_ignoree_supprimee_avec_un_des_biens():
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.duplicates import ignore_pair

    a, b = _prop(), _prop()
    async with AsyncSessionLocal() as session:
        session.add_all([a, b])
        await session.commit()
        await ignore_pair(session, a.id, b.id)
        await session.delete(await session.get(Property, b.id))
        await session.commit()
        assert (await session.execute(select(func.count(IgnoredDuplicate.id)))).scalar_one() == 0
