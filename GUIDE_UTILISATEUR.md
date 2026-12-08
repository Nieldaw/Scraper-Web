# Guide utilisateur — Immo Collector

Ce guide explique, pas à pas, comment installer et utiliser l'application au quotidien. Aucune
connaissance technique n'est nécessaire.

**En deux mots :** l'application va chercher les annonces de **vente** immobilière en Suisse romande
(Genève, Vaud, Neuchâtel, Jura, Fribourg, Valais), les range au même endroit, et vous aide à préparer
puis envoyer des e-mails de contact aux agences. **Elle n'envoie jamais rien toute seule** : un e-mail
ne part que lorsque vous cliquez vous-même sur **Envoyer**.

| Onglet | À quoi il sert |
|---|---|
| Tableau de bord | Vue d'ensemble : compteurs, dernière collecte, derniers biens arrivés |
| Propriétés | Parcourir, filtrer et consulter les biens collectés |
| Mandats | Enregistrer une recherche et voir les biens qui y correspondent |
| Collectes | Historique des collectes et explication des problèmes |
| Configuration | Choisir sources et cantons, lancer une collecte, importer une page |
| Prospection | Relire, valider et envoyer les e-mails de contact |
| Coûts Apify | Dépenses relevées pour les imports Apify |

---

## 1. Installer l'application (une seule fois)

Il faut un PC Windows 10 ou 11 (64 bits), une connexion internet pour la première installation, et
environ 3 Go d'espace disque.

### Récupérer l'application

1. Enregistrez le fichier **`immo-collector.zip`** que l'on vous a envoyé, par exemple sur le Bureau.
2. Clic droit dessus → **Extraire tout…** → choisissez un dossier simple, par exemple `C:\immo-collector`
   (évitez les dossiers synchronisés OneDrive).

### WSL 2

Docker Desktop a besoin de **WSL 2** (sous-système Windows pour Linux). Au premier lancement,
`demarrer.bat` vérifie sa présence et, s'il manque, l'installe tout seul : cliquez sur **Oui** quand
Windows demande l'autorisation, puis patientez jusqu'à la fin de l'installation.

> Si le script vous demande de redémarrer l'ordinateur après avoir installé WSL, faites-le et relancez
> simplement le script.

### Docker Desktop

L'application fonctionne grâce à un programme appelé **Docker Desktop**. `demarrer.bat` l'installe tout
seul s'il est absent : acceptez la demande d'autorisation de Windows, redémarrez le PC si on vous le demande,
puis relancez `demarrer.bat`.

Si l'installation automatique échoue, faites-la à la main :

