"""Fixtures de la suite de tests Tablée.

Principes :

• **Isolation totale** — chaque test travaille sur une base SQLite jetable
  (`tmp_path`), un secret de session jetable et un journal d'audit jetable.
  Rien n'est écrit dans `var/` : lancer les tests ne touche ni la démo locale
  ni le mot de passe affiché à l'exploitant.

• **Pas d'horloge murale implicite** — les dates de référence viennent de
  `booking.today_iso()`, qui lit le fuseau du restaurant. Les tests qui
  dépendent d'un créneau « déjà commencé » construisent la situation à partir
  de `booking.now_local()` au lieu de supposer une heure de la journée.

• **Aucun réseau** — `TestClient` exécute l'application ASGI en mémoire ; les
  tests ne dépendent ni du serveur sur :8800 ni d'un port libre.
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server import auth, booking, db  # noqa: E402  (import après ajustement du chemin)

# Mot de passe de test : le hachage est créé avec peu d'itérations pour que la
# suite reste rapide (1 200 au lieu de 260 000 en production). Le format du
# hachage porte son propre nombre d'itérations : `verify_password` reste donc
# testé sur le vrai chemin de code, seule la constante de coût change.
TEST_PASSWORD = "mot-de-passe-de-test"
TEST_STAFF_EMAIL = "direction@test.local"
TEST_ITERATIONS = 1_200


# ── Jeu de données minimal, déterministe ────────────────────────────────────


def _tables() -> list[tuple[str, str, int, str]]:
    return [
        ("T1", "T1", 2, "salle"),
        ("T2", "T2", 2, "salle"),
        ("T3", "T3", 4, "salle"),
        ("T4", "T4", 4, "salle"),
        ("T5", "T5", 4, "salle"),
        ("T6", "T6", 6, "salle"),
        ("T7", "T7", 6, "véranda"),
        ("T8", "T8", 2, "véranda"),
        ("T9", "T9", 2, "véranda"),
        ("T10", "T10", 4, "véranda"),
        ("T11", "T11", 4, "comptoir"),
        ("T12", "T12", 6, "comptoir"),
    ]


def seed_database(path: Path) -> None:
    """Construit une base complète mais minuscule (5 clients, 9 réservations)."""
    today = booking.today_iso()
    day = lambda offset: (booking.date_cls.fromisoformat(today) + timedelta(days=offset)).isoformat()

    conn = db.connect(path)
    try:
        db.init_schema(conn)
        conn.execute(
            """
            INSERT INTO restaurant (id, nom, ville, adresse, telephone, email, capacite,
                                    capacite_midi, capacite_soir, ticket_moyen, duree_service_min,
                                    creneaux_midi, creneaux_soir)
            VALUES ('resto-test', 'La Belle Époque', 'Rouen', '24 rue du Gros-Horloge',
                    '02 35 71 42 18', 'contact@example.fr', 48, 48, 48, 31.5, 90,
                    '["12:00","12:30","13:00"]',
                    '["19:00","19:30","20:00","20:30"]')
            """
        )
        conn.executemany("INSERT INTO tables (id, nom, places, zone) VALUES (?, ?, ?, ?)", _tables())
        conn.execute(
            "INSERT INTO staff (email, nom, password_hash, cree_le) VALUES (?, ?, ?, ?)",
            (TEST_STAFF_EMAIL, "Direction — test", auth.hash_password(TEST_PASSWORD, TEST_ITERATIONS), booking.utc_now()),
        )
        clients = [
            ("cli-001", "Durand", "Alice", "06 11 22 33 44", "alice@example.fr", "Table calme", "aucune"),
            ("cli-002", "Martin", "Bob", "06 22 33 44 55", "bob@example.fr", "", ""),
            ("cli-003", "Petit", "Chloé", "02 35 00 00 00", "chloe@example.fr", "", "gluten"),
            ("cli-004", "Leroy", "David", "06 44 55 66 77", "", "", ""),
            ("cli-005", "Moreau", "Emma", "06 55 66 77 88", "", "", ""),
        ]
        conn.executemany(
            "INSERT INTO clients (id, nom, prenom, telephone, email, preferences, allergies, cree_le)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(*row, booking.utc_now()) for row in clients],
        )

        stamp = booking.utc_now()
        # (id, référence, client, date, heure, couverts, table, statut, source, note, motif)
        reservations = [
            ("res-001", "TB-AAAA", "cli-001", day(0), "12:00", 2, "T1", "confirmee", "en_ligne", "", ""),
            ("res-002", "TB-BBBB", "cli-002", day(0), "12:30", 4, "T3", "attente", "en_ligne", "", ""),
            ("res-003", "TB-CCCC", "cli-003", day(1), "19:00", 6, "T6", "confirmee", "telephone", "", ""),
            ("res-004", "TB-DDDD", "cli-002", day(1), "20:00", 2, "T2", "attente", "en_ligne", "", ""),
            ("res-005", "TB-EEEE", "cli-001", day(-1), "20:00", 2, "T1", "terminee", "sur_place", "", ""),
            ("res-006", "TB-FFFF", "cli-003", day(-1), "13:00", 2, None, "no_show", "telephone", "", ""),
            ("res-007", "TB-GGGG", "cli-004", day(-2), "19:30", 4, "T4", "annulee", "en_ligne", "", "Empêchement"),
            ("res-008", "TB-HHHH", "cli-005", day(3), "20:30", 2, "T2", "attente", "en_ligne", "", ""),
            ("res-009", "TB-IIII", "cli-004", day(-10), "12:30", 4, "T3", "terminee", "en_ligne", "", ""),
            # Réservation passée encore « confirmée » : sert à vérifier la
            # fermeture de l'annulation en ligne après le créneau.
            ("res-010", "TB-JJJJ", "cli-005", day(-3), "19:00", 2, None, "confirmee", "en_ligne", "", ""),
        ]
        for resa in reservations:
            conn.execute(
                """
                INSERT INTO reservations (id, reference, client_id, date, heure, couverts, table_id,
                                          statut, source, note, motif, consentement, cree_le, maj_le, arrive_le)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (*resa, stamp, stamp, stamp if resa[7] == "terminee" else None),
            )
            if resa[6]:
                conn.execute("INSERT INTO resa_tables (resa_id, table_id) VALUES (?, ?)", (resa[0], resa[6]))
        conn.execute(
            "INSERT INTO resa_events (resa_id, action, statut_avant, statut_apres, motif, par, horodatage)"
            " VALUES ('res-001', 'creation', NULL, 'confirmee', '', 'test', ?)",
            (stamp,),
        )
    finally:
        conn.close()


# ── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Base isolée + secret et audit isolés pour toute la durée d'un test."""
    path = tmp_path / "tablee-test.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(auth, "SECRET_PATH", tmp_path / "secret.key")
    monkeypatch.setattr(auth, "_secret_cache", None)
    monkeypatch.setattr(booking, "AUDIT_PATH", tmp_path / "audit.log")
    seed_database(path)
    return path


@pytest.fixture()
def app_module(db_path: Path) -> Iterator[object]:
    """Module `server.app`, avec les compteurs de rate limit remis à zéro."""
    from server import app as module

    module._HITS.clear()
    yield module
    module._HITS.clear()


@pytest.fixture()
def client(app_module) -> Iterator[TestClient]:
    with TestClient(app_module.app) as test_client:
        yield test_client


@pytest.fixture()
def staff(app_module) -> Iterator[TestClient]:
    """Client déjà authentifié : le cookie de session est posé par l'API."""
    with TestClient(app_module.app) as test_client:
        response = test_client.post(
            "/api/auth/login", json={"email": TEST_STAFF_EMAIL, "motdepasse": TEST_PASSWORD}
        )
        assert response.status_code == 204, response.text
        yield test_client


@pytest.fixture()
def sql(db_path: Path):
    """Accès SQL direct, pour vérifier ce que l'API a réellement écrit."""

    def query(statement: str, params: tuple = ()) -> list[sqlite3.Row]:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(statement, params).fetchall()
            # Les tests s'en servent aussi pour modifier la base (suppression
            # d'un compte, insertion d'une fixture) : sans commit, la
            # connexion refermée annulerait l'écriture.
            conn.commit()
            return rows
        finally:
            conn.close()

    return query


@pytest.fixture()
def payload() -> dict:
    """Demande publique valide, recopiée par les tests qui en dérivent."""
    tomorrow = (booking.date_cls.fromisoformat(booking.today_iso()) + timedelta(days=1)).isoformat()
    return {
        "date": tomorrow,
        "heure": "19:00",
        "couverts": 2,
        "nom": "Test",
        "prenom": "Automate",
        "telephone": "06 99 00 11 22",
        "email": "automate@example.fr",
        "note": "",
        "consentement": True,
    }
