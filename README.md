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
| **Plan de salle** | Plan visuel par salle (Terrasse / Intérieur) : 12 tables numérotées, capacités 2/4/6, capacité totale recalculée, édition et enregistrement local du plan |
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

### Plan de salle (v0.5)

L'écran **Plan de salle** (`#/plan-de-salle`) dessine le plan d'une salle à partir de
`data/seed.json` :

| Salle | Tables | Répartition | Capacité |
|---|---|---|---|
| Terrasse | 12 | 4 × 2 pl. · 5 × 4 pl. · 3 × 6 pl. | **46 places** |
| Intérieur | 12 | 3 × 2 pl. · 6 × 4 pl. · 3 × 6 pl. | **48 places** |

- Chaque salle porte ses `slots` (positions en % du cadre) et ses `tables` (`id`, `nom`,
  `places`, `slot`). La forme suit la capacité : ronde (2), carrée (4), rectangulaire (6).
- La **capacité totale** et le **détail par capacité** (nombre de tables de 2 / 4 / 6, places
  correspondantes) sont recalculés à partir des tables, jamais saisis à la main.
- Le sélecteur Terrasse / Intérieur change le plan, les tables et la capacité affichés.
- **Édition** : « Modifier le plan » permet de changer la capacité d'une table (2, 4 ou 6) et
  d'échanger la place de deux tables (cliquer une table, puis une autre). « Enregistrer le
  plan » écrit le document et affiche un retour visible : notification et ligne d'état
  horodatée (« Enregistré le 21/12/2026 à 20:24 »). « Annuler » jette le brouillon,
  « Rétablir le plan d'origine » efface l'enregistrement local.
- **Persistance** : document local `tablee.plan.v1` (localStorage), séparé du jeu de
  démonstration pour survivre à sa régénération quotidienne ; il fonctionne aussi en mode
  connecté, où le serveur n'expose pas encore de tables par salle. La sélection de salle est
  enregistrée au moment du clic.
- Les 12 tables de la salle Intérieur reprennent exactement celles du dashboard (`data/seed.json`
  → `tables`), donc sa capacité reste égale à `restaurant.capacite` (48) : Paramètres, Service
  et Plan de salle ne se contredisent pas. L'affectation des réservations par salle reste hors
  périmètre (voir « Hors périmètre »).

Contrôle statique du plan livré :

```bash
python3 tools/check_plan.py   # 41 contrôles : 12 tables/salle, capacités, places uniques, totaux
```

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

## Mode démonstration (dashboard sans mot de passe)

Le pied de page de la page publique contient un lien « Espace du restaurant ». Il pointe vers
`/espace-restaurant`, qui :

- redirige vers le **chemin de démonstration secret** si `TABLEE_DEMO_PATH` est défini dans
  l'environnement du service (fichier `/etc/tablee/env`, hors dépôt) — une vraie session signée
  est émise côté serveur, sans mot de passe, avec audit `auth.demo` ;
- redirige vers `/admin/connexion` sinon (comportement de production).

Le chemin est un jeton aléatoire de 32 caractères, jamais commité (le dépôt est public), et
`/admin/` reste protégé : le contourner exige de connaître le jeton. Pour refermer l'accès :

```bash
sudo sed -i '/^TABLEE_DEMO_PATH=/d' /etc/tablee/env && sudo systemctl restart tablee
```

Le code d'authentification n'est pas court-circuité : la démo passe par `auth.make_session`,
donc cookies, expiration, audit et règles restent identiques à une connexion classique.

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

Mesures réelles dans Chromium (voir `docs/verification.md`, `docs/verification-plan.md` et
`docs/captures/`) :
0 erreur console, `scrollWidth === 390` sur les six écrans à 390 px, contrastes ≥ 5,16:1,
actions persistées après rechargement, compteurs recalculés identiques aux valeurs
recalculées en Python depuis le jeu de données exporté.

```bash
python3 tools/check_seed.py docs/seed-generated.json   # cohérence + indicateurs
```

## Mode connecté (v0.4)

```bash
python3 -m pip install -r deploy/requirements.txt   # fastapi + uvicorn épinglés
./server/run.sh            # base créée + remplie au premier lancement, puis uvicorn
```

`server/run.sh` crée `var/tablee.sqlite3` si elle manque (via
`server/seed_db.py`), puis lance uvicorn sur `127.0.0.1:8800`. Le port se change
avec `PORT=9000 ./server/run.sh`. Le script ne fait rien d'autre : si le port
est occupé ou si une dépendance manque, l'erreur est celle d'uvicorn, sans
masquage.

