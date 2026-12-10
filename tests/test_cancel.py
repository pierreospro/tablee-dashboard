"""Annulation en ligne par le client (référence + téléphone).

C'est la seule route publique qui écrit dans une réservation existante : les
invariants sont donc plus stricts que pour la création.

• la référence seule ne prouve rien : le téléphone est exigé et comparé sous
  forme canonique, à temps constant ;
• un mauvais téléphone et une référence inconnue renvoient **exactement** la
  même réponse 404 — aucun oracle d'existence ;
• une annulation ne supprime jamais la ligne : elle change le statut, garde le
  motif, met à jour `maj_le` et journalise un événement `annuler` ;
• l'annulation est fermée une fois le créneau commencé (ou passé).
"""

from __future__ import annotations

import pytest

from server import booking

NOT_FOUND = "Aucune réservation ne correspond à ces informations."


def test_verification_ne_modifie_rien(client, sql):
    response = client.post(
        "/api/annulation/verification",
        json={"reference": "TB-DDDD", "telephone": "06 22 33 44 55"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reference"] == "TB-DDDD"
    assert body["annulable"] is True
    assert body["raison"] == ""
    assert body["nomComplet"] == "Bob Martin"
    assert body["statut"] == "attente"
    assert sql("SELECT statut FROM reservations WHERE reference = 'TB-DDDD'")[0]["statut"] == "attente"


def test_verification_reference_insensible_a_la_casse_et_telephone_plus_33(client):
    response = client.post(
        "/api/annulation/verification",
        json={"reference": "tb-dddd", "telephone": "+33 6 22 33 44 55"},
    )
    assert response.status_code == 200
    assert response.json()["reference"] == "TB-DDDD"


def test_mauvais_telephone_et_reference_inconnue_sont_indistinguables(client):
    mauvais = client.post("/api/annulation", json={"reference": "TB-DDDD", "telephone": "06 99 99 99 99"})
    inconnue = client.post("/api/annulation", json={"reference": "TB-ZZZZ", "telephone": "06 22 33 44 55"})
    assert mauvais.status_code == inconnue.status_code == 404
    assert mauvais.json() == inconnue.json() == {"erreur": NOT_FOUND}
    # Aucune donnée de la réservation visée ne fuit dans la réponse d'erreur.
    assert "Bob" not in mauvais.text and "TB-DDDD" not in mauvais.text


def test_annulation_nominale(client, sql):
    total_avant = sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    response = client.post("/api/annulation", json={"reference": "TB-DDDD", "telephone": "06.22.33.44.55"})
    assert response.status_code == 200
    body = response.json()
    assert body["reference"] == "TB-DDDD"
    assert body["statut"] == "annulee"
    assert body["motif"] == "Annulation en ligne"
    assert body["annuleeLe"].endswith("Z")

    ligne = sql("SELECT * FROM reservations WHERE reference = 'TB-DDDD'")[0]
    assert ligne["statut"] == "annulee"
    assert ligne["motif"] == "Annulation en ligne"
    assert ligne["maj_le"] == body["annuleeLe"]
    assert sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"] == total_avant

    evenement = sql("SELECT * FROM resa_events WHERE resa_id = 'res-004' ORDER BY id DESC")[0]
    assert evenement["action"] == "annuler"
    assert evenement["par"] == "site public"
    assert evenement["statut_apres"] == "annulee"


def test_annulation_avec_motif_libre(client, sql):
    response = client.post(
        "/api/annulation",
        json={"reference": "TB-DDDD", "telephone": "06 22 33 44 55", "motif": "  Train annulé  "},
    )
    assert response.status_code == 200
    assert response.json()["motif"] == "Train annulé"
    assert sql("SELECT motif FROM reservations WHERE reference = 'TB-DDDD'")[0]["motif"] == "Train annulé"


def test_double_annulation(client):
    client.post("/api/annulation", json={"reference": "TB-DDDD", "telephone": "06 22 33 44 55"})
    response = client.post("/api/annulation", json={"reference": "TB-DDDD", "telephone": "06 22 33 44 55"})
    assert response.status_code == 409
    assert "déjà annulée" in response.json()["erreur"]


def test_annulation_apres_le_creneau_refusee(client):
    """res-010 est passée (J-3) mais toujours « confirmée » : l'annulation est fermée."""
    response = client.post("/api/annulation", json={"reference": "TB-JJJJ", "telephone": "06 55 66 77 88"})
    assert response.status_code == 409
    assert "fermée" in response.json()["erreur"]
    assert "02 35 71 42 18" in response.json()["erreur"]


def test_annulation_d_un_no_show_refusee(client):
    response = client.post("/api/annulation", json={"reference": "TB-FFFF", "telephone": "02 35 00 00 00"})
    assert response.status_code == 409
    assert "no-show" in response.json()["erreur"]


def test_annulation_d_une_terminee_refusee(client):
    response = client.post("/api/annulation", json={"reference": "TB-EEEE", "telephone": "06 11 22 33 44"})
    assert response.status_code == 409
    assert "terminée" in response.json()["erreur"]


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"reference": "1234", "telephone": "06 22 33 44 55"}, "TB-XXXX"),
        ({"reference": "TB-DDD", "telephone": "06 22 33 44 55"}, "TB-XXXX"),
        ({"reference": "TB-DDDD", "telephone": "123"}, "téléphone"),
        ({"reference": None, "telephone": "06 22 33 44 55"}, "TB-XXXX"),
        ({}, "TB-XXXX"),
    ],
)
def test_entrees_invalides(client, payload, message):
    response = client.post("/api/annulation/verification", json=payload)
    assert response.status_code == 422
    assert message in response.json()["erreur"]


