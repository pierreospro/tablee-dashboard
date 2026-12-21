# Plan de salle — mesures de la version livrée

Mesures faites dans Chrome (via CDP) sur la démo servie en local
(`python3 -m http.server 8791` dans la racine du dépôt), puis sur la version publiée.
Chaque valeur ci-dessous est une sortie brute relue en DOM, pas une estimation.

## Données livrées

```
$ python3 tools/check_plan.py
terrasse  12 tables · 46 places · 4 × 2 pl. (8 places) · 5 × 4 pl. (20 places) · 3 × 6 pl. (18 places)
interieur 12 tables · 48 places · 3 × 2 pl. (6 places) · 6 × 4 pl. (24 places) · 3 × 6 pl. (18 places)
41 contrôles · 0 échec(s)
Plan de salle conforme.
```

## Sélection de salle (1440 × 900)

État initial :

```json
{"room":"terrasse","nbTables":12,"capacite":"46 places","counts":["4 tables","5 tables","3 tables"],
 "chips":"12 tables 46 places 4 × 2 pl. · 5 × 4 pl. · 3 × 6 pl.",
 "status":"Plan livré · aucune modification enregistrée sur cet appareil","stored":null}
```

Après clic sur « Intérieur » :

```json
{"room":"interieur","nbTables":12,"capacite":"48 places","counts":["3 tables","6 tables","3 tables"],
 "chips":"12 tables 48 places 3 × 2 pl. · 6 × 4 pl. · 3 × 6 pl.",
 "status":"Enregistré le 21/12/2026 à 20:22 · retrouvé après rechargement",
 "toast":"Salle « Intérieur » enregistrée · 48 places",
 "t1":"12%/28%","t12":"88%/76%",
 "stored":{"active":"interieur","updatedAt":"2026-12-21T20:22:31.135Z","interieurTotal":48}}
```

Les positions du plan changent (`T1` passe de `16%/30%` à `12%/28%`, `T12` de `85%/78%` à
`88%/76%`) : le plan affiché est bien celui de la salle choisie.

## Édition et enregistrement

| Geste | Mesure |
|---|---|
| « Modifier le plan » | 12 contrôles de capacité affichés, `save` désactivé tant que rien ne change |
| T1 : 2 → 4 places | capacité `50 places`, détail `2 tables / 7 tables / 3 tables`, statut « … — modifications non enregistrées », `save` actif |
| Échange T1 ↔ T12 | `T1` passe à `88%/76%`, `T12` à `12%/28%` |
| « Enregistrer le plan » | notification « Plan « Intérieur » enregistré · 50 places », statut « Enregistré le 21/12/2026 à 20:22 », document écrit : `[["T1",4,11],["T12",6,0]]`, total `50` |

## Rechargement complet (nouveau document, `?v=7`)

```json
{"room":"interieur","nbTables":12,"capacite":"50 places","counts":["2 tables","7 tables","3 tables"],
 "status":"Enregistré le 21/12/2026 à 20:22 · retrouvé après rechargement",
 "t1":"88%/76%","t12":"12%/28%","t1Label":"Table T1, 4 places",
 "totals":["terrasse:46","interieur:50"],"errs":[]}
```

La sélection de salle, la capacité modifiée et l'échange de places sont retrouvés.

## Retour au plan d'origine

Après « Rétablir le plan d'origine » + confirmation :
`{"room":"terrasse","capacite":"46 places","status":"Plan livré · aucune modification enregistrée sur cet appareil","stored":"absent"}`
— la clé `tablee.plan.v1` est bien supprimée.

## Rendu mobile 390 × 844

```json
{"innerWidth":390,"scrollWidth":390,"canvas":"324x324","minTile":"47x47",
 "overlaps":[],"outsideCanvas":[],"numberFont":"11px","stackColumns":"358px"}
```

- aucun débordement horizontal (`scrollWidth = 390`), plan en une colonne ;
- aucune table ne se chevauche ni ne sort du cadre ; plus petite cible tactile 47 × 47 px ;
- nombre de tables lisible à 11 px, capacité à 9 px.

## Contrôle des autres écrans (non-régression)

Sept écrans chargés à 390 px et à 1440 px : `aria-busy="false"`, aucun état d'erreur,
`scrollWidth` égal à la largeur de fenêtre (390 / 1425), `window.__errs` vide à chaque écran.

## Version publiée (GitHub Pages)

Démo : <https://pierreospro.github.io/tablee-dashboard/#/plan-de-salle>
(`origin/main` = `a270243`, Pages `branch: main, path: /`).

Mesures sur cette URL, dans le même navigateur :

| Étape | Résultat |
|---|---|
| Chargement | Terrasse, `46 places`, 12 tables, 0 erreur console |
| Clic « Intérieur » | `48 places`, détail `3 / 6 / 3`, notification « Salle « Intérieur » enregistrée · 48 places », `tablee.plan.v1` écrit |
| T5 : 4 → 6 places puis « Enregistrer le plan » | `50 places`, détail `3 / 5 / 4`, notification « Plan « Intérieur » enregistré · 50 places », horodatage `20:29:59` |
| Rechargement complet (`?v=2`) | Intérieur, `50 places`, détail `3 / 5 / 4`, statut « Enregistré le 21/12/2026 à 20:29 · retrouvé après rechargement » |
| « Rétablir le plan d'origine » | Terrasse, `46 places`, clé locale supprimée |
| Aperçu / Service / Plan de salle | rendus, `aria-busy="false"`, aucune erreur |
| Mobile 390 × 844 | `scrollWidth = 390`, 12 tables, 0 chevauchement, plus petite cible 47 × 47 px |

## Captures

- `docs/captures/plan-1440.png` — Terrasse, bureau
- `docs/captures/plan-1440-interieur.png` — Intérieur, bureau
- `docs/captures/plan-390.png` — Terrasse, mobile
- `docs/captures/plan-390-interieur.png` — Intérieur, mobile
- `docs/captures/plan-public-1440.png` — version publiée, Intérieur édité (50 places)
- `docs/captures/plan-public-390.png` — version publiée, mobile
