"""Règles métier de Tablée côté serveur.

Elles reprennent volontairement celles déjà écrites côté client
(`js/metrics.js`, `js/actions.js`) :

• « couverts confirmés » = statuts `confirmee` et `terminee` ; `attente`,
  `annulee` et `no_show` n'entrent jamais dans un compteur de couverts ;
• service `midi` = heure < 15:00, `soir` = heure >= 15:00 ;
• transitions : `attente → confirmee`, `attente|confirmee → annulee` à toute
  date ; `arriver`, `terminer`, `no_show` seulement sur une date du jour ou
  passée (jamais `arriver` sur une date future) ;
• une réservation annulée ne compte dans aucun agrégat.

Une seule différence, assumée et limitée à la page publique : une demande
`attente` occupe physiquement une table dès sa création, donc elle réduit les
places restantes affichées. Les compteurs du dashboard, eux, restent inchangés.
"""

from __future__ import annotations

import hashlib
import hmac
import itertools
import os
import re
import secrets
import sqlite3
import unicodedata
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import db

try:  # le restaurant est à Rouen : les « journées » sont des journées françaises
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo(os.environ.get("TABLEE_TZ", "Europe/Paris"))
except Exception:  # pragma: no cover - zoneinfo absent
    TZ = None

MIDI_END_MIN = 15 * 60
COUNTED = ("confirmee", "terminee")
OCCUPYING = ("attente", "confirmee", "terminee")
STATUTS = ("attente", "confirmee", "annulee", "no_show", "terminee")
ACTIONS = ("confirmer", "annuler", "arriver", "terminer", "no_show")
SOURCES = ("en_ligne", "telephone", "sur_place")
MAX_COUVERTS = 12
MAX_JOURS = 90
REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans I, O, 0, 1 (lisible au téléphone)
# Journal d'audit : surchargeable pour isoler les tests (`TABLEE_AUDIT`).
AUDIT_PATH = Path(os.environ.get("TABLEE_AUDIT") or (db.VAR_DIR / "audit.log"))


class ApiError(Exception):
    """Erreur métier rendue au client sous la forme {"erreur": "..."}."""

    def __init__(self, status: int, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra or {}


# ── Temps et formats ─────────────────────────────────────────────────────────


def now_local() -> datetime:
    return datetime.now(TZ) if TZ else datetime.now()


def today_iso() -> str:
    return now_local().date().isoformat()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def minutes_of(hhmm: str) -> int:
    hour, _, minute = str(hhmm).partition(":")
    return int(hour or 0) * 60 + int(minute or 0)


def service_of(heure: str) -> str:
    return "midi" if minutes_of(heure) < MIDI_END_MIN else "soir"


def fold(text: Any) -> str:
    """Minuscules sans accents, pour la recherche (équivalent de utils.normalize)."""
    raw = unicodedata.normalize("NFD", str(text or ""))
    return "".join(ch for ch in raw if unicodedata.category(ch) != "Mn").lower().strip()


def digits_only(text: Any) -> str:
    return re.sub(r"\D+", "", str(text or ""))


def normalize_phone(raw: str) -> str:
    """Ramène un numéro à la forme canonique « 06 12 34 56 78 »."""
    digits = digits_only(raw)
    if digits.startswith("0033"):
        digits = "0" + digits[4:]
    elif digits.startswith("33") and len(digits) == 11:
        digits = "0" + digits[2:]
    if len(digits) == 10 and digits[0] == "0":
        return " ".join([digits[:2], digits[2:4], digits[4:6], digits[6:8], digits[8:10]])
    return digits


PHONE_RE = re.compile(r"^(?:\+33|0033|0)[\s.\-]?[1-9](?:[\s.\-]?\d{2}){4}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
HEURE_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def audit(action: str, resa_id: str | None = "-", staff: str | None = "-", detail: str = "") -> None:
    """Journal d'audit (fichier local). Jamais de mot de passe ni de paiement."""
    try:
        AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(AUDIT_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"{utc_now()}\t{action}\t{resa_id or '-'}\t{staff or '-'}\t{detail}\n")
    except OSError as exc:  # un audit indisponible ne doit pas casser une requête
        print(f"[audit] écriture impossible : {exc}")


# ── Sérialisation (le client parle camelCase, la base snake_case) ────────────


def _json_slots(raw: str) -> list[str]:
    import json

    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return [str(slot) for slot in value] if isinstance(value, list) else []


def restaurant_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "nom": row["nom"],
        "ville": row["ville"],
        "adresse": row["adresse"],
        "telephone": row["telephone"],
        "email": row["email"],
        "capacite": row["capacite"],
        "capaciteMidi": row["capacite_midi"],
        "capaciteSoir": row["capacite_soir"],
        "ticketMoyen": row["ticket_moyen"],
        "dureeServiceMin": row["duree_service_min"],
        "creneauxMidi": _json_slots(row["creneaux_midi"]),
        "creneauxSoir": _json_slots(row["creneaux_soir"]),
        # La journée de service se lit dans le fuseau du restaurant, pas dans
        # celui du visiteur : à 00:10 à Rouen, un navigateur resté en UTC voit
        # encore la veille. Les deux clients (page publique, dashboard) prennent
        # donc cette date comme référence.
        "dateDuJour": today_iso(),
        "fuseau": (str(TZ) if TZ else "local"),
    }


def table_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["id"], "nom": row["nom"], "places": row["places"], "zone": row["zone"]}


def client_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "nom": row["nom"],
        "prenom": row["prenom"],
        "telephone": row["telephone"],
        "email": row["email"],
        "preferences": row["preferences"],
        "allergies": row["allergies"],
        "creeLe": row["cree_le"],
    }


