"""Défenses transverses : rate limit, usurpation d'en-tête, injection, CSP.

Le rate limit public est la seule barrière contre un script qui créerait des
milliers de réservations. Il doit donc compter par **pair réel** et non par la
valeur d'un en-tête choisi par le client : `X-Forwarded-For` n'est honoré que
si la connexion vient d'un proxy déclaré (`TABLEE_TRUSTED_PROXIES`), et dans ce
cas seul le dernier maillon (ajouté par le proxy) est lu.
"""

from __future__ import annotations

import pytest


def _payload(index: int) -> dict:
    return {
        "date": "2027-03-01",
        "heure": "19:00",
        "couverts": 0,  # invalide : consomme un jeton sans écrire en base
        "nom": "Test",
        "prenom": "Limite",
        "telephone": f"06 90 00 00 {index:02d}",
        "consentement": True,
    }


def test_rate_limit_creation(client, app_module):
    codes = [client.post("/api/reservations", json=_payload(i)).status_code for i in range(11)]
    assert codes[:10] == [422] * 10, codes
    assert codes[10] == 429, codes


def test_x_forwarded_for_usurpe_ne_contourne_pas_le_limiteur(client, app_module):
    """Sans proxy déclaré, l'en-tête est ignoré : le compteur reste le même.

    Avant correction, chaque valeur différente créait un compteur neuf : la
    11e requête passait. Ici le pair est `testclient`, jamais dans la liste
    des proxys de confiance.
    """
    codes = [
        client.post("/api/reservations", json=_payload(i), headers={"X-Forwarded-For": f"198.51.100.{i}"}).status_code
        for i in range(11)
    ]
    assert codes[:10] == [422] * 10, codes
    assert codes[10] == 429, codes


def test_proxy_de_confiance_utilise_le_dernier_maillon(client, app_module, monkeypatch):
    """Derrière un proxy déclaré, c'est l'adresse ajoutée par le proxy qui compte.

    Un client qui préfixe `X-Forwarded-For` avec une fausse adresse ne doit pas
    obtenir un compteur neuf : le proxy ajoute la vraie adresse en fin de liste.
    """
    monkeypatch.setattr(app_module, "TRUSTED_PROXIES", {"testclient"})
    codes = []
    for index in range(11):
        # Le client prétend venir d'une IP différente à chaque fois ; le proxy
        # (simulé) ajoute « 203.0.113.7 » en dernier.
        headers = {"X-Forwarded-For": f"198.51.100.{index}, 203.0.113.7"}
        codes.append(client.post("/api/reservations", json=_payload(index), headers=headers).status_code)
    assert codes[10] == 429, codes


def test_deux_clients_derriere_le_proxy_ont_des_compteurs_distincts(client, app_module, monkeypatch):
    monkeypatch.setattr(app_module, "TRUSTED_PROXIES", {"testclient"})
    for index in range(10):
        client.post("/api/reservations", json=_payload(index), headers={"X-Forwarded-For": "203.0.113.7"})
    # Un autre client, derrière le même proxy, garde sa propre fenêtre.
    autre = client.post("/api/reservations", json=_payload(99), headers={"X-Forwarded-For": "203.0.113.8"})
    assert autre.status_code == 422


def test_is_https_ne_croit_pas_un_en_tete_client(client, app_module, monkeypatch):
    """Sans proxy de confiance, `X-Forwarded-Proto` ne rend pas la session Secure."""
    response = client.post(
        "/api/auth/login",
        json={"email": "direction@test.local", "motdepasse": "mot-de-passe-de-test"},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert response.status_code == 204
    assert "secure" not in response.headers["set-cookie"].lower()


def test_injection_sql_dans_la_recherche(staff, sql):
    """La recherche est paramétrée : une chaîne SQL reste une chaîne."""
    avant = sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    response = staff.get("/api/admin/reservations", params={"q": "'; DROP TABLE reservations; --"})
    assert response.status_code == 200
    assert response.json()["total"] == 0
    # La table est toujours là et son contenu est intact.
    assert sql("SELECT COUNT(*) AS n FROM reservations")[0]["n"] == avant


def test_recherche_tres_longue_ne_casse_pas(staff):
    response = staff.get("/api/admin/reservations", params={"q": "a" * 5000})
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_csp_interdit_les_scripts_en_ligne(client):
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]


def test_secret_de_session_jamais_servi(client):
    for path in ("/var/secret.key", "/var/demo-access.txt", "/var/tablee.sqlite3"):
        assert client.get(path).status_code == 404


def test_limiteur_remis_a_zero_entre_les_tests(app_module):
    """Garde-fou de la suite : un état de rate limit qui fuit rendrait les tests instables."""
    assert app_module._HITS == {}