1. Ouvrez <https://www.docker.com/products/docker-desktop/> et cliquez sur **Download for Windows**.
2. Double-cliquez sur le fichier téléchargé (`Docker Desktop Installer.exe`) et laissez les options par défaut
   (gardez cochée l'option **WSL 2**). Acceptez la demande d'autorisation de Windows.
3. Redémarrez le PC si l'installateur le demande.
4. Lancez **Docker Desktop** depuis le menu Démarrer. Acceptez les conditions d'utilisation ; vous pouvez
   ignorer la création de compte (« Skip » ou « Continue without signing in »).
5. Attendez que l'icône de baleine en bas à droite de l'écran cesse de bouger et que Docker indique
   **Engine running** (en bas à gauche de la fenêtre). Cela peut prendre une à deux minutes.

---

## 2. Lancer et arrêter l'application

1. Vérifiez que **Docker Desktop est lancé**.
2. Ouvrez le dossier du programme (par exemple `C:\immo-collector`) et **double-cliquez sur `demarrer.bat`**.
   - Si Windows affiche « Windows a protégé votre ordinateur » : cliquez sur **Informations complémentaires**,
     puis **Exécuter quand même**. Le fichier est un simple script texte, que vous pouvez ouvrir avec le
     Bloc-notes pour vérifier.
3. Une fenêtre noire s'ouvre et affiche l'avancement. **Ne la fermez pas** avant le message
   « L'application est prête ».
   - La toute première fois : 5 à 10 minutes (téléchargement et préparation).
   - Les fois suivantes : quelques secondes.
4. Votre navigateur s'ouvre tout seul sur **http://localhost:8000**. C'est l'application. Une visite guidée
   s'affiche au premier lancement.

> Si le navigateur ne s'ouvre pas, ouvrez-le vous-même et tapez `localhost:8000` dans la barre d'adresse.

### Arrêter et relancer

- **Arrêter** : double-cliquez sur **`arreter.bat`**. Vos données sont conservées.
- **Relancer** : double-cliquez à nouveau sur `demarrer.bat` (Docker Desktop doit être lancé).
- Fermer simplement l'onglet du navigateur n'arrête pas l'application ; elle redémarre aussi avec Docker
  Desktop.

Sous macOS ou Linux : même principe avec Docker Desktop, puis `./start.sh` (arrêt : `./stop.sh`).

---

### Changer le nom ou le logo

Le nom affiché en haut à gauche et dans l'onglet du navigateur vient de la ligne `APP_NAME=` du fichier
`.env` (par ex. `APP_NAME=Immopulse`). Le logo et l'icône d'onglet se trouvent dans
`src/immo_ne_collector/web/static/brand/` et suivent le thème clair/sombre :

- `logo-light.svg` (mode clair) et `logo-dark.svg` (mode sombre) : logo complet, nom compris, affiché à
  la place du nom en haut à gauche ;
- `favicon/light/` et `favicon/dark/` : `favicon.ico`, `favicon-32x32.png`, `apple-touch-icon.png`,
  `site.webmanifest`…

Ils sont détectés automatiquement, sans réglage. À défaut, `APP_LOGO=logo.png` (un seul fichier carré
du même dossier) affiche une petite icône à côté du nom.
Ce nom est aussi utilisé dans les e-mails et les messages Telegram. Relancez ensuite l'application
(`demarrer.bat`). Sans logo, l'icône par défaut reste affichée.

## 3. Récupérer les annonces (première utilisation)

Au tout début, l'application est **vide**.

1. Cliquez sur **Configuration** dans le menu de gauche.
2. Laissez les sources et cantons cochés (ou décochez ceux qui ne vous intéressent pas : moins de cantons =
   collecte plus rapide).
3. Cliquez sur **Lancer la collecte**.
4. Vous arrivez sur **Collectes** : la page se met à jour toute seule. Comptez une à deux minutes.
5. Les annonces apparaissent ensuite dans **Propriétés**.

Vous pouvez relancer une collecte quand vous voulez (par exemple chaque matin) pour voir les nouveautés.

---

## 4. Les onglets, un par un

La barre du haut donne accès à toutes les pages. Sur un petit écran, elles sont dans le menu ☰ en haut à
droite. Elle contient aussi :

- une **recherche rapide** (grands écrans), qui ouvre la page *Propriétés* filtrée sur le texte saisi ;
- le bouton **?**, qui relance la visite guidée ;
- le bouton **soleil / lune**, qui bascule entre le mode sombre (par défaut) et le mode clair. Votre choix
  est retenu par le navigateur ;
- l'**avatar « C »** (Collecteur), tout à droite : son menu mène à **Gérer le compte** et à *Configuration*.
  La page *Mon compte* rappelle votre profil (utilisateur local, sans mot de passe) et indique quels services
  sont actifs : Anthropic (brouillons), Apify, envoi d'e-mails, carte, OCR. Elle n'affiche jamais vos clés ;
  pour changer un de ces réglages, modifiez le fichier `.env` puis relancez l'application.
  Elle contient aussi vos **Préférences**, enregistrées directement dans l'application :
  - **Heure de la collecte automatique** : chaque jour à cette heure, l'application lance seule une collecte,
    suivie du rafraîchissement de tous les biens (voir *Mise à jour quotidienne automatique*)
    (Anibis et Lookmove, toute la Romandie, 3 pages ; jamais Apify, qui est payant). Elle doit être démarrée.
    Si le PC était éteint à l'heure prévue, la collecte est rattrapée au démarrage, le jour même. Laissez
    le champ vide pour la désactiver.
  - **E-mail de notification** : après chaque collecte (automatique ou lancée à la main), cette adresse reçoit
    le résumé des **nouveaux biens**, avec les cantons dans le sujet, par exemple « Immopulse – NE, VD :
    5 nouveaux biens ». Aucun e-mail s'il n'y a rien de nouveau. Il faut que l'envoi d'e-mails (SMTP) soit
    configuré dans le `.env`. **Envoyer un e-mail de test** vérifie que tout fonctionne. Ce message part
    uniquement à **votre** adresse, jamais aux vendeurs.

Survolez (ou sélectionnez au clavier) un bouton, un statut, un onglet ou un filtre : une **infobulle**
explique à quoi il sert.

### Tableau de bord

- **Compteurs** : total des biens, *Nouveaux*, *Modifiés*, *Plus disponible*. Cliquez sur un chiffre pour voir
  la liste correspondante.
- **Dernière collecte** : son statut et sa date ; s'il y a eu une erreur, elle est résumée ici.
- **Derniers nouveaux biens** : les 8 biens arrivés le plus récemment.

### Propriétés

Toutes les annonces, sous forme de cartes : photo (ou visuel de remplacement si l'annonce n'en a pas), statut,
prix, titre, localité, pièces, surface et source. 24 biens par page.

- **Recherche** : un mot du titre, de la ville ou de l'adresse.
- **Onglets** :
  - *Tous* — tous les biens ;
  - *Nouveaux* — vus lors d'une seule collecte jusqu'ici ;
  - *Modifiés* — prix ou texte changé depuis la dernière collecte ;
  - *Plus disponible* — l'annonce n'a plus été vue depuis 7 jours, ou a été retirée.
- **Trier** (à droite des onglets) :
  - *Vus récemment* ;
  - *Date d'arrivée* (plus récents ou plus anciens) ;
  - *Prix* (croissant ou décroissant) ;
  - *Surface* (croissante ou décroissante).

  Les biens sans prix ou sans surface passent en dernier.
- **Plus de filtres** : ville, canton, type de bien, prix minimum et maximum, pièces minimum, **agence**.
  La liste des agences ne contient que celles que les annonces indiquent. Anibis ne les donne pas, les imports
  Apify oui. Tant qu'aucune agence n'est connue, la liste affiche « Aucune agence connue ».
- Cochez **Non traités** pour ne voir que les biens que vous n'avez pas encore regardés.

La liste se met à jour toute seule. L'adresse de la page garde les filtres : vous pouvez la mettre en favori.

**Badge bleu « Nouveau · 24 h »** (en bas à gauche de la photo) : le bien a été vu pour la première fois il y a moins de 24 heures. Le vert
est réservé aux biens *traités*.

**Exporter en CSV** (au-dessus des cartes) : télécharge tous les biens qui correspondent aux filtres
actuels, toutes les pages comprises (5 000 au plus). Le fichier s'ouvre directement dans Excel : séparateur
point-virgule, accents conservés. Il a les mêmes colonnes que l'export MASTER ; vos notes n'y figurent pas.

**Vérifier les doublons** (en haut à droite) : ouvre une page qui liste les paires de biens d'une même
localité qui se ressemblent fortement (titre, adresse, prix, surface, pièces), avec un score de similarité.
Par défaut, les paires à 80 % ou plus sont affichées ; choisissez 85, 90 ou 95 % pour ne garder que les plus
proches. Les deux biens sont présentés côte à côte, cliquez sur une carte pour ouvrir sa fiche. Rien n'est
fusionné sans vous : c'est à vous de juger. Deux biens d'une même promotion (même surface, prix voisins)
peuvent sortir avec un score élevé sans être des doublons.

Si c'est bien le même bien, cliquez **Garder celui-ci et fusionner** sous la fiche à conserver : l'autre
fiche disparaît, et ses annonces, son historique de prix, ses brouillons d'e-mails et ses notes sont
rattachés au bien gardé. Les prochaines collectes de ces annonces mettent à jour le bien gardé.

Une erreur ? En haut de la page, **Annuler la dernière fusion** sépare de nouveau les deux biens, exactement
comme avant. Les notes que vous avez écrites depuis la fusion sont conservées. On peut annuler plusieurs
fusions à la suite, de la plus récente à la plus ancienne.

Ce ne sont pas les mêmes biens ? **Ignorer cette paire** (en haut à droite de la paire) : elle ne vous sera
plus proposée. Les paires ignorées sont listées tout en bas de la page, dans « Paires ignorées » ;
**Rétablir** en refait une suggestion.

**Sélection multiple** : chaque carte a une case à cocher en haut à droite. « Tout sélectionner (page) »
coche les 24 biens affichés. Dès qu'un bien est coché, une barre apparaît en bas de l'écran :

- **Marquer comme traités** (ou **Remettre en non traités**) ;
- **Rafraîchir** : l'application relit tout de suite la fiche de chaque bien sur le site d'origine et met
  à jour prix, pièces, surface et titre. Un changement de prix apparaît dans l'historique de la fiche.
  Limites :
  - Anibis uniquement ;
  - 20 biens au plus par clic ;
  - une page par seconde, donc comptez jusqu'à 40 secondes ;
  - si le site refuse les requêtes, l'opération s'arrête et rien n'est modifié.

  Un résumé s'affiche ensuite en haut de la page.

  Pour rafraîchir **tous** les biens chaque jour sans cliquer, voir *Mise à jour quotidienne automatique*
  (section 4, après *Configuration*).

La sélection ne porte que sur la page affichée : changer de filtre ou de page la vide.

**Badge vendeur** (en bas de chaque carte, et dans la fiche) :

- **Agence** : l'annonce est publiée par une agence ou une entreprise, d'après le site ;
- **Particulier** : publiée depuis un compte personnel qui ne porte pas de nom de société. C'est *probable*,
  pas garanti : vérifiez en lisant l'annonce ;
- **Vendeur inconnu** : le site ne le dit pas (fiche non lue, ou information absente). Ce n'est **pas**
  forcément un particulier.

Les badges sont neutres (gris) : le vert reste réservé aux biens *traités*.

**Petite pastille à côté du prix :**

- ✓ *vérifié* : le prix a été lu sur la fiche de l'annonce, on peut s'y fier.
- ≈ *estimé* : prix lu sur la page de résultats, non confirmé. À vérifier avant de s'y fier.
- *pas de pastille* : on ne sait pas (autre site, ou annonce plus ancienne). Ce n'est pas un signe que le
  prix est faux.

### La fiche d'un bien

Cliquez sur une carte. Vous y trouvez prix, pièces, surface, type, vendeur, dates de première et dernière
observation, la carte, et l'**historique** : chaque changement de prix, de titre ou d'agence constaté par une collecte y
ajoute une ligne. Un changement de prix porte un badge avec l'écart : **rouge** pour une baisse
(ex. « ↓ -15'000 CHF (-1,2 %) »), **vert** pour une hausse.

La **carte** montre un cercle centré sur la localité (le village lui-même, ou la commune), pas l'adresse
exacte. Si la localité est inconnue, elle se rabat sur le centre du code postal.

En bas, le tableau des **annonces sources** : un même bien peut être publié sur plusieurs sites. Les doublons
probables sont regroupés, mais prudemment : en cas de doute, deux annonces restent séparées. Chaque ligne a un
lien vers l'annonce d'origine.

**Mes notes** : un champ libre pour noter ce que vous voulez sur le bien (appel à l'agence, visite,
impressions…). Cliquez sur **Enregistrer les notes** ; la date de dernière modification s'affiche dessous.
Pour effacer, videz le champ et enregistrez. Les notes restent dans l'application : elles ne sont ni
envoyées, ni exportées, et une nouvelle collecte ne les efface pas.

Trois boutons sont utiles :

- **Marquer comme traité** : vous avez fini avec ce bien ; il disparaît de la liste « Non traités ».
- **Générer un email** : prépare un brouillon d'e-mail pour **ce** bien (voir la section 5).
- **Créer un mandat depuis cette annonce** : ouvre le formulaire de mandat déjà rempli avec une recherche
  semblable (même ville et type, prix et surface à ±20 %, pièces à ±1).

### Mandats

Un mandat est une **recherche enregistrée** (par exemple « Maisons à Neuchâtel entre 600 000 et 900 000 CHF »).

- **Créer** : donnez un nom (obligatoire), puis choisissez les critères, tous facultatifs :
  - **Villes** : liste des villes présentes, avec recherche et choix multiple ;
  - **Type de bien** : Appartement, Maison, Terrain ;
  - **Prix, pièces, surface** : curseurs à deux poignées. Une poignée laissée tout au bout veut dire
    « pas de limite » ;
  - **Biens actifs uniquement**.

  Un compteur indique en direct combien de biens correspondent.
- **Consulter** : cliquez sur un mandat pour voir le nombre de biens correspondants et leurs cartes (les 100
  premiers).

Rien n'est envoyé : un mandat est une liste à consulter quand vous le souhaitez.

### Collectes

L'historique des 50 dernières collectes, la plus récente en haut. Pour chacune : un **statut**, le nombre de
biens collectés, nouveaux et mis à jour, la durée, et le nombre d'erreurs et d'avertissements.

| Statut | Signification |
|---|---|
| *Réussie* | Tout s'est bien passé |
| *Avertissements* | La collecte a abouti, mais un site a posé un problème |
| *Partielle* | Au moins un site a échoué |
| *Échec* | La collecte s'est arrêtée |
| *En cours…* | La page se rafraîchit toute seule toutes les 4 secondes |

Cliquez sur une collecte pour voir le détail **par site et par canton**, avec la cause en clair et quoi faire :

| Message | Signification | Que faire |
|---|---|---|
| *Lookmove a refusé l'accès (HTTP 403)* | Le site bloque parfois les programmes automatiques | Rien d'anormal. Les autres sites continuent ; réessayez plus tard |
| *Limite le débit (HTTP 429)* | Trop de demandes en peu de temps | Moins de pages, réessayer plus tard |
| *N'a pas répondu à temps* | Le site a mis trop de temps | Réessayer |
| *Fiches de détail Anibis : prix non vérifiés* | Toutes les fiches n'ont pas pu être lues | Les prix concernés portent la pastille ≈ *estimé* |

### Configuration

Pour lancer une collecte sans rien taper :

1. **Sources** : Anibis, Lookmove, Homegate et ImmoScout24. Un seul bouton lance tout ; l'application
   choisit elle-même le moyen de collecte :
   - **Anibis et Lookmove** sont lus directement ;
   - **Homegate et ImmoScout24** (badge *via Apify*) passent par le service Apify, car ces sites bloquent
     les programmes automatiques. Apify est **payant** : comptez « Annonces max » par canton et par site
     (20 si le champ est vide, 100 au plus). Le coût apparaît dans *Coûts Apify*.

   Toutes les sources sont cochées par défaut, sauf Homegate et ImmoScout24 tant qu'Apify n'est pas prêt
   (clé `APIFY_TOKEN` absente du fichier `.env` placé à côté de `demarrer.bat`). Le module Apify est installé
d'office ; après avoir ajouté la clé, relancez `demarrer.bat` : la raison s'affiche alors
   sous ces deux sources.

   Les sites sont collectés l'un après l'autre ; chacun apparaît comme une ligne distincte dans *Collectes*.
2. **Cantons** : NE est coché par défaut ; cochez les autres si besoin.
3. **Limites** (volontairement basses, par respect des sites) :
   - pages par site et canton : de 1 à 5, 5 par défaut ;
   - nombre maximum d'annonces : vide par défaut, donc toutes celles des pages lues ;
   - pour Anibis, le nombre maximum de fiches ouvertes.
4. **Lancer la collecte** : elle démarre en arrière-plan et vous arrivez sur *Collectes*.

Une seule collecte peut tourner à la fois ; si l'une est en cours, le bouton est désactivé.

### Mise à jour quotidienne automatique

L'application s'en occupe seule, une fois par jour, à l'heure choisie dans **Mon compte** (menu « C » en
haut à droite → *Gérer le compte* → *Heure de la collecte automatique*) :

1. elle collecte les nouvelles annonces (Anibis et Lookmove, toute la Romandie) ;
2. puis elle **rafraîchit tous les biens actifs** : le même travail que le bouton **Rafraîchir**, mais pour
   tous les biens ;
3. enfin, si une adresse de notification est enregistrée, elle vous envoie le résumé par e-mail.

Les résultats apparaissent dans **Collectes** ; le rafraîchissement y est noté « Rafraîchissement
quotidien », une ligne par canton. L'application doit être démarrée (avec Docker, elle redémarre seule
avec le PC). Si le PC était éteint à l'heure prévue, tout est rattrapé au démarrage, le jour même. Aucune
tâche Windows n'est nécessaire.

