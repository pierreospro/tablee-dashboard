# Tablée — dashboard restaurateur (démonstration)

Démo en ligne : **https://pierreospro.github.io/tablee-dashboard/** (`noindex,nofollow`)

Dashboard de réservations pour un restaurant indépendant. Application **statique**
(HTML + CSS + modules ES, aucun framework, aucune étape de build, aucun CDN, aucune
police distante). Les données sont fictives et stockées dans le navigateur.

Client de démonstration : **La Belle Époque**, café-brasserie à Rouen — 12 tables,
48 places, service midi et soir.

Deux modes, une seule interface :

- **statique** (ce qui est publié sur GitHub Pages) : données fictives en `localStorage`,
  aucun serveur, aucun compte ;
- **connecté** (`server/`) : FastAPI + SQLite, page publique de réservation, dashboard
  authentifié sur la même base. Voir « Mode connecté » plus bas.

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

## Mode connecté (v0.2)

```bash
./server/run.sh            # base créée + remplie au premier lancement, puis uvicorn
```

| URL | Rôle |
|---|---|
| `http://127.0.0.1:8800/` | page publique de réservation (mobile d'abord) |
| `http://127.0.0.1:8800/admin/` | dashboard, redirige vers la connexion sans session |
| `http://127.0.0.1:8800/api/...` | API JSON (voir `server/app.py`) |
| `http://127.0.0.1:8800/healthz` | `{"ok":true}` |

- Identifiant de démonstration : `direction@belle-epoque-rouen.fr`. Le **mot de passe est
  généré au seed** et écrit dans `var/demo-access.txt` (hors dépôt) — aucune copie en clair
  ailleurs, la base ne contient qu'un hachage PBKDF2-HMAC-SHA256.
- Base SQLite : `var/tablee.sqlite3`. Journal d'audit : `var/audit.log`.
- `js/store.js` choisit son implémentation au démarrage : API si elle répond, `localStorage`
  sinon. Les six vues sont identiques dans les deux modes.
- Règles métier identiques en JS et en Python : couverts confirmés = `confirmee` + `terminee`,
  `arriver`/`terminer`/`no_show` seulement sur une date du jour ou passée.
- Contrôles reproductibles : `python3 tools/check_api.py` et `python3 tools/check_sql.py`
  (voir `docs/verification-v2.md` pour les mesures de la revue indépendante).

Exposition publique temporaire, si besoin : `cloudflared tunnel --url http://127.0.0.1:8800`
— l'URL `*.trycloudflare.com` ne vit que le temps du processus.

## Hors périmètre

Caisse certifiée NF 525, paiement, commande en ligne et livraison, comptes multiples,
multi-établissements, envoi d'e-mails de confirmation (la référence est affichée à l'écran,
pas envoyée). Pas d'hébergement permanent : le mode connecté tourne en local, l'exposition
publique se fait par tunnel temporaire.

Les données sont fictives : aucune preuve sociale, aucun chiffre d'usage réel n'est
présenté, et la page porte `noindex,nofollow`.
