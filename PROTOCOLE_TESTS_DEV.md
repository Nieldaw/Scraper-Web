# Protocole de tests – développement

Ce qu'il faut lancer, et dans quel ordre, avant de commiter, de pousser ou de livrer un paquet.
Complète `GUIDE_DEVELOPPEUR.md`.

## 0. Règles de base

- **Les tests ne touchent jamais la base de développement.** `tests/conftest.py` redirige
  `DATABASE_URL` vers `<base>_test` (ex. `immo_ne_test`), crée cette base si besoin, recrée son
  schéma à chaque session et vide les tables avant et après chaque test. Il refuse de tourner si
  le nom de la base ne se termine pas par `_test`.
- **Aucun effet extérieur pendant les tests** : `SMTP_HOST`, `TELEGRAM_*` et `ANTHROPIC_API_KEY`
  sont vidés, le géocodage, l'OCR et le planificateur sont désactivés, et `APP_NAME` est forcé à
  `Immo Collector`. Un test qui a besoin d'un service extérieur injecte un faux (`send=`,
  `http_get=`, `monkeypatch`).
- **Aucun test ne fait de requête réseau vers un site immobilier.** Les scrapers sont testés sur
  les fixtures `tests/fixtures/html/` (HTML synthétique reproduisant la structure réelle). Ne
  commitez pas de page réelle complète : extrayez 2 ou 3 cartes et anonymisez-les (agences,
  adresses).
- Python 3.11 à 3.13, `pip install -e '.[dev]'`, `asyncio_mode = "auto"` (pas besoin de
  `@pytest.mark.asyncio`).

## 1. Boucle rapide (à chaque modification)

```bash
pytest -m "not db" -q                       # ≈ 500 tests, ≈ 15 s, sans PostgreSQL
pytest tests/test_native_v5_sources.py -q   # le fichier concerné par la modification
pytest tests/test_x.py::test_nom -q         # un seul test
ruff check <fichiers modifiés>              # lint ciblé (longueur de ligne 100)
```

> `make lint` (`ruff check src tests`) remonte aujourd'hui environ 260 erreurs **déjà présentes**
> (surtout E501). Règle : **ne pas en ajouter**. Vérifiez vos fichiers un par un, et pour un
> fichier existant, comparez avec `git show HEAD:<fichier> | ruff check --stdin-filename <fichier> -`.

## 2. Suite complète (avant chaque commit)

```bash
docker compose up -d db      # PostgreSQL 16 (make db-up)
pytest -q                    # make test : toute la suite, base de test incluse (≈ 8 min)
```

Les tests marqués `@pytest.mark.db` (≈ 145) ont besoin de PostgreSQL. Pour viser une autre base :
`TEST_DATABASE_URL=postgresql+asyncpg://user:pass@hôte:5432/autre_test pytest -q` (le nom doit
finir par `_test`).

**Test instable connu** : `test_price_alerts_ignored_duplicates.py::test_ignorer_puis_retablir_une_paire`
échoue parfois avec `RuntimeError: Event loop is closed` dans la suite complète, mais passe seul.
Relancez-le isolément avant de conclure à une régression.

## 3. Vérifier ce qui est réellement commité

Le dépôt contient souvent des expériences locales non commitées (FlareSolverr, `*.bak`, etc.). Une
suite verte sur l'arbre de travail **ne prouve pas** que le commit fonctionne seul. Avant de
pousser un commit qui n'inclut qu'une partie des fichiers modifiés :

```bash
WT=$(mktemp -d)/wt
git worktree add --detach "$WT" HEAD
git diff --cached | (cd "$WT" && git apply)       # le contenu de l'index, seul
(cd "$WT" && PYTHONPATH="$WT/src" pytest -m "not db" -q -p no:cacheprovider)
git worktree remove --force "$WT"
```

`PYTHONPATH` est indispensable : sans lui, l'installation éditable importe le code de `/app/src`.

Avant de commiter, vérifiez aussi l'absence de secrets dans l'index :

```bash
git diff --cached | grep -E -i 'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_|sk-ant-|apify_api_|password\s*='
```

`.env` et `.env.*` sont ignorés par git. `make package` construit le zip **depuis HEAD**, donc
seul ce qui est commité est livré.

## 4. Tester un scraper

| Niveau | Comment | Réseau |
|---|---|---|
| Parseur | fixture HTML → `Scraper(html_path=…).parse_html(...)`, assertions sur prix, pièces, surface, NPA, `address_raw`, `raw_data["transaction_type"]`, `raw_data["detected_canton"]` | non |
| Chaîne | `collect_and_normalize` puis `filter_collection_batch(..., transaction_type="sale", canton=…)` : tout est gardé pour le bon canton, rien pour un autre | non |
| Fetch | `fetch_polite_to_cache(http_get=faux)` : robots.txt interdit → `RobotsDisallowedError` sans appel à l'URL ; challenge → `AntiBotChallengeError` sans fichier en cache | non |
| Collecteur | `scripts/collect_sale_by_canton.py` chargé via importlib, `fetch_polite_to_cache` remplacé par `monkeypatch` : statut WARNING et motif d'arrêt corrects | non |
| Essai réel (manuel) | quelques URLs, **sans écrire en base** : `fetch_polite_to_cache` → parseur → filtre, dans un script jetable sous le répertoire temporaire | oui, 1 requête/s max |

Points obligatoires pour tout nouveau scraper :

- **Adresse** : `address_raw` ne contient que rue + numéro. « 2056 Dombresson » seul doit donner
  `address_raw=None`, sinon SITN le croirait complet (`assess_sitn_eligibility`).
- **Jamais l'adresse de l'agence** comme adresse du bien (piège du JSON-LD `offers.seller`).
- **Transaction** : `raw_data["transaction_type"]` vaut `"sale"`, sinon l'annonce est rejetée par
  le filtre strict.
- **robots.txt et anti-bot** : un test prouve que l'URL interdite n'est jamais appelée et qu'un
  challenge arrête la source (WARNING, pas FAIL).
- Pagination plafonnée (`--max-pages <= 10`).

## 5. Tester l'interface

```bash
make run    # http://localhost:8000
```

À vérifier à la main après un changement d'interface : /settings (sources cochables et grisées,
avec leur raison), lancement d'une collecte réduite (1 canton, 1 page, « Annonces max » = 5),
page « Collectes » (statut et diagnostics par source), « Mon compte » (boutons de test e-mail et
Telegram), thème clair et sombre, largeur mobile (≈ 400 px).

## 6. Checklist avant push

- [ ] `pytest -m "not db" -q` vert
- [ ] `pytest -q` vert (ou seul le test instable connu échoue, et il passe isolé)
- [ ] aucune nouvelle erreur `ruff` dans les fichiers touchés
- [ ] index testé seul (section 3) si le commit est partiel
- [ ] aucun secret dans `git diff --cached`
- [ ] docs à jour (`CLAUDE.md`, `docs/10_sources_status.md` pour une source)
- [ ] travail sur une branche dédiée, pas directement sur `main`
