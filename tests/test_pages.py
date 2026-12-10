"""Pages, fichiers statiques et contrat HTTP de base.

Ces tests vérifient ce que voit un visiteur ou une sonde de supervision :
statut, type de contenu, en-têtes de sécurité, et le fait qu'aucun fichier
sensible (`var/`) ne soit servi.
"""

from __future__ import annotations

import re

import pytest


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_healthz_head_pour_les_sondes(client):
    """Une sonde de supervision interroge souvent en HEAD : 405 serait lu comme une panne."""
    response = client.head("/healthz")
    assert response.status_code == 200
    assert response.content == b""


def test_page_publique(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Réserver une table" in response.text
    # La page publique appelle bien l'API same-origin, sans CDN.
    assert "/public/resa.js" in response.text
    assert "http://" not in response.text.replace("http://www.w3.org", "")


def test_page_publique_head(client):
    assert client.head("/").status_code == 200


def test_robots_txt_est_servi(client):
    """Le fichier existe pour GitHub Pages ; le serveur doit aussi le servir."""
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "Disallow: /admin/" in response.text
    assert client.head("/robots.txt").status_code == 200


def test_page_annulation_noindex(client):
    response = client.get("/annulation")
    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.text.count("<h1") == 1


def test_page_connexion(client):
    response = client.get("/admin/connexion")
    assert response.status_code == 200
    assert "Connexion" in response.text


def test_admin_sans_session_redirige(client):
    response = client.get("/admin/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/connexion")


def test_admin_avec_session_sert_le_dashboard(staff):
    response = staff.get("/admin/")
    assert response.status_code == 200
    # Le shell réécrit les chemins en absolu et force le mode connecté.
    assert 'data-api="live"' in response.text
    assert 'href="/css/app.css"' in response.text
    assert 'src="/js/app.js"' in response.text


def test_espace_restaurant_redirige_vers_la_connexion(client):
    response = client.get("/espace-restaurant", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/connexion"


@pytest.mark.parametrize(
    "path, media",
    [
        ("/css/app.css", "text/css"),
        ("/js/app.js", "text/javascript"),
        ("/js/store.js", "text/javascript"),
        ("/data/seed.json", "application/json"),
        ("/public/resa.css", "text/css"),
        ("/public/resa.js", "text/javascript"),
        ("/public/annulation.js", "text/javascript"),
    ],
)
def test_fichiers_statiques(client, path, media):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(media)


@pytest.mark.parametrize(
    "path",
    [
        "/var/secret.key",
        "/var/tablee.sqlite3",
        "/var/demo-access.txt",
        "/css/../var/secret.key",
        "/public/../var/tablee.sqlite3",
        "/server/app.py",
        "/server/db.py",
        "/.git/config",
    ],
)
def test_aucun_fichier_interne_servi(client, path):
    """`var/` contient le secret de session et le mot de passe : jamais exposé."""
    response = client.get(path)
    assert response.status_code == 404, f"{path} a répondu {response.status_code}"


def test_api_inconnue_repond_json(client):
    response = client.get("/api/inexistant")
    assert response.status_code == 404
    assert response.json() == {"erreur": "Ressource inconnue."}


def test_methode_non_autorisee_repond_json(client):
    """Aucune route DELETE n'existe : l'API doit le dire en JSON, pas en HTML."""
    response = client.request("DELETE", "/api/admin/reservations/res-001")
    assert response.status_code == 405
    assert response.json() == {"erreur": "Méthode non autorisée sur cette route."}


def test_page_inconnue_repond_texte(client):
    response = client.get("/inexistant")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/plain")


def test_entetes_de_securite(client):
    response = client.get("/")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self'" in csp


def test_api_non_mise_en_cache(client):
    """Les disponibilités changent à chaque réservation : jamais de cache.

    (/api/restaurant est volontairement cacheable 60 s : c'est une
    configuration quasi statique, testée séparément juste après.)
    """
    response = client.get("/api/disponibilites")
    assert response.headers["cache-control"] == "no-store"


def test_configuration_publique_cacheable(client):
    response = client.get("/api/restaurant")
    assert response.headers["cache-control"] == "public, max-age=60"


def test_pages_publiques_sans_ressource_externe(client):
    """Aucun CDN, aucune police distante : la page reste utilisable hors ligne."""
    for path in ("/", "/annulation"):
        text = client.get(path).text
        externes = [url for url in re.findall(r"https?://[^\"'<> ]+", text) if "www.w3.org" not in url]
        assert not externes, f"{path} référence {externes}"
