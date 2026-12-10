"""API publique : configuration, disponibilités, création d'une réservation.

Invariants vérifiés :

• une demande valide crée une ligne `attente`, des liens `resa_tables` et un
  événement `creation` — le tout dans la même transaction ;
• toute entrée invalide renvoie 422 avec un message français, jamais une trace ;
• une demande réémise dans les deux minutes renvoie la même référence (200,
  `doublon: true`) au lieu de créer une seconde ligne ;
• quand le créneau est saturé, la réponse est 409 avec des créneaux voisins,
  jamais 500.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest

from server import booking

REF_RE = re.compile(r"TB-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}")


def iso(offset: int) -> str:
    return (booking.date_cls.fromisoformat(booking.today_iso()) + timedelta(days=offset)).isoformat()


# ── Configuration et disponibilités ─────────────────────────────────────────


def test_restaurant(client):
    body = client.get("/api/restaurant").json()
    assert body["nom"] == "La Belle Époque"
    assert body["ville"] == "Rouen"
    assert body["capaciteMidi"] == body["capaciteSoir"] == 48
    assert body["creneauxMidi"] == ["12:00", "12:30", "13:00"]
    assert body["creneauxSoir"] == ["19:00", "19:30", "20:00", "20:30"]
    # La journée de service est celle du restaurant, pas celle du visiteur.
    assert body["dateDuJour"] == booking.today_iso()
    assert body["fuseau"] == "Europe/Paris"


def test_disponibilites_structure(client):
    body = client.get("/api/disponibilites", params={"date": iso(1), "couverts": 2}).json()
    assert body["date"] == iso(1)
    assert body["couverts"] == 2
    assert [service["service"] for service in body["services"]] == ["midi", "soir"]
    assert [len(service["creneaux"]) for service in body["services"]] == [3, 4]
    for service in body["services"]:
        for slot in service["creneaux"]:
            assert set(slot) == {"heure", "placesRestantes", "disponible", "complet", "passe"}
            assert slot["placesRestantes"] <= service["capacite"]


def test_disponibilites_par_defaut_aujourdhui(client):
    body = client.get("/api/disponibilites").json()
    assert body["date"] == booking.today_iso()
    assert body["couverts"] == 2


def test_disponibilites_tiennent_compte_des_reservations(client):
    """Le créneau du soir à J+1 contient déjà 6 couverts confirmés (res-003)."""
    body = client.get("/api/disponibilites", params={"date": iso(1), "couverts": 2}).json()
    soir = next(service for service in body["services"] if service["service"] == "soir")
    slot_19 = next(slot for slot in soir["creneaux"] if slot["heure"] == "19:00")
    assert slot_19["placesRestantes"] == 48 - 6 - 2  # res-003 (19:00) + res-004 (20:00, chevauchement)


@pytest.mark.parametrize(
    "params, message",
    [
        ({"date": "2026-2-3"}, "format AAAA-MM-JJ"),
        ({"date": "hier"}, "format AAAA-MM-JJ"),
        ({"date": "2026-02-30"}, "n'existe pas"),
        ({"date": "2020-01-01"}, "déjà passée"),
        ({"date": iso(91)}, "90 jours"),
        ({"couverts": "abc"}, "nombre entier"),
        ({"couverts": "1.5"}, "nombre entier"),
        ({"couverts": "0"}, "entre 1 et 12"),
        ({"couverts": "13"}, "entre 1 et 12"),
        ({"couverts": "true"}, "nombre entier"),
    ],
)
def test_disponibilites_entrees_invalides(client, params, message):
    response = client.get("/api/disponibilites", params=params)
    assert response.status_code == 422
    assert message in response.json()["erreur"]
    assert "Traceback" not in response.text


def test_disponibilites_bornes_acceptees(client):
    """Les bornes 1 couvert et 90 jours à l'avance sont valides."""
    for params in ({"date": iso(90), "couverts": 1}, {"date": iso(0), "couverts": 12}):
        response = client.get("/api/disponibilites", params=params)
        assert response.status_code == 200, response.text


# ── Création nominale ───────────────────────────────────────────────────────


