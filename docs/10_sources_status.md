# Sources status (MVP)

Ce document centralise le statut operationnel des sources du projet en mode MVP prudent.

## Regles globales

- Pas de scraping massif.
- Pagination controlee (`max-pages <= 10`).
- Filtrage canton strict.
- En cas de doute de deduplication: ne pas fusionner.
- Pas de contournement anti-bot (pas de Playwright, proxy, headless furtif, CAPTCHA, SDK bypass, UA de navigateur usurpe).
- robots.txt verifie avant chaque URL pour les sources v5 (`scrapers/robots.py`, regles `*`/`$` facon Google).

## Statut par source

| Source | Cantons configures | Types couverts | Statut | Raison / notes |
|---|---|---|---|---|
| Anibis | GE, VD, NE, JU, FR, VS | appartements, maisons, terrains | **ACTIF** | URLs de recherche filtrees vente, collecte prudente, audit Romandie attendu PASS. |
| Lookmove | GE, VD, NE, JU, FR, VS | appartements, maisons (vente), terrains selon donnees source | **ACTIF** | Collecte prudente, pagination detectee si disponible, arret propre en cas de blocage HTTP. |
| Homegate | GE, VD, NE, JU, FR, VS (`residential` + `land`) | residential + terrains | **DISABLED** | Risque anti-bot/Cloudflare en fetch HTTP simple. Parser local-only pret sur cache HTML. |
| ImmoScout | GE, VD, NE, JU, FR, VS (`residential` + `land`) | residential + terrains | **DISABLED** | URLs manuelles configurees; activation reportee tant que validation reseau prudente anti-bot non terminee. |
| RealAdvisor | GE, VD, NE, JU, FR, VS (`all` + `appartement` + `maison`) | tous types vente | **ACTIF** (natif, v5) | Pages `/fr/acheter/canton-<x>[/<type>]` autorisees par robots.txt, UA honnete. **1 page par chemin** : `?page=` et l'API `/api/listings` sont interdits par robots.txt (le `Disallow: /` final ne laisse que des chemins listes). ≈ 50 annonces distinctes par canton et par jour. |
| Immostreet | GE, VD, NE, JU, FR, VS (`appartement` + `maison`) | appartements, maisons | **ACTIF** (natif, v5) | Portail satellite du groupe SMG : memes annonces que Homegate/ImmoScout24 (lien canonique `homegate.ch/acheter/<id>` enregistre comme URL, d'ou rapprochement avec `homegate_apify`). robots.txt n'interdit que `/wp-admin/`, aucun challenge pour un robot identifie. Pagination `?pageNum=N`, 20 annonces/page, arret a la derniere page. Test reel NE : 77 annonces distinctes en 4 requetes. |
| Newhome | — | — | **DISABLED** | Cloudflare : HTTP 403 + challenge « Just a moment… » des la page d'accueil. Pas de natif, pas d'acteur Apify configure. |
| Dreamo | GE, VD, NE, JU, FR, VS (`appartement-canton-<x>` + `maison-canton-<x>`) | appartements, maisons | **ACTIF** (natif, lot 2) | Groupe Immomig. robots.txt OK pour `/fr/recherche/…` ; la pagination AJAX `/fr/a/o/search/list` est interdite (`Disallow: /*/a/`), on utilise `?page=N` (autorise, 19 annonces/page). Cartes : titre (pieces, m²), prix, adresse complete ou NPA seul. Test reel NE : 76 annonces en 4 requetes. |
| Urbanhome | GE, VD, NE, JU, FR, VS (`/suchen/kaufen/wohnen/<canton>`) | logements | **ACTIF** (natif, lot 2) | URL canonique renvoyee par le site pour « acheter, logement » dans le canton ; `?page=N`, 18 annonces/page. robots.txt interdit `/api/`, `/public/` (photos : jamais telechargees), `/Search/DoSearch`. Test reel NE : 36 annonces en 2 requetes. |
| Aclado | GE, VD, NE, JU, FR, VS (sitemap) | immobilier commercial | **ACTIF** (natif, lot 2) | Application Blazor, sans recherche par canton dans une URL : `sitemap.xml` (≈ 8 Mo, lu une fois par collecte) → fiches `/<type>-vente-<localite>-…` dont la localite est dans le canton (Repertoire officiel des localites), puis JSON-LD `RealEstateListing` de chaque fiche ; 20 fiches max par canton. ≈ 50 fiches a vendre en Romandie (surtout VD/VS). |
| Acheter-Louer | — | — | **DISABLED** | robots.txt permissif mais Cloudflare : HTTP 403 + `cf-mitigated: challenge` des la page d'accueil. Pas de natif sans contournement. |
| Immobilier.ch | GE, VD, NE, JU, FR, VS | appartements, maisons | **BLOQUE** (parser pret) | robots.txt permissif mais AWS WAF Bot Control : challenge HTTP 202 (`x-amzn-waf-action`) des que le client s'identifie comme robot. Arret propre (WARNING `ANTI_BOT_CHALLENGE`), pas de contournement. Import manuel HTML (liste ou fiche, JSON-LD) disponible. Acteur Apify prepare, CLI seulement : `collect_apify_to_db.py --platform immobilier_ch` (`lexis-solutions/immobilier-ch-scraper`, ≈ 0.01 $/annonce). |
| Comparis | GE, VD, NE, JU, FR, VS | tous types vente | **EN TEST via Apify** | DataDome : HTTP 403 + captcha des la 1re requete, pas de natif. Acteur `memo23/comparis-ch-scraper` (`APIFY_COMPARIS_ACTOR_ID`), `enrichEmails=false`, URLs de recherche vente (`DealType` 20) a valider au 1er essai (`--dry-run --max-items 5`). Selectionnable sur /settings (badge « via Apify »). |
| Properstar | GE, VD, NE, JU, FR, VS | appartements + maisons vente | **ACTIF via Apify** (Lot 3) | Pare-feu Azure (challenge JS) en natif. Acteur `memo23/properstar-leads-scraper` (`APIFY_PROPERSTAR_ACTOR_ID`), ≈ 0.0008 $/annonce + 0.005 $/lancement, `enrichEmails=false`. URLs `switzerland/<canton>-canton/buy/apartment-house` (JU : Delemont + Porrentruy). Items imbriques convertis par `services/properstar_items.py` ; adresse gardee seulement si l'agence l'affiche (`showAddress`), nom de courtier jamais garde. Selectionnable sur /settings, jamais dans la collecte planifiee. Essai NE 08.12.2026 : 5/5 ventes NE. |
| Tutti | – | – | **ABANDONNE** (Lot 3) | Essai Apify 08.12.2026 (`getascraper/tutti-ch-scraper`) : rubrique immobiliere surtout faite de locations et d'objets hors sujet (0 vente utile sur 5). |
| Ricardo | – | – | **ABANDONNE** (Lot 3) | Essai Apify 08.12.2026 (`memo23/apify-ricardo-ch-scraper`) : pas de rubrique immobiliere, la recherche renvoie des meubles. |

## Comportement audit attendu

- `anibis,lookmove,realadvisor,immostreet,dreamo,urbanhome,aclado`: **PASS** attendu sur collecte/caches valides.
- `immobilier_ch`: **WARNING** (`ANTI_BOT_CHALLENGE`) tant que le WAF bloque les robots identifies.
- `homegate,immoscout` (disabled): **WARNING** attendu, pas FAIL.
- FAIL reserve aux erreurs critiques (ex: hors-canton dans exports by_canton, erreurs hard non recuperables).

## Commandes de verification rapides

```bash
python3 scripts/collect_sale_by_canton.py --list-config --sources anibis,lookmove,homegate,immoscout
python3 scripts/audit_sale_collection.py --all-romandie --sources anibis,lookmove --max-pages 3 --use-cache
python3 scripts/audit_sale_collection.py --all-romandie --sources homegate,immoscout --max-pages 1
python3 scripts/export_csv.py
python3 scripts/summarize_quality_report.py
pytest -q
```
