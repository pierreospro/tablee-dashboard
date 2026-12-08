"""Accès SQLite de Tablée : schéma, connexions, petits helpers.

Choix d'implémentation :
• une connexion par requête HTTP (SQLite est rapide à ouvrir, et cela évite de
  partager un curseur entre les threads du pool FastAPI) ;
• mode WAL + `busy_timeout` pour que la lecture du dashboard ne bloque pas une
  écriture de réservation ;
• `isolation_level=None` (autocommit) afin de piloter explicitement les
  transactions `BEGIN IMMEDIATE` autour de la création d'une réservation :
  c'est ce qui empêche deux visiteurs de prendre la même dernière table.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VAR_DIR = ROOT / "var"
DB_PATH = Path(os.environ.get("TABLEE_DB") or (VAR_DIR / "tablee.sqlite3"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS restaurant (
    id                TEXT PRIMARY KEY,
    nom               TEXT NOT NULL,
    ville             TEXT NOT NULL DEFAULT '',
    adresse           TEXT NOT NULL DEFAULT '',
    telephone         TEXT NOT NULL DEFAULT '',
    email             TEXT NOT NULL DEFAULT '',
    capacite          INTEGER NOT NULL DEFAULT 0,
    capacite_midi     INTEGER NOT NULL DEFAULT 0,
    capacite_soir     INTEGER NOT NULL DEFAULT 0,
    ticket_moyen      REAL NOT NULL DEFAULT 0,
    duree_service_min INTEGER NOT NULL DEFAULT 90,
    creneaux_midi     TEXT NOT NULL DEFAULT '[]',
    creneaux_soir     TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS tables (
    id     TEXT PRIMARY KEY,
    nom    TEXT NOT NULL,
    places INTEGER NOT NULL,
    zone   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS clients (
    id          TEXT PRIMARY KEY,
    nom         TEXT NOT NULL,
    prenom      TEXT NOT NULL DEFAULT '',
    telephone   TEXT NOT NULL DEFAULT '',
    email       TEXT NOT NULL DEFAULT '',
    preferences TEXT NOT NULL DEFAULT '',
    allergies   TEXT NOT NULL DEFAULT '',
    cree_le     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clients_tel ON clients(telephone);

CREATE TABLE IF NOT EXISTS reservations (
    id           TEXT PRIMARY KEY,
    reference    TEXT NOT NULL UNIQUE,
    client_id    TEXT NOT NULL REFERENCES clients(id),
    date         TEXT NOT NULL,
    heure        TEXT NOT NULL,
    couverts     INTEGER NOT NULL,
    table_id     TEXT,
    statut       TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'en_ligne',
    note         TEXT NOT NULL DEFAULT '',
    motif        TEXT NOT NULL DEFAULT '',
    consentement INTEGER NOT NULL DEFAULT 0,
    cree_le      TEXT NOT NULL,
    maj_le       TEXT NOT NULL,
    arrive_le    TEXT
);
CREATE INDEX IF NOT EXISTS idx_resa_date ON reservations(date);
CREATE INDEX IF NOT EXISTS idx_resa_client ON reservations(client_id);
CREATE INDEX IF NOT EXISTS idx_resa_statut ON reservations(statut);

-- Occupation réelle des tables : une tablée de 12 couverts occupe deux tables.
CREATE TABLE IF NOT EXISTS resa_tables (
    resa_id  TEXT NOT NULL REFERENCES reservations(id) ON DELETE CASCADE,
    table_id TEXT NOT NULL REFERENCES tables(id),
    PRIMARY KEY (resa_id, table_id)
);

-- Journal métier d'une réservation (affiché dans le panneau de détail).
CREATE TABLE IF NOT EXISTS resa_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    resa_id      TEXT NOT NULL,
    action       TEXT NOT NULL,
    statut_avant TEXT,
    statut_apres TEXT,
    motif        TEXT NOT NULL DEFAULT '',
    par          TEXT NOT NULL DEFAULT '',
    horodatage   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_resa ON resa_events(resa_id);

CREATE TABLE IF NOT EXISTS staff (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    nom           TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    cree_le       TEXT NOT NULL
);
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Ouvre une connexion configurée (WAL, clés étrangères, timeout)."""
    target = Path(path or DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def session():
    """Connexion ouverte pour la durée d'une requête HTTP."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return conn.execute(sql, params).fetchall()


def one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> sqlite3.Row | None:
    return conn.execute(sql, params).fetchone()


def is_seeded(conn: sqlite3.Connection) -> bool:
    """Vrai si l'établissement et le compte staff existent."""
    resto = one(conn, "SELECT 1 FROM restaurant LIMIT 1")
    staff = one(conn, "SELECT 1 FROM staff LIMIT 1")
    return bool(resto and staff)