Pour rafraîchir les biens tout de suite, sans attendre : double-cliquez sur **`mise_a_jour_quotidienne.bat`**.

Bon à savoir :
- **Anibis uniquement**, comme le bouton. Une page par seconde : pour environ 800 biens, comptez un quart
  d'heure.
- Si Anibis refuse les requêtes, le rafraîchissement **s'arrête** (sans contourner le blocage). Les biens
  restants seront relus le lendemain, en commençant par les moins récents.
- Il ne démarre pas si une autre collecte est déjà en cours.

### Alertes : erreurs par e-mail, mandats sur Telegram

Deux alertes s'ajoutent au résumé quotidien (réglages visibles dans **Mon compte → Alertes**) :

- **Erreur de collecte** : si une collecte échoue ou s'arrête en partie (site qui bloque, panne…), un
  e-mail part à l'adresse d'alerte (par défaut Yxdrasill@gmail.com, modifiable avec
  `ERROR_NOTIFICATION_EMAIL` dans le `.env`). Son sujet commence toujours par
  **`[ERREUR]`** suivi du nom de l'application (`APP_NAME`, par ex. `[ERREUR] Immopulse`) : dans
  Gmail, créez un filtre sur ce texte, à adapter si vous changez de nom (étiquette, étoile…). Le
  bouton **Tester l'alerte d'erreur** envoie un faux message pour régler le filtre. Nécessite SMTP.
