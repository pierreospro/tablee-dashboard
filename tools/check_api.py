#!/usr/bin/env python3
"""Contrôles de l'API Tablée, exécutés contre le serveur réel sur 127.0.0.1:8800.

Chaque contrôle affiche PASS/FAIL et un détail mesuré ; le résultat complet est
écrit dans docs/verification-v2-raw.json. Le script nettoie derrière lui les
réservations de test (note « TEST-AUTO ») : la base de démonstration revient à
son état initial.

Le rate limit public (10 créations/minute/IP) est une exigence : le scénario
marque donc deux pauses de 61 s pour repartir d'une fenêtre propre, au lieu de
contourner la limite.

Usage : python3 tools/check_api.py
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8800"
DB_PATH = ROOT / "var" / "tablee.sqlite3"
ACCESS = ROOT / "var" / "demo-access.txt"
RAW_OUT = ROOT / "docs" / "verification-v2-raw.json"

results: list[dict] = []


def check(name: str, ok: bool, detail) -> bool:
    results.append({"controle": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name} — {detail}")
    return bool(ok)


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
    # Le serveur raisonne en Europe/Paris ; la machine peut être en UTC. Entre 00:00 et
    # 01:00 heure de Paris, `date.today()` renvoie encore la veille et le serveur refuse
    # cette date comme passée (422) : `services` manque alors et le script plante.
    # La seule date de référence valable est donc celle que donne le serveur.
    with httpx.Client(base_url=BASE, timeout=20) as _probe:
        today = date.fromisoformat(_probe.get("/api/disponibilites").json()["date"])
    far1 = (today + timedelta(days=45)).isoformat()
    far2 = (today + timedelta(days=46)).isoformat()
    far3 = (today + timedelta(days=47)).isoformat()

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

    print("\n… pause de 61 s avant la mesure exacte du rate limit\n")
    time.sleep(61)

    # ── 8. Rafale : la 11e création de la minute doit être refusée ─────────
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

    # ── 9. Clients, paramètres, statistiques ──────────────────────────────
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

    # ── 10. Nettoyage ─────────────────────────────────────────────────────
    cleaned = query("SELECT id FROM reservations WHERE note LIKE 'TEST-AUTO%'")
    ids = [row["id"] for row in cleaned]
    conn = sqlite3.connect(DB_PATH)
    try:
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
    check("nettoyage des données de test", len(ids) > 0, f"{len(ids)} réservations de test supprimées")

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