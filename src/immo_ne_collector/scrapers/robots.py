"""Lecture et respect du robots.txt (règles façon Google : jokers ``*`` et ancre ``$``).

``urllib.robotparser`` ne comprend que des préfixes : il se trompe sur des règles comme
``Disallow: /fr/acheter/*?`` (RealAdvisor). Ici :

- on retient le groupe ``User-agent`` qui nomme notre robot, sinon le groupe ``*`` ;
- la règle la plus longue qui correspond l'emporte ; à égalité, ``Allow`` gagne ;
- robots.txt absent (4xx) → tout est permis ; erreur serveur ou réseau → on s'abstient (prudence).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

ROBOT_TOKEN = "immonecollector"


def _pattern_to_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = "".join(".*" if char == "*" else re.escape(char) for char in body)
    return re.compile(regex + ("$" if anchored else ""))


@dataclass(frozen=True)
class _Rule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]


@dataclass
class RobotsRules:
    groups: dict[str, list[_Rule]] = field(default_factory=dict)
    disallow_all: bool = False

    @classmethod
    def allow_everything(cls) -> RobotsRules:
        return cls()

    @classmethod
    def deny_everything(cls) -> RobotsRules:
        return cls(disallow_all=True)

    @classmethod
    def parse(cls, text: str) -> RobotsRules:
        groups: dict[str, list[_Rule]] = {}
        agents: list[str] = []
        last_was_agent = False
        for raw_line in text.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if not last_was_agent:
                    agents = []
                agents.append(value.lower())
                groups.setdefault(value.lower(), [])
                last_was_agent = True
                continue
            last_was_agent = False
            if key not in ("allow", "disallow") or not agents:
                continue
            if not value:  # « Disallow: » vide = aucune restriction
                continue
            rule = _Rule(allow=key == "allow", pattern=value, regex=_pattern_to_regex(value))
            for agent in agents:
                groups[agent].append(rule)
        return cls(groups=groups)

    def _rules_for(self, robot_token: str) -> list[_Rule]:
        token = robot_token.lower()
        for agent, rules in self.groups.items():
            if agent != "*" and agent in token:
                return rules
        return self.groups.get("*", [])

    def is_allowed(self, url: str, robot_token: str = ROBOT_TOKEN) -> bool:
        if self.disallow_all:
            return False
        parsed = urlparse(url)
        target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        best: _Rule | None = None
        for rule in self._rules_for(robot_token):
            if not rule.regex.match(target):
                continue
            if (
                best is None
                or len(rule.pattern) > len(best.pattern)
                or (len(rule.pattern) == len(best.pattern) and rule.allow)
            ):
                best = rule
        return True if best is None else best.allow


HttpGet = Callable[[str], Awaitable[httpx.Response]]

_CACHE: dict[str, RobotsRules] = {}


def robots_url_for(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}/robots.txt"


async def load_robots(url: str, http_get: HttpGet) -> RobotsRules:
    """robots.txt de l'hôte de ``url`` (mis en cache pour la durée du processus)."""
    robots_url = robots_url_for(url)
    if robots_url in _CACHE:
        return _CACHE[robots_url]
    try:
        response = await http_get(robots_url)
    except Exception:
        rules = RobotsRules.deny_everything()
    else:
        if response.status_code >= 500:
            rules = RobotsRules.deny_everything()
        elif response.status_code >= 400:
            rules = RobotsRules.allow_everything()
        else:
            rules = RobotsRules.parse(response.text)
    _CACHE[robots_url] = rules
    return rules


def clear_robots_cache() -> None:
    _CACHE.clear()