- **Mandats (Telegram)** : dès qu'une étape de collecte trouve un **nouveau** bien qui correspond à un
  mandat actif, un message Telegram part tout de suite (titre, lieu, pièces, surface, prix, liens).
  Chaque bien n'est signalé qu'une fois par mandat ; au-delà de 10 biens d'un coup, les derniers sont
  regroupés dans un seul message. Les baisses de prix ne déclenchent pas d'alerte.

Mettre en place Telegram (une seule fois) :

1. Dans Telegram, ouvrez **@BotFather**, envoyez `/newbot` et suivez les questions ; il vous donne un
   **jeton** (`123456789:ABC…`).
2. Ouvrez la conversation avec votre nouveau bot et envoyez-lui un message (par ex. « bonjour »).
3. Dans un navigateur, ouvrez `https://api.telegram.org/bot<JETON>/getUpdates` : le nombre après
   `"chat":{"id":` est votre **identifiant de conversation**.
4. Ajoutez au `.env` : `TELEGRAM_BOT_TOKEN=…` et `TELEGRAM_CHAT_ID=…`, puis relancez l'application.
5. **Mon compte → Tester Telegram** : le message d'essai doit arriver.

Ne partagez jamais le jeton du bot : il permet d'écrire en son nom.

**Importer une page HTML** : pour un site que l'application ne sait pas lire seule (Homegate, ImmoScout24…),
ouvrez la page de résultats dans votre navigateur, enregistrez-la (`Ctrl+S`), puis dans **Configuration →
Importer une page HTML** choisissez le site, le canton et le fichier. Seules les annonces **à vendre** sont
gardées.

