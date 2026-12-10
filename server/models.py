"""Modèles d'entrée de l'API.

Volontairement permissifs sur les types : toutes les bornes et tous les
messages d'erreur en français sont produits dans `booking.py`, de façon à ce
qu'aucune réponse ne contienne une trace Pydantic ou une pile d'appels.
Ces modèles servent de garde-fou de forme (JSON objet, champs connus) et de
documentation du contrat.
"""

from __future__ import annotations

from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict


class ReservationIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    date: Optional[str] = None
    heure: Optional[str] = None
    # `Any` volontaire : avec `Union[int, str, float]`, Pydantic convertit
    # `true` en 1 (mode laxiste) et la validation métier ne voit plus le
    # booléen. Ici la valeur arrive telle quelle et `booking.validate_booking`
    # la refuse explicitement, avec un message en français.
    couverts: Optional[Any] = None
    nom: Optional[str] = None
    prenom: Optional[str] = None
    telephone: Optional[str] = None
    email: Optional[str] = None
    note: Optional[str] = None
    consentement: Optional[Union[bool, str, int]] = None


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    email: Optional[str] = None
    motdepasse: Optional[str] = None


class TransitionIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    action: Optional[str] = None
    motif: Optional[str] = None


class AnnulationIn(BaseModel):
    """Annulation par le client : le couple référence + téléphone fait foi."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    reference: Optional[str] = None
    telephone: Optional[str] = None
    motif: Optional[str] = None


class ParametresIn(BaseModel):
    """Patch partiel des réglages : tout champ absent reste inchangé."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    nom: Optional[str] = None
    ville: Optional[str] = None
    adresse: Optional[str] = None
    telephone: Optional[str] = None
    email: Optional[str] = None
    # Même raison que pour `couverts` : un booléen ne doit pas devenir 1.
    capacite: Optional[Any] = None
    capaciteMidi: Optional[Any] = None
    capaciteSoir: Optional[Any] = None
    ticketMoyen: Optional[Any] = None
    dureeServiceMin: Optional[Any] = None
    creneauxMidi: Optional[list[str]] = None
    creneauxSoir: Optional[list[str]] = None


class ClientIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    telephone: Optional[str] = None
    email: Optional[str] = None
    preferences: Optional[str] = None
    allergies: Optional[str] = None


def dump_models() -> dict[str, Any]:
    """Utilitaire de documentation (schémas JSON des entrées)."""
    return {
        "ReservationIn": ReservationIn.model_json_schema(),
        "LoginIn": LoginIn.model_json_schema(),
        "TransitionIn": TransitionIn.model_json_schema(),
        "AnnulationIn": AnnulationIn.model_json_schema(),
        "ParametresIn": ParametresIn.model_json_schema(),
        "ClientIn": ClientIn.model_json_schema(),
    }
