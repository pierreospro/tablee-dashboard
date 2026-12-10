"""Authentification : mot de passe, cookie de session, portée des routes staff.

Invariants vérifiés :

• aucune route `/api/admin/*` ni `/api/auth/moi` ne répond sans session ;
• le cookie est HttpOnly + SameSite=Lax + Path=/, et `Secure` seulement en HTTPS ;
• une session signée invalide, expirée ou dont le compte a été supprimé est refusée ;
• un échec de connexion ne révèle pas si l'email existe (même code, même message).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from server import auth

from conftest import TEST_PASSWORD, TEST_STAFF_EMAIL


def test_connexion_valide(client):
    response = client.post("/api/auth/login", json={"email": TEST_STAFF_EMAIL, "motdepasse": TEST_PASSWORD})
    assert response.status_code == 204
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    # En HTTP local, le drapeau Secure empêcherait le cookie d'être renvoyé.
    assert "secure" not in cookie


def test_connexion_email_insensible_a_la_casse(client):
    response = client.post("/api/auth/login", json={"email": TEST_STAFF_EMAIL.upper(), "motdepasse": TEST_PASSWORD})
    assert response.status_code == 204


def test_moi_avec_session(staff):
    response = staff.get("/api/auth/moi")
    assert response.status_code == 200
    assert response.json() == {"email": TEST_STAFF_EMAIL, "nom": "Direction — test"}


@pytest.mark.parametrize(
    "body",
    [
        {"email": TEST_STAFF_EMAIL, "motdepasse": "mauvais"},
        {"email": "inconnu@test.local", "motdepasse": TEST_PASSWORD},
        {"email": "", "motdepasse": ""},
        {},
    ],
)
def test_echec_connexion_generique(client, body):
    """Même code et même message pour un email inconnu et un mot de passe faux."""
    response = client.post("/api/auth/login", json=body)
    assert response.status_code == 401
    assert response.json() == {"erreur": "Identifiants incorrects."}
    assert "set-cookie" not in response.headers


def test_deconnexion_efface_le_cookie(staff):
    response = staff.post("/api/auth/logout")
    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()
    assert staff.get("/api/auth/moi").status_code == 401


@pytest.mark.parametrize(
    "path, method",
    [
        ("/api/auth/moi", "GET"),
        ("/api/admin/etat", "GET"),
        ("/api/admin/reservations", "GET"),
        ("/api/admin/reservations/res-001", "GET"),
        ("/api/admin/clients", "GET"),
        ("/api/admin/stats", "GET"),
        ("/api/admin/parametres", "GET"),
        ("/api/admin/reservations/res-001", "PATCH"),
        ("/api/admin/clients/cli-001", "PATCH"),
        ("/api/admin/parametres", "PATCH"),
    ],
)
def test_routes_staff_exigent_une_session(client, path, method):
    response = client.request(method, path, json={"action": "confirmer"} if method == "PATCH" else None)
    assert response.status_code == 401
    assert response.json()["erreur"].startswith("Session requise")


def test_session_alteree_refusee(staff):
    """Modifier un caractère de la signature doit invalider la session."""
    token = staff.cookies.get(auth.COOKIE_NAME)
    assert token
    parts = token.split(".")
    altered = ".".join(parts[:-1] + ["A" + parts[-1][1:] if parts[-1][0] != "A" else "B" + parts[-1][1:]])
    staff.cookies.set(auth.COOKIE_NAME, altered)
    assert staff.get("/api/auth/moi").status_code == 401


def test_session_expiree_refusee(client):
    expired = auth.make_session(TEST_STAFF_EMAIL, ttl=-60)
    client.cookies.set(auth.COOKIE_NAME, expired)
    assert client.get("/api/auth/moi").status_code == 401


def test_session_d_un_compte_supprime_refusee(staff, sql):
    """Le compte est revérifié en base à chaque requête : le supprimer ferme la session."""
    sql("DELETE FROM staff")  # comptage : la base de test n'a qu'un compte
    assert staff.get("/api/auth/moi").status_code == 401


def test_cookie_non_signe_refuse(client):
    client.cookies.set(auth.COOKIE_NAME, "abc.def.ghi")
    assert client.get("/api/auth/moi").status_code == 401


def test_limiteur_de_connexion(client):
    """8 tentatives par minute et par IP : la 9e est refusée avec Retry-After."""
    codes = []
    for index in range(9):
        response = client.post(
            "/api/auth/login", json={"email": TEST_STAFF_EMAIL, "motdepasse": f"faux-{index}"}
        )
        codes.append(response.status_code)
        if response.status_code == 429:
            assert response.headers["retry-after"].isdigit()
    assert codes[:8] == [401] * 8, codes
    assert codes[8] == 429, codes


def test_hachage_et_verification_de_mot_de_passe():
    hashed = auth.hash_password("un-mot-de-passe-solide", iterations=1000)
    assert hashed.startswith("pbkdf2_sha256$1000$")
    assert auth.verify_password(hashed, "un-mot-de-passe-solide") is True
    assert auth.verify_password(hashed, "autre-chose") is False
    # Un format inattendu vaut échec, jamais exception.
    assert auth.verify_password("n'importe-quoi", "peu-importe") is False
    assert auth.verify_password("pbkdf2_sha256$1000$%%%$###", "x") is False


def test_mot_de_passe_trop_court_refuse():
    with pytest.raises(ValueError):
        auth.hash_password("court")


def test_verification_factice_ne_reussit_jamais():
    """Le chemin « email inconnu » calcule quand même un PBKDF2 et renvoie False."""
    assert auth.verify_dummy("n'importe-quoi") is False