### Prospection

Là où se trouvent vos brouillons d'e-mails (voir la section 5).


---

## 5. Les e-mails de prospection

### Principe

1. Sur la fiche d'un bien, cliquez sur **Générer un email**.
2. Vous arrivez sur la page **Prospection**. Le brouillon met **10 à 30 secondes** à apparaître :
   **rechargez la page** (touche F5) après quelques instants.
3. Vous **relisez** le texte.
4. Vous cliquez sur **Valider**.
5. Vous vérifiez l'adresse du destinataire, puis vous cliquez sur **Envoyer**.

### Les statuts d'un brouillon

| Statut | Signification | Boutons disponibles |
|---|---|---|
| **Brouillon** | Généré, pas encore relu | *Valider*, *Marquer comme envoyé* |
| **Validé** | Vous l'avez relu et approuvé | *Envoyer*, *Remettre en brouillon*, *Marquer comme envoyé* |
| **Envoyé** | Parti (date et destinataire enregistrés) | aucun : il n'est plus modifiable |

Les onglets en haut de la page (*Tous*, *Brouillon*, *Validé*, *Envoyé*) filtrent la liste.

### Le bouton « Envoyer »

Il n'apparaît que sur les brouillons **validés**. À côté, une case **Destinataire (contact de l'agence)** :

