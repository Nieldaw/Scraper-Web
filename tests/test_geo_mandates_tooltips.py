from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import Property
from immo_ne_collector.scrapers.base import RawListing
from immo_ne_collector.services.collection import collect_and_normalize
from immo_ne_collector.services.geocoding import (
    geocode_missing_properties,
    geocode_place,
    geocode_postal_code,
    parse_search_response,
    pick_place,
)
from immo_ne_collector.services.persistence import persist_collection_batch

MARTIGNY = {"results": [{"attrs": {"lat": 46.106361, "lon": 7.099298, "origin": "zipcode"}}]}


def test_parse_search_response():
    assert parse_search_response(MARTIGNY) == (46.106361, 7.099298)
    assert parse_search_response({"results": []}) is None
    assert parse_search_response({"results": [{"attrs": {"lat": 10, "lon": 7}}]}) is None  # hors Suisse
    assert parse_search_response("x") is None


async def test_geocode_sends_only_postal_code():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=MARTIGNY)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await geocode_postal_code(client, "1920") == (46.106361, 7.099298)
        assert await geocode_postal_code(client, "pas un npa") is None
    assert len(seen) == 1
    assert seen[0].url.params["searchText"] == "1920" and seen[0].url.params["origins"] == "zipcode"
    assert "api3.geo.admin.ch" in str(seen[0].url)


# Réponses réelles (abrégées) de geo.admin.ch pour Areuse, NPA 2015 : le centre de la zone postale
# tombe dans le lac de Neuchâtel, le lieu habité « Areuse » est sur la rive.
ZIP_2015 = {"results": [{"attrs": {"label": "<b>2015 - Areuse</b>", "lat": 46.9401, "lon": 6.8955}}]}
GAZ_AREUSE = {
    "results": [
        {"attrs": {"label": "<i>Ausfahrt</i> <b>Areuse</b> (NE) - Boudry", "lat": 46.9585, "lon": 6.8599}},
        {"attrs": {"label": "<i>Ort</i> <b>Areuse</b> (NE) - Boudry", "lat": 46.9576, "lon": 6.8566}},
    ]
}
GAZ_NEUCHATEL = {
    "results": [{"attrs": {"label": "<b>Neuchâtel\n</b> (NE) - Neuchâtel", "lat": 46.995, "lon": 6.93}}]
}
GG25_HOMONYMES = {
    "results": [
        {"attrs": {"label": "<b>Corcelles (BE)</b>", "lat": 47.28, "lon": 7.45}},
        {"attrs": {"label": "<b>Corcelles-près-Payerne (VD)</b>", "lat": 46.83, "lon": 6.96}},
    ]
}


def test_pick_place_localite_commune_et_homonymes():
    near = (46.9401, 6.8955)
    # « Ort » et nom identique ; la sortie d'autoroute homonyme est ignorée.
    assert pick_place(GAZ_AREUSE, "gazetteer", "Areuse", near) == (46.9576, 6.8566)
    # Agglomération sans type, accents et casse indifférents.
    assert pick_place(GAZ_NEUCHATEL, "gazetteer", "neuchatel", (46.99, 6.94)) == (46.995, 6.93)
    # Commune homonyme trop loin du NPA (> 12 km) : refusée.
    assert pick_place(GG25_HOMONYMES, "gg25", "Corcelles", (46.95, 6.88)) is None
    assert pick_place(GG25_HOMONYMES, "gg25", "Corcelles", None) == (47.28, 7.45)


async def test_geocode_place_prefere_la_localite_au_centre_du_npa():
    seen = []

    def handler(request):
        origin = request.url.params["origins"]
        seen.append((origin, request.url.params["searchText"]))
        return httpx.Response(200, json={"zipcode": ZIP_2015, "gazetteer": GAZ_AREUSE}.get(origin, {}))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await geocode_place(client, "2015", "Areuse") == (46.9576, 6.8566)
        # Localité inconnue : on garde le centre du NPA.
        assert await geocode_place(client, "2015", "Ailleurs") == (46.9401, 6.8955)
    # Seuls le NPA et le nom de la localité sont envoyés.
    assert {text for _, text in seen} == {"2015", "Areuse", "Ailleurs"}


