"""Transitions de statut côté staff (PATCH /api/admin/reservations/{id}).

Les règles testées sont celles qui protègent l'exploitation :

• `confirmer` seulement depuis `attente` ;
• `arriver`, `terminer`, `no_show` seulement sur une date du jour ou passée —
  on ne pointe pas une arrivée qui n'a pas eu lieu ;
• `annuler` possible depuis `attente` et `confirmee`, avec un motif tracé ;
• chaque transition écrit un événement `resa_events` et met à jour `maj_le` ;
• une action refusée ne modifie rien.
"""

from __future__ import annotations

import pytest


def test_confirmer(client, staff, sql):
    avant = sql("SELECT maj_le FROM reservations WHERE id = 'res-002'")[0]["maj_le"]
    response = staff.patch("/api/admin/reservations/res-002", json={"action": "confirmer"})
    assert response.status_code == 200
    body = response.json()
    assert body["statut"] == "confirmee"
    assert body["majLe"] >= avant
    evenement = sql("SELECT * FROM resa_events WHERE resa_id = 'res-002' ORDER BY id DESC")[0]
    assert (evenement["action"], evenement["statut_avant"], evenement["statut_apres"]) == (
        "confirmer",
        "attente",
        "confirmee",
    )
    assert evenement["par"] == "direction@test.local"


def test_confirmer_deux_fois_refuse(staff, sql):
    staff.patch("/api/admin/reservations/res-002", json={"action": "confirmer"})
    evenements = len(sql("SELECT id FROM resa_events WHERE resa_id = 'res-002'"))
    response = staff.patch("/api/admin/reservations/res-002", json={"action": "confirmer"})
    assert response.status_code == 409
    assert "pas possible" in response.json()["erreur"]
    assert len(sql("SELECT id FROM resa_events WHERE resa_id = 'res-002'")) == evenements


def test_arriver_sur_date_future_refuse(staff, sql):
    """res-008 est à J+3 : pointer une arrivée serait un mensonge d'exploitation."""
    response = staff.patch("/api/admin/reservations/res-008", json={"action": "arriver"})
    assert response.status_code == 409
    assert sql("SELECT arrive_le FROM reservations WHERE id = 'res-008'")[0]["arrive_le"] is None


def test_arriver_aujourdhui(staff, sql):
    response = staff.patch("/api/admin/reservations/res-001", json={"action": "arriver"})
    assert response.status_code == 200
    body = response.json()
    assert body["statut"] == "confirmee"
    assert body["arriveLe"] and body["arriveLe"].endswith("Z")
    assert sql("SELECT arrive_le FROM reservations WHERE id = 'res-001'")[0]["arrive_le"] == body["arriveLe"]


def test_arriver_deux_fois_refuse(staff):
    staff.patch("/api/admin/reservations/res-001", json={"action": "arriver"})
    response = staff.patch("/api/admin/reservations/res-001", json={"action": "arriver"})
    assert response.status_code == 409


def test_terminer_sur_date_future_refuse(staff):
    response = staff.patch("/api/admin/reservations/res-003", json={"action": "terminer"})
    assert response.status_code == 409


def test_terminer_aujourdhui(staff):
    response = staff.patch("/api/admin/reservations/res-001", json={"action": "terminer"})
    assert response.status_code == 200
    assert response.json()["statut"] == "terminee"


def test_no_show_sur_date_passee(staff, sql):
    response = staff.patch("/api/admin/reservations/res-010", json={"action": "no_show"})
    assert response.status_code == 200
    assert response.json()["statut"] == "no_show"
    assert sql("SELECT statut FROM reservations WHERE id = 'res-010'")[0]["statut"] == "no_show"


def test_annuler_avec_motif(staff, sql):
    response = staff.patch("/api/admin/reservations/res-002", json={"action": "annuler", "motif": "Client absent"})
    assert response.status_code == 200
    body = response.json()
    assert body["statut"] == "annulee"
    assert body["motif"] == "Client absent"
    evenement = sql("SELECT * FROM resa_events WHERE resa_id = 'res-002' ORDER BY id DESC")[0]
    assert evenement["action"] == "annuler"
    assert evenement["motif"] == "Client absent"


def test_annuler_sans_motif_trace_un_motif(staff):
    response = staff.patch("/api/admin/reservations/res-002", json={"action": "annuler"})
    assert response.status_code == 200
    assert response.json()["motif"] == "Sans motif"


@pytest.mark.parametrize("resa_id", ["res-005", "res-006", "res-009"])
def test_annuler_une_reservation_close_refuse(staff, resa_id):
    response = staff.patch(f"/api/admin/reservations/{resa_id}", json={"action": "annuler"})
    assert response.status_code == 409


@pytest.mark.parametrize("action", ["teleporter", "", None, "CONFIRMER"])
def test_action_inconnue(staff, action):
    response = staff.patch("/api/admin/reservations/res-002", json={"action": action})
    assert response.status_code == 422
    assert "Action inconnue" in response.json()["erreur"]


def test_reservation_inconnue(staff):
    response = staff.patch("/api/admin/reservations/res-9999", json={"action": "confirmer"})
    assert response.status_code == 404
    assert response.json()["erreur"] == "Réservation introuvable."


def test_detail_reservation(staff):
    response = staff.get("/api/admin/reservations/res-001")
    assert response.status_code == 200
    body = response.json()
    assert body["client"]["nom"] == "Durand"
    assert body["client"]["prenom"] == "Alice"
    assert body["historique"][0]["action"] == "creation"
    assert isinstance(body["actionsPossibles"], list)
    # res-001 est aujourd'hui, confirmée, sans arrivée : les quatre actions de
    # service sont proposées.
    assert {"arriver", "terminer", "no_show", "annuler"} <= set(body["actionsPossibles"])


def test_detail_reservation_inconnue(staff):
    response = staff.get("/api/admin/reservations/res-9999")
    assert response.status_code == 404
    assert response.json() == {"erreur": "Réservation introuvable."}


def test_actions_possibles_sur_une_annulee(staff):
    body = staff.get("/api/admin/reservations/res-007").json()
    assert body["statut"] == "annulee"
    assert body["actionsPossibles"] == []