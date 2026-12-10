"""Concurrence : la dernière place ne se vend pas deux fois.

Le serveur ouvre une connexion SQLite par requête et encadre la création d'une
réservation par `BEGIN IMMEDIATE` : la seconde écriture attend la première et
voit son résultat. Ce test le vérifie réellement, avec deux threads et deux
connexions distinctes — sans lui, la garantie ne serait qu'un commentaire.
"""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from server import booking, db
from server.models import ReservationIn


def _payload(tel: str) -> ReservationIn:
    return ReservationIn(
        date=(booking.date_cls.fromisoformat(booking.today_iso()) + booking.timedelta(days=4)).isoformat(),
        heure="19:00",
        couverts=6,
        nom="Concurrent",
        prenom="Test",
        telephone=tel,
        consentement=True,
    )


def _book(payload: ReservationIn) -> int:
    """Crée une réservation sur sa propre connexion, comme une requête HTTP."""
    with db.session() as conn:
        try:
            status, _ = booking.create_reservation(conn, payload)
            return status
        except booking.ApiError as exc:
            return exc.status


@pytest.fixture()
def salle_presque_pleine(db_path, sql):
    """42 des 48 places du service du soir sont déjà prises (7 tablées de 6)."""
    jour = (booking.date_cls.fromisoformat(booking.today_iso()) + booking.timedelta(days=4)).isoformat()
    stamp = booking.utc_now()
    for index in range(7):
        sql(
            "INSERT INTO reservations (id, reference, client_id, date, heure, couverts, table_id,"
            " statut, source, note, motif, consentement, cree_le, maj_le, arrive_le)"
            " VALUES (?, ?, 'cli-004', ?, '19:00', 6, NULL, 'confirmee', 'telephone', '', '', 1, ?, ?, NULL)",
            (f"res-bulk-{index}", f"TB-BLK{index}", jour, stamp, stamp),
        )
    return jour


def test_deux_demandes_simultanees_pour_les_dernieres_places(salle_presque_pleine, sql):
    avant = sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(_book, [_payload("06 71 00 00 01"), _payload("06 71 00 00 02")]))

    assert sorted(codes) == [201, 409], codes
    # Une seule ligne ajoutée : le perdant n'a rien écrit (pas de place fantôme).
    assert sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"] == avant + 1
    places = sql(
        "SELECT COALESCE(SUM(couverts), 0) AS n FROM reservations"
        " WHERE date = ? AND heure = '19:00' AND statut IN ('attente','confirmee','terminee')",
        (salle_presque_pleine,),
    )[0]["n"]
    assert places == 48, f"{places} couverts placés pour 48 places"


def test_pas_de_verrou_bloque_en_cas_de_conflit(salle_presque_pleine):
    """Le perdant reçoit un 409 métier, pas une erreur SQLite « database is locked »."""
    codes = [_book(_payload(f"06 72 00 00 {index:02d}")) for index in range(3)]
    assert 201 in codes and 409 in codes
    assert all(code in (201, 409) for code in codes), codes