- si l'annonce publie l'adresse e-mail de l'agence, la case est **déjà remplie** ;
- sinon, ouvrez l'annonce d'origine (lien dans la fiche du bien), copiez l'adresse de contact de l'agence et
  collez-la dans la case.

Après l'envoi, un message vert confirme le départ et le brouillon passe à **Envoyé**. Si un message rouge
s'affiche, l'e-mail **n'est pas parti** ; le message explique pourquoi (adresse invalide, serveur d'e-mail qui
refuse…).

Le bouton est **grisé** dans deux cas :

- le texte contient encore `[Votre nom]` ou `[Votre agence]` : demandez à la personne qui a installé
  l'application d'enregistrer votre nom et votre agence, puis régénérez le brouillon ;
- l'envoi direct n'est pas configuré : envoyez alors le texte depuis votre messagerie habituelle (copier-coller),
  puis cliquez sur **Marquer comme envoyé**.

### Avant d'envoyer — à vérifier chaque fois

- **Relisez tout.** Le texte est écrit par une intelligence artificielle ; il peut contenir une erreur.
- Vérifiez que le message ne dit rien que l'annonce ne dit pas.
- Vérifiez l'**adresse du destinataire** : c'est celle de l'agence qui publie l'annonce.

### Si le message « Aucune clé API Anthropic n'est configurée » s'affiche

