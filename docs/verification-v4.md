# Tablée v0.4 — remise en état et durcissement : vérification

Mesures prises le **10 décembre 2026 entre 00:00 et 01:00 UTC** sur la machine
locale (Python 3.14.9, FastAPI 0.133.1, uvicorn 0.54.0, SQLite 3), service sur
`http://127.0.0.1:8800`. Chaque affirmation ci-dessous vient d'une commande,
d'une réponse HTTP, d'une sortie de test ou d'une requête SQL ; les sorties
sont recopiées telles quelles, pas résumées.

État de départ (9 décembre, 23:58 UTC) : `curl http://127.0.0.1:8800/` → `000`,
aucun processus uvicorn, base présente (1 389 réservations) mais service arrêté.

## 1. Démarrage

```console
$ bash server/run.sh
INFO:     Started server process [1650395]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8800 (Press CTRL+C to quit)

$ curl -sS -i http://127.0.0.1:8800/healthz
HTTP/1.1 200 OK
content-length: 11
content-type: application/json
x-content-type-options: nosniff
referrer-policy: no-referrer
x-frame-options: DENY
content-security-policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'
permissions-policy: geolocation=(), camera=(), microphone=()

{"ok":true}

$ curl -sS -i http://127.0.0.1:8800/
HTTP/1.1 200 OK
content-type: text/html; charset=utf-8
content-length: 7014
last-modified: Wed, 09 Dec 2026 17:51:28 GMT
etag: "d229cd99600b89e39c4d3cbdcd765c14"
x-content-type-options: nosniff
```

Le serveur n'a nécessité aucune installation : `fastapi`, `uvicorn`, `httpx` et
`pydantic` étaient présents. `server/run.sh` n'a pas été modifié dans son
contrat (création de la base si absente, puis uvicorn sur `127.0.0.1:8800`,
`PORT` surchargeable).

Redémarrage vérifié plusieurs fois (dont après `seed_db.py --reset`) :
`bash var/restart.sh` → healthz 200 en moins d'une seconde, port unique 8800.

## 2. Défauts constatés et corrigés (14)

| # | Défaut | Preuve avant | Correction | Preuve après |
|---|---|---|---|---|
| 1 | `/robots.txt` en 404 alors que le fichier existe | `GET /robots.txt` → `404 text/plain « Not Found »` | route `GET /robots.txt` (FileResponse + cache 1 h) | `200`, `content-type: text/plain; charset=utf-8`, `Disallow: /admin/` |
| 2 | Rate limit contournable par `X-Forwarded-For` | 11 requêtes avec XFF différent : `[422×11]` (la 11e aurait dû être 429) | `client_ip` ne lit plus l'en-tête brut : pair réel, ou dernier maillon si le pair est un proxy déclaré | instance `--no-proxy-headers` sans proxy déclaré : `[422×10, 429]` ; avec `TABLEE_TRUSTED_PROXIES=127.0.0.1` et préfixe usurpé variable : `[422×10, 429]` |
| 3 | `X-Forwarded-Proto` cru sans condition (cookie `Secure` décidé par le client) | `is_https` = `header == https` même sans proxy | schéma réel, ou en-tête seulement si pair = proxy déclaré | `pytest tests/test_security.py::test_is_https_ne_croit_pas_un_en_tete_client` |
| 4 | Liste des réservations figée après une action du panneau | après « Confirmer » : panneau « Confirmée », toast OK, **ligne du tableau toujours « En attente »** | `onChanged` relit la collection (`store.list`) puis re-rend ; le panneau remplace aussi sa copie de l'historique | après clic : badge de ligne `Confirmée`, `data-statut=confirmee`, 0 erreur console |
| 5 | `couverts: true` accepté comme 1 couvert | Pydantic (mode laxiste) convertissait `true` → `1`, réservation créée | champ `Any` dans le modèle, refus explicite dans `validate_booking` | `422 « Le nombre de couverts doit être un nombre entier. »` |
| 6 | `capacite: true` accepté comme 1 place | même conversion dans `ParametresIn` | mêmes champs en `Any`, refus dans `update_restaurant` | `422 « La capacité doit être un nombre. »` |
| 7 | Jeu de démo : réservations « créées » dans le futur | panneau : « Créée le 11/12/2026 à 16:10 » consulté le 10/12 à 01:15 | `_created_stamp` borne l'horodatage à `now - 5..90 min` | `SELECT count(*) … WHERE cree_le > now` → `0` sur 1 447 lignes |
| 8 | Message 422 sur JSON malformé : « champ « 1 » » | `{"erreur":"Requête illisible (champ « 1 »)…"}` | seuls les noms de champs textuels sont repris | `« Requête illisible : vérifiez les données envoyées. »` |
| 9 | `HEAD /` et `HEAD /healthz` → 405 (sonde = panne) | `curl -I /` → `405 text/plain` | routes `HEAD` explicites (pages, santé, robots) | `curl -I /` → `200`, `content-type: text/html` |
| 10 | Le temps de réponse révélait quels emails existent | aucun PBKDF2 lancé si l'email est absent | `auth.verify_dummy` : hachage factice vérifié dans tous les cas | `pytest …::test_verification_factice_ne_reussit_jamais` + message unique |
| 11 | `/espace-restaurant` redirigeait vers `/admin/` alors que le README annonce la connexion | `303 → /admin/` puis second saut | redirection directe | `303 → /admin/connexion` |
| 12 | Créneau du jour déjà passé : « Ce créneau vient d'être pris » | `slot_state` fusionnait `passe` et `complet` | message distinct, voisins conservés | `pytest …::test_creneau_du_jour_deja_passe_a_un_message_distinct` |
| 13 | `?filtre=` (formulaire remis à zéro) → 422 | `GET /api/admin/reservations?filtre=` → `422 « Filtre inconnu »` | chaîne vide = « toutes » | `200` |
| 14 | Fiche client modifiée : le tableau Clients gardait l'ancienne valeur | allergies « test-vérif » enregistrées (toast OK), colonne Allergies toujours « — » | `onChanged` relit les fiches et reconstruit les lignes | colonne `test-vérif` après enregistrement, puis « — » après effacement ; 0 erreur console |

