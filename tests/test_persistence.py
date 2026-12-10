"""Persistance réelle : ce qui est écrit survit à un redémarrage du service.

Un serveur qui répond 201 mais dont la donnée disparaît au redémarrage est un
serveur cassé. On simule donc un redémarrage en fermant le client ASGI et en en
ouvrant un neuf sur le même fichier SQLite, puis on vérifie la ligne, son
historique et le journal d'audit.
"""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from server import booking, db

from conftest import TEST_PASSWORD, TEST_STAFF_EMAIL


def _login(test_client: TestClient) -> None:
    response = test_client.post(
        "/api/auth/login", json={"email": TEST_STAFF_EMAIL, "motdepasse": TEST_PASSWORD}
    )
    assert response.status_code == 204


def test_reservation_survit_a_un_redemarrage(app_module, payload, db_path):
    with TestClient(app_module.app) as premier:
        response = premier.post("/api/reservations", json={**payload, "note": "persistance"})
        assert response.status_code == 201
        created = response.json()

    # Nouveau client ASGI, nouvelle connexion : plus aucun état en mémoire ne
    # relie les deux appels, seul le fichier SQLite fait le lien.
    with TestClient(app_module.app) as redemarre:
        _login(redemarre)
        detail = redemarre.get(f"/api/admin/reservations/{created['id']}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["reference"] == created["reference"]
        assert body["statut"] == "attente"
        assert body["note"] == "persistance"
        assert [event["action"] for event in body["historique"]] == ["creation"]

    # La donnée est bien dans le fichier, pas seulement en mémoire.
    conn = sqlite3.connect(db_path)
    try:
        ligne = conn.execute("SELECT reference FROM reservations WHERE id = ?", (created["id"],)).fetchone()
    finally:
        conn.close()
    assert ligne is not None and ligne[0] == created["reference"]


def test_transition_survit_a_un_redemarrage(app_module, sql):
    with TestClient(app_module.app) as premier:
        _login(premier)
        assert premier.patch("/api/admin/reservations/res-002", json={"action": "confirmer"}).status_code == 200

    with TestClient(app_module.app) as redemarre:
        _login(redemarre)
        detail = redemarre.get("/api/admin/reservations/res-002").json()
        assert detail["statut"] == "confirmee"
        assert [event["action"] for event in detail["historique"]][-1] == "confirmer"

    assert sql("SELECT statut FROM reservations WHERE id = 'res-002'")[0]["statut"] == "confirmee"


def test_annulation_publique_survit_a_un_redemarrage(app_module):
    with TestClient(app_module.app) as premier:
        assert premier.post(
            "/api/annulation", json={"reference": "TB-DDDD", "telephone": "06 22 33 44 55"}
        ).status_code == 200

    with TestClient(app_module.app) as redemarre:
        # La vérification est publique : elle suffit à relire l'état.
        body = redemarre.post(
            "/api/annulation/verification",
            json={"reference": "TB-DDDD", "telephone": "06 22 33 44 55"},
        ).json()
        assert body["statut"] == "annulee"
        assert body["annulable"] is False


def test_journal_d_audit_ecrit_sans_secret(client):
    response = client.post(
        "/api/reservations",
        json={
            "date": (booking.date_cls.fromisoformat(booking.today_iso()) + booking.timedelta(days=2)).isoformat(),
            "heure": "19:00",
            "couverts": 2,
            "nom": "Audit",
            "prenom": "Test",
            "telephone": "06 98 00 00 01",
            "consentement": True,
        },
    )
    assert response.status_code == 201
    texte = booking.AUDIT_PATH.read_text("utf-8")
    assert "reservation.cree" in texte
    assert response.json()["reference"] in texte
    # Aucun mot de passe ni jeton de session dans le journal.
    assert "motdepasse" not in texte
    assert "tablee_session" not in texte


def test_base_en_mode_wal(db_path):
    """WAL : une lecture du dashboard ne bloque pas une écriture de réservation."""
    conn = db.connect(db_path)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()