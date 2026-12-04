# Sécurité – état des lieux

Version 0.2, décembre 2026, branche `main`. V3 : inventaire, modèle de menace et constats
vérifiés dans le code (ce n'est pas un test d'intrusion). **V4 : S1 (authentification) et S2
(CSRF) corrigés**, voir section 2 bis.

## 1. Périmètre et modèle de menace

L'application est un **outil mono-utilisateur installé sur le PC de l'utilisateur** (Docker,
`docker-compose.app.yml`) : FastAPI + Jinja2/HTMX, PostgreSQL, tâches de collecte en
sous-processus, appels sortants (sites d'annonces, Apify, Anthropic, SMTP, Telegram).

| Actif | Pourquoi il compte |
|---|---|
| Clés API (`ANTHROPIC_API_KEY`, `APIFY_TOKEN`, `SMTP_*`, `TELEGRAM_BOT_TOKEN`, `GITHUB_TOKEN`) | Coût financier (Apify, Anthropic), envoi d'e-mails ou de messages au nom de l'utilisateur, accès au dépôt |
| Base PostgreSQL | Biens, notes de prospection, brouillons d'e-mails, coordonnées d'agences |
| Envoi d'e-mails de prospection | Action visible par des tiers, irréversible |
| Réputation vis-à-vis des sites sources | Règles : pas de contournement anti-bot, robots.txt respecté |

Menaces retenues : fuite de secrets (dépôt, paquet, journaux), accès réseau non prévu à
l'application ou à la base, **requêtes déclenchées par un site web malveillant ouvert dans le
navigateur du même PC** (CSRF vers `localhost`), dépendances front chargées depuis des CDN,
contenu HTML hostile (pages importées ou collectées).

## 2. Constats

Gravité : 🔴 élevée · 🟠 moyenne · 🟡 faible · ✅ bon point vérifié.

| # | Gravité | Constat | Où |
|---|---|---|---|
| S1 | ✅ corrigé (V4) | *Constat V3 :* aucune authentification ; tout client atteignant le port 8000 avait tous les droits (collectes Apify payantes, envoi d'e-mails, fusions). *Correction :* connexion obligatoire sur toutes les pages et l'API, voir 2 bis. | `web/security.py`, `web/auth_routes.py` |
| S2 | ✅ corrigé (V4) | *Constat V3 :* aucun jeton CSRF sur les routes `POST` ; une page web malveillante ouverte sur le même PC pouvait soumettre un formulaire vers `http://localhost:8000/…` (ex. `/settings`, `/prospection/{id}/send`). *Correction :* jeton exigé sur tout `POST`, voir 2 bis. | `web/security.py`, `static/csrf.js` |
| S3 | 🟠 | En développement, `docker-compose.yml` publie PostgreSQL sur **toutes les interfaces** (`5432:5432`) avec le mot de passe par défaut `immo`/`immo` si `.env` ne le définit pas. Sur un réseau partagé, la base est accessible. Le compose utilisateur ne publie pas la base ✅. | `docker-compose.yml` |
| S4 | 🟠 | Expérience locale **non commitée** : `http_fetcher.py` bascule sur FlareSolverr en cas de 403/429 (contournement anti-bot, contraire aux règles du projet), et le service `flaresolverr` publie le port 8191 sur toutes les interfaces. Ce n'est pas livré (`make package` part de HEAD) mais c'est actif dans l'arbre de travail. | arbre de travail |
| S5 | 🟠 | Scripts et feuilles de style tiers chargés depuis des CDN (Tailwind play CDN, unpkg, jsDelivr, Google Fonts) **sans `integrity` (SRI)**. Une compromission d'un CDN exécuterait du JavaScript dans l'application, avec les droits de l'utilisateur connecté. Les versions sont épinglées ✅. | `web/templates/base.html` |
| S6 | 🟡 | `{{ attrs \| safe }}` dans les macros `button`/`link` : sans risque tant que `attrs` reste une chaîne écrite par le développeur. Ne jamais y passer une donnée collectée ou saisie. | `web/templates/_components.html` |
| S7 | 🟡 | Pas d'en-têtes de sécurité HTTP (`Content-Security-Policy`, `X-Frame-Options`/`frame-ancestors`, `X-Content-Type-Options`, `Referrer-Policy`). | `main.py` |
| S8 | 🟡 | Le conteneur applicatif écoute sur `0.0.0.0` à l'intérieur du conteneur. C'est correct parce que le compose ne publie que `127.0.0.1:8000` ✅, mais un `docker run -p 8000:8000` manuel exposerait la page de connexion au réseau. | `Dockerfile.app` |
| ✅ | — | Secrets : `.env` et `.env.*` ignorés par git, seul `.env.example` est suivi (sans valeur réelle) ; aucun `*.bak` n'est suivi. `make package` construit le zip depuis HEAD. | `.gitignore`, `scripts/build_package.py` |
| ✅ | — | Jeton Telegram masqué dans les erreurs et le `repr` ; `GITHUB_TOKEN` fourni à git par un credential helper local (`.git/config`), jamais écrit dans un fichier suivi. | `services/telegram.py` |
| ✅ | — | Sous-processus lancés avec une liste d'arguments, sans shell (`create_subprocess_exec`) ; pas d'`eval`, de `pickle` ni de `shell=True` trouvés. | `services/scraping_manager.py` |
| ✅ | — | SQL via SQLAlchemy (requêtes paramétrées) ; Jinja2 avec échappement automatique. | — |
| ✅ | — | Import HTML : taille plafonnée (15 Mo), nom de fichier généré côté serveur (`manual_<source>_<horodatage>.html`), le nom envoyé par le client n'est pas utilisé. | `services/html_import.py` |
| ✅ | — | Tests isolés : base `_test` obligatoire, SMTP/Telegram/Anthropic vidés, aucun envoi réel. | `tests/conftest.py` |
| ✅ | — | Collecte : robots.txt vérifié pour les sources v5, User-Agent honnête, arrêt sur challenge anti-bot, pagination plafonnée. | `scrapers/polite_fetch.py`, `scrapers/robots.py` |

## 2 bis. Corrections V4

**S1 – Connexion obligatoire** (`web/security.py`, `web/auth_routes.py`, `services/auth.py`)
- Toutes les pages et l'API exigent un compte actif, sauf `/login`, `/setup`, `/health` et
  `/static/`. Sans session : redirection vers `/login` (retour à la page demandée, chemin local
  uniquement), `401` JSON pour `/api`, `401` + `HX-Redirect` pour HTMX.
- Mots de passe hachés avec **scrypt** (`hashlib.scrypt`, sel aléatoire de 16 octets, n=2¹⁴,
  r=8, p=1), 10 caractères minimum, comparaison en temps constant ; un e-mail inconnu prend le
  même temps qu'un mauvais mot de passe et reçoit le même message.
- Session : cookie `immo_session` signé HMAC-SHA256, `HttpOnly`, `SameSite=Lax`, 14 jours
  (`SESSION_MAX_AGE_DAYS`), `Secure` activable (`SESSION_COOKIE_SECURE`). Clé : `SESSION_SECRET`,
  sinon clé aléatoire créée une fois dans `data/session_secret` (droits 600, ignorée par git).
  Le cookie contient une empreinte du mot de passe : le changer ferme les sessions ouvertes ;
  un compte désactivé ou supprimé est déconnecté à la requête suivante.
- Premier compte (administrateur) sur `/setup`, ouverte **uniquement tant qu'aucun compte
  n'existe** ; comptes suivants, changement de mot de passe et désactivation avec
  `scripts/create_user.py` (mot de passe saisi au clavier, jamais en argument).

**S2 – Jeton CSRF** : un jeton aléatoire par session, exigé par une dépendance globale
(`verify_csrf`) sur tout `POST`/`PUT`/`PATCH`/`DELETE`, y compris `/login` et `/setup`. Il est
lu dans le champ caché `csrf_token` (macro `{{ csrf_input() }}`, présente dans les 15
formulaires POST et le bouton « Se déconnecter ») ou dans l'en-tête `X-CSRF-Token`, ajouté par
`static/csrf.js` aux requêtes HTMX et `fetch` (chat). Le jeton est renouvelé à la connexion.
Un test parcourt toutes les pages et vérifie que chaque formulaire POST porte le jeton.

**Limites connues**
- `AUTH_ENABLED=false` coupe connexion **et** CSRF (prévu pour les tests automatisés) : un
  avertissement est journalisé au démarrage.
- Pas de limitation du nombre d'essais de connexion (le hachage scrypt ralentit chaque essai) ;
  pas encore de rôles : tout compte actif a tous les droits, `is_admin` est seulement affiché.
- Session sans état côté serveur : « Se déconnecter » efface le cookie du navigateur, mais une
  copie volée du cookie reste valable jusqu'à son expiration, sauf changement de mot de passe.
- Les notes par agent (`property_notes`) existent en base mais l'interface utilise encore la
  note partagée `properties.notes`.

## 3. Plan d'action proposé

| Priorité | Action | Constat |
|---|---|---|
| ✅ | ~~Jeton CSRF sur tous les formulaires POST~~ (V4) | S2 |
| ✅ | ~~Authentification sur la table `users`, cookie de session `HttpOnly`/`SameSite=Lax`, toutes les routes protégées~~ (V4) | S1 |
| 1 | Limiter les essais de connexion (par adresse IP et par compte) ; journal des connexions | S1 |
| 2 | Rôles (administrateur / agent) pour la configuration, la collecte Apify et les fusions | S1 |
| 3 | Dev : publier PostgreSQL sur `127.0.0.1:5432:5432` et exiger `POSTGRES_PASSWORD` (`${POSTGRES_PASSWORD:?…}`) comme dans le compose utilisateur | S3 |
| 4 | Retirer le repli FlareSolverr de `http_fetcher.py` (ou le garder sur une branche d'expérimentation), publier 8191 sur `127.0.0.1` uniquement | S4 |
| 5 | Ajouter les attributs `integrity` + `crossorigin` aux scripts CDN, ou servir les fichiers depuis `web/static/` ; remplacer le Tailwind play CDN par un CSS compilé | S5 |
| 6 | En-têtes de sécurité (CSP adaptée aux CDN restants, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: same-origin`) | S7 |
| 7 | Rotation : régénérer tout secret qui aurait été collé dans un ticket, un chat ou un fichier `*.bak` ; jetons GitHub à portée minimale (fine-grained, ce dépôt seul, *Contents: read/write*) avec date d'expiration | — |

## 4. Gestion des secrets – règles

- Les secrets vivent **uniquement** dans `.env` (jamais commité) ou dans les variables du
  conteneur ; `.env.example` ne contient que des valeurs factices.
- Ne jamais journaliser un secret ni l'inclure dans un message d'erreur, une URL de log ou une
  capture d'écran.
- Avant chaque commit : `git diff --cached | grep -E -i 'gh[pousr]_|github_pat_|sk-ant-|apify_api_|password\s*='`
  (voir `PROTOCOLE_TESTS_DEV.md`).
- Jeton fuité : le révoquer **d'abord** (GitHub, Apify, Anthropic, @BotFather), le remplacer
  ensuite. Le supprimer de l'historique git ne suffit pas.

## 5. Signaler un problème

Problème de sécurité découvert : ne pas ouvrir d'issue publique. Prévenir directement le
mainteneur du dépôt, avec les étapes pour reproduire et l'impact.

## 6. Prochaine itération (V3.1)

- Revue détaillée des routes `POST` (validation, droits, effets de bord) et de l'API JSON.
- Audit des dépendances (`pip-audit`) et épinglage des versions de production.
- Contrôle des contenus HTML collectés affichés dans l'interface (descriptions, titres).
- Durcissement des conteneurs (utilisateur non root, système de fichiers en lecture seule hors
  `data/`).
