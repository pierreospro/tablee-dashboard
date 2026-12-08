# Tablée — dashboard restaurateur (démonstration)

Démo en ligne : **https://pierreospro.github.io/tablee-dashboard/** (`noindex,nofollow`)

Dashboard de réservations pour un restaurant indépendant. Application **statique**
(HTML + CSS + modules ES, aucun framework, aucune étape de build, aucun CDN, aucune
police distante). Les données sont fictives et stockées dans le navigateur.

Client de démonstration : **La Belle Époque**, café-brasserie à Rouen — 12 tables,
48 places, service midi et soir.

## Lancer en local

Les modules ES imposent un serveur HTTP (pas de `file://`) :

```bash
python3 -m http.server 8790
# puis http://127.0.0.1:8790/
```

## Les six écrans

| Écran | Contenu |
|---|---|
| **Aperçu** | 4 indicateurs (couverts confirmés midi/soir, taux de remplissage, prochaine arrivée, CA estimé), arrivées du jour avec action rapide, prochains créneaux libres |
| **Réservations** | Filtres Aujourd'hui / Futures / Passées / Toutes, filtre par statut, recherche nom/téléphone/email, tri, tableau paginé, panneau de détail avec actions |
| **Service** | Timeline des tables par service (midi/soir) et par créneau, couverts par créneau, réservations sans table |
| **Clients** | Liste (visites, dernière visite, no-shows, allergies), fiche avec historique et préférences modifiables |
| **Statistiques** | Couverts par jour sur 30 jours (SVG natif), origine des réservations, taux de no-show, taux d'annulation, semaine contre semaine |
| **Paramètres** | Établissement, créneaux, durée d'occupation, capacité par service, réinitialisation de la démo |

## Données

- `data/seed.json` : configuration de l'établissement, 12 tables, listes de noms/préférences.
- `js/seed.js` : génère clients (138) et réservations (≈1 400) **relativement à la date du
  jour** : 60 jours passés, aujourd'hui, 30 jours à venir. Génération déterministe pour
  une date donnée.
- Persistance : `localStorage` (clé `tablee.demo.v2`). Au premier lancement la démo est
  générée ; si la journée de référence n'est plus la date du jour, elle est régénérée
  automatiquement (les réglages de l'établissement sont conservés).

### Couche de données

`js/store.js` est le **seul** fichier qui touche au stockage :

```js
await store.list('reservations')          // Promise<Array>
await store.read('reservations', id)      // Promise<Object|null>
await store.write('reservations', item)   // upsert par id, Promise<Object>
await store.remove('clients', id)
```

Brancher une API ou une base revient à réécrire `store.js` : les vues ne connaissent
que cette interface. Aucun `localStorage.getItem` ailleurs dans le code.

## Indicateurs : définitions

Tous les chiffres sont recalculés depuis les réservations (`js/metrics.js`), jamais codés
en dur :

- **Couverts confirmés** = somme des couverts au statut `confirmee` ou `terminee`.
  Les statuts `attente`, `annulee` et `no_show` n'entrent dans aucun compteur de couverts.
- **Taux de remplissage** = couverts confirmés du jour / (capacité midi + capacité soir).
- **CA encaissé estimé** = couverts terminés × ticket moyen (réglable dans Paramètres).
- **Taux de no-show** = no-shows / réservations dues sur 60 jours (annulées exclues).
- Service midi = heure < 15:00, service soir = heure ≥ 15:00.

## Vérification

Mesures réelles dans Chromium (voir `docs/verification.md` et `docs/captures/`) :
0 erreur console, `scrollWidth === 390` sur les six écrans à 390 px, contrastes ≥ 5,16:1,
actions persistées après rechargement, compteurs recalculés identiques aux valeurs
recalculées en Python depuis le jeu de données exporté.

```bash
python3 tools/check_seed.py docs/seed-generated.json   # cohérence + indicateurs
```

## Hors périmètre de cette étape

Caisse certifiée NF 525, paiement, commande en ligne, livraison, comptes utilisateurs,
authentification, backend, multi-établissements. `store.js` **permet** le branchement
API, il ne le fait pas.

Les données sont fictives : aucune preuve sociale, aucun chiffre d'usage réel n'est
présenté, et la page porte `noindex,nofollow`.
