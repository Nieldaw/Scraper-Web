"""Téléchargement « poli » pour les sources natives ajoutées en v5 (RealAdvisor, Immobilier.ch).

- User-Agent honnête du projet (pas de déguisement en navigateur) ;
- robots.txt vérifié avant chaque URL (``scrapers/robots.py``) ;
- httpx simple : jamais de solveur de captcha ni de proxy ; un challenge anti-bot (AWS WAF,
  DataDome, Cloudflare) ou un HTTP 403/429 arrête la source, sans tentative de contournement ;
- même cache HTML que les autres sources (``fetch_html_to_cache``), même limiteur de débit.
"""

from __future__ import annotations

from pathlib import Path

import httpx

from immo_ne_collector.scrapers.http_fetcher import CachedFetchResult, fetch_html_to_cache
from immo_ne_collector.scrapers.robots import load_robots
from immo_ne_collector.scrapers.safety import RateLimiter, SafetyConfig, ScraperHTTPError

USER_AGENT = "ImmoNECollector/0.1 (+local-test)"
_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "fr-CH,fr;q=0.9",
}


class RobotsDisallowedError(RuntimeError):
    def __init__(self, *, source: str, url: str) -> None:
        self.source = source
        self.url = url
        super().__init__(f"{source}: URL interdite par robots.txt ({url})")


class AntiBotChallengeError(ScraperHTTPError):
    """Le site répond par un challenge anti-bot : on s'arrête (pas de contournement)."""

    def __init__(self, *, source: str, status_code: int, url: str, provider: str) -> None:
        super().__init__(source=source, status_code=status_code, url=url)
        self.provider = provider
        self.args = (f"{source}: protection anti-bot {provider} (HTTP {status_code}) ({url})",)


def detect_anti_bot(response: httpx.Response) -> str | None:
    """Nom de la protection anti-bot si la réponse est un challenge, sinon None."""
    headers = response.headers
    if headers.get("x-amzn-waf-action"):
        return "AWS WAF"
    if headers.get("x-datadome") or headers.get("x-dd-b"):
        return "DataDome"
    if headers.get("cf-mitigated") == "challenge":
        return "Cloudflare"
    if response.status_code in (202, 403, 429, 503):
        head = response.text[:4000].lower()
        if "captcha-delivery.com" in head or "datadome" in head:
            return "DataDome"
        if "cf-chl" in head or "just a moment" in head:
            return "Cloudflare"
        if response.status_code == 202 and not head.strip():
            return "challenge (réponse vide)"
    return None


async def plain_http_get(url: str) -> httpx.Response:
    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        return await client.get(url, headers=_HEADERS)


async def fetch_polite_to_cache(
    *,
    url: str,
    source: str,
    cache_dir: Path,
    safety: SafetyConfig | None = None,
    rate_limiter: RateLimiter | None = None,
    http_get=None,
) -> CachedFetchResult:
    """Vérifie robots.txt, télécharge ``url`` et l'écrit dans le cache HTML.

    Lève ``RobotsDisallowedError``, ``AntiBotChallengeError`` ou ``ScraperHTTPError``.
    """
    getter = http_get or plain_http_get
    rules = await load_robots(url, getter)
    if not rules.is_allowed(url):
        raise RobotsDisallowedError(source=source, url=url)

    async def checked_get(target: str) -> httpx.Response:
        response = await getter(target)
        provider = detect_anti_bot(response)
        if provider:
            raise AntiBotChallengeError(
                source=source, status_code=response.status_code, url=target, provider=provider
            )
        return response

    return await fetch_html_to_cache(
        url=url,
        cache_dir=cache_dir,
        source=source,
        safety=safety,
        rate_limiter=rate_limiter,
        http_get=checked_get,
    )
