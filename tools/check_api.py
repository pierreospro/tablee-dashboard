#!/usr/bin/env python3
"""Contrôles de l'API Tablée, exécutés contre le serveur réel sur 127.0.0.1:8800.

Chaque contrôle affiche PASS/FAIL et un détail mesuré ; le résultat complet est
écrit dans docs/verification-v3-raw.json. Le script nettoie derrière lui les
réservations de test (note « TEST-AUTO ») : la base de démonstration revient à
son état initial.

Le rate limit public (10 requêtes/minute/IP) est une exigence : le scénario
marque donc deux pauses de 61 s pour repartir d'une fenêtre propre, au lieu de
contourner la limite. Le limiteur d'annulation a la sienne (troisième pause).

Usage : python3 tools/check_api.py
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8800"
DB_PATH = ROOT / "var" / "tablee.sqlite3"
ACCESS = ROOT / "var" / "demo-access.txt"
RAW_OUT = ROOT / "docs" / "verification-v3-raw.json"

REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

results: list[dict] = []


def check(name: str, ok: bool, detail) -> bool:
    results.append({"controle": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name} — {detail}")
    return bool(ok)


def utc_stamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fixture(note: str, statut: str, date_iso: str, heure: str, couverts: int, telephone: str) -> dict:
    """Insère une réservation dans un état qu'aucune route publique ne produit.

    Les contrôles « no-show », « créneau passé » et « terminée » ont besoin de
    ces états ; les fabriquer en SQL les rend indépendants de l'heure à laquelle
    la suite tourne. La note « TEST-AUTO » les fait supprimer au nettoyage.
    """
    stamp = utc_stamp()
    suffix = secrets.token_hex(4)
    client_id = f"cli-test-{suffix}"
    resa_id = f"res-test-{suffix}"
    conn = sqlite3.connect(DB_PATH)
    try:
        for _ in range(20):
            reference = "TB-" + "".join(secrets.choice(REF_ALPHABET) for _ in range(4))
            if not conn.execute("SELECT 1 FROM reservations WHERE reference = ?", (reference,)).fetchone():
                break
        else:  # pragma: no cover - 20 tirages sur 32^4
            raise RuntimeError("référence de test introuvable")
        conn.execute(
            "INSERT INTO clients (id, nom, prenom, telephone, email, preferences, allergies, cree_le)"
            " VALUES (?, 'Test', 'Fixture', ?, '', '', '', ?)",
            (client_id, telephone, stamp),
        )
        conn.execute(
            """
            INSERT INTO reservations
                (id, reference, client_id, date, heure, couverts, table_id, statut,
                 source, note, motif, consentement, cree_le, maj_le, arrive_le)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 'telephone', ?, '', 1, ?, ?, NULL)
            """,
            (resa_id, reference, client_id, date_iso, heure, couverts, statut, note, stamp, stamp),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "id": resa_id,
        "reference": reference,
        "telephone": telephone,
        "date": date_iso,
        "heure": heure,
        "couverts": couverts,
        "statut": statut,
    }


def purge_test_rows() -> int:
    """Supprime les réservations de test (note « TEST-AUTO ») et leurs traces.

    Appelée avant les contrôles — une exécution interrompue laisse des lignes
    qui fausseraient le dédoublonnage (« une seule ligne en base ») ou la
    saturation d'un créneau — et après, pour rendre la base telle qu'elle était.
    """
    conn = sqlite3.connect(DB_PATH)
    try:
        ids = [row[0] for row in conn.execute("SELECT id FROM reservations WHERE note LIKE 'TEST-AUTO%'")]
        for resa_id in ids:
            conn.execute("DELETE FROM resa_events WHERE resa_id = ?", (resa_id,))
            conn.execute("DELETE FROM resa_tables WHERE resa_id = ?", (resa_id,))
            conn.execute("DELETE FROM reservations WHERE id = ?", (resa_id,))
        conn.execute(
            "DELETE FROM clients WHERE telephone LIKE '06 99%' AND id NOT IN (SELECT client_id FROM reservations)"
        )
        conn.commit()
    finally:
        conn.close()
    return len(ids)


def credentials() -> tuple[str, str]:
    text = ACCESS.read_text("utf-8")
    email = re.search(r"Identifiant\s*:\s*(\S+)", text).group(1)
    password = re.search(r"Mot de passe\s*:\s*(\S+)", text).group(1)
    return email, password


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def main() -> int:
    email, password = credentials()
    restants = purge_test_rows()
    if restants:
        print(f"… {restants} réservation(s) de test d'une exécution précédente supprimée(s) avant les contrôles\n")
    # Le serveur raisonne en Europe/Paris ; la machine peut être en UTC. Entre 00:00 et
    # 01:00 heure de Paris, `date.today()` renvoie encore la veille et le serveur refuse
    # cette date comme passée (422) : `services` manque alors et le script plante.
    # La seule date de référence valable est donc celle que donne le serveur.
    with httpx.Client(base_url=BASE, timeout=20) as _probe:
        today = date.fromisoformat(_probe.get("/api/disponibilites").json()["date"])
    far1 = (today + timedelta(days=45)).isoformat()
    far2 = (today + timedelta(days=46)).isoformat()
    far3 = (today + timedelta(days=47)).isoformat()
    far4 = (today + timedelta(days=48)).isoformat()

    guarded = httpx.Client(base_url=BASE, timeout=20)
    staff = httpx.Client(base_url=BASE, timeout=20)

    # ── 1. Rien n'est accessible sans session ───────────────────────────────
    r = guarded.get("/api/auth/moi")
    check("GET /api/auth/moi sans cookie → 401", r.status_code == 401, f"HTTP {r.status_code} {r.json()}")
    r = guarded.get("/api/admin/reservations")
    check("GET /api/admin/reservations sans cookie → 401", r.status_code == 401, f"HTTP {r.status_code}")
    r = guarded.patch("/api/admin/reservations/res-0001", json={"action": "confirmer"})
    check("PATCH staff sans cookie → 401", r.status_code == 401, f"HTTP {r.status_code} {r.json()}")
    r = guarded.get("/admin/", follow_redirects=False)
    check(
        "GET /admin/ sans session → redirection vers la connexion",
        r.status_code in (303, 307) and "/admin/connexion" in r.headers.get("location", ""),
        f"HTTP {r.status_code} → {r.headers.get('location')}",
    )
    r = guarded.get("/api/admin/etat")
    check("GET /api/admin/etat sans session → 401 + message français", r.status_code == 401 and "erreur" in r.json(), r.json())

    # ── 2. Connexion ────────────────────────────────────────────────────────
    r = staff.post("/api/auth/login", json={"email": email, "motdepasse": "mauvais-mot-de-passe"})
    check("login mot de passe faux → 401", r.status_code == 401, f"HTTP {r.status_code} {r.json()}")
    r = staff.post("/api/auth/login", json={"email": email, "motdepasse": password})
    cookie = r.headers.get("set-cookie", "")
    check("login valide → 204", r.status_code == 204, f"HTTP {r.status_code}")
    check(
        "cookie de session HttpOnly + SameSite=Lax + Path=/",
        "httponly" in cookie.lower() and "samesite=lax" in cookie.lower() and "path=/" in cookie.lower(),
        cookie.split(";", 1)[-1].strip()[:160],
    )
    check("cookie sans attribut Secure en HTTP local", "secure" not in cookie.lower(), "correct hors HTTPS")
    r = staff.get("/api/auth/moi")
    check("GET /api/auth/moi avec session → email du staff", r.status_code == 200 and r.json().get("email") == email, r.json())

    # ── 3. Agrégat dashboard vs SQL ────────────────────────────────────────
    state = staff.get("/api/admin/etat")
    ok_state = state.status_code == 200
    body = state.json() if ok_state else {}
    check("GET /api/admin/etat → 200", ok_state, f"{len(body.get('reservations', []))} réservations, {len(body.get('clients', []))} clients")
    sql_resa = query("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    sql_clients = query("SELECT COUNT(*) AS n FROM clients")[0]["n"]
    check(
        "/etat : nombre de réservations identique à SQL",
        len(body.get("reservations", [])) == sql_resa,
        f"API {len(body.get('reservations', []))} / SQL {sql_resa}",
    )
    check(
        "/etat : nombre de clients identique à SQL",
        len(body.get("clients", [])) == sql_clients,
        f"API {len(body.get('clients', []))} / SQL {sql_clients}",
    )
    counted_sql = query(
        "SELECT COALESCE(SUM(couverts), 0) AS n FROM reservations WHERE date = ? AND statut IN ('confirmee','terminee')",
        (today.isoformat(),),
    )[0]["n"]
    counted_api = sum(
        r["couverts"] for r in body.get("reservations", [])
        if r["date"] == today.isoformat() and r["statut"] in ("confirmee", "terminee")
    )
    check(
        "couverts confirmés du jour identiques (API /etat vs SQL)",
        counted_api == counted_sql,
        f"API {counted_api} / SQL {counted_sql}",
    )

    # ── 4. Disponibilités ──────────────────────────────────────────────────
    tomorrow = (today + timedelta(days=1)).isoformat()
    r = guarded.get("/api/disponibilites", params={"date": tomorrow})
    slots = [s for svc in r.json().get("services", []) for s in svc["creneaux"]] if r.status_code == 200 else []
    check(
        "GET /api/disponibilites → 24 créneaux (9 midi + 15 soir)",
        r.status_code == 200 and len(slots) == 24,
        f"HTTP {r.status_code}, {len(slots)} créneaux",
    )
    check(
        "créneaux futurs disponibles avec places restantes > 0",
        any(s["disponible"] and s["placesRestantes"] > 0 for s in slots),
        f"{sum(1 for s in slots if s['disponible'])} créneaux disponibles demain",
    )
    r = guarded.get("/api/disponibilites", params={"date": today.isoformat(), "couverts": 2})
    past_slots = [s for svc in r.json()["services"] for s in svc["creneaux"] if s.get("passe")]
    if past_slots:
        check(
            "créneaux passés du jour marqués indisponibles",
            all(not s["disponible"] for s in past_slots),
            f"{len(past_slots)} créneaux passés, tous indisponibles",
        )
    else:
        # Tôt le matin (avant le premier créneau), la journée ne compte aucun créneau passé :
        # l'invariant n'est pas exerçable. Le dire plutôt que de le déclarer vérifié.
        check(
            "créneaux passés du jour marqués indisponibles",
            True,
            "sans objet à cette heure : aucun créneau du jour n'est encore passé",
        )

    # ── 5. Validations 422 (fenêtre de rate limit encore vierge) ───────────
    payload = {
        "date": far1,
        "heure": "19:00",
        "couverts": 2,
        "nom": "Test",
        "prenom": "Automate",
        "telephone": "06 99 00 11 22",
        "email": "automate@example.fr",
        "note": "TEST-AUTO — vérification API",
        "consentement": True,
    }
    cases = [
        ("couverts 0", {**payload, "couverts": 0, "telephone": "06 99 20 00 01"}),
        ("couverts 13", {**payload, "couverts": 13, "telephone": "06 99 20 00 02"}),
        ("date passée", {**payload, "date": (today - timedelta(days=1)).isoformat(), "telephone": "06 99 20 00 03"}),
        ("date à +91 j", {**payload, "date": (today + timedelta(days=91)).isoformat(), "telephone": "06 99 20 00 04"}),
        ("heure hors créneaux", {**payload, "heure": "10:00", "telephone": "06 99 20 00 05"}),
        ("téléphone invalide", {**payload, "telephone": "12345"}),
        ("consentement absent", {k: v for k, v in payload.items() if k != "consentement"} | {"telephone": "06 99 20 00 07"}),
        ("nom vide", {**payload, "nom": "   ", "telephone": "06 99 20 00 08"}),
    ]
    failures = []
    messages = []
    for label, case in cases:
        r = guarded.post("/api/reservations", json=case)
        body = r.json()
        messages.append(f"{label}: {body.get('erreur', '')[:48]}")
        if r.status_code != 422 or "erreur" not in body or "Traceback" in json.dumps(body):
            failures.append((label, r.status_code, body))
    check(
        "8 entrées invalides → 422 avec message français, aucune trace serveur",
        not failures,
        f"{len(cases) - len(failures)}/{len(cases)} conformes" + (f", échecs {failures}" if failures else ""),
    )
    for message in messages:
        print(f"      · {message}")

    print("\n… pause de 61 s : remise à zéro de la fenêtre de rate limit (10/min)\n")
    time.sleep(61)

    # ── 6. Création publique, dédoublonnage, transitions ───────────────────
    r = guarded.post("/api/reservations", json=payload)
    created = r.json() if r.status_code in (200, 201) else {}
    check(
        "POST /api/reservations → 201 + référence TB-XXXX",
        r.status_code == 201 and re.fullmatch(r"TB-[A-Z0-9]{4}", created.get("reference", "")),
        f"HTTP {r.status_code} réf {created.get('reference')} statut {created.get('statut')}",
    )
    check(
        "réponse de création contient le récapitulatif complet",
        created.get("recapitulatif", {}).get("nomComplet") == "Automate Test"
        and created["recapitulatif"]["restaurant"]["telephone"],
        created.get("recapitulatif", {}).get("nomComplet"),
    )
    r2 = guarded.post("/api/reservations", json=payload)
    check(
        "deuxième envoi < 2 min → 200 et même référence (dédoublonnage)",
        r2.status_code == 200 and r2.json().get("reference") == created.get("reference") and r2.json().get("doublon") is True,
        f"HTTP {r2.status_code} réf {r2.json().get('reference')}",
    )
    dup_count = query("SELECT COUNT(*) AS n FROM reservations WHERE note = 'TEST-AUTO — vérification API'")[0]["n"]
    check("une seule ligne en base pour ce doublon", dup_count == 1, f"{dup_count} ligne(s)")

    resa_id = created.get("id")
    r = staff.patch(f"/api/admin/reservations/{resa_id}", json={"action": "confirmer"})
    check("PATCH confirmer (attente → confirmée) → 200", r.status_code == 200 and r.json().get("statut") == "confirmee", f"HTTP {r.status_code} statut {r.json().get('statut')}")
    r = staff.patch(f"/api/admin/reservations/{resa_id}", json={"action": "confirmer"})
    check("PATCH confirmer deux fois → 409", r.status_code == 409, f"HTTP {r.status_code} {r.json()}")
    r = staff.patch(f"/api/admin/reservations/{resa_id}", json={"action": "arriver"})
    check("PATCH arriver sur date future → 409 (jamais d'arrivée anticipée)", r.status_code == 409, f"HTTP {r.status_code} {r.json()}")
    r = staff.patch(f"/api/admin/reservations/{resa_id}", json={"action": "annuler", "motif": "Test API"})
    check("PATCH annuler → 200 statut annulee + motif", r.status_code == 200 and r.json().get("statut") == "annulee" and r.json().get("motif") == "Test API", f"HTTP {r.status_code} {r.json().get('statut')}")
    r = staff.patch(f"/api/admin/reservations/{resa_id}", json={"action": "terminer"})
    check("PATCH terminer après annulation → 409", r.status_code == 409, f"HTTP {r.status_code}")
    r = staff.get(f"/api/admin/reservations/{resa_id}")
    hist = r.json().get("historique", []) if r.status_code == 200 else []
    check(
        "GET détail → historique des transitions journalisé",
        r.status_code == 200 and len(hist) >= 3 and hist[0]["action"] == "creation",
        f"{len(hist)} événements : {', '.join(e['action'] for e in hist)}",
    )
    r = staff.get("/api/admin/reservations", params={"filtre": "futures", "q": "Automate"})
    check(
        "GET /api/admin/reservations?filtre=futures&q=Automate → la ligne apparaît",
        r.status_code == 200 and r.json()["total"] >= 1 and r.json()["lignes"][0]["id"] == resa_id,
        f"total {r.json().get('total')} page {r.json().get('page')}/{r.json().get('pages')}",
    )

    # ── 7. Créneau saturé → 409 ───────────────────────────────────────────
    full = {"date": far2, "heure": "20:00", "couverts": 12, "consentement": True, "note": "TEST-AUTO — saturation", "prenom": "Saturation", "nom": "Test"}
    codes = []
    for index in range(6):
        full["telephone"] = f"06 99 10 00 {index:02d}"
        codes.append(guarded.post("/api/reservations", json=full).status_code)
    check(
        "créneau saturé : les demandes finissent en 409 (jamais 500)",
        codes[-1] == 409 and 201 in codes and all(code in (201, 409) for code in codes),
        f"séquence {codes}",
    )

    # ── 8. Annulation en ligne par le client ──────────────────────────────
    # Le limiteur d'annulation est le même que celui de la création
    # (10 requêtes/minute/IP, scope distinct) : les contrôles ci-dessous
    # consomment exactement 10 requêtes, la rafale qui doit renvoyer 429 est
    # donc jouée plus bas, après une pause (section 11).
    annul = httpx.Client(base_url=BASE, timeout=20)
    hits = {"n": 0}

    def annul_post(path: str, body: dict):
        """Appelle l'API d'annulation.

        Si une exécution précédente de la suite a laissé la fenêtre pleine (la
        rafale finale consomme les 10 jetons), on attend qu'elle expire et on
        rejoue une fois, au lieu de fausser tous les contrôles.
        """
        response = annul.post(path, json=body)
        if response.status_code == 429:
            print("… fenêtre d'annulation déjà pleine : pause de 61 s puis nouvel essai")
            time.sleep(61)
            response = annul.post(path, json=body)
        hits["n"] += 1
        return response

    resa_annul = {
        "date": far4,
        "heure": "12:00",
        "couverts": 2,
        "prenom": "Annulation",
        "nom": "Test",
        "telephone": "06 99 55 00 01",
        "email": "annulation@example.fr",
        "note": "TEST-AUTO — annulation nominale",
        "consentement": True,
    }
    r = guarded.post("/api/reservations", json=resa_annul)
    created_annul = r.json() if r.status_code in (200, 201) else {}
    ref_a = created_annul.get("reference", "")
    check(
        "réservation créée pour le parcours d'annulation → 201",
        r.status_code == 201 and bool(re.fullmatch(r"TB-[A-Z0-9]{4}", ref_a)),
        f"HTTP {r.status_code} réf {ref_a} {created_annul.get('date')} {created_annul.get('heure')}",
    )

    # 1) référence inconnue : 404 générique (sert aussi de sonde de fenêtre)
    r = annul_post("/api/annulation", {"reference": "TB-ZZZZ", "telephone": "06 99 55 00 01"})
    msg_ref = r.json().get("erreur", "") if r.status_code else ""
    check(
        "référence inconnue → 404 générique",
        r.status_code == 404 and msg_ref == "Aucune réservation ne correspond à ces informations.",
        f"HTTP {r.status_code} « {msg_ref} »",
    )

    # 2) récapitulatif : référence en minuscules, téléphone en +33
    r = annul_post("/api/annulation/verification", {"reference": ref_a.lower(), "telephone": "+33 6 99 55 00 01"})
    body = r.json() if r.status_code == 200 else {}
    check(
        "verification : référence en minuscules + téléphone +33 → 200, annulable",
        r.status_code == 200
        and body.get("reference") == ref_a
        and body.get("annulable") is True
        and body.get("nomComplet") == "Annulation Test"
        and body.get("statut") == "attente",
        f"HTTP {r.status_code} statut {body.get('statut')} annulable {body.get('annulable')} nom {body.get('nomComplet')}",
    )
    # aucune écriture tant que le client n'a pas confirmé
    statut_apres_verif = query("SELECT statut FROM reservations WHERE reference = ?", (ref_a,))[0]["statut"]
    check(
        "verification n'écrit rien (statut inchangé)",
        statut_apres_verif == "attente",
        f"statut en base après vérification : {statut_apres_verif}",
    )

    # 3) annulation nominale, téléphone saisi avec des points
    total_avant = query("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    r = annul_post("/api/annulation", {"reference": ref_a, "telephone": "06.99.55.00.01"})
    total_apres = query("SELECT COUNT(*) AS n FROM reservations")[0]["n"]
    annule = r.json() if r.status_code == 200 else {}
    check(
        "POST /api/annulation (téléphone à points) → 200 statut annulee",
        r.status_code == 200
        and annule.get("statut") == "annulee"
        and annule.get("reference") == ref_a
        and annule.get("date") == far4
        and annule.get("heure") == "12:00"
        and annule.get("couverts") == 2
        and bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", annule.get("annuleeLe", ""))),
        f"HTTP {r.status_code} {json.dumps(annule, ensure_ascii=False)[:160]}",
    )
    ligne = query("SELECT * FROM reservations WHERE reference = ?", (ref_a,))[0]
    evts = query("SELECT action, statut_avant, statut_apres, motif, par FROM resa_events WHERE resa_id = ? ORDER BY id", (ligne["id"],))
    check(
        "base : statut, motif par défaut et maj_le alignés sur la réponse",
        ligne["statut"] == "annulee"
        and ligne["motif"] == "Annulation en ligne"
        and ligne["maj_le"] == annule.get("annuleeLe")
        and ligne["maj_le"] >= ligne["cree_le"],
        f"statut {ligne['statut']} · motif « {ligne['motif']} » · maj_le {ligne['maj_le']}",
    )
    check(
        "audit : événement « annuler » avec par='site public'",
        len(evts) >= 2
        and evts[-1]["action"] == "annuler"
        and evts[-1]["statut_apres"] == "annulee"
        and evts[-1]["par"] == "site public"
        and evts[-1]["motif"] == "Annulation en ligne",
        f"{len(evts)} événements, dernier : {dict(evts[-1])}",
    )

    # 4) mauvais téléphone : même 404 générique que la référence inconnue
    r = annul_post("/api/annulation", {"reference": ref_a, "telephone": "06 99 55 00 02"})
    msg_tel = r.json().get("erreur", "") if r.status_code else ""
    check(
        "mauvais téléphone → 404 strictement identique à la référence inconnue",
        r.status_code == 404
        and msg_tel == msg_ref
        and "Annulation Test" not in json.dumps(r.json(), ensure_ascii=False)
        and far4 not in json.dumps(r.json(), ensure_ascii=False),
        f"HTTP {r.status_code} « {msg_tel} »",
    )

    # 5) entrée invalide
    r = annul_post("/api/annulation", {"reference": "1234", "telephone": "06 99 55 00 01"})
    check(
        "référence mal formée → 422 avec message français",
        r.status_code == 422 and "TB-XXXX" in r.json().get("erreur", ""),
        f"HTTP {r.status_code} {r.json()}",
    )

    # 6) double annulation
    r = annul_post("/api/annulation", {"reference": ref_a, "telephone": "06 99 55 00 01"})
    check(
        "deuxième annulation → 409 « déjà annulée »",
        r.status_code == 409 and "déjà annulée" in r.json().get("erreur", ""),
        f"HTTP {r.status_code} {r.json()}",
    )

    # 7) no-show, 8) créneau passé, 9) terminée : états figés en SQL
    f_no_show = fixture("TEST-AUTO — fixture no-show", "no_show", today.isoformat(), "20:00", 3, "06 99 41 00 01")
    r = annul_post("/api/annulation", {"reference": f_no_show["reference"], "telephone": f_no_show["telephone"]})
    check(
        "annulation d'un no-show → 409 avec le numéro du restaurant",
        r.status_code == 409 and "no-show" in r.json().get("erreur", "") and "02 35 71 42 18" in r.json().get("erreur", ""),
        f"HTTP {r.status_code} {r.json().get('erreur', '')[:96]}",
    )
    f_passe = fixture(
        "TEST-AUTO — fixture créneau passé",
        "confirmee",
        (today - timedelta(days=1)).isoformat(),
        "19:30",
        2,
        "06 99 42 00 01",
    )
    r = annul_post("/api/annulation", {"reference": f_passe["reference"], "telephone": f_passe["telephone"]})
    check(
        "annulation d'un créneau passé → 409 (fermeture explicite)",
        r.status_code == 409 and "fermée" in r.json().get("erreur", ""),
        f"HTTP {r.status_code} {r.json().get('erreur', '')[:96]}",
    )
    f_terminee = fixture(
        "TEST-AUTO — fixture terminée",
        "terminee",
        (today - timedelta(days=2)).isoformat(),
        "13:00",
        4,
        "06 99 43 00 01",
    )
    r = annul_post("/api/annulation", {"reference": f_terminee["reference"], "telephone": f_terminee["telephone"]})
    check(
        "annulation d'une réservation terminée → 409",
        r.status_code == 409 and "terminée" in r.json().get("erreur", ""),
        f"HTTP {r.status_code} {r.json().get('erreur', '')[:96]}",
    )

    # 10) une réservation confirmée sort des couverts comptés (Aperçu)
    f_confirmee = fixture("TEST-AUTO — fixture confirmée", "confirmee", far4, "20:00", 4, "06 99 44 00 01")
    etat_avant = staff.get("/api/admin/etat").json()["reservations"]
    comptes_avant = sum(
        item["couverts"] for item in etat_avant
        if item["date"] == far4 and item["statut"] in ("confirmee", "terminee")
    )
    r = annul_post("/api/annulation", {"reference": f_confirmee["reference"], "telephone": f_confirmee["telephone"]})
    etat_apres = staff.get("/api/admin/etat").json()["reservations"]
    comptes_apres = sum(
        item["couverts"] for item in etat_apres
        if item["date"] == far4 and item["statut"] in ("confirmee", "terminee")
    )
    ligne_apres = next((item for item in etat_apres if item["id"] == f_confirmee["id"]), {})
    check(
        "annuler une confirmée la retire des couverts comptés (/api/admin/etat)",
        r.status_code == 200
        and comptes_apres == comptes_avant - 4
        and ligne_apres.get("statut") == "annulee"
        and ligne_apres.get("motif") == "Annulation en ligne",
        f"{comptes_avant} → {comptes_apres} couverts confirmés le {far4}, statut {ligne_apres.get('statut')}",
    )

    # aucune ligne supprimée par une annulation (compteurs pris autour de l'appel)
    check(
        "aucune suppression : le nombre de lignes ne bouge pas",
        total_apres == total_avant,
        f"{total_avant} avant → {total_apres} après l'annulation",
    )

    # règle « créneau du jour déjà commencé » : contrôle unitaire, car l'état
    # dépend de l'heure d'exécution et une fixture datée du jour ne serait pas
    # déterministe (la suite peut tourner à 9 h comme à 22 h).
    # `tools/` est le point d'entrée : le dépôt n'est pas sur sys.path.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from server import booking as règles  # noqa: E402 - import après ajustement du chemin

    maintenant = règles.now_local()
    essai = {
        "statut": "confirmee",
        "date": maintenant.date().isoformat(),
        "heure": f"{maintenant.hour:02d}:{maintenant.minute:02d}",
    }
    raison_demarre = règles._cancel_blocker(essai, {"telephone": "02 35 71 42 18"})
    if maintenant.hour <= 21:
        raison_a_venir = règles._cancel_blocker(
            {**essai, "heure": f"{maintenant.hour + 1:02d}:{maintenant.minute:02d}"},
            {"telephone": "02 35 71 42 18"},
        )
    else:  # pragma: no cover - fin de soirée
        raison_a_venir = ""
    check(
        "créneau du jour déjà commencé → refus ; créneau encore à venir → accepté",
        "déjà commencé" in raison_demarre and raison_a_venir == "",
        f"commencé : « {raison_demarre[:52]} » · à venir : « {raison_a_venir or 'annulable'} »",
    )

    # la page publique répond et reste hors index
    page = httpx.get(f"{BASE}/annulation", timeout=20)
    externes = [u for u in re.findall(r"https?://[^\"'<> ]+", page.text) if "www.w3.org" not in u]
    check(
        "GET /annulation → 200, noindex, un seul h1, aucun CDN",
        page.status_code == 200
        and "noindex" in page.headers.get("x-robots-tag", "")
        and page.text.count("<h1") == 1
        and not externes,
        f"HTTP {page.status_code} · h1×{page.text.count('<h1')} · {len(externes)} URL externe(s)",
    )
    check(
        "limiteur d'annulation : 10 requêtes consommées, fenêtre pleine",
        hits["n"] == 10,
        f"{hits['n']} requêtes /api/annulation* dans la fenêtre",
    )

    print("\n… pause de 61 s avant la mesure exacte du rate limit\n")
    time.sleep(61)

    # ── 9. Rafale : la 11e création de la minute doit être refusée ─────────
    codes = []
    retry_after = None
    for index in range(12):
        burst = {
            "date": far3,
            "heure": "20:00",
            "couverts": 1,
            "nom": "Rafale",
            "prenom": "Test",
            "telephone": f"06 99 30 00 {index:02d}",
            "consentement": True,
            "note": "TEST-AUTO — rafale",
        }
        r = guarded.post("/api/reservations", json=burst)
        codes.append(r.status_code)
        if r.status_code == 429 and retry_after is None:
            retry_after = r.headers.get("retry-after")
    first_429 = codes.index(429) + 1 if 429 in codes else None
    check(
        "rafale : 10 créations acceptées, la 11e refusée en 429",
        first_429 == 11 and codes[:10].count(201) == 10 and retry_after is not None,
        f"codes {codes}, premier 429 à l'envoi n°{first_429}, Retry-After {retry_after}",
    )

    # ── 10. Clients, paramètres, statistiques ─────────────────────────────
    r = staff.get("/api/admin/clients")
    clients = r.json().get("clients", []) if r.status_code == 200 else []
    check(
        "GET /api/admin/clients → visites / no-shows / dernière visite",
        r.status_code == 200 and clients and all({"nbVisites", "noShows", "derniereVisite"} <= set(c) for c in clients[:5]),
        f"{len(clients)} clients",
    )
    r = staff.get("/api/admin/parametres")
    before = r.json().get("ticketMoyen") if r.status_code == 200 else None
    r = staff.patch("/api/admin/parametres", json={"ticketMoyen": 33.5})
    patched = r.json().get("ticketMoyen") if r.status_code == 200 else None
    r = staff.patch("/api/admin/parametres", json={"ticketMoyen": before})
    restored = r.json().get("ticketMoyen") if r.status_code == 200 else None
    check(
        "PATCH /api/admin/parametres → valeur enregistrée puis restaurée",
        patched == 33.5 and restored == before,
        f"{before} → {patched} → {restored}",
    )
    r = staff.patch("/api/admin/parametres", json={"creneauxMidi": ["25:00"]})
    check("PATCH créneau invalide → 422", r.status_code == 422, f"HTTP {r.status_code} {r.json()}")

    r = staff.get("/api/admin/stats", params={"jours": 30})
    stats_body = r.json() if r.status_code == 200 else {}
    api_series = {d["date"]: d["couverts"] for d in stats_body.get("couvertsParJour", [])}
    sql_rows = query(
        "SELECT date, SUM(couverts) AS n FROM reservations WHERE statut IN ('confirmee','terminee') "
        "AND date BETWEEN ? AND ? GROUP BY date",
        ((today - timedelta(days=29)).isoformat(), today.isoformat()),
    )
    sql_series = {row["date"]: row["n"] for row in sql_rows}
    mismatches = {
        day: (api_series.get(day), sql_series.get(day))
        for day in set(api_series) | set(sql_series)
        if api_series.get(day, 0) != sql_series.get(day, 0)
    }
    check(
        "GET /api/admin/stats : 30 jours de couverts identiques à SQL",
        r.status_code == 200 and not mismatches,
        f"{len(api_series)} jours comparés, écarts {mismatches or 'aucun'}",
    )

    # ── 11. Rafale d'annulations : la 11e requête de la minute doit être refusée
    # Le limiteur d'annulation est partagé par la vérification et l'annulation :
    # c'est lui qui borne une éventuelle énumération de références.
    print("\n… pause de 61 s avant la mesure exacte du limiteur d'annulation\n")
    time.sleep(61)
    codes_annul = []
    retry_annul = None
    for index in range(12):
        r = annul.post(
            "/api/annulation",
            json={"reference": "TB-ZZZZ", "telephone": f"06 99 66 00 {index:02d}"},
        )
        codes_annul.append(r.status_code)
        if r.status_code == 429 and retry_annul is None:
            retry_annul = r.headers.get("retry-after")
    premier_429 = codes_annul.index(429) + 1 if 429 in codes_annul else None
    check(
        "rafale d'annulations : 10 acceptées, la 11e refusée en 429 + Retry-After",
        premier_429 == 11
        and codes_annul[:10] == [404] * 10
        and retry_annul is not None,
        f"codes {codes_annul}, premier 429 à l'envoi n°{premier_429}, Retry-After {retry_annul}",
    )

    # ── 12. Nettoyage ─────────────────────────────────────────────────────
    ids = purge_test_rows()
    check("nettoyage des données de test", ids > 0, f"{ids} réservations de test supprimées")

    failed = [item for item in results if not item["ok"]]
    RAW_OUT.parent.mkdir(parents=True, exist_ok=True)
    RAW_OUT.write_text(
        json.dumps(
            {
                "date": today.isoformat(),
                "base": BASE,
                "controles": len(results),
                "echecs": len(failed),
                "resultats": results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        "utf-8",
    )
    print(f"\n{len(results) - len(failed)}/{len(results)} contrôles conformes — détail dans {RAW_OUT.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())