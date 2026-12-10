"""Lectures du dashboard : état, filtres, clients, statistiques, paramètres.

Ces tests comparent l'API à la base SQL quand c'est possible : un indicateur
« recalculé côté serveur » doit toujours retomber sur les lignes réellement
stockées. Les règles de comptage sont celles du README : couverts confirmés =
`confirmee` + `terminee`, jamais `attente`, `annulee` ou `no_show`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from server import booking


def iso(offset: int) -> str:
    return (booking.date_cls.fromisoformat(booking.today_iso()) + timedelta(days=offset)).isoformat()


# ── État complet ───────────────────────────────────────────────────────────


def test_etat_complet(staff, sql):
    response = staff.get("/api/admin/etat")
    assert response.status_code == 200
    body = response.json()
    assert len(body["reservations"]) == sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    assert len(body["clients"]) == sql("SELECT COUNT(*) AS n FROM clients")[0]["n"]
    assert len(body["tables"]) == sql("SELECT COUNT(*) AS n FROM tables")[0]["n"]
    assert body["meta"]["mode"] == "api"
    assert body["meta"]["anchorDate"] == booking.today_iso()
    assert body["meta"]["compteurs"] == {
        "reservations": len(body["reservations"]),
        "clients": len(body["clients"]),
        "tables": len(body["tables"]),
    }
    assert body["restaurant"][0]["nom"] == "La Belle Époque"


def test_couverts_confirmes_identiques_a_sql(staff, sql):
    body = staff.get("/api/admin/etat").json()
    api = sum(
        resa["couverts"] for resa in body["reservations"]
        if resa["date"] == booking.today_iso() and resa["statut"] in ("confirmee", "terminee")
    )
    attendu = sql(
        "SELECT COALESCE(SUM(couverts), 0) AS n FROM reservations"
        " WHERE date = ? AND statut IN ('confirmee','terminee')",
        (booking.today_iso(),),
    )[0]["n"]
    assert api == attendu


# ── Filtres et recherche ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "filtre, attendu",
    [
        ("aujourdhui", {f"res-00{i}" for i in (1, 2)}),
        ("futures", {"res-003", "res-004", "res-008"}),
        ("passees", {"res-005", "res-006", "res-007", "res-009", "res-010"}),
        ("toutes", {f"res-00{i}" for i in range(1, 10)} | {"res-010"}),
    ],
)
def test_filtres_de_periode(staff, filtre, attendu):
    body = staff.get("/api/admin/reservations", params={"filtre": filtre}).json()
    assert {ligne["id"] for ligne in body["lignes"]} == attendu
    assert body["total"] == len(attendu)


def test_filtre_par_statut(staff):
    body = staff.get("/api/admin/reservations", params={"statut": "attente"}).json()
    assert {ligne["id"] for ligne in body["lignes"]} == {"res-002", "res-004", "res-008"}


@pytest.mark.parametrize("filtre", ["inconnu", "", "FUTURES", "1"])
def test_filtre_invalide(staff, filtre):
    if filtre == "":
        # Une chaîne vide vaut « pas de filtre » : un formulaire remis à zéro
        # ne doit pas produire une erreur.
        assert staff.get("/api/admin/reservations", params={"filtre": filtre}).status_code == 200
        return
    response = staff.get("/api/admin/reservations", params={"filtre": filtre})
    assert response.status_code == 422
    assert "Filtre inconnu" in response.json()["erreur"]


def test_statut_invalide(staff):
    response = staff.get("/api/admin/reservations", params={"statut": "peut_etre"})
    assert response.status_code == 422
    assert response.json()["erreur"] == "Statut inconnu."


def test_recherche_par_nom_sans_accent(staff):
    body = staff.get("/api/admin/reservations", params={"q": "chloe"}).json()
    assert {ligne["id"] for ligne in body["lignes"]} == {"res-003", "res-006"}


def test_recherche_par_telephone(staff):
    body = staff.get("/api/admin/reservations", params={"q": "0622"}).json()
    assert {ligne["id"] for ligne in body["lignes"]} == {"res-002", "res-004"}


def test_recherche_sans_resultat(staff):
    body = staff.get("/api/admin/reservations", params={"q": "zzzz"}).json()
    assert body["lignes"] == [] and body["total"] == 0


def test_pagination(staff):
    body = staff.get("/api/admin/reservations", params={"page": 99}).json()
    assert body["page"] == 1  # page ramenée dans les bornes
    assert body["pages"] == 1
    assert body["taille"] == 40
    assert len(body["lignes"]) == 10


def test_pagination_non_numerique(staff):
    response = staff.get("/api/admin/reservations", params={"page": "abc"})
    assert response.status_code == 422
    assert "Requête illisible" in response.json()["erreur"]


def test_tri_des_reservations(staff):
    lignes = staff.get("/api/admin/reservations", params={"filtre": "toutes"}).json()["lignes"]
    dates = [ligne["date"] for ligne in lignes]
    assert dates == sorted(dates)


# ── Clients ────────────────────────────────────────────────────────────────


def test_liste_clients_et_agregats(staff):
    body = staff.get("/api/admin/clients").json()
    assert body["total"] == 5
    par_id = {client["id"]: client for client in body["clients"]}
    assert par_id["cli-001"]["nbVisites"] == 1  # res-005 terminée
    assert par_id["cli-003"]["noShows"] == 1  # res-006
    assert par_id["cli-004"]["nbVisites"] == 1  # res-009
    # res-001 (aujourd'hui, confirmée) compte comme dernière réservation
    # honorée : la vue Clients affiche la date du jour.
    assert par_id["cli-001"]["derniereVisite"] == iso(0)
    # Les fiches sans visite restent à zéro, sans None.
    assert par_id["cli-005"]["nbVisites"] == 0


def test_modification_client(staff, sql):
    response = staff.patch(
        "/api/admin/clients/cli-002",
        json={"preferences": "Près de la fenêtre", "allergies": "fruits à coque"},
    )
    assert response.status_code == 200
    assert response.json()["preferences"] == "Près de la fenêtre"
    assert response.json()["allergies"] == "fruits à coque"
    ligne = sql("SELECT preferences, allergies FROM clients WHERE id = 'cli-002'")[0]
    assert (ligne["preferences"], ligne["allergies"]) == ("Près de la fenêtre", "fruits à coque")


def test_modification_client_telephone_normalise(staff):
    response = staff.patch("/api/admin/clients/cli-002", json={"telephone": "+33 6 22 33 44 55"})
    assert response.status_code == 200
    assert response.json()["telephone"] == "06 22 33 44 55"


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"telephone": "12345"}, "téléphone français"),
        ({"email": "pas-un-email"}, "email invalide"),
    ],
)
def test_modification_client_invalide(staff, patch, message):
    response = staff.patch("/api/admin/clients/cli-002", json=patch)
    assert response.status_code == 422
    assert message in response.json()["erreur"]


def test_client_inconnu(staff):
    response = staff.patch("/api/admin/clients/cli-9999", json={"preferences": "x"})
    assert response.status_code == 404
    assert response.json() == {"erreur": "Client introuvable."}


# ── Statistiques ───────────────────────────────────────────────────────────


def test_statistiques_30_jours(staff, sql):
    body = staff.get("/api/admin/stats", params={"jours": 30}).json()
    assert body["jours"] == 30
    assert len(body["couvertsParJour"]) == 30
    assert body["au"] == booking.today_iso()
    assert body["du"] == iso(-29)

    api = {jour["date"]: jour["couverts"] for jour in body["couvertsParJour"]}
    attendu = {
        ligne["date"]: ligne["n"]
        for ligne in sql(
            "SELECT date, SUM(couverts) AS n FROM reservations"
            " WHERE statut IN ('confirmee','terminee') AND date BETWEEN ? AND ? GROUP BY date",
            (iso(-29), booking.today_iso()),
        )
    }
    for jour, couverts in api.items():
        assert couverts == attendu.get(jour, 0), jour
    assert body["totaux"]["couverts"] == sum(api.values())
    assert 0 <= body["noShow"]["taux"] <= 1
    assert body["noShow"]["total"] >= body["noShow"]["noShow"]
    assert set(body["semaine"]) == {"courante", "precedente", "variationPct"}
    assert sum(part["nb"] for part in body["sources"]["parts"]) == body["sources"]["total"]


@pytest.mark.parametrize("jours", [0, -1, 181, 1000])
def test_statistiques_periode_invalide(staff, jours):
    response = staff.get("/api/admin/stats", params={"jours": jours})
    assert response.status_code == 422
    assert "entre 1 et 180" in response.json()["erreur"]


# ── Paramètres ────────────────────────────────────────────────────────────


def test_parametres_get(staff):
    body = staff.get("/api/admin/parametres").json()
    assert body["nom"] == "La Belle Époque"
    assert body["ticketMoyen"] == 31.5
    assert body["creneauxSoir"] == ["19:00", "19:30", "20:00", "20:30"]


def test_parametres_patch_et_restauration(staff, sql):
    avant = staff.get("/api/admin/parametres").json()["ticketMoyen"]
    response = staff.patch("/api/admin/parametres", json={"ticketMoyen": 33.5})
    assert response.status_code == 200
    assert response.json()["ticketMoyen"] == 33.5
    assert sql("SELECT ticket_moyen FROM restaurant")[0]["ticket_moyen"] == 33.5

    restored = staff.patch("/api/admin/parametres", json={"ticketMoyen": avant})
    assert restored.json()["ticketMoyen"] == avant


def test_parametres_patch_partiel_ne_touche_que_le_champ(staff):
    avant = staff.get("/api/admin/parametres").json()
    apres = staff.patch("/api/admin/parametres", json={"ville": "Sotteville-lès-Rouen"}).json()
    assert apres["ville"] == "Sotteville-lès-Rouen"
    for champ in ("nom", "capaciteMidi", "creneauxMidi", "dureeServiceMin", "ticketMoyen"):
        assert apres[champ] == avant[champ]


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"capacite": 0}, "entre 1 et 300"),
        ({"capacite": 301}, "entre 1 et 300"),
        ({"capaciteMidi": "abc"}, "doit être un nombre"),
        ({"capacite": True}, "doit être un nombre"),
        ({"dureeServiceMin": 10}, "entre 30 et 240"),
        ({"ticketMoyen": 0}, "entre 1 et 500"),
        ({"nom": "   "}, "obligatoire"),
        ({"email": "nope"}, "email invalide"),
        ({"telephone": "123"}, "téléphone français"),
        ({"creneauxMidi": ["25:00"]}, "HH:MM"),
        ({"creneauxMidi": []}, "au moins un créneau"),
    ],
)
def test_parametres_invalides(staff, patch, message):
    response = staff.patch("/api/admin/parametres", json=patch)
    assert response.status_code == 422, response.text
    assert message in response.json()["erreur"]


def test_parametres_creneaux_tries_et_dedupliques(staff):
    response = staff.patch("/api/admin/parametres", json={"creneauxSoir": ["21:00", "19:00", "21:00", "20:00"]})
    assert response.status_code == 200
    assert response.json()["creneauxSoir"] == ["19:00", "20:00", "21:00"]


def test_parametres_champ_inconnu_ignore(staff):
    """Les modèles ignorent les champs inconnus : pas d'écriture arbitraire."""
    avant = staff.get("/api/admin/parametres").json()
    response = staff.patch("/api/admin/parametres", json={"inconnu": "x", "capacite": 50})
    assert response.status_code == 200
    assert response.json()["capacite"] == 50
    assert "inconnu" not in response.json()
    assert response.json()["nom"] == avant["nom"]


def test_parametres_sans_champ_ne_change_rien(staff):
    avant = staff.get("/api/admin/parametres").json()
    response = staff.patch("/api/admin/parametres", json={})
    assert response.status_code == 200
    assert response.json() == avant