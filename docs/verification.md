# Vérification — Tablée (mesures réelles)

Environnement : Chromium piloté par CDP sur `python3 -m http.server`, page servie en
`http://127.0.0.1:8790/`. Collecteur d'erreurs `window.__errs` injecté **avant**
chargement (erreurs `window.onerror`, promesses rejetées, `console.error`).
Résultats bruts : `docs/verification-raw.json`. Jeu de données exporté depuis
l'application : `docs/seed-generated.json`.

## Rendu et intégrité

| Mesure | Résultat |
|---|---|
| Écrans parcourus | 6/6 (Aperçu, Réservations, Service, Clients, Statistiques, Paramètres) |
| Erreurs console / JS | **0** (cumul sur tous les rechargements et parcours) |
| `<h1>` par écran | 1 sur chacun des 6 écrans |
| Bandeau « Démonstration — données fictives » | visible sur les 6 écrans |
| `scrollWidth` à 1440 px | 1440 (aucun débordement) |
| `scrollWidth` à 390 px | **390** sur les 6 écrans (`documentElement.scrollWidth`) |
| Ressources réseau | 16 requêtes, **toutes same-origin** (aucun CDN, aucune police distante) |
| Contraste texte minimal | **5,16:1** (seuil 4,5:1) — 0 violation |
| Cibles interactives | 0 contrôle sous 24 px |
| Chemin d'erreur | `fetch` de `data/seed.json` bloqué → état « Impossible de charger les données » + message + bouton « Réessayer » fonctionnel (aucune page blanche) — `docs/captures/erreur-chargement-1440.png` |

Captures 1440 : `docs/captures/{apercu,reservations,service,clients,statistiques,parametres}-1440.png`
+ `reservations-panneau-1440.png`. Captures 390 : `{apercu,reservations,service}-390.png`.

## Parcours fonctionnel (jeu de données final)

| Cas | Mesure |
|---|---|
| Confirmer une réservation **future** (`res-1317`, 30/12 21:30, 2 couv.) | statut `confirmee` dans le store, badge « Confirmée », **toujours `confirmee` après `location.reload()`** |
| Confirmer une demande du **jour** (`res-1055`, 22:30, 6 couv.) | compteur Aperçu 62 → **68** (+6) |
| Annuler une réservation comptée du jour (`res-1050`, 20:15, 2 couv.) avec motif | compteur 68 → **66** (−2), motif « Empêchement de dernière minute » conservé après reload, statut `annulee` dans « Futures » |
| Marquer arrivé (`res-1051`) | `arriveLe` posé dans le store, chip « Arrivé » affiché, compteur inchangé (déjà compté) |
| Échap | ferme le panneau de détail, focus rendu au déclencheur |
| Panneau de détail | piège de focus : 12 tabulations consécutives restent dans `.drawer` |
| Tabulation depuis le haut | skip link → 6 liens de navigation → filtres → selects → recherche → lignes du tableau ; outline visible 2 px |

Note : confirmer une réservation **future** ne modifie pas le compteur du jour — c'est
attendu, ce compteur ne compte que la journée en cours ; la persistance est vérifiée
séparément, et les deux actions du jour ci-dessus prouvent le recalcul.

## Filtres et recherche (lignes comptées dans le DOM)

| Filtre | Attendu | Rendu | Conforme |
|---|---|---|---|
| Toutes | 1 391 | 40 (page 1/35) | ✔ |
| Aujourd'hui | 22 | 22 | ✔ |
| Passées | 1 034 | 40 | ✔ (dates toutes < aujourd'hui) |
| Futures | 335 | 40 | ✔ (dates toutes > aujourd'hui) |
| Passées + no-show | 53 | 40 | ✔ (statuts tous `no_show`) |
| Passées + « Sarah Fournier » | 10 | 10 | ✔ (contient `res-0003`) |
| Futures + « Sarah Fournier » | 0 | 0 | ✔ (`res-0003` absente) |
| Recherche « Manon Chevalier » | 18 | 18 | ✔ |

## Cohérence des données (recalcul Python indépendant)

`python3 tools/check_seed.py docs/seed-generated.json` → **21 contrôles, tous OK** :

- 12 tables / 48 places / 138 clients ; identifiants uniques (tables, clients, réservations) ;
- **0 référence orpheline** (`clientId`, `tableId`) ; 0 heure / date / statut / source invalide ;
- fenêtre 2026-10-09 → 2027-01-07 pour une référence au 2026-12-08 (60 jours passés, 30 à venir) ;
- 0 conflit de table (aucune double occupation pendant `dureeServiceMin`) ;
- couverts ≤ places de la table affectée ; annulées exclues des compteurs.

| Indicateur | Interface (DOM) | Recalcul Python |
|---|---|---|
| Couverts du jour | 62 (midi 28 · soir 34) | 62 (28 · 34) |
| Taux de remplissage | 65 % | 65 % |
| CA encaissé estimé | 1 480,50 € | 1 480,50 € |
| Couverts 7 jours | 341 | 341 (365 les 7 jours précédents) |
| Taux de no-show | 5,3 % | 5,3 % (53 sur 993 réservations dues) |
| Taux d'annulation | 3,3 % | 3,3 % (17 sur 509) |
| Réservations du jour | 22 | 22 |

## Paramètres

- Ticket moyen 34 € + ville « Rouen (test) » enregistrés → **persistés après reload** ;
  valeurs remises ensuite à 31,5 € / Rouen.
- Créneau invalide `25:99` → message « Midi — Format HH:MM attendu : 25:99 », aucun écrit.
- « Réinitialiser la démo » → jeu reconstruit (1 391 réservations, référence du jour),
  réglages conservés (La Belle Époque, ticket 31,5 €), retour à l'Aperçu.

## Limites connues

- `localStorage` : la démo est locale au navigateur ; vider le stockage ou changer
  d'appareil régénère le jeu. Si `localStorage` est refusé, un message d'erreur s'affiche
  et les modifications ne survivent pas au rechargement.
- Les tableaux larges défilent **à l'intérieur** de leur carte (le document, lui, ne
  déborde pas à 390 px).
- Aucune authentification, aucun backend : hors périmètre assumé de cette étape.

## Publication (contrôle dans l'environnement cible)

Dépôt : `github.com/pierreospro/tablee-dashboard` (public), GitHub Pages depuis `main`,
racine. URL : https://pierreospro.github.io/tablee-dashboard/

| Contrôle | Résultat |
|---|---|
| `curl` de l'URL publique | HTTP 200 |
| `<title>` servi | `Tablée — Dashboard restaurateur (démonstration)` |
| `<meta name="robots">` | `noindex,nofollow` |
| `css/app.css`, `js/app.js`, `data/seed.json` | 200 avec les bons types MIME (liens relatifs → OK en sous-dossier) |
| Chargement dans Chromium (HTTPS, sous-dossier) | 6 écrans rendus, 1 `<h1>` par écran, **0 erreur console**, 0 requête hors origine |
| `scrollWidth` à 390 px sur la page publique | **390** |
| Données | générées au premier chargement depuis `data/seed.json` (localStorage créé) |
| Timeline du service public | 15 créneaux, 12 tables, blocs cliquables ouvrant le panneau (actions `arriver/terminer/no_show/annuler`) |

Capture de la page publique : `docs/captures/public-github-pages-1440.png`.