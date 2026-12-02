"""Champ de texte chiffré en base (Fernet / AES), avec la clé CLE_CHIFFREMENT.

Sans la clé, le contenu de ces champs est illisible, même pour l'hébergeur.
On ne chiffre que les textes sensibles (notes, coordonnées, journal) : les noms et les dates
restent en clair pour pouvoir trier et chercher.
"""

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models

PREFIXE = "fernet:"


def _fernet() -> Fernet:
    cle = settings.CLE_CHIFFREMENT
    if not cle:
        raise ImproperlyConfigured("La variable CLE_CHIFFREMENT doit être définie en production.")
    return Fernet(cle.encode() if isinstance(cle, str) else cle)


def chiffrer(texte: str) -> str:
    if not texte:
        return ""
    return PREFIXE + _fernet().encrypt(texte.encode("utf-8")).decode()


def dechiffrer(valeur: str) -> str:
    if not valeur:
        return ""
    if not valeur.startswith(PREFIXE):
        return valeur  # ancienne valeur en clair : lue telle quelle, chiffrée au prochain enregistrement
    try:
        return _fernet().decrypt(valeur[len(PREFIXE):].encode()).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Impossible de déchiffrer : la clé CLE_CHIFFREMENT ne correspond pas.") from exc


class TexteChiffre(models.TextField):
    """TextField dont le contenu est chiffré avant d'être écrit en base."""

    def from_db_value(self, value, expression, connection):
        return dechiffrer(value) if value is not None else value

    def to_python(self, value):
        if isinstance(value, str) and value.startswith(PREFIXE):
            return dechiffrer(value)
        return value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return chiffrer(value) if value else (value or "")