@pytest.mark.db
async def test_geocode_refresh_recalcule_les_biens_deja_places():
    await persist_collection_batch(await collect_and_normalize(_Fake("r1", city="Areuse", npa="2015")))
    async with AsyncSessionLocal() as session:
        row = (await session.execute(select(Property))).scalar_one()
        row.latitude, row.longitude = 46.9401, 6.8955  # ancien point, dans le lac
        await session.commit()

    def handler(request):
        origin = request.url.params["origins"]
        return httpx.Response(200, json={"zipcode": ZIP_2015, "gazetteer": GAZ_AREUSE}.get(origin, {}))

    async with AsyncSessionLocal() as session:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await geocode_missing_properties(session, client=client) == 0  # déjà placé
            assert await geocode_missing_properties(session, client=client, refresh=True) == 1
        row = (await session.execute(select(Property))).scalar_one()
    assert (row.latitude, row.longitude) == (46.9576, 6.8566)


class _Fake:
    source = "anibis"

    def __init__(self, sid="g1", city="Martigny", npa="1920", price="CHF 700'000", rooms="4.5 pièces"):
        self.sid, self.city, self.npa, self.price, self.rooms = sid, city, npa, price, rooms

    async def collect_safe(self):
        return [
            RawListing(
                source="anibis",
                source_listing_id=self.sid,
                url=f"https://www.anibis.ch/fr/d/{self.sid}",
                title="Villa",
                property_type="house",
                price_raw=self.price,
                rooms_raw=self.rooms,
                city_raw=self.city,
                postal_code_raw=self.npa,
                fetched_at=datetime.now(UTC),
                raw_data={},
            )
        ]


@pytest.mark.db
async def test_geocode_missing_properties_updates_all_with_same_npa():
    await persist_collection_batch(await collect_and_normalize(_Fake("g1")))
    await persist_collection_batch(await collect_and_normalize(_Fake("g2")))
    calls = []

    def handler(request):
        calls.append(request.url.params["origins"])
        return httpx.Response(200, json=MARTIGNY)

    async with AsyncSessionLocal() as session:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            updated = await geocode_missing_properties(session, client=client)
        rows = (await session.execute(select(Property))).scalars().all()
    assert updated == len(rows) and all(r.latitude == 46.106361 for r in rows)
    # Une seule recherche par couple (NPA, localité) : NPA puis gazetteer et gg25 sans résultat
    # portant le nom « Martigny » → repli sur le centre du NPA.
    assert len(calls) == 3


@pytest.mark.db
async def test_geocode_failure_does_not_raise():
    await persist_collection_batch(await collect_and_normalize(_Fake("g3")))

    def handler(request):
        return httpx.Response(500)

    async with AsyncSessionLocal() as session:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await geocode_missing_properties(session, client=client) == 0


@pytest.mark.db
async def test_mandate_prefill_preview_and_wording():
    from httpx import ASGITransport, AsyncClient

    from immo_ne_collector.main import app

    await persist_collection_batch(await collect_and_normalize(_Fake("m1")))
    await persist_collection_batch(
        await collect_and_normalize(_Fake("m2", city="Sion", npa="1950", price="CHF 300'000"))
    )
    async with AsyncSessionLocal() as session:
        pid = (
            await session.execute(select(Property.id).where(Property.city == "Martigny"))
        ).scalar_one()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        detail = (await client.get(f"/properties/{pid}")).text
        assert "Créer un mandat depuis cette annonce" in detail
        assert f"/mandates?from_property={pid}" in detail
        form = (await client.get(f"/mandates?from_property={pid}")).text
        assert 'value="Martigny"' in form and 'value="560000"' in form and 'value="840000"' in form
        assert "pré-rempli" in form and "/mandates/preview" in form
        one = (await client.get("/mandates/preview?cities=Martigny&only_active=on")).text
        assert 'data-count="1"' in one and "1 bien correspond actuellement" in one
        two = (await client.get("/mandates/preview")).text
        assert 'data-count="2"' in two and "2 biens correspondent" in two
        none = (await client.get("/mandates/preview?cities=Nulle%20part")).text
        assert 'data-count="0"' in none
        grid = (await client.get("/properties")).text
        assert "Plus disponible" in grid and "Inactifs" not in grid
        assert 'data-tippy-content="Plus vus sur le site depuis 7 jours' in grid