La génération d'e-mails a besoin d'une **clé** (un code personnel fourni par Anthropic). Elle n'est pas encore
enregistrée. Demandez à la personne qui a installé l'application de la configurer. Le reste de l'application
fonctionne sans cette clé.

> **Coût :** chaque e-mail généré coûte quelques centimes. Ne cliquez pas sur « Générer un email » pour tous
> les biens « au cas où » : choisissez ceux qui vous intéressent.

---

## 6. Qualité des données — à savoir

- **Prix Anibis** : sur la page de résultats d'Anibis, prix, titres et nombres de pièces ne sont pas fiables.
  L'application ouvre donc la fiche de chaque annonce pour lire les vrais chiffres. Quand elle n'a pas pu
  le faire, le prix porte la pastille **≈ estimé** : ne l'utilisez pas tel quel.
- **Prix bizarre** (par exemple une maison à 2 141 CHF) : l'erreur vient souvent du vendeur lui-même, pas de
  l'application.
- **Terrains** : la surface indiquée est celle de la parcelle, pas une surface habitable.
- **Photos** : affichées quand l'annonce en fournit ; sinon, un visuel de remplacement.
- **Adresse lue sur une photo** : quand une annonce ne donne pas d'adresse, l'application peut essayer de lire
  un panneau de rue sur les photos (si la personne qui gère l'application l'a activé). Une telle adresse est
  une **piste à vérifier**, pas une certitude.
- **Ventes uniquement** : les locations, et les annonces dont on ne sait pas si elles sont à vendre, sont
  écartées.

---

## 7. Les fichiers exportés

Les exports CSV (ouvrables avec Excel) se trouvent dans le dossier **`data`**, à côté de `demarrer.bat`,
sous `data\exports`. Il y en a un jeu global et un jeu par canton (`data\exports\by_canton\NE`, etc.) :
tous les biens, les nouveaux, les modifiés, les inactifs…

---

## 8. Problèmes fréquents

| Symptôme | Que faire |
|---|---|
| « Docker Desktop n'est pas lancé » | Ouvrez Docker Desktop, attendez « Engine running », relancez `demarrer.bat` |
| « L'installation automatique de WSL 2 a échoué » | Terminal (administrateur) → `wsl --install`, redémarrez, relancez `demarrer.bat` |
| « Docker Desktop n'est pas installé » | `demarrer.bat` l'installe seul ; sinon, voir la section 1 |
| Docker demande d'activer la virtualisation ou WSL | Redémarrez le PC ; sinon, demandez de l'aide (réglage du BIOS) |
| « port is already allocated » (port 8000) | Un autre programme utilise ce port : fermez-le, puis relancez |
| Windows bloque `demarrer.bat` | *Informations complémentaires* → *Exécuter quand même* |
| La page ne s'ouvre pas | Attendez 30 secondes, puis actualisez (F5) |
| La liste est vide | Vous n'avez pas encore lancé de collecte : voir la section 3 |
| Un prix paraît faux | Regardez la pastille : ≈ *estimé* signifie « à vérifier sur l'annonce » |
| Le brouillon n'apparaît pas | Patientez 30 secondes et rechargez la page. Sinon, prévenez la personne qui gère l'application |
| Le bouton *Envoyer* est grisé | Voir « Le bouton Envoyer » (section 5) |
| Message rouge après *Envoyer* | L'e-mail n'est pas parti. Corrigez l'adresse, ou prévenez la personne qui gère l'application |

**Tout effacer et repartir de zéro** supprime toutes les données (biens, brouillons, historique). Ne le faites
qu'en connaissance de cause et demandez conseil avant.

---

## 9. À retenir

- L'application **ne contacte personne d'elle-même** : un e-mail ne part que sur votre clic **Envoyer**, après
  validation.
- Elle ne garde que les annonces **publiques** et **à vendre**.
- Elle ne cherche pas d'informations sur la situation personnelle des vendeurs.
- Relisez toujours un e-mail et son destinataire avant de l'envoyer.