def test_creation_nominale(client, payload, sql):
    response = client.post("/api/reservations", json=payload)
    assert response.status_code == 201
    body = response.json()
    assert REF_RE.fullmatch(body["reference"])
    assert body["statut"] == "attente"
    assert body["date"] == payload["date"] and body["heure"] == payload["heure"]
    assert body["couverts"] == 2
    assert body["recapitulatif"]["nomComplet"] == "Automate Test"
    assert body["recapitulatif"]["restaurant"]["telephone"] == "02 35 71 42 18"
    assert body["restaurant"] == "La Belle Époque"
    assert body["recapitulatif"]["table"]  # une table (ou un assemblage) est attribuée

    ligne = sql("SELECT * FROM reservations WHERE id = ?", (body["id"],))[0]
    assert ligne["statut"] == "attente"
    assert ligne["consentement"] == 1
    assert ligne["source"] == "en_ligne"
    assert ligne["cree_le"] == ligne["maj_le"]
    liens = sql("SELECT table_id FROM resa_tables WHERE resa_id = ? ORDER BY table_id", (body["id"],))
    assert liens, "aucune table liée : la réservation saturerait à tort le créneau"
    assert [row["table_id"] for row in liens] == sorted(row["table_id"] for row in liens)
    evenements = sql("SELECT action, statut_apres, par FROM resa_events WHERE resa_id = ?", (body["id"],))
    assert len(evenements) == 1
    assert evenements[0]["action"] == "creation"
    assert evenements[0]["statut_apres"] == "attente"
    assert evenements[0]["par"] == "site public"


def test_telephone_normalise(client, payload, sql):
    response = client.post("/api/reservations", json={**payload, "telephone": "+33 6 99 00 11 22"})
    assert response.status_code == 201
    body = response.json()
    assert body["recapitulatif"]["telephone"] == "06 99 00 11 22"
    # La fiche client est enregistrée sous la forme canonique : le couple
    # référence + téléphone de l'annulation en ligne fonctionnera quelle que
    # soit la façon dont le client retape son numéro.
    stored = sql(
        "SELECT c.telephone FROM clients c JOIN reservations r ON r.client_id = c.id WHERE r.id = ?",
        (body["id"],),
    )[0]
    assert stored["telephone"] == "06 99 00 11 22"


def test_client_existant_reutilise(client, payload, sql):
    """Le téléphone est la clé de la fiche client : deux demandes, une seule fiche."""
    client.post("/api/reservations", json=payload)
    second = client.post(
        "/api/reservations",
        json={**payload, "date": iso(2), "heure": "19:30", "nom": "Test", "note": ""},
    )
    assert second.status_code == 201
    fiches = sql("SELECT id FROM clients WHERE telephone = '06 99 00 11 22'")
    assert len(fiches) == 1
    # La fiche garde ses préférences et complète seulement ce qui manque.
    assert second.json()["recapitulatif"]["prenom"] == "Automate"


def test_dedoublonnage_deux_minutes(client, payload, sql):
    first = client.post("/api/reservations", json=payload)
    second = client.post("/api/reservations", json=payload)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["reference"] == first.json()["reference"]
    assert second.json()["doublon"] is True
    lignes = sql(
        "SELECT r.id FROM reservations r JOIN clients c ON c.id = r.client_id WHERE c.telephone = ?",
        (payload["telephone"],),
    )
    assert len(lignes) == 1, "le second envoi a créé une ligne au lieu de renvoyer la première"


def test_doublon_ne_s_applique_pas_a_une_autre_heure(client, payload):
    first = client.post("/api/reservations", json=payload)
    second = client.post("/api/reservations", json={**payload, "heure": "19:30"})
    assert (first.status_code, second.status_code) == (201, 201)
    assert second.json()["reference"] != first.json()["reference"]


def test_creneau_du_jour_deja_passe_a_un_message_distinct(client, payload, monkeypatch, sql):
    """À 23:30, demander midi le jour même n'est pas « déjà pris » mais « passé »."""
    from datetime import datetime as dt

    fin_de_journee = dt.fromisoformat(f"{booking.today_iso()}T23:30:00").replace(tzinfo=booking.TZ)
    monkeypatch.setattr(booking, "now_local", lambda: fin_de_journee)
    avant = len(sql("SELECT id FROM reservations"))
    response = client.post(
        "/api/reservations", json={**payload, "date": booking.today_iso(), "heure": "12:00"}
    )
    assert response.status_code == 409
    assert "déjà passé" in response.json()["erreur"]
    assert len(sql("SELECT id FROM reservations")) == avant


