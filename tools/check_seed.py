#!/usr/bin/env python3
"""Vérification indépendante du jeu de données Tablée.

Usage : python3 tools/check_seed.py docs/seed-generated.json

Contrôle la cohérence structurelle (références, doublons, dates, statuts,
conflits de table) puis recalcule les indicateurs affichés par l'interface.
Sortie : JSON lisible + code de sortie 1 si une vérification échoue.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta

STATUTS = {"confirmee", "attente", "annulee", "no_show", "terminee"}
SOURCES = {"en_ligne", "telephone", "sur_place"}
COMPTES = {"confirmee", "terminee"}


def parse_iso(value: str) -> date:
    return date.fromisoformat(value)


def main(path: str) -> int:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)

    checks = {}

    def check(name, ok, detail=""):
        checks[name] = {"ok": bool(ok), "detail": detail}

    resto = data["restaurant"][0]
    tables = data["tables"]
    clients = data["clients"]
    resas = data["reservations"]
    anchor = parse_iso(data["meta"]["anchorDate"])

    # — Structure
    check("collections", all(k in data for k in ("restaurant", "tables", "clients", "reservations")))
    check("tables_12", len(tables) == 12, f"{len(tables)} tables")
    places = sum(t["places"] for t in tables)
    check("places_48", places == 48, f"{places} places")
    check("capacite_coherente", resto["capacite"] == places, f"capacite={resto['capacite']} places={places}")
    check("clients_120_160", 120 <= len(clients) <= 160, f"{len(clients)} clients")

    # — Identifiants uniques
    ids = {
        "tables": [t["id"] for t in tables],
        "clients": [c["id"] for c in clients],
        "reservations": [r["id"] for r in resas],
    }
    for name, values in ids.items():
        dupes = [k for k, v in Counter(values).items() if v > 1]
        check(f"ids_uniques_{name}", not dupes, f"{len(dupes)} doublons")

    # — Références
    client_ids = set(ids["clients"])
    table_by_id = {t["id"]: t for t in tables}
    orphelins_clients = [r["id"] for r in resas if r["clientId"] not in client_ids]
    orphelins_tables = [r["id"] for r in resas if r["tableId"] and r["tableId"] not in table_by_id]
    check("refs_client_valides", not orphelins_clients, f"{len(orphelins_clients)} orphelins")
    check("refs_table_valides", not orphelins_tables, f"{len(orphelins_tables)} orphelins")

    # — Valeurs contrôlées
    bad_statut = [r["id"] for r in resas if r["statut"] not in STATUTS]
    bad_source = [r["id"] for r in resas if r["source"] not in SOURCES]
    bad_heure = [r["id"] for r in resas if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", r["heure"])]
    check("statuts_valides", not bad_statut, f"{len(bad_statut)} invalides")
    check("sources_valides", not bad_source, f"{len(bad_source)} invalides")
    check("heures_valides", not bad_heure, f"{len(bad_heure)} invalides")

    # — Dates relatives à la journée de référence
    dates = []
    bad_date = []
    for r in resas:
        try:
            dates.append(parse_iso(r["date"]))
        except ValueError:
            bad_date.append(r["id"])
    check("dates_valides", not bad_date, f"{len(bad_date)} invalides")
    mini, maxi = min(dates), max(dates)
    check("fenetre_60_30", mini >= anchor - timedelta(days=60) and maxi <= anchor + timedelta(days=30),
          f"{mini.isoformat()} → {maxi.isoformat()} (référence {anchor.isoformat()})")
    check("passees_et_futures", mini < anchor < maxi)
    check("jour_reference_present", any(d == anchor for d in dates))

    # — Capacité des tables
    trop_grandes = [
        r["id"] for r in resas
        if r["tableId"] and r["couverts"] > table_by_id[r["tableId"]]["places"]
    ]
    check("couverts_tiennent_dans_table", not trop_grandes, f"{len(trop_grandes)} dépassements")

    # — Pas deux réservations comptées sur la même table au même moment
    duree = int(resto["dureeServiceMin"])
    par_table = defaultdict(list)
    for r in resas:
        if r["tableId"] and r["statut"] in COMPTES:
            h, m = map(int, r["heure"].split(":"))
            par_table[(r["date"], r["tableId"])].append((h * 60 + m, h * 60 + m + duree, r["id"]))
    conflits = []
    for key, spans in par_table.items():
        spans.sort()
        for (s1, e1, i1), (s2, e2, i2) in zip(spans, spans[1:]):
            if s2 < e1:
                conflits.append((key, i1, i2))
    check("aucun_conflit_de_table", not conflits, f"{len(conflits)} conflits")

    # — Recomptage des indicateurs affichés
    today = anchor
    jour = [r for r in resas if parse_iso(r["date"]) == today]
    comptes = [r for r in jour if r["statut"] in COMPTES]
    midi = sum(r["couverts"] for r in comptes if r["heure"] < "15:00")
    soir = sum(r["couverts"] for r in comptes if r["heure"] >= "15:00")
    capacite = resto["capaciteMidi"] + resto["capaciteSoir"]
    total = midi + soir
    # Math.round JS : arrondi au plus proche, 0,5 vers le haut
    remplissage = int((total / capacite) * 100 + 0.5)
    terminees = [r for r in jour if r["statut"] == "terminee"]
    ca = round(sum(r["couverts"] for r in terminees) * resto["ticketMoyen"], 2)

    def couverts_entre(debut: date, fin: date) -> int:
        return sum(
            r["couverts"] for r in resas
            if debut <= parse_iso(r["date"]) <= fin and r["statut"] in COMPTES
        )

    j7 = couverts_entre(today - timedelta(days=7), today - timedelta(days=1))
    j7_prec = couverts_entre(today - timedelta(days=14), today - timedelta(days=8))

    dues = [r for r in resas if today - timedelta(days=60) <= parse_iso(r["date"]) <= today - timedelta(days=1)
            and r["statut"] != "annulee"]
    no_show = [r for r in dues if r["statut"] == "no_show"]
    taux_no_show = round(len(no_show) / len(dues) * 100, 1)

    f30 = [r for r in resas if today - timedelta(days=30) <= parse_iso(r["date"]) <= today - timedelta(days=1)]
    annulees = [r for r in f30 if r["statut"] == "annulee"]
    taux_annulation = round(len(annulees) / len(f30) * 100, 1)

    indicateurs = {
        "couverts_jour": total,
        "couverts_midi": midi,
        "couverts_soir": soir,
        "remplissage_pct": remplissage,
        "ca_estime": ca,
        "couverts_7j": j7,
        "couverts_7j_precedents": j7_prec,
        "taux_no_show_pct": taux_no_show,
        "taux_annulation_pct": taux_annulation,
        "reservations_total": len(resas),
        "reservations_jour": len(jour),
    }

    # — Rien de non compté dans les couverts : une annulée n'apparaît nulle part
    annulee_dans_jour = any(r["statut"] == "annulee" and r["date"] == today.isoformat() for r in resas)
    check("annulees_exclues_des_couverts",
          all(r["statut"] != "annulee" for r in comptes),
          f"annulée présente aujourd'hui : {annulee_dans_jour}")

    ok = all(c["ok"] for c in checks.values())
    print(json.dumps({"ok": ok, "checks": checks, "indicateurs": indicateurs}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "docs/seed-generated.json"))
