# Guide Telegram – alertes de mandats

Recevez un message Telegram **dès qu'un nouveau bien correspond à l'un de vos mandats de recherche
actifs**, sans attendre l'e-mail récapitulatif de fin de collecte.

Durée : environ 5 minutes. Il faut un compte Telegram (téléphone ou ordinateur) et l'accès au
fichier `.env` de l'application.

---

## Ce que vous recevrez

Après chaque étape d'une collecte (scrapers natifs, puis chaque site Apify), l'application compare
les biens **apparus depuis le début de la collecte** à vos mandats actifs (mêmes critères que la
page « Mandats »). Pour chaque correspondance :

```
🎯 Immo Collector – Mandat « Neuchâtel 4 pces » : nouveau bien
Appartement 4.5 pièces avec balcon
[NE] 2000 Neuchâtel · 4.5 pces · 102 m² · CHF 690'000
http://localhost:8000/properties/1234
Annonce : https://…
```

- Un bien n'est signalé **qu'une fois par mandat**, même s'il réapparaît dans les collectes
  suivantes.
- Au-delà de 10 correspondances dans une même étape, vous recevez 9 messages détaillés puis **un
  seul récapitulatif** (pas d'avalanche).
- Les **baisses de prix ne déclenchent pas d'alerte**, seuls les nouveaux biens comptent.
- Les messages partent uniquement vers **votre propre conversation** avec votre bot, jamais vers
  un vendeur ni un tiers.

---

## Étape 1 – Créer votre bot

1. Dans Telegram, ouvrez une conversation avec **@BotFather** (le compte officiel, avec le badge
   bleu).
2. Envoyez `/newbot`.
3. Choisissez un nom affiché (ex. « Mes alertes immo ») puis un identifiant qui finit par `bot`
   (ex. `mes_alertes_immo_bot`).
4. BotFather répond avec un **jeton**, de la forme `123456789:AAH…`. C'est votre
   `TELEGRAM_BOT_TOKEN`.

> ⚠️ Le jeton donne le contrôle total du bot. Ne le partagez pas, ne le collez pas dans un
> e-mail ou un ticket, ne le commitez jamais. S'il a fuité : dans @BotFather, `/revoke`, puis
> mettez le nouveau jeton dans `.env`.

## Étape 2 – Trouver votre identifiant de conversation (chat ID)

1. Ouvrez la conversation avec **votre** bot (lien `t.me/<identifiant_du_bot>` donné par
   BotFather) et appuyez sur **Démarrer** (ou envoyez `bonjour`). Sans ce premier message, le
   bot n'a pas le droit de vous écrire.
2. Dans un navigateur, ouvrez l'adresse suivante en remplaçant `<JETON>` par votre jeton :

   ```
   https://api.telegram.org/bot<JETON>/getUpdates
   ```

3. Repérez `"chat":{"id":123456789,…}` dans la réponse. Ce nombre est votre `TELEGRAM_CHAT_ID`.
   Pour un groupe, l'identifiant commence par `-` : gardez le signe.

Si la réponse est `{"ok":true,"result":[]}`, renvoyez un message au bot puis rechargez la page.

## Étape 3 – Configurer l'application

Ajoutez ces deux lignes au fichier `.env`, à la racine de l'application :

```dotenv
TELEGRAM_BOT_TOKEN=123456789:AAH...votre_jeton...
TELEGRAM_CHAT_ID=123456789
```

Puis redémarrez l'application pour qu'elle relise le `.env` :

| Installation | Commande |
|---|---|
| Docker (utilisateur final) | `docker compose -f docker-compose.app.yml up -d` (recrée le conteneur avec les nouvelles variables) |
| Développement (`make run`) | arrêter puis relancer `make run` |

## Étape 4 – Tester

1. Ouvrez **Mon compte**. Le bloc « Mandats (Telegram) » doit indiquer **Activé**.
2. Cliquez sur **Tester Telegram**. Vous devez recevoir :
   « ✅ Immo Collector : Telegram fonctionne. »
3. Vérifiez qu'au moins un mandat est **actif** sur la page « Mandats ». Sans mandat actif,
   aucune alerte ne part.

---

## Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| « Non configuré » sur Mon compte | Variable absente, mal orthographiée, ou application pas redémarrée | Vérifier les deux lignes du `.env`, puis redémarrer (étape 3) |
| « Telegram a refusé le message : Unauthorized » | Jeton faux ou révoqué | Recopier le jeton depuis @BotFather (sans espace ni guillemet) |
| « … chat not found » | Mauvais chat ID, ou vous n'avez jamais écrit au bot | Envoyer un message au bot, puis refaire l'étape 2 |
| « … bot was blocked by the user » | Le bot a été bloqué dans Telegram | Débloquer le bot dans la conversation |
| « Telegram injoignable » | Pas d'accès Internet ou pare-feu | Vérifier la connexion du PC ou du serveur |
| Le test marche mais aucune alerte | Aucun mandat actif, aucun **nouveau** bien correspondant, ou bien déjà signalé | Vérifier les mandats ; consulter le journal de la collecte (page « Collectes ») |

Le journal de chaque collecte contient une ligne
`Alerte mandats (Telegram) : sent, N message(s) pour M bien(s)` quand des alertes sont parties,
ou la raison d'un échec. **Le jeton n'apparaît jamais** dans les journaux ni dans les messages
d'erreur : il est masqué (`***`).

## Désactiver les alertes

Videz (ou supprimez) `TELEGRAM_BOT_TOKEN` ou `TELEGRAM_CHAT_ID` dans `.env`, puis redémarrez
l'application. Pour couper les alertes d'un seul mandat, désactivez ce mandat sur la page
« Mandats ».
