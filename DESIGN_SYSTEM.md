# Design System

Référence du design de l'interface, écrite pour être **réutilisée sur d'autres projets**. Toutes les
valeurs viennent du code de l'application ; ce document les rassemble. En cas de doute, le code fait
foi :

| Fichier | Contenu |
|---|---|
| `src/immo_ne_collector/web/static/style.css` | Variables du thème (clair / sombre), ombres, infobulles, composants hors Tailwind |
| `src/immo_ne_collector/web/templates/base.html` | Configuration Tailwind, police, bibliothèques, initialisation des infobulles, bascule de thème |
| `src/immo_ne_collector/web/templates/_components.html` | Classes partagées et macros Jinja (boutons, cartes, badges, champs…) |
| `src/immo_ne_collector/web/templates/_icons.html` | Icônes SVG (macro `icon`) |
| `src/immo_ne_collector/services/property_queries.py` | Textes des infobulles (`TIPS`) |

## Sommaire

1. [Socle technique](#1-socle-technique)
2. [Principes UI/UX](#2-principes-uiux)
3. [Palette de couleurs](#3-palette-de-couleurs)
4. [Typographie](#4-typographie)
5. [Espacements et mise en page](#5-espacements-et-mise-en-page)
6. [Bordures et rayons](#6-bordures-et-rayons)
7. [Ombres](#7-ombres)
8. [Transitions, survol et focus](#8-transitions-survol-et-focus)
9. [Composants](#9-composants)
10. [Infobulles (Tippy.js)](#10-infobulles-tippyjs)
11. [Thème clair / sombre](#11-thème-clair--sombre)
12. [Réutiliser sur un autre projet](#12-réutiliser-sur-un-autre-projet)
13. [Points d'attention](#13-points-dattention)

---

## 1. Socle technique

| Brique | Version | Rôle |
|---|---|---|
| Tailwind CSS (CDN « play ») | 3.4.17, plugin `forms` | Classes utilitaires ; couleurs et ombres branchées sur les variables CSS |
| Variables CSS | – | Couleurs en **canaux RGB** (`61 90 168`), ombres complètes |
| Inter (Google Fonts) | graisses 400, 500, 600 | Police unique |
| Jinja2 | – | Macros de composants (`_components.html`) |
| HTMX | 2.0.4 | Rechargement partiel (filtres, grilles) |
| Tippy.js + Popper | 6.3.7 + 2.11.8 | Infobulles |
| Driver.js | 1.3.1 | Visite guidée (habillée aux couleurs du thème) |

**Aucune couleur n'est écrite en dur** dans les gabarits : tout passe par les classes Tailwind
branchées sur les variables (`bg-surface`, `text-muted`, `border-border`, `bg-accent/10`…).

## 2. Principes UI/UX

1. **Sombre par défaut**, clair au choix. Le choix est mémorisé dans le navigateur et appliqué avant
   l'affichage (pas de flash).
2. **Une seule couleur d'accent** (bleu) pour l'action principale, les liens, la sélection et le
   focus. Les couleurs sémantiques (succès, avertissement, danger) ne servent qu'aux états.
   Le vert est réservé à « Traité » / réussi : un badge informatif reste neutre.
3. **Trois graisses seulement** : 400, 500, 600. Pas de gras 700 (`strong` et `b` sont ramenés à 600).
4. **Grille de 4 px** : tous les espacements sont des multiples de 4 px (échelle Tailwind).
5. **Chiffres alignés** : `tabular-nums` partout où des nombres se comparent (prix, compteurs,
   tableaux, pagination).
6. **Mouvement discret** : 150 ms, `ease-out`, couleurs et ombres seulement (un décalage de 1 px au
   survol des cartes). Tout mouvement est coupé si l'utilisateur a demandé `prefers-reduced-motion`.
7. **Focus toujours visible au clavier** : anneau accent de 2 px (`focus-visible`), jamais supprimé
   sans remplacement.
8. **Chaque contrôle s'explique** : une infobulle (`data-tippy-content`) sur les boutons, badges et
   en-têtes dont le sens n'est pas évident.
9. **Textes dans les paramètres, pas dans les composants** : les macros reçoivent leurs libellés
   (valeurs par défaut en français), les infobulles viennent d'un dictionnaire unique (`TIPS`).
10. **Mobile pris en compte** : zones sûres de l'iPhone (`viewport-fit=cover`,
    `env(safe-area-inset-*)`), pas de focus automatique sur écran tactile, grilles qui passent à une
    colonne.

## 3. Palette de couleurs

Les couleurs sont définies comme **canaux RGB sans `rgb()`**, pour que Tailwind puisse appliquer une
opacité (`bg-accent/10`, `border-accent/40`). Thème clair sur `:root`, thème sombre sur `.dark`.

| Variable | Classe Tailwind | Usage | Clair (RGB) | Clair (hex) | Sombre (RGB) | Sombre (hex) |
|---|---|---|---|---|---|---|
| `--bg` | `bg-bg` | Fond de page | `247 248 250` | `#F7F8FA` | `11 14 19` | `#0B0E13` |
| `--surface` | `bg-surface` | Cartes, barre du haut, menus | `255 255 255` | `#FFFFFF` | `17 21 28` | `#11151C` |
| `--surface-2` | `bg-surface-2` | Champs, en-têtes de tableau, survols, infobulles | `241 243 246` | `#F1F3F6` | `23 28 37` | `#171C25` |
| `--border` | `border-border` | Bordures, séparateurs | `226 230 236` | `#E2E6EC` | `36 43 54` | `#242B36` |
| `--text` | `text-fg` | Texte principal | `21 26 35` | `#151A23` | `230 233 238` | `#E6E9EE` |
| `--text-muted` | `text-muted` | Texte secondaire, libellés, métadonnées | `91 100 114` | `#5B6472` | `143 152 166` | `#8F98A6` |
| `--accent` | `bg-accent`, `text-accent` | Action principale, liens, sélection, focus | `61 90 168` | `#3D5AA8` | `111 140 214` | `#6F8CD6` |
| `--accent-hover` | `bg-accent-hover` | Survol de l'accent | `48 73 140` | `#30498C` | `135 160 228` | `#87A0E4` |
| `--accent-fg` | `text-accent-fg` | Texte posé sur l'accent | `255 255 255` | `#FFFFFF` | `11 14 19` | `#0B0E13` |
| `--success` | `text-success`, `bg-success/10` | Réussi, traité, envoyé | `22 130 93` | `#16825D` | `74 186 140` | `#4ABA8C` |
| `--warning` | `text-warning`, `bg-warning/10` | Modifié, partiel, estimé | `135 90 15` | `#875A0F` | `214 168 87` | `#D6A857` |
| `--danger` | `text-danger`, `bg-danger/10` | Échec, erreur, action destructrice | `192 57 67` | `#C03943` | `224 108 117` | `#E06C75` |

En mode sombre, l'accent s'éclaircit et le texte posé dessus devient foncé (`--accent-fg`), pour
garder le contraste.

### Contraste (WCAG)

| Paire | Clair | Sombre |
|---|---|---|
| Texte sur fond | 16,4:1 | 15,9:1 |
| Texte secondaire sur surface | 6,0:1 | 6,3:1 |
| Texte secondaire sur surface-2 (champs) | 5,4:1 | 5,9:1 |
| Accent sur surface (liens) | 6,5:1 | 5,6:1 |
| Texte sur bouton accent | 6,5:1 | 5,9:1 |
| Succès / avertissement / danger sur surface | 4,8 / 6,0 / 5,4:1 | 7,6 / 8,4 / 5,7:1 |

**Badges** : texte du ton sur son propre fond à 10 %, posé sur surface / fond de page / surface-2.

| Ton du badge | Clair | Sombre |
|---|---|---|
| Accent (Nouveau, validé) | 5,6 / 5,3 / 5,1:1 | 4,9 / 5,3 / 4,6:1 |
| Avertissement (Modifié, estimé) | 5,2 / 4,9 / 4,7:1 | 7,1 / 7,7 / 6,6:1 |
| Succès (Traité, envoyé) | **4,2 / 4,0 / 3,8:1** | 6,5 / 7,0 / 6,0:1 |
| Danger (Échec) | **4,6 / 4,4 / 4,2:1** | 5,1 / 5,5 / 4,7:1 |

Le texte courant atteint partout le niveau AA (4,5:1). **Deux badges du mode clair restent en
dessous : succès et danger** (voir [Points d'attention](#13-points-dattention)).

**Règle : mesurer un ton sur le fond réel du badge**, c'est-à-dire la couleur à 10 % posée sur
la surface. Ce fond teinté fait perdre environ 15 % de contraste par rapport au fond blanc. C'est
pourquoi l'avertissement en mode clair a été assombri de `176 118 20` à `135 90 15` le 09.12.2026 :
l'ancien orange n'atteignait que 3,9:1 sur fond blanc et 3,1:1 dans un badge sur surface-2.

### Les variables, prêtes à copier

```css
:root { /* THÈME CLAIR */
  --bg: 247 248 250;       --surface: 255 255 255;    --surface-2: 241 243 246;
  --border: 226 230 236;   --text: 21 26 35;          --text-muted: 91 100 114;
  --accent: 61 90 168;     --accent-hover: 48 73 140; --accent-fg: 255 255 255;
  --success: 22 130 93;    --warning: 135 90 15;      --danger: 192 57 67;
  --shadow-card: 0 1px 2px rgb(16 24 40 / 0.05);
  --shadow-card-hover: 0 4px 12px rgb(16 24 40 / 0.08);
  --shadow-pop: 0 8px 24px rgb(16 24 40 / 0.12);
  color-scheme: light;
}
.dark { /* THÈME SOMBRE (défaut) */
  --bg: 11 14 19;          --surface: 17 21 28;       --surface-2: 23 28 37;
  --border: 36 43 54;      --text: 230 233 238;       --text-muted: 143 152 166;
  --accent: 111 140 214;   --accent-hover: 135 160 228; --accent-fg: 11 14 19;
  --success: 74 186 140;   --warning: 214 168 87;     --danger: 224 108 117;
  --shadow-card: 0 0 0 1px rgb(255 255 255 / 0.02);
  --shadow-card-hover: 0 4px 16px rgb(0 0 0 / 0.35);
  --shadow-pop: 0 8px 28px rgb(0 0 0 / 0.5);
  color-scheme: dark;
}
html { background: rgb(var(--bg)); }
body { font-feature-settings: "cv11", "ss01"; }
strong, b { font-weight: 600; }
[hidden][hidden] { display: none; } /* plus fort qu'une classe .flex/.grid, sans !important */
```

### La configuration Tailwind correspondante

```html
<script src="https://cdn.tailwindcss.com/3.4.17?plugins=forms"></script>
<script>
  tailwind.config = {
    darkMode: "class",
    theme: {
      extend: {
        fontFamily: { sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"] },
        colors: {
          bg: "rgb(var(--bg) / <alpha-value>)",
          surface: "rgb(var(--surface) / <alpha-value>)",
          "surface-2": "rgb(var(--surface-2) / <alpha-value>)",
          border: "rgb(var(--border) / <alpha-value>)",
          fg: "rgb(var(--text) / <alpha-value>)",
          muted: "rgb(var(--text-muted) / <alpha-value>)",
          accent: "rgb(var(--accent) / <alpha-value>)",
          "accent-hover": "rgb(var(--accent-hover) / <alpha-value>)",
          "accent-fg": "rgb(var(--accent-fg) / <alpha-value>)",
          success: "rgb(var(--success) / <alpha-value>)",
          warning: "rgb(var(--warning) / <alpha-value>)",
          danger: "rgb(var(--danger) / <alpha-value>)",
        },
        boxShadow: {
          card: "var(--shadow-card)",
          "card-hover": "var(--shadow-card-hover)",
          pop: "var(--shadow-pop)",
        },
      },
    },
  };
</script>
```

## 4. Typographie

**Police** : Inter, graisses 400, 500 et 600, chargée depuis Google Fonts
(`family=Inter:wght@400;500;600&display=swap`). Repli : `ui-sans-serif, system-ui, sans-serif`.
Variantes OpenType activées sur `body` : `cv11` (a à un étage) et `ss01` (chiffres ouverts).

**Corps de page** : `font-sans text-sm leading-relaxed text-fg antialiased` sur `<body>`. La taille
de base de l'interface est donc **14 px**, pas 16 px.

| Classe | Taille / interligne | Usage |
|---|---|---|
| `text-xs` | 12 / 16 px | Badges, métadonnées des cartes, en-têtes de tableau, aides (`HINT`), infobulles |
| `text-sm` | 14 / 20 px | **Taille par défaut** : texte, boutons, champs, libellés, liens de navigation |
| `text-base` | 16 / 24 px | Titres de section (`H2`), prix sur les cartes |
| `text-xl` | 20 / 28 px | Titre de page (`H1`) |
| `text-2xl` | 24 / 32 px | Chiffres clés (macro `stat`) |

`text-lg` n'est pas utilisé : l'écart entre 16 et 20 px suffit à hiérarchiser.

| Graisse | Classe | Usage |
|---|---|---|
| 400 | `font-normal` (défaut) | Texte courant |
| 500 | `font-medium` | Boutons, libellés, badges, onglets, titres de carte |
| 600 | `font-semibold` | Titres (`H1`, `H2`), prix, chiffres clés, `strong` |

**Règles**

- Titres : `font-semibold tracking-tight leading-snug` (classes `H1`, `H2`).
- Paragraphes longs : `leading-relaxed`, largeur limitée (`max-w-3xl` sous un titre de page,
  `max-w-md` dans un état vide).
- **`tabular-nums` sur tous les nombres comparables** : prix, pièces, surfaces, compteurs, dates des
  cartes, pagination, cellules de tableau chiffrées.
- Prix au format suisse avec apostrophe : `1'250'000 CHF` (macro `price`).
- Titres de carte coupés à deux lignes (`line-clamp-2`), texte complet en infobulle au-delà de
  60 caractères.

## 5. Espacements et mise en page

**Grille de 4 px** : l'échelle Tailwind (`1` = 4 px) est utilisée telle quelle, sans valeur
arbitraire.

| Valeur | px | Usage typique |
|---|---|---|
| `gap-1`, `space-y-1` | 4 | Icône + texte dans un badge, titre + sous-titre |
| `gap-1.5`, `space-y-1.5` | 6 | Bloc prix / titre / lieu d'une carte |
| `gap-2` | 8 | **Le plus courant** : icône + libellé de bouton, groupes de badges, boutons voisins |
| `gap-3` | 12 | Éléments de menu, alertes (icône + texte) |
| `gap-4`, `space-y-4` | 16 | Champs d'un formulaire, contenu d'une section |
| `p-4` | 16 | Alertes, toasts, barre d'actions groupées |
| `p-5` | 20 | **Intérieur des cartes**, chiffres clés, barre de filtres |
| `p-6` | 24 | Cartes de formulaire plus aérées |
| `gap-6`, `space-y-6` | 24 | **Entre les cartes** d'une grille, blocs d'une page |
| `space-y-8` | 32 | Entre les sections d'une page (`<main>`) |

**Hauteurs de contrôle** : `h-8` (32 px) pour les petits boutons, `h-9` (36 px) pour les boutons
normaux, les champs, les éléments de menu et les boutons icône (`h-9 w-9`). Barre du haut : `h-14`
(56 px).

**Conteneur de page** :

```html
<main class="mx-auto max-w-7xl space-y-8 px-4 py-8 pb-28 sm:px-6 lg:px-8 lg:py-12 lg:pb-28">
```

- largeur maximale 1280 px (`max-w-7xl`), marges latérales 16 → 24 → 32 px selon l'écran ;
- `pb-28` (112 px) en bas pour que le bas de page puisse passer au-dessus de la bulle du chat.

**Grilles de cartes** : `grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3`.

## 6. Bordures et rayons

Bordures : **1 px**, couleur `border-border`. Au survol ou en sélection, elles passent à l'accent
(`hover:border-accent/40`, `border-accent`). Séparateurs : `border-t border-border` ou
`divide-y divide-border`.

| Classe | Rayon | Usage |
|---|---|---|
| `rounded-md` | 6 px | Badges, pastilles sur les photos, code en ligne, compteurs d'onglet |
| `rounded-lg` | 8 px | **Boutons, champs, éléments de menu**, boutons icône, infobulles (8 px aussi) |
| `rounded-xl` | 12 px | **Cartes**, alertes, toasts, états vides, tableaux, visite guidée |
| `rounded-full` | – | Avatar du profil, bulle du chat |

Règle : plus l'élément est grand, plus le rayon est grand (badge 6 → bouton 8 → carte 12).

## 7. Ombres

Trois niveaux seulement, définis par thème (variables) et exposés à Tailwind (`shadow-card`,
`shadow-card-hover`, `shadow-pop`).

| Classe | Clair | Sombre | Usage |
|---|---|---|---|
| `shadow-card` | `0 1px 2px rgb(16 24 40 / 0.05)` | `0 0 0 1px rgb(255 255 255 / 0.02)` | Cartes au repos |
| `shadow-card-hover` | `0 4px 12px rgb(16 24 40 / 0.08)` | `0 4px 16px rgb(0 0 0 / 0.35)` | Carte cliquable au survol |
| `shadow-pop` | `0 8px 24px rgb(16 24 40 / 0.12)` | `0 8px 28px rgb(0 0 0 / 0.5)` | Éléments flottants : menus, toasts, infobulles, bulle du chat, visite guidée |

En sombre, une ombre portée se voit mal : la carte au repos reçoit plutôt un liseré clair presque
invisible, et les éléments flottants une ombre plus dense.

Carte sélectionnée (case cochée) : bordure accent + anneau de 1 px
(`box-shadow: 0 0 0 1px rgb(var(--accent))`).

## 8. Transitions, survol et focus

Classes partagées (dans `_components.html`) :

```jinja
{% set TRANS = "transition-colors duration-150 ease-out motion-reduce:transition-none" %}
{% set FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 focus-visible:ring-offset-2 focus-visible:ring-offset-bg" %}
{% set CARD_HOVER = "transition duration-150 ease-out hover:shadow-card-hover hover:border-accent/40 hover:-translate-y-px motion-reduce:transition-none motion-reduce:transform-none" %}
```

| Élément | Au survol |
|---|---|
| Bouton principal | `bg-accent` → `bg-accent-hover` |
| Bouton secondaire | bordure → `border-accent/50` |
| Bouton discret (ghost), bouton icône, élément de menu | `text-muted` → `text-fg`, fond `bg-surface-2` |
| Lien | `text-accent` → `text-accent-hover`, souligné (`underline-offset-4`) |
| Carte cliquable | ombre `card-hover`, bordure `accent/40`, monte de 1 px |
| Ligne de tableau | fond `bg-surface-2` |
| Onglet inactif | `text-muted` → `text-fg` |

**Règles**

- Durée **150 ms**, courbe `ease-out`. On anime les couleurs et les ombres, le seul déplacement
  étant le 1 px des cartes.
- `motion-reduce:transition-none` (et `motion-reduce:transform-none`) sur tout ce qui bouge ; la
  bulle du chat est aussi couverte par une règle `@media (prefers-reduced-motion: reduce)`.
- Focus : anneau accent à 60 % d'opacité, décalé de 2 px sur la couleur de fond, uniquement au
  clavier (`focus-visible`). Les champs utilisent `focus:border-accent focus:ring-2
  focus:ring-accent/30`.
- Désactivé : `disabled:opacity-50 disabled:cursor-not-allowed`, sans effet de survol.
- Chargement HTMX : la grille est remplacée par un squelette (`skeleton_cards`, `animate-pulse`)
  pendant la requête.

## 9. Composants

Import dans un gabarit :

```jinja
{% from "_components.html" import button, badge, page_header, CARD, INPUT with context %}
{% from "_icons.html" import icon %}
```

### Classes partagées

Pour les éléments trop spécifiques pour une macro, on compose avec ces constantes :

| Constante | Rôle | Classes |
|---|---|---|
| `H1` | Titre de page | `text-xl font-semibold tracking-tight leading-snug text-fg` |
| `H2` | Titre de section | `text-base font-semibold tracking-tight leading-snug text-fg` |
| `CARD` | Carte | `rounded-xl border border-border bg-surface shadow-card` |
| `CARD_HOVER` | Carte cliquable | voir [section 8](#8-transitions-survol-et-focus) |
| `LINK` | Lien dans un texte | `text-accent underline-offset-4 hover:text-accent-hover hover:underline rounded` + `TRANS` + `FOCUS` |
| `LABEL` | Libellé de champ | `block text-sm font-medium text-fg` |
| `HINT` | Aide sous un champ | `text-xs text-muted leading-relaxed` |
| `INPUT` | Champ texte | `h-9 w-full rounded-lg border border-border bg-surface-2 px-3 text-sm text-fg placeholder:text-muted` + focus accent + désactivé |
| `SELECT` | Liste déroulante | `INPUT` + `pr-8` |
| `TEXTAREA` | Zone de texte | comme `INPUT`, avec `py-2 leading-relaxed` et sans hauteur fixe |
| `CHECKBOX` | Case à cocher | `h-4 w-4 rounded border-border bg-surface-2 text-accent` + focus |
| `CHECK_LABEL` | Libellé de case | `inline-flex items-center gap-2 text-sm text-fg cursor-pointer` |
| `TR` / `TD` | Ligne / cellule de tableau | `hover:bg-surface-2` / `px-4 py-3 align-top` |
| `CODE` | Code en ligne | `rounded-md bg-surface-2 px-1 py-0.5 text-xs text-fg` |

### Boutons : `button()`

```jinja
{{ button("Enregistrer", variant="primary") }}
{{ button("Exporter en CSV", href="/export.csv", icon_name="download", size="sm", tip=TIPS.btn_export) }}
{{ button("Annuler", variant="ghost", type="button") }}
```

Base commune : `inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium
whitespace-nowrap`, plus `TRANS` et `FOCUS`. Avec `href`, la macro produit un lien `<a>` qui a
l'apparence d'un bouton.

| Variante | Classes | Usage |
|---|---|---|
| `primary` | `bg-accent text-accent-fg hover:bg-accent-hover` | **Une seule action principale** par zone |
| `secondary` (défaut) | `bg-surface-2 border border-border text-fg hover:border-accent/50` | Actions courantes |
| `ghost` | `text-muted hover:text-fg hover:bg-surface-2` | Actions secondaires, annuler |

| Taille | Classes |
|---|---|
| `md` (défaut) | `h-9 px-4` (36 px) |
| `sm` | `h-8 px-3` (32 px) |

Paramètres : `type`, `href`, `icon_name`, `tip` (infobulle), `name` / `value`, `disabled`,
`aria_label` (obligatoire pour un bouton sans texte), `attrs` (attributs écrits tels quels : **ne
jamais y mettre une donnée venant de l'utilisateur ou d'une annonce**), `cls`.

Bouton icône seul (barre du haut) : `grid h-9 w-9 place-items-center rounded-lg text-muted
hover:bg-surface-2 hover:text-fg`, avec `aria-label` et une infobulle.

### Badges : `badge()`

```jinja
{{ badge("Nouveau", "accent", tip=TIPS.new) }}
{{ badge("Traité", "success", icon_name="check") }}
```

Base : `inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium`. Un ton
= fond à 10 %, texte plein, bordure à 20 % :

| Ton | Classes | Usage |
|---|---|---|
| `neutral` | `bg-surface-2 text-muted border-border` | Information (source, vendeur, inactif) |
| `accent` | `bg-accent/10 text-accent border-accent/20` | Nouveau, validé, en cours |
| `success` | `bg-success/10 text-success border-success/20` | Traité, réussi, envoyé |
| `warning` | `bg-warning/10 text-warning border-warning/20` | Modifié, partiel, prix estimé |
| `danger` | `bg-danger/10 text-danger border-danger/20` | Échec |

Correspondances prêtes à l'emploi : `STATUS_TONES` (statut d'un bien), `RUN_TONES` (collectes),
`DRAFT_TONES` (brouillons d'e-mail), `SELLER_BADGES` + macro `seller_badge()` (agence, particulier,
inconnu, toujours en ton neutre).

Une infobulle rend le badge focalisable (`tabindex="0"`). Dans un lien (une carte), passer
`focusable=False` pour éviter un élément focalisable dans un autre.

### Cartes

- **Conteneur** : `CARD` (+ `CARD_HOVER` si la carte est un lien) ; intérieur `p-5`.
- **Chiffre clé** : `stat(value, label, href=None, tip=None)` : valeur en `text-2xl font-semibold
  tabular-nums`, libellé en `text-sm text-muted`.
- **Carte d'annonce** : `property_card(p, selectable=False)` :
  - photo en 16:9 (`aspect-video`), avec la pastille de statut en haut à gauche et « Nouveau · 24 h »
    en bas à gauche ;
  - prix en `text-base font-semibold`, titre sur deux lignes, lieu avec l'icône `pin` ;
  - pied séparé par `border-t` (pièces, surface, date, en `text-xs tabular-nums`), puis les badges ;
  - case de sélection en haut à droite ; une carte cochée prend une bordure accent.

### Champs de formulaire

```jinja
<label class="{{ LABEL }}" for="email">E-mail</label>
<input id="email" name="email" class="{{ INPUT }}">
<p class="{{ HINT }}">Utilisé seulement pour les notifications.</p>
```

Hauteur 36 px, fond `surface-2` (le champ se détache de la carte `surface`), bordure accent et
anneau à 30 % au focus. Chaque `<form method="post">` de l'application contient aussi
`{{ csrf_input() }}` (sécurité, pas design).

### Autres macros

| Macro | Rôle |
|---|---|
| `page_header(title, subtitle)` | Titre `H1` + sous-titre `text-muted max-w-3xl` ; actions à droite via `{% call %}` |
| `section(title, tip, id)` | Bloc `space-y-4` avec un titre `H2` (infobulle facultative) |
| `alert(tone, title)` | Message encadré `rounded-xl border p-4` au ton choisi, icône à gauche ; `role="alert"` pour `danger`, sinon `status` |
| `toast(tone)` | Confirmation flottante en haut à droite (`shadow-pop`), fermable |
| `empty_state(text, icon_name, action_label, action_href)` | Bordure en pointillés, icône, texte `muted`, bouton facultatif |
| `skeleton_cards(count)` | Squelette de chargement (`animate-pulse`) pendant les requêtes HTMX |
| `tab_link(label, href, active, count)` | Onglet : actif = texte `fg` + soulignement accent de 2 px ; compteur en pastille |
| `table(headers)` | Tableau dans une carte, en-tête `bg-surface-2 text-xs text-muted`, lignes `divide-y`, défilement horizontal |
| `price(value)` | Prix suisse `1'250'000 CHF`, `tabular-nums` |
| `icon(name, size=16)` | Icône SVG (voir ci-dessous) |

### Icônes : `icon()`

SVG en trait, `viewBox 0 0 24 24`, épaisseur **1,5**, extrémités arrondies, couleur héritée
(`currentColor`), `aria-hidden="true"`. Taille par défaut 16 px, 12 px dans les badges et
métadonnées, 20 px dans les états vides.

Icônes disponibles : `home building target clock chart chat mail send user search menu plus bed
expand link external help cog image sun moon check x refresh download upload play arrow-left
chevron-left chevron-right chevron-down alert info inbox pin calendar note filter copy merge
arrow-down arrow-up eye-off undo`.

## 10. Infobulles (Tippy.js)

**Usage** : ajouter `data-tippy-content="…"` à n'importe quel élément (ou passer `tip=` aux macros
`button`, `badge`, `stat`, `tab_link`, `section`). Les éléments chargés par HTMX sont pris en compte
automatiquement.

```html
<span data-tippy-content="Plus vus depuis 7 jours : probablement vendus." tabindex="0">Inactif</span>
```

**Initialisation** (fin de `base.html`) :

```html
<script src="https://unpkg.com/@popperjs/core@2.11.8/dist/umd/popper.min.js"></script>
<script src="https://unpkg.com/tippy.js@6.3.7/dist/tippy-bundle.umd.min.js"></script>
<script>
  function initTooltips(root) {
    root = root || document;
    if (typeof window.tippy !== "function") return;
    var nodes = Array.prototype.slice.call(root.querySelectorAll("[data-tippy-content]:not([data-tippy-ready])"));
    if (root.matches && root.matches("[data-tippy-content]:not([data-tippy-ready])")) nodes.push(root);
    nodes = nodes.filter(function (el) { return el.getAttribute("data-tippy-content"); });
    tippy(nodes, {
      delay: [300, 0], duration: [150, 100], animation: "shift-away-subtle", placement: "top",
      arrow: false, offset: [0, 8], maxWidth: 260, theme: "app", appendTo: function () { return document.body; },
    });
    nodes.forEach(function (el) { el.setAttribute("data-tippy-ready", ""); });
  }
  if (window.htmx) htmx.onLoad(initTooltips); else document.addEventListener("DOMContentLoaded", function () { initTooltips(); });
</script>
```

Avec la feuille d'animation dans le `<head>` :
`https://unpkg.com/tippy.js@6.3.7/animations/shift-away-subtle.css`.

| Réglage | Valeur | Raison |
|---|---|---|
| Délai | 300 ms à l'ouverture, 0 à la fermeture | Pas d'infobulle au simple passage de la souris |
| Durée | 150 ms / 100 ms | Même rythme que les transitions |
| Position | au-dessus, à 8 px, sans flèche | Sobre ; placée dans `body` pour ne jamais être coupée |
| Largeur max | 260 px | Lisible, 2 à 4 lignes |

**Thème « app »** (`style.css`) :

```css
.tippy-box[data-theme~='app'] {
  background: rgb(var(--surface-2)); color: rgb(var(--text));
  border: 1px solid rgb(var(--border)); border-radius: 8px;
  box-shadow: var(--shadow-pop); font-size: 12px; line-height: 1.5; font-weight: 500;
}
.tippy-box[data-theme~='app'] .tippy-content { padding: 6px 10px; }
```

**Règles de rédaction**

- Tous les textes sont dans le dictionnaire `TIPS` (`services/property_queries.py`), disponible dans
  les gabarits : `tip=TIPS.btn_export`.
- Une à deux phrases qui disent **ce qui va se passer** ou **ce que signifie** la valeur, pas le nom
  du bouton.
- Un élément non focalisable qui porte une infobulle reçoit `tabindex="0"`, pour qu'elle s'affiche
  aussi au clavier.

## 11. Thème clair / sombre

- La classe `dark` sur `<html>` active le thème sombre ; Tailwind est configuré en
  `darkMode: "class"`.
- **Sombre par défaut** : `<html lang="fr" class="dark">`, puis un script dans le `<head>` applique le
  choix mémorisé **avant l'affichage** (clé `localStorage["theme"]`, `"dark"` ou `"light"`).
- Le bouton `[data-theme-toggle]` bascule la classe, enregistre le choix et met à jour `aria-pressed`
  et `aria-label` (« Passer en mode clair / sombre »).
- Logos et favicons existent en deux versions (`brand/…/light|dark`). `window.syncThemeIcons()`
  change le favicon ; les logos sont masqués par CSS selon le thème.
- Comme les couleurs ne sont que des variables, **aucune classe `dark:` n'est nécessaire** dans les
  gabarits (sauf pour échanger deux images).

## 12. Réutiliser sur un autre projet

1. Copier le bloc de variables CSS ([section 3](#les-variables-prêtes-à-copier)), le thème Tippy
   ([section 10](#10-infobulles-tippyjs)) et les quelques règles de base (`html`, `body`, `strong`,
   `[hidden]`).
2. Copier la configuration Tailwind ([section 3](#la-configuration-tailwind-correspondante)) et le
   lien Google Fonts d'Inter (400, 500, 600).
3. Copier `_components.html` et `_icons.html` si le projet utilise Jinja ; sinon reprendre les
   chaînes de classes des tableaux de la [section 9](#9-composants) dans les composants du
   framework choisi.
4. Copier le script anti-flash du thème et la bascule ([section 11](#11-thème-clair--sombre)).
5. **Changer de marque = changer `--accent`, `--accent-hover` et `--accent-fg`** dans les deux thèmes,
   puis revérifier les contrastes (au moins 4,5:1 pour le texte).
6. Retirer ce qui est propre à cette application : `property_card`, `seller_badge`, `STATUS_TONES` et
   les tons associés, la galerie photo, la carte Leaflet, les curseurs doubles, le style de Driver.js.

## 13. Points d'attention

- **Changer une couleur sémantique** (`--success`, `--warning`, `--danger`, `--accent`) : revérifier
  le contraste du texte sur la surface **et** sur le fond des badges (couleur à 10 % posée sur
  `surface`, `bg` et `surface-2`), avec au moins 4,5:1 partout.
- **À corriger : badges succès et danger en mode clair** (3,8 à 4,6:1). Valeurs calculées pour
  atteindre au moins 4,6:1 dans les badges en gardant la teinte : `--success: 19 113 81`
  (`#137151`, au lieu de `22 130 93`) et `--danger: 180 53 63` (`#B4353F`, au lieu de
  `192 57 67`). Non appliquées : à valider visuellement.
- **Tailwind en CDN « play »** : pratique (pas d'étape de compilation) mais plus lourd au chargement et
  déconseillé par Tailwind en production. Pour un projet public, compiler Tailwind avec la même
  configuration.
- Dépendances chargées depuis des CDN (unpkg, jsDelivr, Google Fonts) : pas de mode hors ligne.
