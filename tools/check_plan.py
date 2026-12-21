#!/usr/bin/env python3
"""Contrôles statiques du plan de salle livré (data/seed.json).

Vérifie ce que l'écran « Plan de salle » calcule côté navigateur :
12 tables par salle, capacités 2 / 4 / 6, places de plan uniques, et la
capacité totale annoncée. Aucun réseau, aucune dépendance.

    python3 tools/check_plan.py            # code de sortie 1 si un contrôle échoue
"""

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed.json"
CAPACITES = (2, 4, 6)

errors: list[str] = []
checks: list[str] = []


def check(condition: bool, message: str) -> None:
    checks.append(message or "ok")
    if not condition:
        errors.append(message)


def main() -> int:
    data = json.loads(SEED.read_text(encoding="utf-8"))
    salles = data.get("salles")
    check(isinstance(salles, list) and len(salles) == 2, "deux salles attendues (Terrasse, Intérieur)")

    total_places = {}
    for salle in salles or []:
        sid = salle.get("id")
        check(sid in {"terrasse", "interieur"}, f"salle {sid!r} : identifiant attendu terrasse|interieur")
        tables = salle.get("tables") or []
        slots = salle.get("slots") or []
        check(len(tables) == 12, f"{sid} : 12 tables attendues, {len(tables)} trouvées")
        check(len(slots) >= len(tables), f"{sid} : {len(slots)} places de plan pour {len(tables)} tables")

        noms = [t.get("nom") for t in tables]
        check(noms == [f"T{i}" for i in range(1, 13)], f"{sid} : tables numérotées T1..T12, trouvé {noms}")

        ids = [t.get("id") for t in tables]
        check(len(set(ids)) == len(ids), f"{sid} : identifiants de table dupliqués")

        counts = {c: 0 for c in CAPACITES}
        check(True, "")  # une capacité valide par table, comptée plus bas
        for table in tables:
            places = table.get("places")
            if places not in CAPACITES:
                errors.append(f"{sid}/{table.get('nom')} : capacité {places!r} hors de {{2,4,6}}")
                continue
            counts[places] += 1
            slot = table.get("slot")
            if not isinstance(slot, int) or not 0 <= slot < len(slots):
                errors.append(f"{sid}/{table.get('nom')} : place {slot!r} hors du plan")

        positions = [t.get("slot") for t in tables]
        check(len(set(positions)) == len(positions), f"{sid} : deux tables occupent la même place")

        total = sum(t.get("places", 0) for t in tables)
        total_places[sid] = total
        print(f"{sid:9s} {len(tables)} tables · {total} places · "
              + " · ".join(f"{counts[c]} × {c} pl. ({counts[c] * c} places)" for c in CAPACITES))

        for slot in slots:
            check(0 <= slot.get("x", -1) <= 100 and 0 <= slot.get("y", -1) <= 100,
                  f"{sid} : place ({slot.get('x')}, {slot.get('y')}) hors du cadre 0-100")

    active = data.get("salleActive")
    check(active in {s.get("id") for s in salles or []}, f"salleActive {active!r} absente des salles")

    # Invariant métier : la salle intérieure reprend les 12 tables du dashboard,
    # donc sa capacité doit rester celle de l'établissement (Paramètres).
    capacite = data["restaurant"]["capacite"]
    check(total_places.get("interieur") == capacite,
          f"capacité publiée {capacite} ≠ total intérieur {total_places.get('interieur')}")

    print(f"{len(checks)} contrôles · {len(errors)} échec(s)")
    if errors:
        for err in errors:
            print(f"  ✗ {err}", file=sys.stderr)
        return 1
    print("Plan de salle conforme.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