def resa_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "reference": row["reference"],
        "clientId": row["client_id"],
        "date": row["date"],
        "heure": row["heure"],
        "couverts": row["couverts"],
        "tableId": row["table_id"],
        "statut": row["statut"],
        "source": row["source"],
        "note": row["note"],
        "motif": row["motif"],
        "creeLe": row["cree_le"],
        "majLe": row["maj_le"],
        "arriveLe": row["arrive_le"],
    }


# ── Lecture de la configuration ──────────────────────────────────────────────


def get_restaurant(conn: sqlite3.Connection) -> dict[str, Any]:
    row = db.one(conn, "SELECT * FROM restaurant LIMIT 1")
    if not row:
        raise ApiError(503, "La base n'est pas initialisée. Lancez « python3 server/seed_db.py ».")
    return restaurant_dict(row)


def get_tables(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [table_dict(row) for row in db.rows(conn, "SELECT * FROM tables ORDER BY nom")]


def day_occupancy(conn: sqlite3.Connection, date_iso: str) -> list[dict[str, Any]]:
    """Réservations qui occupent une table un jour donné, avec leurs tables."""
    rows = db.rows(
        conn,
        """
        SELECT r.id, r.heure, r.couverts, r.statut, GROUP_CONCAT(rt.table_id) AS tables
        FROM reservations r
        LEFT JOIN resa_tables rt ON rt.resa_id = r.id
        WHERE r.date = ? AND r.statut IN ('attente', 'confirmee', 'terminee')
        GROUP BY r.id
        """,
        (date_iso,),
    )
    out = []
    for row in rows:
        tables = [t for t in (row["tables"] or "").split(",") if t]
        out.append(
            {
                "id": row["id"],
                "start": minutes_of(row["heure"]),
                "couverts": row["couverts"],
                "statut": row["statut"],
                "tables": tables,
            }
        )
    return out


def _overlaps(start: int, other_start: int, duration: int) -> bool:
    return other_start < start + duration and start < other_start + duration


def pick_tables(free_tables: list[dict[str, Any]], couverts: int) -> list[dict[str, Any]] | None:
    """Choisit la plus petite table possible, ou une combinaison de 2–3 tables.

    Les tablées de 7 à 12 couverts n'ont pas de table unique dans la salle
    (la plus grande fait 6 places) : on rapproche alors deux ou trois tables,
    comme le ferait le service.
    """
    if couverts <= 0:
        return None
    singles = [t for t in free_tables if int(t["places"]) >= couverts]
    if singles:
        return [min(singles, key=lambda t: (int(t["places"]), t["nom"]))]
    ordered = sorted(free_tables, key=lambda t: (-int(t["places"]), t["nom"]))
    for size in (2, 3):
        if len(ordered) < size:
            break
        best: tuple[int, tuple[dict[str, Any], ...]] | None = None
        for combo in itertools.combinations(ordered, size):
            total = sum(int(t["places"]) for t in combo)
            if total >= couverts and (best is None or total < best[0]):
                best = (total, combo)
        if best:
            return list(best[1])
    return None


def _capacity(restaurant: dict[str, Any], service: str) -> int:
    value = restaurant["capaciteMidi"] if service == "midi" else restaurant["capaciteSoir"]
    return int(value or restaurant["capacite"] or 0)


def slot_state(
    restaurant: dict[str, Any],
    tables: list[dict[str, Any]],
    occupancy: list[dict[str, Any]],
    date_iso: str,
    heure: str,
    couverts: int,
) -> dict[str, Any]:
    start = minutes_of(heure)
    duration = int(restaurant["dureeServiceMin"] or 90)
    busy = [item for item in occupancy if _overlaps(start, item["start"], duration)]
    used = sum(item["couverts"] for item in busy)
    blocked = {table for item in busy for table in item["tables"]}
    free = [table for table in tables if table["id"] not in blocked]
    combo = pick_tables(free, couverts)
    service = service_of(heure)
    capacity = _capacity(restaurant, service)
    remaining = max(0, capacity - used)
    past = date_iso == today_iso() and start <= now_local().hour * 60 + now_local().minute
    return {
        "heure": heure,
        "placesRestantes": remaining,
        "disponible": bool(combo) and remaining >= couverts and not past,
        "complet": combo is None or remaining < couverts,
        "passe": past,
        "capacite": capacity,
        "tables": combo if combo else [],
    }


def _slots(restaurant: dict[str, Any], service: str) -> list[str]:
    return restaurant["creneauxMidi"] if service == "midi" else restaurant["creneauxSoir"]


def availability(conn: sqlite3.Connection, date_iso: str, couverts: int = 2) -> dict[str, Any]:
    restaurant = get_restaurant(conn)
    tables = get_tables(conn)
    occupancy = day_occupancy(conn, date_iso)
    services = []
    for service in ("midi", "soir"):
        creneaux = [
            {
                "heure": heure,
                "placesRestantes": state["placesRestantes"],
                "disponible": state["disponible"],
                "complet": state["complet"],
                "passe": state["passe"],
            }
            for heure in _slots(restaurant, service)
            for state in [slot_state(restaurant, tables, occupancy, date_iso, heure, couverts)]
        ]
        services.append(
            {
                "service": service,
                "capacite": _capacity(restaurant, service),
                "creneaux": creneaux,
            }
        )
    return {"date": date_iso, "couverts": couverts, "services": services}


def neighbours(
    conn: sqlite3.Connection, date_iso: str, heure: str, couverts: int, span: int = 3
) -> list[str]:
    """Créneaux voisins encore disponibles, pour une réponse 409 utile."""
    restaurant = get_restaurant(conn)
    tables = get_tables(conn)
    occupancy = day_occupancy(conn, date_iso)
    service = service_of(heure)
    slots = _slots(restaurant, service)
    if heure not in slots:
        return []
    index = slots.index(heure)
    out = []
    for offset in range(1, span + 1):
        for candidate in (index - offset, index + offset):
            if 0 <= candidate < len(slots):
                slot = slots[candidate]
                if slot_state(restaurant, tables, occupancy, date_iso, slot, couverts)["disponible"]:
                    out.append(slot)
    # dédoublonnage en conservant l'ordre de proximité
    return list(dict.fromkeys(out))[:3]


# ── Validation de la réservation publique ────────────────────────────────────


def parse_date(value: Any) -> str:
    if not isinstance(value, str) or not DATE_RE.match(value.strip()):
        raise ApiError(422, "La date est obligatoire, au format AAAA-MM-JJ.")
    try:
        parsed = date_cls.fromisoformat(value.strip())
    except ValueError as exc:
        raise ApiError(422, "Cette date n'existe pas dans le calendrier.") from exc
    today = date_cls.fromisoformat(today_iso())
    if parsed < today:
        raise ApiError(422, "La date choisie est déjà passée.")
    if parsed > today + timedelta(days=MAX_JOURS):
        raise ApiError(422, f"Les réservations en ligne sont ouvertes jusqu'à {MAX_JOURS} jours à l'avance.")
    return parsed.isoformat()


def _text(value: Any, label: str, *, required: bool, maxlen: int) -> str:
    if value is None:
        text = ""
    elif isinstance(value, (int, float)):
        text = str(value)
    elif isinstance(value, str):
        text = value
    else:
        raise ApiError(422, f"{label} : format inattendu.")
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ch.isprintable()).strip()
    if required and not text:
        raise ApiError(422, f"{label} est obligatoire.")
    if len(text) > maxlen:
        raise ApiError(422, f"{label} ne doit pas dépasser {maxlen} caractères.")
    return text