def test_couverts_maximum_avec_assemblage_de_tables(client, payload):
    """12 couverts : aucune table ne fait 12 places, l'API rapproche des tables."""
    response = client.post("/api/reservations", json={**payload, "couverts": 12})
    assert response.status_code == 201, response.text
    table = response.json()["recapitulatif"]["table"]
    assert "+" in table, f"attendu un assemblage, reçu {table!r}"


# ── Entrées invalides : message français, code 422, aucune écriture ────────


@pytest.mark.parametrize(
    "override, message",
    [
        ({"couverts": 0}, "entre 1 et 12"),
        ({"couverts": 13}, "entre 1 et 12"),
        ({"couverts": 2.5}, "nombre entier"),
        ({"couverts": True}, "nombre entier"),
        ({"couverts": None}, "obligatoire"),
        ({"date": "2020-01-01"}, "déjà passée"),
        ({"date": iso(91)}, "90 jours"),
        ({"date": "2026-13-01"}, "n'existe pas"),
        ({"heure": "10:00"}, "créneau"),
        ({"heure": "25:00"}, "format HH:MM"),
        ({"heure": None}, "obligatoire"),
        ({"nom": "   "}, "obligatoire"),
        ({"nom": "x" * 61}, "60 caractères"),
        ({"prenom": ""}, "obligatoire"),
        ({"telephone": "12345"}, "téléphone français"),
        ({"telephone": "06 99 00 11"}, "téléphone français"),
        ({"email": "pas-un-email"}, "email invalide"),
        ({"email": "a@b."}, "email invalide"),
        ({"note": "n" * 501}, "500 caractères"),
    ],
)
def test_creation_entrees_invalides(client, payload, override, message, sql):
    avant = len(sql("SELECT id FROM reservations"))
    response = client.post("/api/reservations", json={**payload, **override})
    assert response.status_code == 422, response.text
    assert message.lower() in response.json()["erreur"].lower()
    assert "Traceback" not in response.text
    assert len(sql("SELECT id FROM reservations")) == avant, "une demande invalide a écrit en base"


@pytest.mark.parametrize("consent", [True, "on", "true", 1])
def test_consentement_accepte(client, payload, consent):
    response = client.post("/api/reservations", json={**payload, "consentement": consent})
    assert response.status_code == 201, response.text


@pytest.mark.parametrize("consent", [False, "false", 0, None])
def test_consentement_obligatoire(client, payload, consent, sql):
    avant = len(sql("SELECT id FROM reservations"))
    body = {**payload, "consentement": consent}
    response = client.post("/api/reservations", json=body)
    assert response.status_code == 422
    assert "consentement" in response.json()["erreur"]
    assert len(sql("SELECT id FROM reservations")) == avant


def test_corps_mal_forme(client):
    response = client.post("/api/reservations", content=b"{pas du json", headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert "Requête illisible" in response.json()["erreur"]
    # Pas d'index numérique dans le message (champ « 1 » impossible à corriger).
    assert "« 1 »" not in response.json()["erreur"]


def test_corps_non_objet(client):
    response = client.post("/api/reservations", json=["pas", "un", "objet"])
    assert response.status_code == 422
    assert response.json()["erreur"] == "Requête illisible : vérifiez les données envoyées."


# ── Saturation ─────────────────────────────────────────────────────────────


def test_creneau_sature_repond_409_avec_voisins(client, payload):
    """À J+1 19:00, res-003 occupe T6 : deux tablées de 6 tiennent encore, pas trois."""
    codes = []
    for index in range(9):
        response = client.post(
            "/api/reservations",
            json={**payload, "heure": "19:00", "couverts": 6, "telephone": f"06 77 00 00 {index:02d}"},
        )
        codes.append(response.status_code)
        if response.status_code == 409:
            body = response.json()
            assert "voisins" in body and isinstance(body["voisins"], list)
            assert "02 35 71 42 18" in body["erreur"]  # le numéro du restaurant est proposé
    assert 201 in codes and codes[-1] == 409, codes
    assert set(codes) <= {201, 409}


def test_saturation_des_tables_finit_toujours_en_409(client, payload):
    """Trois tables de 6 places seulement : au-delà, refus explicite, jamais 500."""
    codes = []
    for index in range(10):
        response = client.post(
            "/api/reservations",
            json={**payload, "heure": "19:30", "couverts": 6,
                  "telephone": f"06 78 00 00 {index:02d}", "date": iso(5)},
        )
        codes.append(response.status_code)
    assert set(codes) <= {201, 409}, codes
    assert codes[-1] == 409, codes