Deux durcissements sans effet visible, ajoutés au passage :

- purge des seaux de rate limit au-delà de 10 000 clés (le dictionnaire ne
  grossit plus indéfiniment) ;
- migration de `@app.on_event("startup")` vers `lifespan` (l'API est dépréciée
  dans FastAPI 0.133 et polluait la sortie de tests).

## 3. Suite de tests automatisés — 228/228

```console
$ python3 -m pytest
tests/test_admin_reads.py ............... 46
tests/test_auth.py ...................... 26
tests/test_cancel.py .................... 25
tests/test_pages.py ..................... 32
tests/test_persistence.py ...............  5
tests/test_public_api.py ................ 53
tests/test_security.py .................. 10
tests/test_seed_quality.py ..............  8
tests/test_transitions.py ............... 21
tests/test_concurrency.py ...............  2
============================= 228 passed in 3.55s ==============================
```

Chaque test tourne sur une base SQLite jetable (`tmp_path`), un
`var/secret.key` jetable et un journal d'audit jetable : la démo locale, son
mot de passe et `var/audit.log` ne sont jamais touchés. Aucun port n'est ouvert,
aucun réseau n'est utilisé (`TestClient` exécute l'ASGI en mémoire).

Couverture par nature : nominal (création, transitions, annulation, lectures),
limites (1 et 12 couverts, J+0 et J+90, pagination, bornes des paramètres),
erreurs (20 entrées invalides de création, 5 d'annulation, 12 de paramètres,
404/405/409/422/429), persistance (fermeture/réouverture complète du client), concurrence (deux
créations simultanées pour les dernières places), sécurité (auth, cookie,
injection SQL, en-têtes).

## 4. Contrôles HTTP réels — 55/55

```console
$ python3 tools/check_api.py
…
PASS  rafale : 10 créations acceptées, la 11e refusée en 429 — codes [201×10, 429, 429], premier 429 à l'envoi n°11, Retry-After 60
PASS  GET /api/admin/stats : 30 jours de couverts identiques à SQL — 30 jours comparés, écarts aucun
PASS  rafale d'annulations : 10 acceptées, la 11e refusée en 429 + Retry-After
PASS  nettoyage des données de test — 19 réservations de test supprimées

55/55 contrôles conformes — détail dans docs/verification-v3-raw.json
```