def validate_booking(payload: Any, restaurant: dict[str, Any]) -> dict[str, Any]:
    """Valide et normalise une demande de réservation publique."""
    data = {
        "date": parse_date(getattr(payload, "date", None)),
        "heure": None,
        "couverts": None,
        "nom": _text(getattr(payload, "nom", None), "Le nom", required=True, maxlen=60),
        "prenom": _text(getattr(payload, "prenom", None), "Le prénom", required=True, maxlen=60),
        "telephone": _text(getattr(payload, "telephone", None), "Le téléphone", required=True, maxlen=30),
        "email": _text(getattr(payload, "email", None), "L'email", required=False, maxlen=120),
        "note": _text(getattr(payload, "note", None), "La note", required=False, maxlen=500),
    }

    heure = getattr(payload, "heure", None)
    if not isinstance(heure, str) or not HEURE_RE.match(heure.strip()):
        raise ApiError(422, "L'heure est obligatoire, au format HH:MM.")
    heure = heure.strip()
    if heure not in restaurant["creneauxMidi"] and heure not in restaurant["creneauxSoir"]:
        raise ApiError(422, "Ce créneau n'existe pas dans les horaires du restaurant.")
    data["heure"] = heure

    raw_couverts = getattr(payload, "couverts", None)
    if isinstance(raw_couverts, bool) or raw_couverts is None:
        # Un booléen JSON (`true`) n'est pas un nombre de couverts : sans ce
        # garde-fou, Pydantic le convertissait en 1 et la réservation passait.
        message = "Le nombre de couverts est obligatoire." if raw_couverts is None else "Le nombre de couverts doit être un nombre entier."
        raise ApiError(422, message)
    if isinstance(raw_couverts, float) and not raw_couverts.is_integer():
        raise ApiError(422, "Le nombre de couverts doit être un nombre entier.")
    try:
        couverts = int(str(raw_couverts).strip())
    except (TypeError, ValueError) as exc:
        raise ApiError(422, "Le nombre de couverts doit être un nombre entier.") from exc
    if not 1 <= couverts <= MAX_COUVERTS:
        raise ApiError(422, f"Le nombre de couverts doit être compris entre 1 et {MAX_COUVERTS}.")
    data["couverts"] = couverts

    if not PHONE_RE.match(data["telephone"].replace(" ", " ")):
        raise ApiError(422, "Numéro de téléphone français invalide (exemple : 06 12 34 56 78).")
    data["telephone"] = normalize_phone(data["telephone"])

    if data["email"] and not EMAIL_RE.match(data["email"]):
        raise ApiError(422, "Adresse email invalide.")

    consent = getattr(payload, "consentement", None)
    consent_ok = consent is True or (isinstance(consent, str) and consent.strip().lower() in ("true", "on", "1")) \
        or (isinstance(consent, int) and not isinstance(consent, bool) and consent == 1)
    if not consent_ok:
        raise ApiError(422, "Le consentement est obligatoire pour enregistrer la réservation.")
    data["consentement"] = True
    return data


# ── Création d'une réservation ───────────────────────────────────────────────


def _make_reference(conn: sqlite3.Connection) -> str:
    for _ in range(40):
        reference = "TB-" + "".join(secrets.choice(REF_ALPHABET) for _ in range(4))
        if not db.one(conn, "SELECT 1 FROM reservations WHERE reference = ?", (reference,)):
            return reference
    raise ApiError(500, "Impossible d'attribuer une référence pour l'instant, réessayez.")


def _find_duplicate(conn: sqlite3.Connection, data: dict[str, Any]) -> sqlite3.Row | None:
    """Même client / date / heure / couverts soumis il y a moins de 2 minutes."""
    since = (
        datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=120)
    ).isoformat().replace("+00:00", "Z")
    return db.one(
        conn,
        """
        SELECT r.* FROM reservations r
        JOIN clients c ON c.id = r.client_id
        WHERE r.date = ? AND r.heure = ? AND r.couverts = ?
          AND r.statut != 'annulee' AND c.telephone = ? AND r.cree_le >= ?
        ORDER BY r.cree_le DESC LIMIT 1
        """,
        (data["date"], data["heure"], data["couverts"], data["telephone"], since),
    )