| URL | Rôle |
|---|---|
| `http://127.0.0.1:8800/` | page publique de réservation (mobile d'abord) |
| `http://127.0.0.1:8800/annulation` | page publique d'annulation (référence + téléphone) |
| `http://127.0.0.1:8800/admin/` | dashboard, redirige vers la connexion sans session |
| `http://127.0.0.1:8800/api/...` | API JSON (voir `server/app.py`) |
| `http://127.0.0.1:8800/healthz` | `{"ok":true}` (GET et HEAD) |
| `http://127.0.0.1:8800/robots.txt` | règles d'indexation (`Disallow: /admin/`) |

- Identifiant de démonstration : `direction@belle-epoque-rouen.fr`. Le **mot de passe est
  généré au seed** et écrit dans `var/demo-access.txt` (hors dépôt) — aucune copie en clair
  ailleurs, la base ne contient qu'un hachage PBKDF2-HMAC-SHA256.
- Base SQLite : `var/tablee.sqlite3`. Journal d'audit : `var/audit.log`.
- `js/store.js` choisit son implémentation au démarrage : API si elle répond, `localStorage`
  sinon. Les six vues sont identiques dans les deux modes.
- Règles métier identiques en JS et en Python : couverts confirmés = `confirmee` + `terminee`,
  `arriver`/`terminer`/`no_show` seulement sur une date du jour ou passée.
- **Aucune route `DELETE`** n'est exposée : ni une réservation ni un client ne se supprime par
  l'API. Une annulation change le statut et laisse la ligne (historique client, audit). Les seules
  suppressions sont celles de `tools/check_api.py`, qui nettoie ses propres lignes de test en SQL.
- **Rate limit et proxy** : les limiteurs comptent par adresse de pair, jamais par la valeur brute
  d'un en-tête client. Deux configurations valides :
  1. uvicorn normalise lui-même l'en-tête (`--proxy-headers --forwarded-allow-ips 127.0.0.1`,
     c'est ce que fait `deploy/tablee.service`) : `request.client` porte alors l'adresse du client ;
  2. uvicorn est lancé sans gestion de proxy : déclarer le proxy dans `TABLEE_TRUSTED_PROXIES`
     (`127.0.0.1,::1`), et seul le **dernier** maillon de `X-Forwarded-For`, ajouté par le proxy,
     est lu.
  Sans l'une ou l'autre, l'en-tête est ignoré : un client qui le change à chaque requête ne gagne
  pas un compteur neuf (c'était le cas avant correction).

### Annulation en ligne (v0.3)

Le client annule sans téléphoner, sans compte et sans e-mail. Deux points d'entrée :

| Route | Rôle |
|---|---|
| `POST /api/annulation/verification` | récapitulatif en lecture seule : `{reference, telephone}` → nom, date, heure, couverts, statut, `annulable` |
| `POST /api/annulation` | annulation : `{reference, telephone, motif?}` → `200 {reference, statut:"annulee", date, heure, couverts, annuleeLe}` |

- La **référence seule ne suffit jamais** : le couple référence + téléphone est exigé, le
  téléphone est comparé sous forme canonique (`06 12 34 56 78`, `+33 6 12 34 56 78` et
  `0612345678` désignent la même ligne) et à temps constant (`hmac.compare_digest` sur un
  condensé SHA-256).
- Échec du couple → `404` avec un message **unique et générique**, identique pour une
  référence inconnue et pour un mauvais téléphone : aucun oracle d'existence, aucune donnée
  d'une autre réservation dans le corps de la réponse.
- Annulation acceptée seulement pour `attente` et `confirmee`, et seulement **avant l'heure
  du créneau** (Europe/Paris). Sinon `409` explicite avec le numéro du restaurant.
- Écriture : `statut='annulee'`, `motif` (défaut « Annulation en ligne »), `maj_le`, un
  événement `resa_events` (`action='annuler'`, `par='site public'`). Aucune ligne n'est
  jamais supprimée : la réservation reste dans l'historique du client et le recalcul des
  couverts confirmés de l'Aperçu la retire automatiquement.
- Même limiteur que la création : 10 requêtes/minute/IP (`scope="annulation"`), `429` avec
  `Retry-After`.

- Contrôles reproductibles : `python3 tools/check_api.py` et `python3 tools/check_sql.py`
  (voir `docs/verification-v4.md` pour les mesures de la remise en état, et
  `docs/verification-v3.md` pour la version en production).

Exposition publique : `deploy/provision-caddy.sh` installe l'app sur un serveur déjà servi par
Caddy (`https://reservation-192-248-172-80.sslip.io` pour la démo actuelle) ; en local, un
tunnel jetable reste possible avec `cloudflared tunnel --url http://127.0.0.1:8800`.

Mesures de la remise en état (bugs corrigés, sorties brutes) :
**`docs/verification-v4.md`**.

## Contrôles automatisés

```bash
python3 -m pip install -r deploy/requirements.txt -r tests/requirements.txt
python3 -m pytest                  # 228 tests, ~4 s, aucun port, aucun réseau
python3 -m pytest -q tests/test_cancel.py     # un fichier
```

La suite (`tests/`) utilise `fastapi.testclient.TestClient` : l'application ASGI est exécutée en
mémoire, sur une base SQLite jetable par test (`tmp_path`), avec un `var/secret.key` et un
`var/audit.log` eux aussi jetables. **Lancer les tests ne touche ni la démo locale, ni son mot de
passe, ni le journal d'audit.** Les dates de référence viennent de l'API (`dateDuJour`), jamais de
l'horloge supposée de la machine.

| Fichier | Ce qui est réellement vérifié |
|---|---|
| `test_pages.py` | `/`, `/annulation`, `/admin/connexion`, `/robots.txt`, statiques, `HEAD`, 404/405 JSON vs texte, CSP et en-têtes, `var/` jamais servi, aucune URL externe dans les pages publiques |
| `test_auth.py` | login 204 + cookie HttpOnly/SameSite=Lax, message unique pour email inconnu et mot de passe faux, session altérée/expirée/compte supprimé refusée, 10 routes staff en 401 sans cookie, limiteur de connexion (8/min) |
| `test_public_api.py` | configuration et créneaux (3 midi + 4 soir sur la base de test), 20 entrées invalides sans écriture, création + tables liées + événement, dédoublonnage 2 min, téléphone `+33` normalisé, 12 couverts = assemblage de tables, saturation → 409 avec voisins |
| `test_transitions.py` | `confirmer`/`arriver`/`terminer`/`no_show`/`annuler`, refus sur date future, double action → 409, motif tracé, historique et `actionsPossibles`, id inconnu → 404 |
| `test_cancel.py` | vérification sans écriture, 404 strictement identique pour mauvais téléphone et référence inconnue, téléphones équivalents (`+33`, points, `0033`), annulation sans suppression de ligne, créneau passé fermé, limiteur 10/min |
| `test_admin_reads.py` | `/api/admin/etat` vs SQL, filtres et recherche sans accent, pagination, agrégats clients, statistiques 30 jours vs SQL, paramètres (patch partiel, bornes, créneaux triés/dédupliqués) |
| `test_persistence.py` | écriture relue après fermeture/réouverture complète du client ASGI, transition et annulation publiques persistées, journal d'audit sans secret, WAL + clés étrangères |
| `test_security.py` | limiteur 10/min, `X-Forwarded-For` usurpé sans effet, proxy de confiance lisant le dernier maillon, `X-Forwarded-Proto` non cru sans proxy, injection SQL inerte, CSP sans `unsafe-inline` pour les scripts |
| `test_seed_quality.py` | aucune réservation créée « dans le futur », statuts/tables cohérents, références uniques, pas de client deux fois au même créneau, génération déterministe, horizon −60/+30 jours |
| `test_concurrency.py` | deux créations simultanées pour les dernières places : un 201 et un 409, une seule ligne écrite, jamais « database is locked » |

Deux contrôles complémentaires restent utiles, et sont plus lents par construction :

```bash
python3 tools/check_api.py   # ~4 min : 55 contrôles HTTP réels sur :8800, avec 3 pauses de 61 s
                             # pour mesurer le rate limit sans le contourner
python3 tools/check_sql.py   # cohérence SQL (doublons de tables, liens orphelins)
```

`tools/check_api.py` parle au serveur **réel** : il faut `./server/run.sh` dans un autre terminal.
Il nettoie ses lignes de test (note `TEST-AUTO`) avant et après, et réécrit
`docs/verification-v3-raw.json`.

### Ce qui a été vérifié à la main, en plus

- parcours public complet dans Chromium (choix du jour, créneau, formulaire, confirmation,
  annulation avec référence préremplie), 0 erreur console, seuls appels `/api/restaurant`,
  `/api/disponibilites`, `/api/reservations`, `/api/annulation*` ;
- dashboard connecté : les six écrans rendus, 0 erreur console, seuls appels `/api/admin/etat` et
  `/api/auth/moi` ; une action du panneau met à jour la ligne du tableau derrière (auparavant elle
  restait « En attente » jusqu'au rechargement) ;
- persistance : réservation créée et confirmée, serveur arrêté puis relancé, ligne et historique
  intacts ; annulation publique relue après redémarrage ;
- `curl -I /` et `curl -I /healthz` → 200 (les sondes en HEAD ne reçoivent plus 405).

## Hors périmètre

Caisse certifiée NF 525, paiement, commande en ligne et livraison, comptes multiples,
multi-établissements, envoi d'e-mails de confirmation (la référence est affichée à l'écran,
pas envoyée). Le plan de salle décrit le mobilier : l'affectation des réservations **par salle**
n'est pas encore branchée (l'écran Service utilise la liste de tables du dashboard). Pas d'hébergement permanent : le mode connecté tourne en local, l'exposition
publique se fait par tunnel temporaire.

Les données sont fictives : aucune preuve sociale, aucun chiffre d'usage réel n'est
présenté, et la page porte `noindex,nofollow`.