La suite parle au serveur réel, marque ses lignes `TEST-AUTO` et les supprime
avant/après (vérifié après coup : 1 447 réservations, 138 clients, 0 ligne de
test, 0 client orphelin, 1 compte staff).

## 5. Parcours de bout en bout dans Chromium

Page publique (`/`) : 7 jours proposés, 24 créneaux, appels
`200 /api/restaurant` et `200 /api/disponibilites?date=2026-12-10&couverts=2`,
**0 erreur console**.

Réservation réelle via l'interface : jour J+2, créneau 12:30, formulaire
rempli, `POST /api/reservations` → `201`, confirmation affichée avec
`TB-88J8` et lien `/annulation?ref=TB-88J8`.

Annulation via `/annulation?ref=TB-88J8` : référence préremplie, focus sur le
téléphone, `POST /api/annulation/verification` → `200` (récapitulatif
« en attente de confirmation »), confirmation explicite, `POST /api/annulation`
→ `200`, écran « Réservation annulée », **0 erreur console**.

Dashboard connecté (`/admin/`) : les six écrans rendus (Aperçu, Réservations,
Service, Clients, Statistiques, Paramètres), seuls appels
`200 /api/admin/etat` et `200 /api/auth/moi`, **0 erreur console**. Un clic sur
« Confirmer » dans le panneau produit `200 PATCH
/api/admin/reservations/res-1085`, un toast, et la ligne du tableau passe à
« Confirmée » sans rechargement (défaut n°4).

Paramètres depuis l'interface : ticket moyen 31,5 → 32,5 enregistré
(`200 PATCH /api/admin/parametres`), toast « Établissement enregistré », valeur
relue à 32,5 puis restaurée à 31,5 (`SELECT ticket_moyen FROM restaurant` →
`31.5`). **0 erreur console**.

Fiche client : allergies d'une cliente passées à « test-vérif »
(`200 PATCH /api/admin/clients/cli-078`), la colonne Allergies du tableau
affiche immédiatement `test-vérif`, puis revient à « — » après effacement
(base : `allergies = ''`). **0 erreur console**.

## 6. Persistance

Réservation créée par l'API (`TB-CXXY`, 2027-02-14 20:00, note
`TEST-VERIF-PERSISTANCE`), confirmée par `PATCH`, puis :

```console
$ pkill -f "[u]vicorn server.app:app" ; bash server/run.sh
$ curl -sS http://127.0.0.1:8800/healthz
{"ok":true}
# après reconnexion :
GET /api/admin/reservations/res-6a8eaa5e → 200, statut « confirmee »,
historique ['creation', 'confirmer']
SQLite : {'id': 'res-6a8eaa5e', 'statut': 'confirmee', 'note': 'TEST-VERIF-PERSISTANCE'}
```

La même propriété est couverte sans redémarrage réel par
`tests/test_persistence.py` (client ASGI fermé puis rouvert, base relue).

## 7. Ce qui reste hors de portée

- **Pas de suppression par l'API** : `DELETE /api/admin/reservations/{id}`
  répond `405` en JSON. C'est un choix (historique client, audit) et non un
  oubli ; la vérification associée est
  `tests/test_pages.py::test_methode_non_autorisee_repond_json`.
- **Sessions sans état serveur** : une déconnexion efface le cookie mais un
  jeton copié reste valide jusqu'à son expiration (12 h). Assumé dans
  `auth.py`, à remplacer par une liste de révocation si le besoin apparaît.
- **Rate limit en mémoire** : par processus. Avec `--workers 1` (le cas de
  `run.sh` et de `tablee.service`) le compteur est global ; plusieurs workers
  imposeraient Redis.
- **Journal d'audit sans rotation** : `var/audit.log` croît indéfiniment ;
  `logrotate` ou une purge planifiée reste à mettre en place en production.
- **Le démonstration locale écoute sur 127.0.0.1** : un client local peut
  toujours usurper `X-Forwarded-For` face à uvicorn, qui fait confiance à la
  boucle locale (`--forwarded-allow-ips 127.0.0.1`). Ce n'est pas une faille
  distante : la vérification de la propriété se fait donc au niveau applicatif
  (pair non déclaré → en-tête ignoré), et en production uvicorn ne réécrit
  `request.client` que si le pair est le proxy.