def _upsert_client(conn: sqlite3.Connection, data: dict[str, Any]) -> sqlite3.Row:
    existing = db.one(conn, "SELECT * FROM clients WHERE telephone = ?", (data["telephone"],))
    now = utc_now()
    if existing:
        # Le client existant garde ses préférences ; on complète seulement ce qui manque.
        nom = data["nom"] or existing["nom"]
        prenom = data["prenom"] or existing["prenom"]
        email = data["email"] or existing["email"]
        if (nom, prenom, email) != (existing["nom"], existing["prenom"], existing["email"]):
            conn.execute(
                "UPDATE clients SET nom = ?, prenom = ?, email = ? WHERE id = ?",
                (nom, prenom, email, existing["id"]),
            )
            refreshed = db.one(conn, "SELECT * FROM clients WHERE id = ?", (existing["id"],))
            assert refreshed is not None
            existing = refreshed
        return existing
    client_id = "cli-" + secrets.token_hex(4)
    conn.execute(
        "INSERT INTO clients (id, nom, prenom, telephone, email, preferences, allergies, cree_le)"
        " VALUES (?, ?, ?, ?, ?, '', '', ?)",
        (client_id, data["nom"], data["prenom"], data["telephone"], data["email"], now),
    )
    created = db.one(conn, "SELECT * FROM clients WHERE id = ?", (client_id,))
    assert created is not None
    return created


def _recap(resa: dict[str, Any], client: dict[str, Any], restaurant: dict[str, Any]) -> dict[str, Any]:
    return {
        "nom": client["nom"],
        "prenom": client["prenom"],
        "nomComplet": f"{client['prenom']} {client['nom']}".strip(),
        "telephone": client["telephone"],
        "email": client["email"],
        "note": resa["note"],
        "table": resa["tableId"],
        "restaurant": {
            "nom": restaurant["nom"],
            "ville": restaurant["ville"],
            "adresse": restaurant["adresse"],
            "telephone": restaurant["telephone"],
        },
    }


def booking_body(resa: dict[str, Any], client: dict[str, Any], restaurant: dict[str, Any], duplicate: bool = False) -> dict[str, Any]:
    body = {
        "id": resa["id"],
        "reference": resa["reference"],
        "date": resa["date"],
        "heure": resa["heure"],
        "couverts": resa["couverts"],
        "statut": resa["statut"],
        "recapitulatif": _recap(resa, client, restaurant),
    }
    if duplicate:
        body["doublon"] = True
    return body


