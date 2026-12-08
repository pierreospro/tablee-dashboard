# Tablée v0.2 — vérification

Deux modes coexistent : la **démo statique** (`localStorage`, publiée sur GitHub Pages) et le
**mode connecté** (FastAPI + SQLite, servi sur `127.0.0.1:8800`). Les chiffres ci-dessous sont
des mesures, pas des appréciations.

## 1. Mode connecté — parcours de bout en bout

| Contrôle | Résultat mesuré |
|---|---|
| `/admin/` sans session | `303 → /admin/connexion?suite=/admin/` |
| Les 4 routes staff sans cookie | `401` sur `reservations`, `stats`, `clients`, `parametres` |
| Mot de passe erroné | `401 {"erreur":"Identifiants incorrects."}` |
| Cookie de session (HTTPS) | `HttpOnly; Secure; SameSite=lax; Path=/; Max-Age=43200` |
| Réservation publique créée depuis `/` (390 px) | `201`, réf `TB-WMSF`, statut `attente`, table T3 |
| La même résa vue côté staff | présente dans « Aujourd'hui », recherche « Vasseur » → 2 lignes |
| Confirmation depuis le dashboard | toast « Réservation confirmée », compteur **68 → 70** (midi 28 → 30) |
| Après `location.reload()` | compteur `70/96`, statut `confirmee` conservé |
| Agrégats SQL comparés au dashboard | `70` couverts (midi 30 · soir 40) — **identiques** |
| Journal d'audit de la résa | `creation` (`par=site public`) puis `confirmer` (`par=direction@…`) |
| Captures | `docs/captures/v2/` (390 et 1440, page publique + dashboard) |

## 2. Règles métier

| Cas | Attendu | Mesuré |
|---|---|---|
| `arriver` sur une date future (+2 j) | refus | `409` |
| `terminer` sur une date future | refus | `409` |
| `confirmer` sur une date future | accepté | `200`, statut `confirmee` |
| Créneau saturé : 6 places restantes, résa de 6 | accepté puis créneau plein | `201`, puis `disponible=false`, `placesRestantes=0` |
| Réservation sur ce créneau plein | refus explicite | `409` + 3 créneaux voisins proposés |
| Couverts hors bornes (99) | refus | `422` message en français |
| Téléphone invalide | refus | `422` |
| Consentement absent | refus | `422` |
| Double soumission < 2 min | une seule réservation | `200` avec la **même** référence |
| Rafale de créations | limitation | `429` après 10 requêtes/minute |
| `logout` puis route staff | refus | `204` puis `401` |

## 3. Non-régression du mode statique

Servi sans backend (`python3 -m http.server 8794` sur le même dossier) :

- 6 écrans chargés, `scrollWidth === 390` à 390 px sur chacun, 1 `h1` visible par écran ;
- **0 erreur console** ; stockage `tablee.demo.v2` ; étiquette « Démo · données fictives » ;
- aucune requête bloquante vers une API absente.

Étiquette de mode : « Démo · données fictives » en statique, « Connecté à la base » sur `/admin/`.

## 4. Exposition publique (tunnel)

Tunnel rapide cloudflared sur `127.0.0.1:8800`, vérifié sur l'URL publique :

| Contrôle | Résultat |
|---|---|
| `GET /` | `200` |
| `GET /healthz` | `200` |
| `GET /admin/` | `303` vers la page de connexion (pas d'accès sans session) |
| `GET /api/restaurant` | `200` JSON |
| Réservation depuis l'URL publique | `201`, réf `TB-7YV4`, 4 couverts, table T7, 20:30 |
| Cette résa vue côté staff via l'API publique | présente, champs identiques, `source=en_ligne` |
| En-têtes | `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` |
| Console navigateur sur la page publique | 0 erreur, `scrollWidth === 390` |

Une URL `*.trycloudflare.com` est éphémère : elle ne vit que tant que le processus cloudflared
tourne. Pour un domaine stable, il faudra un vrai hébergement (VPS ou tunnel nommé + DNS).

## 5. Sécurité et secrets

- Base, secret de session, journal d'audit et mot de passe de démonstration dans `var/`,
  ignoré par git (`.gitignore`).
- `grep` du dépôt (`*.py`, `*.js`, `*.html`, `*.json`, `*.md`) : aucune occurrence du mot de passe ;
  la seule correspondance est l'attribut `name="motdepasse"` du formulaire de connexion.
- Mot de passe haché en PBKDF2-HMAC-SHA256 (≥ 200 000 itérations, sel 16 octets), session
  signée HMAC-SHA256, 12 h.
- Validation serveur sur toutes les entrées de la page publique ; aucune trace de pile exposée
  (`422`/`409` renvoient un message en français).

## 6. Note de méthode

Trois « échecs » de la première passe venaient de la sonde, pas du code : la sonde comparait la
date UTC (`2026-12-08`) alors que le serveur raisonne en `Europe/Paris` (déjà le 9 décembre), et
le limiteur de débit a coupé le test de saturation avant qu'il ne remplisse le créneau. Rejoués
correctement, les trois cas passent. Les données de sonde ont ensuite été supprimées (réservations
marquées par leur note, puis clients devenus orphelins) et l'intégrité revérifiée : 0 référence
orpheline, 0 doublon strict.

Une seule référence de table hors nomenclature subsiste et c'est volontaire : `T3+T4`, pour une
réservation de 6 couverts répartie sur deux tables — la jonction réelle est dans `resa_tables`.