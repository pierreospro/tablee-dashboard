"""Initialisation de la base de démonstration de Tablée.

Usage :
    python3 server/seed_db.py            # crée la base si elle est vide
    python3 server/seed_db.py --reset    # efface et reconstruit tout

Contenu créé :
• l'établissement et les 12 tables, lus dans `data/seed.json` (même source que
  la démo statique, pour que les deux modes racontent la même salle) ;
• 138 clients fictifs et ~1 800 réservations : 60 jours passés, aujourd'hui
  (construit autour de l'heure courante) et 30 jours à venir ;
• un compte staff unique, mot de passe aléatoire haché PBKDF2-HMAC-SHA256.
  Le mot de passe en clair n'existe qu'une fois, dans `var/demo-access.txt`
  (0600, hors dépôt) : ni dans le code, ni en base, ni dans un log.

La génération est déterministe pour une date donnée (PRNG semé par le jour),
donc deux exécutions le même jour produisent le même jeu de données.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sqlite3
import sys
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__ in (None, ""):  # exécution directe : python3 server/seed_db.py
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from server import auth, db  # type: ignore
    from server.booking import (  # type: ignore
        MIDI_END_MIN,
        minutes_of,
        normalize_phone,
        utc_now,
    )
else:
    from . import auth, db
    from .booking import MIDI_END_MIN, minutes_of, normalize_phone, utc_now

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "data" / "seed.json"
DEMO_ACCESS = db.VAR_DIR / "demo-access.txt"
STAFF_EMAIL = "direction@belle-epoque-rouen.fr"
STAFF_NAME = "Direction — La Belle Époque"
ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo(os.environ.get("TABLEE_TZ", "Europe/Paris"))
except Exception:  # pragma: no cover
    TZ = timezone.utc


# ── PRNG déterministe (mulberry32, identique à js/seed.js) ───────────────────


def hash_str(text: str) -> int:
    value = 2166136261
    for char in text:
        value ^= ord(char)
        value = (value * 16777619) & 0xFFFFFFFF
    return value


def mulberry32(seed: int):
    state = seed & 0xFFFFFFFF

    def nxt() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = state
        t = ((t ^ (t >> 15)) * (1 | t)) & 0xFFFFFFFF
        t = (((t + ((t ^ (t >> 7)) * (61 | t))) & 0xFFFFFFFF) ^ t) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    return nxt


def pick(rng, items):
    return items[min(len(items) - 1, int(rng() * len(items)))]


def rand_int(rng, low: int, high: int) -> int:
    return low + int(rng() * (high - low + 1))


def iso_add_days(iso: str, days: int) -> str:
    return (date_cls.fromisoformat(iso) + timedelta(days=days)).isoformat()


def js_dow(iso: str) -> int:
    """Jour de semaine au format JavaScript (0 = dimanche)."""
    return (date_cls.fromisoformat(iso).weekday() + 1) % 7


def take_party(rng, left: int) -> int:
    weights = [(1, 2), (2, 32), (3, 12), (4, 32), (5, 9), (6, 13)]
    available = [(size, weight) for size, weight in weights if size <= left]
    if not available:
        return left
    total = sum(weight for _, weight in available)
    roll = rng() * total
    for size, weight in available:
        roll -= weight
        if roll <= 0:
            return size
    return available[-1][0]


def weighted_slot(rng, slots: list[str]) -> str:
    """Tirage centré sur le milieu du service (12:30 / 20:00 plutôt que 14:00)."""
    count = len(slots)
    center = (count - 1) / 2
    spread = max(1.0, count / 3.2)
    weights = [1 + 4 * pow(2.718281828, -(((i - center) / spread) ** 2)) for i in range(count)]
    total = sum(weights)
    roll = rng() * total
    for index, weight in enumerate(weights):
        roll -= weight
        if roll <= 0:
            return slots[index]
    return slots[-1]


def slug(text: str) -> str:
    import unicodedata

    raw = unicodedata.normalize("NFD", text)
    ascii_text = "".join(ch for ch in raw if unicodedata.category(ch) != "Mn").lower()
    return "".join(ch for ch in ascii_text if ch.isalpha())


# ── Construction du jeu de données ──────────────────────────────────────────


class Builder:
    def __init__(self, template: dict, now: datetime):
        self.template = template
        self.restaurant = dict(template["restaurant"])
        self.tables = [dict(table) for table in template["tables"]]
        self.pools = template["pools"]
        self.now = now
        self.anchor = now.date().isoformat()
        self.rng = mulberry32(hash_str(f"tablee|{self.anchor}"))
        self.duration = int(self.restaurant.get("dureeServiceMin") or 90)
        self.clients: list[dict] = []
        self.reservations: list[dict] = []
        self.occupancy: dict[str, list[dict]] = {}
        self.slot_clients: dict[tuple[str, str], set[str]] = {}
        self.refs: set[str] = set()
        self.seq = 0

    # -- clients ------------------------------------------------------------
    def build_clients(self, target: int = 138) -> None:
        rng = self.rng
        used = set()
        guard = 0
        while len(self.clients) < target and guard < target * 40:
            guard += 1
            prenom = pick(rng, self.pools["prenoms"])
            nom = pick(rng, self.pools["noms"])
            if (prenom, nom) in used:
                continue
            used.add((prenom, nom))
            mobile = rng() < 0.78
            numero = "".join(f"{rand_int(rng, 10, 99):02d}" for _ in range(4))
            telephone = normalize_phone(f"{'06' if mobile else '02'}{numero}")
            prefs = []
            if rng() < 0.55:
                prefs.append(pick(rng, self.pools["preferences"]))
            if rng() < 0.18:
                extra = pick(rng, self.pools["preferences"])
                if extra not in prefs:
                    prefs.append(extra)
            allergies = [pick(rng, self.pools["allergies"])] if rng() < 0.22 else []
            suffix = rand_int(rng, 2, 89) if rng() < 0.3 else ""
            self.clients.append(
                {
                    "id": f"cli-{len(self.clients) + 1:03d}",
                    "nom": nom,
                    "prenom": prenom,
                    "telephone": telephone,
                    "email": f"{slug(prenom)}.{slug(nom)}{suffix}@example.fr",
                    "preferences": " · ".join(prefs),
                    "allergies": " · ".join(allergies),
                    "cree_le": iso_add_days(self.anchor, -rand_int(rng, 12, 1100)),
                }
            )

    # -- occupation des tables ---------------------------------------------
    def _busy(self, date_iso: str, start: int) -> list[dict]:
        return [
            block
            for block in self.occupancy.get(date_iso, [])
            if start < block["end"] and block["start"] < start + self.duration
        ]

    def _assign(self, date_iso: str, start: int, couverts: int) -> list[str] | None:
        busy = self._busy(date_iso, start)
        used = {block["table"] for block in busy}
        free = [table for table in self.tables if table["id"] not in used]
        singles = [table for table in free if table["places"] >= couverts]
        chosen: list[dict]
        if singles:
            chosen = [min(singles, key=lambda t: (t["places"], t["nom"]))]
        else:
            import itertools

            ordered = sorted(free, key=lambda t: (-t["places"], t["nom"]))
            best = None
            for size in (2, 3):
                if len(ordered) < size:
                    break
                for combo in itertools.combinations(ordered, size):
                    total = sum(t["places"] for t in combo)
                    if total >= couverts and (best is None or total < best[0]):
                        best = (total, combo)
                if best:
                    break
            if not best:
                return None
            chosen = list(best[1])
        self.occupancy.setdefault(date_iso, []).extend(
            {"table": table["id"], "start": start, "end": start + self.duration} for table in chosen
        )
        return [table["id"] for table in chosen]

    # -- réservations -------------------------------------------------------
    def _reference(self) -> str:
        while True:
            reference = "TB-" + "".join(secrets.choice(REF_ALPHABET) for _ in range(4))
            if reference not in self.refs:
                self.refs.add(reference)
                return reference

    def _created_stamp(self, date_iso: str, heure: str, statut: str) -> str:
        rng = self.rng
        moment = datetime.fromisoformat(f"{date_iso}T{heure}:00").replace(tzinfo=TZ)
        lead = rand_int(rng, 1, 26) if statut in ("terminee", "no_show") or date_iso < self.anchor else rand_int(rng, 0, 18)
        moment = moment - timedelta(days=lead)
        moment = moment.replace(
            hour=rand_int(rng, 9, 20), minute=pick(rng, [0, 10, 15, 25, 30, 40, 45, 55]), second=0, microsecond=0
        )
        # Une réservation ne peut pas avoir été créée après l'instant courant.
        # Pour les créneaux du jour, le tirage (0 à 18 jours d'avance, heure
        # entre 9 h et 20 h) tombait sinon sur une heure encore à venir : le
        # panneau de détail affichait « Créée le » dans le futur.
        if moment > self.now:
            moment = self.now - timedelta(minutes=rand_int(rng, 5, 90))
        return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    def note_pool(self, heure: str) -> list[str]:
        notes = list(self.pools["notes"])
        if minutes_of(heure) < MIDI_END_MIN:
            notes += list(self.pools.get("notesMidi") or [])
        return notes

    def add(
        self,
        date_iso: str,
        heure: str,
        couverts: int,
        statut: str,
        *,
        assign: bool = True,
        motif: str = "",
        client: dict | None = None,
    ) -> dict | None:
        rng = self.rng
        start = minutes_of(heure)
        tables: list[str] = []
        if assign and statut in ("attente", "confirmee", "terminee"):
            found = self._assign(date_iso, start, couverts)
            if not found:
                return None
            tables = found
        self.seq += 1
        chosen_client = client or pick(rng, self.clients)
        # Un même client ne doit pas se retrouver deux fois au même créneau :
        # c'est exactement ce que le dédoublonnage de l'API refuse en ligne.
        seen = self.slot_clients.setdefault((date_iso, heure), set())
        if chosen_client["id"] in seen:
            for _ in range(12):
                candidate = pick(rng, self.clients)
                if candidate["id"] not in seen:
                    chosen_client = candidate
                    break
            else:
                return None
        seen.add(chosen_client["id"])
        note = pick(rng, self.note_pool(heure)) if rng() < 0.34 else ""
        roll = rng()
        source = "en_ligne" if roll < 0.46 else ("telephone" if roll < 0.86 else "sur_place")
        created = self._created_stamp(date_iso, heure, statut)
        resa = {
            "id": f"res-{self.seq:04d}",
            "reference": self._reference(),
            "client_id": chosen_client["id"],
            "date": date_iso,
            "heure": heure,
            "couverts": couverts,
            "table_id": "+".join(sorted(tables)) or None,
            "tables": tables,
            "statut": statut,
            "source": source,
            "note": note,
            "motif": motif or (pick(rng, self.pools["motifsAnnulation"]) if statut == "annulee" else ""),
            "cree_le": created,
            "maj_le": created,
            "arrive_le": created if statut == "terminee" else None,
        }
        self.reservations.append(resa)
        return resa

    def past_status(self) -> str:
        roll = self.rng()
        return "terminee" if roll < 0.89 else ("no_show" if roll < 0.95 else "annulee")

    def future_status(self) -> str:
        roll = self.rng()
        return "confirmee" if roll < 0.70 else ("attente" if roll < 0.92 else "annulee")

    def fill_service(self, date_iso: str, service: str, target: int, status_fn) -> None:
        slots = self.restaurant["creneauxMidi"] if service == "midi" else self.restaurant["creneauxSoir"]
        if not slots:
            return
        left = max(0, int(target))
        guard = 0
        while left > 0 and guard < 60:
            guard += 1
            size = take_party(self.rng, min(6, left))
            placed = None
            for _ in range(5):
                if placed:
                    break
                placed = self.add(date_iso, weighted_slot(self.rng, slots), size, status_fn())
            left -= placed["couverts"] if placed else size

    def day_targets(self, date_iso: str, offset: int) -> tuple[int, int]:
        rng = self.rng
        dow = js_dow(date_iso)
        weekend = 1 if dow in (5, 6) else 0
        sunday = 1 if dow == 0 else 0
        if offset < 0:
            return rand_int(rng, 20, 30) + sunday * 5, rand_int(rng, 24, 34) + weekend * 6
        decay = 1 - (offset / 30) * 0.55
        return (
            round((rand_int(rng, 18, 28) + sunday * 4) * decay),
            round((rand_int(rng, 22, 34) + weekend * 5) * decay),
        )

    def build_reservations(self) -> None:
        rng = self.rng
        # 60 jours passés
        for offset in range(-60, 0):
            date_iso = iso_add_days(self.anchor, offset)
            midi, soir = self.day_targets(date_iso, offset)
            self.fill_service(date_iso, "midi", midi, self.past_status)
            self.fill_service(date_iso, "soir", soir, self.past_status)

        # Aujourd'hui : plans fixes, statuts cohérents avec l'heure courante
        now_min = self.now.hour * 60 + self.now.minute
        today = self.anchor
        for heure, couverts in (
            ("12:00", 4), ("12:15", 2), ("12:30", 6), ("12:45", 4),
            ("13:00", 3), ("13:15", 2), ("13:30", 5), ("13:45", 2),
        ):
            statut = "terminee" if minutes_of(heure) + self.duration <= now_min else (
                "attente" if rng() < 0.25 else "confirmee"
            )
            self.add(today, heure, couverts, statut)
        self.add(today, "12:45", 2, "no_show")
        self.add(today, "13:15", 4, "annulee", assign=False, motif="Réservation en double")

        used_times = set()
        for heure, couverts in (
            ("19:00", 4), ("19:15", 2), ("19:30", 6), ("19:45", 3),
            ("20:00", 4), ("20:15", 2), ("20:45", 5), ("21:15", 2),
        ):
            statut = "terminee" if minutes_of(heure) + self.duration <= now_min else (
                "attente" if rng() < 0.2 else "confirmee"
            )
            if self.add(today, heure, couverts, statut):
                used_times.add(heure)

        soir_slots = self.restaurant["creneauxSoir"]
        upcoming = [
            slot for slot in soir_slots
            if minutes_of(slot) >= now_min + 10 and slot not in used_times
        ][:4]
        if len(upcoming) < 2:
            upcoming = [slot for slot in soir_slots[-2:] if slot not in used_times]
        for index, slot in enumerate(upcoming):
            statut = "attente" if index == len(upcoming) - 1 else "confirmee"
            if not self.add(today, slot, [4, 2, 6, 3][index % 4], statut):
                # table indisponible pour cette taille : on tente 2 couverts
                self.add(today, slot, 2, statut)
        self.add(today, soir_slots[2] if len(soir_slots) > 2 else "19:30", 3, "no_show")

        # 30 jours à venir
        for offset in range(1, 31):
            date_iso = iso_add_days(self.anchor, offset)
            midi, soir = self.day_targets(date_iso, offset)
            self.fill_service(date_iso, "midi", midi, self.future_status)
            self.fill_service(date_iso, "soir", soir, self.future_status)

        # La démo doit toujours montrer au moins une demande à confirmer aujourd'hui.
        if not any(r["date"] == today and r["statut"] == "attente" for r in self.reservations):
            candidates = [r for r in self.reservations if r["date"] == today and r["statut"] == "confirmee"]
            if candidates:
                candidates[-1]["statut"] = "attente"

    def restaurant_row(self) -> dict:
        resto = self.restaurant
        return {
            "id": resto.get("id") or "resto-belle-epoque",
            "nom": resto["nom"],
            "ville": resto.get("ville", ""),
            "adresse": resto.get("adresse", ""),
            "telephone": resto.get("telephone", ""),
            "email": resto.get("email", ""),
            "capacite": int(resto.get("capacite") or 0),
            "capacite_midi": int(resto.get("capaciteMidi") or resto.get("capacite") or 0),
            "capacite_soir": int(resto.get("capaciteSoir") or resto.get("capacite") or 0),
            "ticket_moyen": float(resto.get("ticketMoyen") or 0),
            "duree_service_min": int(resto.get("dureeServiceMin") or 90),
            "creneaux_midi": json.dumps(resto.get("creneauxMidi") or []),
            "creneaux_soir": json.dumps(resto.get("creneauxSoir") or []),
        }


# ── Écriture en base ────────────────────────────────────────────────────────


def wipe(conn: sqlite3.Connection) -> None:
    for table in ("resa_tables", "resa_events", "reservations", "clients", "tables", "restaurant", "staff"):
        conn.execute(f"DELETE FROM {table}")


def write_all(conn: sqlite3.Connection, builder: Builder, password: str) -> dict:
    resto = builder.restaurant_row()
    conn.execute(
        """
        INSERT INTO restaurant (id, nom, ville, adresse, telephone, email, capacite, capacite_midi,
                                capacite_soir, ticket_moyen, duree_service_min, creneaux_midi, creneaux_soir)
        VALUES (:id, :nom, :ville, :adresse, :telephone, :email, :capacite, :capacite_midi,
                :capacite_soir, :ticket_moyen, :duree_service_min, :creneaux_midi, :creneaux_soir)
        """,
        resto,
    )
    conn.executemany(
        "INSERT INTO tables (id, nom, places, zone) VALUES (?, ?, ?, ?)",
        [(t["id"], t["nom"], int(t["places"]), t.get("zone", "")) for t in builder.tables],
    )
    conn.executemany(
        "INSERT INTO clients (id, nom, prenom, telephone, email, preferences, allergies, cree_le)"
        " VALUES (:id, :nom, :prenom, :telephone, :email, :preferences, :allergies, :cree_le)",
        builder.clients,
    )
    conn.executemany(
        """
        INSERT INTO reservations (id, reference, client_id, date, heure, couverts, table_id, statut,
                                  source, note, motif, consentement, cree_le, maj_le, arrive_le)
        VALUES (:id, :reference, :client_id, :date, :heure, :couverts, :table_id, :statut,
                :source, :note, :motif, 1, :cree_le, :maj_le, :arrive_le)
        """,
        builder.reservations,
    )
    links = [
        (resa["id"], table)
        for resa in builder.reservations
        for table in resa["tables"]
    ]
    conn.executemany("INSERT INTO resa_tables (resa_id, table_id) VALUES (?, ?)", links)

    conn.execute(
        "INSERT INTO staff (email, nom, password_hash, cree_le) VALUES (?, ?, ?, ?)",
        (STAFF_EMAIL, STAFF_NAME, auth.hash_password(password), utc_now()),
    )
    return {"clients": len(builder.clients), "reservations": len(builder.reservations), "tables": len(builder.tables), "liens": len(links)}


def write_access_file(password: str) -> None:
    db.VAR_DIR.mkdir(parents=True, exist_ok=True)
    payload = (
        "Tablée — accès de démonstration\n"
        f"URL         : http://127.0.0.1:8800/admin/connexion\n"
        f"Identifiant : {STAFF_EMAIL}\n"
        f"Mot de passe: {password}\n"
        f"Créé le     : {utc_now()}\n\n"
        "Ce fichier est hors dépôt (var/ est dans .gitignore).\n"
        "Il n'existe aucune copie du mot de passe en clair ailleurs :\n"
        "la base ne contient qu'un hachage PBKDF2-HMAC-SHA256.\n"
    )
    DEMO_ACCESS.write_text(payload, "utf-8")
    os.chmod(DEMO_ACCESS, 0o600)


def generate_password(length: int = 16) -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(length))
    return "-".join(raw[i : i + 4] for i in range(0, length, 4))


def count(conn: sqlite3.Connection, table: str) -> int:
    row = db.one(conn, f"SELECT COUNT(*) AS n FROM {table}")
    assert row is not None
    return int(row["n"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialise la base de démonstration de Tablée.")
    parser.add_argument("--reset", action="store_true", help="efface les données et reconstruit tout")
    parser.add_argument("--force", action="store_true", help="reconstruit même si la base est déjà remplie")
    args = parser.parse_args(argv)

    if not TEMPLATE_PATH.exists():
        print(f"data/seed.json introuvable : {TEMPLATE_PATH}", file=sys.stderr)
        return 1

    template = json.loads(TEMPLATE_PATH.read_text("utf-8"))
    db.VAR_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.connect()
    db.init_schema(conn)

    if db.is_seeded(conn) and not (args.reset or args.force):
        counts = {
            "reservations": count(conn, "reservations"),
            "clients": count(conn, "clients"),
        }
        print(f"Base déjà initialisée ({counts['reservations']} réservations, {counts['clients']} clients).")
        print(f"Accès : {DEMO_ACCESS} — utilisez --reset pour reconstruire.")
        conn.close()
        return 0

    now = datetime.now(TZ)
    builder = Builder(template, now)
    builder.build_clients()
    builder.build_reservations()
    password = generate_password()

    conn.execute("BEGIN IMMEDIATE")
    try:
        if db.is_seeded(conn) or args.reset or args.force:
            wipe(conn)
        stats = write_all(conn, builder, password)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    write_access_file(password)
    print(f"Base initialisée : {db.DB_PATH}")
    print(f"  {stats['reservations']} réservations, {stats['clients']} clients, {stats['tables']} tables, {stats['liens']} liens table↔résa")
    print(f"  compte staff : {STAFF_EMAIL}")
    print(f"  mot de passe : {DEMO_ACCESS} (0600)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