def create_reservation(conn: sqlite3.Connection, payload: Any) -> tuple[int, dict[str, Any]]:
    """Crée une demande en attente. Renvoie (code HTTP, corps)."""
    restaurant = get_restaurant(conn)
    data = validate_booking(payload, restaurant)

    duplicate = _find_duplicate(conn, data)
    if duplicate:
        client = db.one(conn, "SELECT * FROM clients WHERE id = ?", (duplicate["client_id"],))
        return 200, booking_body(resa_dict(duplicate), client_dict(client), restaurant, duplicate=True)

    # `BEGIN IMMEDIATE` : deux réservations simultanées ne peuvent pas viser la
    # même dernière table, la seconde voit l'écriture de la première.
    conn.execute("BEGIN IMMEDIATE")
    try:
        occupancy = day_occupancy(conn, data["date"])
        state = slot_state(restaurant, get_tables(conn), occupancy, data["date"], data["heure"], data["couverts"])
        voisins = lambda: neighbours(conn, data["date"], data["heure"], data["couverts"])
        if state["passe"]:
            # Message distinct de « vient d'être pris » : à 21 h, demander midi
            # le jour même n'est pas un conflit de disponibilité mais un
            # horaire déjà écoulé.
            raise ApiError(
                409,
                "Ce créneau est déjà passé. Choisissez un autre horaire, "
                f"ou appelez le restaurant au {restaurant['telephone']}.",
                extra={"voisins": voisins()},
            )
        if not state["disponible"] or not state["tables"]:
            raise ApiError(
                409,
                "Ce créneau vient d'être pris. Choisissez un autre horaire, "
                f"ou appelez le restaurant au {restaurant['telephone']}.",
                extra={"voisins": voisins()},
            )
        client = _upsert_client(conn, data)
        now = utc_now()
        resa_id = "res-" + secrets.token_hex(4)
        reference = _make_reference(conn)
        table_id = "+".join(sorted(table["id"] for table in state["tables"]))
        conn.execute(
            """
            INSERT INTO reservations
                (id, reference, client_id, date, heure, couverts, table_id, statut,
                 source, note, motif, consentement, cree_le, maj_le, arrive_le)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'attente', 'en_ligne', ?, '', 1, ?, ?, NULL)
            """,
            (
                resa_id,
                reference,
                client["id"],
                data["date"],
                data["heure"],
                data["couverts"],
                table_id,
                data["note"],
                now,
                now,
            ),
        )
        for table in state["tables"]:
            conn.execute(
                "INSERT INTO resa_tables (resa_id, table_id) VALUES (?, ?)", (resa_id, table["id"])
            )
        conn.execute(
            "INSERT INTO resa_events (resa_id, action, statut_avant, statut_apres, motif, par, horodatage)"
            " VALUES (?, 'creation', NULL, 'attente', ?, 'site public', ?)",
            (resa_id, data["note"][:120], now),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

    audit("reservation.cree", resa_id, "site public", f"{data['date']} {data['heure']} {data['couverts']} couv. {reference}")
    row = db.one(conn, "SELECT * FROM reservations WHERE id = ?", (resa_id,))
    assert row is not None
    return 201, booking_body(resa_dict(row), client_dict(client), restaurant)


# ── Transitions de statut ────────────────────────────────────────────────────


def allowed_actions(resa: dict[str, Any], today: str | None = None) -> list[str]:
    """Même règle que js/actions.js (une seule source de vérité côté client)."""
    today = today or today_iso()
    futur = resa["date"] > today
    out: list[str] = []
    if resa["statut"] == "attente":
        out.append("confirmer")
    if resa["statut"] in ("attente", "confirmee"):
        if not futur and not resa.get("arriveLe"):
            out.append("arriver")
        if not futur:
            out.extend(["terminer", "no_show"])
        out.append("annuler")
    return out


def transition(conn: sqlite3.Connection, resa_id: str, action: str | None, motif: str | None, staff: str) -> dict[str, Any]:
    row = db.one(conn, "SELECT * FROM reservations WHERE id = ?", (resa_id,))
    if not row:
        raise ApiError(404, "Réservation introuvable.")
    resa = resa_dict(row)
    if action not in ACTIONS:
        raise ApiError(422, "Action inconnue. Utilisez confirmer, annuler, arriver, terminer ou no_show.")
    if action not in allowed_actions(resa):
        raise ApiError(409, "Cette action n'est pas possible pour ce statut.")

    now = utc_now()
    statut = resa["statut"]
    arrive_le = resa["arriveLe"]
    motif_final = resa["motif"]
    if action == "confirmer":
        statut = "confirmee"
    elif action == "arriver":
        arrive_le = now
        statut = "confirmee"
    elif action == "terminer":
        statut = "terminee"
    elif action == "no_show":
        statut = "no_show"
    elif action == "annuler":
        statut = "annulee"
        motif_final = (motif or "").strip()[:120] or "Sans motif"

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE reservations SET statut = ?, arrive_le = ?, motif = ?, maj_le = ? WHERE id = ?",
            (statut, arrive_le, motif_final, now, resa_id),
        )
        conn.execute(
            "INSERT INTO resa_events (resa_id, action, statut_avant, statut_apres, motif, par, horodatage)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (resa_id, action, resa["statut"], statut, motif_final[:120], staff, now),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

    audit(f"reservation.{action}", resa_id, staff, f"{resa['statut']} -> {statut}")
    updated = db.one(conn, "SELECT * FROM reservations WHERE id = ?", (resa_id,))
    assert updated is not None
    return resa_dict(updated)


# ── Annulation en ligne par le client ───────────────────────────────────────
#
# Le client n'a pas de compte : la preuve d'identité est le couple
# référence + téléphone. Deux conséquences tenues ici :
#
# • la référence seule ne doit jamais rien révéler ni rien écrire, donc
#   l'existence de la réservation et la correspondance du téléphone sont
#   testées ensemble, et l'échec renvoie un 404 unique et générique ;
# • les deux numéros sont comparés sous forme canonique (10 chiffres), via un
#   condensé, donc à temps constant et indépendamment des espaces, points ou
#   de l'indicatif +33.

NOT_FOUND = "Aucune réservation ne correspond à ces informations."
REF_INPUT_RE = re.compile(r"^TB-[A-Z0-9]{4}$")
MOTIF_ANNULATION = "Annulation en ligne"
ANNULABLE = ("attente", "confirmee")


def phone_key(raw: Any) -> str:
    """Forme comparable d'un numéro : chiffres seuls, indicatif ramené à 0."""
    return digits_only(normalize_phone(str(raw or "")))


def same_phone(left: Any, right: Any) -> bool:
    """Vrai si les deux numéros désignent la même ligne, comparaison à temps constant.

    Les condensés ont toujours la même taille : la durée de la comparaison ne
    dépend donc ni du contenu ni de la longueur des entrées.
    """
    digest_left = hashlib.sha256(phone_key(left).encode("utf-8")).digest()
    digest_right = hashlib.sha256(phone_key(right).encode("utf-8")).digest()
    return hmac.compare_digest(digest_left, digest_right)


def _cancel_reference(raw: Any) -> str:
    """Référence normalisée (majuscules, sans espaces) ou 422 explicite."""
    text = str(raw or "").strip().upper().replace(" ", "").replace("—", "-").replace("–", "-")
    if not REF_INPUT_RE.match(text):
        raise ApiError(422, "La référence ressemble à TB-XXXX (quatre caractères, par exemple TB-K7QM).")
    return text


def _cancel_phone(raw: Any) -> str:
    """Téléphone de recherche : refusé seulement s'il n'a pas l'air d'un numéro."""
    text = str(raw or "").strip()
    if len(phone_key(text)) < 9:
        raise ApiError(422, "Indiquez le téléphone utilisé lors de la réservation (exemple : 06 12 34 56 78).")
    return text


def _cancel_row(conn: sqlite3.Connection, reference: str) -> sqlite3.Row | None:
    return db.one(
        conn,
        """
        SELECT r.*, c.telephone AS client_telephone, c.nom AS client_nom, c.prenom AS client_prenom
        FROM reservations r JOIN clients c ON c.id = r.client_id
        WHERE upper(r.reference) = ?
        """,
        (reference,),
    )


def _cancel_blocker(row: sqlite3.Row | Mapping[str, Any], restaurant: dict[str, Any]) -> str:
    """Raison (destinée au client) pour laquelle l'annulation est refusée, '' sinon.

    Appelée seulement après correspondance du couple référence/téléphone : les
    messages peuvent donc nommer l'état de *cette* réservation sans trahir une
    autre ligne.
    """
    phone = restaurant["telephone"]
    statut = row["statut"]
    if statut == "annulee":
        return "Cette réservation est déjà annulée."
    if statut == "no_show":
        return f"Cette réservation a été pointée comme non honorée (no-show). Appelez le restaurant au {phone}."
    if statut == "terminee":
        return f"Cette réservation est déjà terminée. Appelez le restaurant au {phone} pour toute question."
    if statut not in ANNULABLE:
        return f"Cette réservation ne peut pas être annulée en ligne. Appelez le restaurant au {phone}."
    now = now_local()
    today = now.date().isoformat()
    if row["date"] < today:
        return (
            f"Cette réservation date du {row['date']} : l'annulation en ligne est fermée. "
            f"Appelez le restaurant au {phone}."
        )
    if row["date"] == today and minutes_of(row["heure"]) <= now.hour * 60 + now.minute:
        return (
            f"Le créneau de {row['heure']} a déjà commencé : l'annulation en ligne est fermée. "
            f"Appelez le restaurant au {phone}."
        )
    return ""


def cancel_lookup(conn: sqlite3.Connection, payload: Any) -> dict[str, Any]:
    """Étape 1 du parcours public : récapitulatif en lecture seule.

    Aucune écriture : même une réservation annulable reste intacte tant que le
    client n'a pas cliqué sur « Annuler ma réservation ».
    """
    restaurant = get_restaurant(conn)
    reference = _cancel_reference(getattr(payload, "reference", None))
    telephone = _cancel_phone(getattr(payload, "telephone", None))
    row = _cancel_row(conn, reference)
    # Les deux termes sont évalués dans tous les cas : la durée de la réponse
    # ne dit pas si la référence existe.
    matched = same_phone(row["client_telephone"] if row else "", telephone)
    if not (row is not None and matched):
        audit("annulation.verification.echec", "-", "site public", reference)
        raise ApiError(404, NOT_FOUND)

    blocker = _cancel_blocker(row, restaurant)
    return {
        "reference": row["reference"],
        "statut": row["statut"],
        "date": row["date"],
        "heure": row["heure"],
        "couverts": row["couverts"],
        "nomComplet": f"{row['client_prenom']} {row['client_nom']}".strip(),
        "annulable": not blocker,
        "raison": blocker,
        "motif": row["motif"],
        "restaurant": {
            "nom": restaurant["nom"],
            "ville": restaurant["ville"],
            "adresse": restaurant["adresse"],
            "telephone": restaurant["telephone"],
        },
    }


def cancel_booking(conn: sqlite3.Connection, payload: Any) -> dict[str, Any]:
    """Étape 2 : annule réellement, sans jamais supprimer la ligne."""
    restaurant = get_restaurant(conn)
    reference = _cancel_reference(getattr(payload, "reference", None))
    telephone = _cancel_phone(getattr(payload, "telephone", None))
    motif = _text(getattr(payload, "motif", None), "Le motif", required=False, maxlen=120) or MOTIF_ANNULATION

    row = _cancel_row(conn, reference)
    matched = same_phone(row["client_telephone"] if row else "", telephone)
    if not (row is not None and matched):
        audit("annulation.echec", "-", "site public", reference)
        raise ApiError(404, NOT_FOUND)

    blocker = _cancel_blocker(row, restaurant)
    if blocker:
        raise ApiError(409, blocker)

    now = utc_now()
    # L'UPDATE garde sa condition de statut : deux annulations simultanées
    # (client + restaurant) ne peuvent pas produire deux fois le même état, et
    # la seconde voit la première.
    conn.execute("BEGIN IMMEDIATE")
    try:
        changed = conn.execute(
            "UPDATE reservations SET statut = 'annulee', motif = ?, maj_le = ? "
            "WHERE id = ? AND statut IN ('attente', 'confirmee')",
            (motif, now, row["id"]),
        )
        if changed.rowcount != 1:
            raise ApiError(
                409,
                "Cette réservation vient d'être modifiée par le restaurant : vérifiez son état avant de réessayer.",
            )
        conn.execute(
            "INSERT INTO resa_events (resa_id, action, statut_avant, statut_apres, motif, par, horodatage)"
            " VALUES (?, 'annuler', ?, 'annulee', ?, 'site public', ?)",
            (row["id"], row["statut"], motif[:120], now),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

    audit("annulation.en_ligne", row["id"], "site public", f"{row['reference']} {row['date']} {row['heure']}")
    return {
        "reference": row["reference"],
        "statut": "annulee",
        "date": row["date"],
        "heure": row["heure"],
        "couverts": row["couverts"],
        "annuleeLe": now,
        "motif": motif,
    }


# ── Lectures du dashboard ────────────────────────────────────────────────────


def _resa_query(conn: sqlite3.Connection, filtre: str, statut: str, q: str, page: int, taille: int = 40) -> dict[str, Any]:
    today = today_iso()
    rows = db.rows(
        conn,
        """
        SELECT r.*, c.nom AS c_nom, c.prenom AS c_prenom, c.telephone AS c_tel,
               c.email AS c_email, c.allergies AS c_allergies
        FROM reservations r JOIN clients c ON c.id = r.client_id
        """,
    )
    needle = fold(q)
    needle_digits = digits_only(q)
    selected = []
    for row in rows:
        if statut and row["statut"] != statut:
            continue
        if filtre == "aujourdhui" and row["date"] != today:
            continue
        if filtre == "futures" and not row["date"] > today:
            continue
        if filtre == "passees" and not row["date"] < today:
            continue
        if needle:
            haystack = fold(f"{row['c_prenom']} {row['c_nom']} {row['c_email']}")
            if needle not in haystack and not (
                len(needle_digits) >= 2 and needle_digits in digits_only(row["c_tel"])
            ):
                continue
        selected.append(row)
    selected.sort(key=lambda r: (r["date"], minutes_of(r["heure"])), reverse=(filtre == "passees"))
    total = len(selected)
    pages = max(1, -(-total // taille))
    page = max(1, min(page, pages))
    chunk = selected[(page - 1) * taille : page * taille]
    lignes = []
    for row in chunk:
        item = resa_dict(row)
        item["client"] = {
            "id": row["client_id"],
            "nom": row["c_nom"],
            "prenom": row["c_prenom"],
            "telephone": row["c_tel"],
            "email": row["c_email"],
            "allergies": row["c_allergies"],
        }
        lignes.append(item)
    return {"lignes": lignes, "total": total, "page": page, "pages": pages, "taille": taille, "filtre": filtre}


def admin_reservations(conn: sqlite3.Connection, filtre: str = "toutes", statut: str = "", q: str = "", page: int = 1) -> dict[str, Any]:
    # Un paramètre vide (`?filtre=`) vaut « pas de filtre » : c'est ce que
    # produit un formulaire remis à zéro, et le refuser en 422 n'aiderait pas.
    filtre = (filtre or "toutes").strip() or "toutes"
    if filtre not in ("futures", "passees", "aujourdhui", "toutes"):
        raise ApiError(422, "Filtre inconnu : utilisez futures, passees, aujourdhui ou toutes.")
    if statut and statut not in STATUTS:
        raise ApiError(422, "Statut inconnu.")
    return _resa_query(conn, filtre, statut, q, page)


def resa_detail(conn: sqlite3.Connection, resa_id: str) -> dict[str, Any]:
    row = db.one(conn, "SELECT * FROM reservations WHERE id = ?", (resa_id,))
    if not row:
        raise ApiError(404, "Réservation introuvable.")
    client = db.one(conn, "SELECT * FROM clients WHERE id = ?", (row["client_id"],))
    events = [
        {
            "action": event["action"],
            "statutAvant": event["statut_avant"],
            "statutApres": event["statut_apres"],
            "motif": event["motif"],
            "par": event["par"],
            "horodatage": event["horodatage"],
        }
        for event in db.rows(conn, "SELECT * FROM resa_events WHERE resa_id = ? ORDER BY id", (resa_id,))
    ]
    body = resa_dict(row)
    body["client"] = client_dict(client) if client else None
    body["historique"] = events
    body["actionsPossibles"] = allowed_actions(body)
    return body


def clients_list(conn: sqlite3.Connection) -> dict[str, Any]:
    today = today_iso()
    rows = db.rows(conn, "SELECT * FROM clients")
    aggregates: dict[str, dict[str, Any]] = {}
    for row in db.rows(
        conn,
        """
        SELECT client_id,
               SUM(CASE WHEN statut = 'terminee' THEN 1 ELSE 0 END) AS visites,
               SUM(CASE WHEN statut = 'no_show' THEN 1 ELSE 0 END) AS no_shows,
               SUM(CASE WHEN statut IN ('confirmee','terminee') THEN couverts ELSE 0 END) AS couverts,
               MAX(CASE WHEN statut IN ('confirmee','terminee') AND date <= ? THEN date END) AS derniere
        FROM reservations GROUP BY client_id
        """,
        (today,),
    ):
        aggregates[row["client_id"]] = {
            "nbVisites": int(row["visites"] or 0),
            "noShows": int(row["no_shows"] or 0),
            "couverts": int(row["couverts"] or 0),
            "derniereVisite": row["derniere"],
        }
    out = []
    for row in rows:
        item = client_dict(row)
        item.update(aggregates.get(row["id"], {"nbVisites": 0, "noShows": 0, "couverts": 0, "derniereVisite": None}))
        out.append(item)
    out.sort(key=lambda c: (fold(c["nom"]), fold(c["prenom"])))
    return {"clients": out, "total": len(out)}


def update_client(conn: sqlite3.Connection, client_id: str, payload: Any, staff: str) -> dict[str, Any]:
    row = db.one(conn, "SELECT * FROM clients WHERE id = ?", (client_id,))
    if not row:
        raise ApiError(404, "Client introuvable.")
    telephone = row["telephone"]
    if getattr(payload, "telephone", None) is not None:
        raw = str(payload.telephone or "")
        if raw and not PHONE_RE.match(raw):
            raise ApiError(422, "Numéro de téléphone français invalide.")
        telephone = normalize_phone(raw)
    email = row["email"] if getattr(payload, "email", None) is None else str(payload.email or "")
    if email and not EMAIL_RE.match(email):
        raise ApiError(422, "Adresse email invalide.")
    preferences = row["preferences"] if getattr(payload, "preferences", None) is None else str(payload.preferences or "")[:200]
    allergies = row["allergies"] if getattr(payload, "allergies", None) is None else str(payload.allergies or "")[:200]
    conn.execute(
        "UPDATE clients SET telephone = ?, email = ?, preferences = ?, allergies = ? WHERE id = ?",
        (telephone, email, preferences, allergies, client_id),
    )
    audit("client.modifie", "-", staff, client_id)
    updated = db.one(conn, "SELECT * FROM clients WHERE id = ?", (client_id,))
    assert updated is not None
    return client_dict(updated)


def stats(conn: sqlite3.Connection, jours: int = 30) -> dict[str, Any]:
    if not 1 <= jours <= 180:
        raise ApiError(422, "La période doit être comprise entre 1 et 180 jours.")
    today = date_cls.fromisoformat(today_iso())
    start = today - timedelta(days=jours - 1)
    rows = db.rows(
        conn,
        "SELECT date, heure, couverts, statut, source FROM reservations WHERE date BETWEEN ? AND ?",
        (start.isoformat(), today.isoformat()),
    )
    by_date: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        by_date.setdefault(row["date"], []).append(row)

    serie = []
    for offset in range(jours):
        day = (start + timedelta(days=offset)).isoformat()
        day_rows = by_date.get(day, [])
        counted = [r for r in day_rows if r["statut"] in COUNTED]
        serie.append(
            {
                "date": day,
                "couverts": sum(r["couverts"] for r in counted),
                "reservations": len(counted),
                "noShow": sum(1 for r in day_rows if r["statut"] == "no_show"),
            }
        )

    in_window = [r for r in rows if r["statut"] != "annulee"]
    parts = {source: 0 for source in SOURCES}
    for row in in_window:
        parts[row["source"]] = parts.get(row["source"], 0) + 1
    total_sources = len(in_window)

    def period(from_day: date_cls, to_day: date_cls) -> dict[str, Any]:
        chunk = [r for r in rows if from_day.isoformat() <= r["date"] <= to_day.isoformat() and r["statut"] in COUNTED]
        return {
            "du": from_day.isoformat(),
            "au": to_day.isoformat(),
            "couverts": sum(r["couverts"] for r in chunk),
            "reservations": len(chunk),
        }

    courante = period(today - timedelta(days=7), today - timedelta(days=1))
    precedente = period(today - timedelta(days=14), today - timedelta(days=8))
    variation = None
    if precedente["couverts"]:
        variation = round((courante["couverts"] - precedente["couverts"]) / precedente["couverts"] * 100, 1)

    dues = [r for r in rows if r["date"] < today.isoformat() and r["statut"] != "annulee"]
    no_show = [r for r in dues if r["statut"] == "no_show"]

    return {
        "jours": jours,
        "du": start.isoformat(),
        "au": today.isoformat(),
        "couvertsParJour": serie,
        "totaux": {
            "couverts": sum(day["couverts"] for day in serie),
            "reservations": sum(day["reservations"] for day in serie),
            "moyenne": round(sum(day["couverts"] for day in serie) / jours, 1),
        },
        "sources": {
            "total": total_sources,
            "parts": [
                {"source": source, "nb": nb, "part": (nb / total_sources) if total_sources else 0}
                for source, nb in parts.items()
            ],
        },
        "noShow": {
            "total": len(dues),
            "noShow": len(no_show),
            "couvertsPerdus": sum(r["couverts"] for r in no_show),
            "taux": (len(no_show) / len(dues)) if dues else 0,
        },
        "semaine": {"courante": courante, "precedente": precedente, "variationPct": variation},
    }


def update_restaurant(conn: sqlite3.Connection, payload: Any, staff: str) -> dict[str, Any]:
    current = get_restaurant(conn)
    patch: dict[str, Any] = {}

    for field, column, maxlen in (
        ("nom", "nom", 80),
        ("ville", "ville", 60),
        ("adresse", "adresse", 120),
        ("telephone", "telephone", 30),
        ("email", "email", 80),
    ):
        value = getattr(payload, field, None)
        if value is None:
            continue
        text = str(value).strip()
        if field == "nom" and not text:
            raise ApiError(422, "Le nom de l'établissement est obligatoire.")
        if len(text) > maxlen:
            raise ApiError(422, f"Le champ {field} ne doit pas dépasser {maxlen} caractères.")
        if field == "email" and text and not EMAIL_RE.match(text):
            raise ApiError(422, "Adresse email invalide.")
        if field == "telephone" and text and not PHONE_RE.match(text):
            raise ApiError(422, "Numéro de téléphone français invalide.")
        patch[column] = text

    for field, column, low, high, label in (
        ("capacite", "capacite", 1, 300, "La capacité"),
        ("capaciteMidi", "capacite_midi", 1, 300, "La capacité du midi"),
        ("capaciteSoir", "capacite_soir", 1, 300, "La capacité du soir"),
        ("ticketMoyen", "ticket_moyen", 1, 500, "Le ticket moyen"),
        ("dureeServiceMin", "duree_service_min", 30, 240, "La durée d'occupation"),
    ):
        value = getattr(payload, field, None)
        if value is None:
            continue
        try:
            number = float(str(value).replace(",", "."))
        except (TypeError, ValueError) as exc:
            raise ApiError(422, f"{label} doit être un nombre.") from exc
        if not low <= number <= high:
            raise ApiError(422, f"{label} doit être comprise entre {low} et {high}.")
        patch[column] = int(number) if column != "ticket_moyen" else round(number, 2)

    import json

    for field, column, label in (
        ("creneauxMidi", "creneaux_midi", "Les créneaux du midi"),
        ("creneauxSoir", "creneaux_soir", "Les créneaux du soir"),
    ):
        value = getattr(payload, field, None)
        if value is None:
            continue
        slots = []
        for raw in value:
            slot = str(raw).strip()
            if not HEURE_RE.match(slot):
                raise ApiError(422, f"{label} : format HH:MM attendu (reçu « {slot[:12]} »).")
            slots.append(slot)
        slots = sorted(dict.fromkeys(slots), key=minutes_of)
        if not slots:
            raise ApiError(422, f"{label} : indiquez au moins un créneau.")
        patch[column] = json.dumps(slots)

    if not patch:
        return current

    columns = ", ".join(f"{column} = ?" for column in patch)
    conn.execute(f"UPDATE restaurant SET {columns} WHERE id = ?", (*patch.values(), current["id"]))
    audit("parametres.modifies", "-", staff, ",".join(patch))
    return get_restaurant(conn)


# ── Agrégat pour le dashboard ───────────────────────────────────────────────


def dashboard_state(conn: sqlite3.Connection) -> dict[str, Any]:
    """Photo complète consommée par le dashboard connecté (`js/store.js`).

    Les vues calculent leurs indicateurs en client (js/metrics.js) : elles ont
    donc besoin de la même matière que le mode statique, pas d'une pagination.
    """
    restaurant = get_restaurant(conn)
    tables = get_tables(conn)
    clients = [client_dict(row) for row in db.rows(conn, "SELECT * FROM clients ORDER BY nom COLLATE NOCASE")]
    reservations = [
        resa_dict(row)
        for row in db.rows(conn, "SELECT * FROM reservations ORDER BY date, heure, id")
    ]
    return {
        "restaurant": [restaurant],
        "tables": tables,
        "clients": clients,
        "reservations": reservations,
        "meta": {
            "version": 2,
            "anchorDate": today_iso(),
            "generatedAt": utc_now(),
            "demo": True,
            "mode": "api",
            "compteurs": {
                "reservations": len(reservations),
                "clients": len(clients),
                "tables": len(tables),
            },
        },
    }


def iter_statuses() -> Iterable[str]:
    return STATUTS
