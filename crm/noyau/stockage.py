"""Stockage des fichiers dans la base PostgreSQL, chiffrés avec CLE_CHIFFREMENT.

Gratuit (inclus dans la base Scalingo), en France, et sauvegardé avec la base.
Si un jour le volume devient trop gros, il suffit de définir les variables S3_… (voir settings.py).
"""

import base64

from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.urls import reverse
from django.utils.deconstruct import deconstructible

from .chiffrement import _fernet


def _chiffrer(octets: bytes) -> bytes:
    # Le jeton Fernet est en base64 : on le stocke décodé pour ne pas perdre 33 % de place.
    return base64.urlsafe_b64decode(_fernet().encrypt(octets))


def _dechiffrer(octets: bytes) -> bytes:
    return _fernet().decrypt(base64.urlsafe_b64encode(bytes(octets)))


@deconstructible
class StockageBase(Storage):
    def _modele(self):
        from .models import FichierStocke
        return FichierStocke

    def _save(self, name, content):
        if hasattr(content, "seek"):
            content.seek(0)
        octets = b"".join(content.chunks()) if hasattr(content, "chunks") else content.read()
        self._modele().objects.create(nom=name, contenu=_chiffrer(octets), taille=len(octets))
        return name

    def _open(self, name, mode="rb"):
        ligne = self._modele().objects.filter(nom=name).only("contenu").first()
        if ligne is None:
            raise FileNotFoundError(name)
        return ContentFile(_dechiffrer(ligne.contenu), name=name)

    def exists(self, name):
        return self._modele().objects.filter(nom=name).exists()

    def delete(self, name):
        self._modele().objects.filter(nom=name).delete()

    def size(self, name):
        ligne = self._modele().objects.filter(nom=name).values("taille").first()
        if ligne is None:
            raise FileNotFoundError(name)
        return ligne["taille"]

    def listdir(self, path):
        prefixe = f"{path.rstrip('/')}/" if path else ""
        dossiers, fichiers = set(), []
        for nom in self._modele().objects.filter(nom__startswith=prefixe).values_list("nom", flat=True):
            reste = nom[len(prefixe):]
            (dossiers.add(reste.split("/", 1)[0]) if "/" in reste else fichiers.append(reste))
        return sorted(dossiers), fichiers

    def url(self, name):
        return reverse("fichier", args=[name])