def test_annulation_apres_le_debut_du_creneau_unit():
    """Le créneau du jour déjà commencé ferme l'annulation (règle horaire).

    Test unitaire : l'état dépend de l'heure d'exécution, une fixture datée du
    jour ne serait pas déterministe.
    """
    now = booking.now_local()
    aujourdhui = now.date().isoformat()
    commence = f"{now.hour:02d}:{now.minute:02d}"
    raison = booking._cancel_blocker(
        {"statut": "confirmee", "date": aujourdhui, "heure": commence},
        {"telephone": "02 35 71 42 18"},
    )
    assert "déjà commencé" in raison

    plus_tard = (now.replace(minute=0) + booking.timedelta(hours=2)).strftime("%H:%M")
    if plus_tard > commence:
        assert booking._cancel_blocker(
            {"statut": "confirmee", "date": aujourdhui, "heure": plus_tard},
            {"telephone": "02 35 71 42 18"},
        ) == ""


@pytest.mark.parametrize(
    "gauche, droite",
    [
        ("06 12 34 56 78", "0612345678"),
        ("06.12.34.56.78", "06 12 34 56 78"),
        ("+33 6 12 34 56 78", "06 12 34 56 78"),
        ("0033 6 12 34 56 78", "06 12 34 56 78"),
        ("+33612345678", "06 12 34 56 78"),
    ],
)
def test_telephones_equivalents(gauche, droite):
    assert booking.same_phone(gauche, droite) is True


@pytest.mark.parametrize("droite", ["06 12 34 56 79", "07 12 34 56 78", "", "inconnu"])
def test_telephones_differents(droite):
    assert booking.same_phone("06 12 34 56 78", droite) is False


def test_limiteur_d_annulation(client):
    """10 requêtes par minute et par IP, vérification et annulation confondues."""
    codes = []
    for index in range(11):
        response = client.post(
            "/api/annulation/verification",
            json={"reference": "TB-ZZZZ", "telephone": f"06 99 00 00 {index:02d}"},
        )
        codes.append(response.status_code)
        if response.status_code == 429:
            assert response.headers["retry-after"].isdigit()
    assert codes[:10] == [404] * 10
    assert codes[10] == 429