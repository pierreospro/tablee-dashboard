"""Qualité du jeu de démonstration (`server/seed_db.py`).

Le jeu de données est la vitrine : une date incohérente (réservation créée
« dans le futur », client deux fois au même créneau) se voit immédiatement dans
le panneau de détail. Ces tests figent les invariants du générateur.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from server import booking
from server.seed_db import Builder

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = json.loads((ROOT / "data" / "seed.json").read_text("utf-8"))
TZ = ZoneInfo("Europe/Paris")


def build(now: datetime) -> Builder:
    builder = Builder(TEMPLATE, now)
    builder.build_clients()
    builder.build_reservations()
    return builder


@pytest.fixture(scope="module")
def jeu() -> Builder:
    """Jeu construit à 01:15, l'heure où le bug « créée le » apparaissait."""
    return build(datetime(2026, 12, 10, 1, 15, tzinfo=TZ))


def test_aucune_reservation_creee_dans_le_futur(jeu):
    """Régression : « Créée le 11/12 à 16:10 » pour une résa consultée le 10 à 01:15."""
    maintenant = jeu.now.isoformat().replace("+00:00", "Z")
    fautives = [
        resa for resa in jeu.reservations
        if datetime.fromisoformat(resa["cree_le"].replace("Z", "+00:00")) > jeu.now
    ]
    assert not fautives, f"{len(fautives)} réservations créées après maintenant (ex. {fautives[0]['cree_le'] if fautives else ''})"
    assert maintenant  # garde l'intention explicite du test


def test_statuts_et_tables_coherents(jeu):
    for resa in jeu.reservations:
        assert resa["statut"] in booking.STATUTS
        if resa["statut"] in ("attente", "confirmee", "terminee"):
            assert resa["tables"], f"{resa['id']} occupe une table mais n'en a aucune"
            assert resa["table_id"] == "+".join(sorted(resa["tables"]))
        else:
            # Une annulée ou un no-show ne bloque aucune table.
            assert resa["tables"] == []


def test_references_uniques_et_lisibles(jeu):
    references = [resa["reference"] for resa in jeu.reservations]
    assert len(references) == len(set(references))
    assert all(ref.startswith("TB-") and len(ref) == 7 for ref in references)


def test_pas_de_client_deux_fois_au_meme_creneau(jeu):
    """Le dédoublonnage de l'API refuse ce cas : la démo ne doit pas le montrer."""
    vus = {}
    for resa in jeu.reservations:
        if resa["statut"] not in ("attente", "confirmee", "terminee"):
            continue
        cle = (resa["date"], resa["heure"], resa["client_id"])
        assert cle not in vus, f"client {resa['client_id']} deux fois le {resa['date']} à {resa['heure']}"
        vus[cle] = resa["id"]


def test_generation_deterministe_pour_une_date(jeu):
    """Deux générations le même jour décrivent la même salle (hors références)."""
    autre = build(datetime(2026, 12, 10, 1, 15, tzinfo=TZ))
    assert len(autre.reservations) == len(jeu.reservations)
    signature = lambda b: [(r["date"], r["heure"], r["couverts"], r["statut"], r["client_id"]) for r in b.reservations]
    assert signature(autre) == signature(jeu)
    assert [(c["nom"], c["prenom"], c["telephone"]) for c in autre.clients] == [
        (c["nom"], c["prenom"], c["telephone"]) for c in jeu.clients
    ]


def test_la_journee_montre_au_moins_une_demande_a_confirmer(jeu):
    aujourdhui = jeu.now.date().isoformat()
    assert any(r["date"] == aujourdhui and r["statut"] == "attente" for r in jeu.reservations)


def test_couverts_du_jour_sous_la_capacite(jeu):
    """La démo ne doit pas afficher 130 % de remplissage un jour ordinaire."""
    aujourdhui = jeu.now.date().isoformat()
    couverts = sum(
        r["couverts"] for r in jeu.reservations
        if r["date"] == aujourdhui and r["statut"] in ("confirmee", "terminee")
    )
    capacite = int(jeu.restaurant["capaciteMidi"]) + int(jeu.restaurant["capaciteSoir"])
    assert couverts <= capacite, f"{couverts} couverts pour {capacite} places"


def test_horizon_de_generation(jeu):
    """60 jours passés, aujourd'hui, 30 jours à venir."""
    aujourdhui = jeu.now.date()
    dates = {datetime.fromisoformat(r["date"]).date() for r in jeu.reservations}
    assert aujourdhui - timedelta(days=60) <= min(dates)
    assert max(dates) <= aujourdhui + timedelta(days=30)
    assert aujourdhui in dates