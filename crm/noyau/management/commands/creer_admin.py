"""Crée (ou met à jour) le compte administrateur à partir des variables d'environnement.

    ADMIN_IDENTIFIANT=fouwad ADMIN_PASSWORD=... python manage.py creer_admin

Le mot de passe n'est jamais écrit dans le code : il vient de la variable ADMIN_PASSWORD
(la même que l'ancienne appli). Sans cette variable, la commande ne fait rien.
"""

import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand

from noyau.models import Pole


class Command(BaseCommand):
    help = "Crée le compte administrateur depuis ADMIN_IDENTIFIANT / ADMIN_PASSWORD."

    def handle(self, *args, **options):
        identifiant = os.getenv("ADMIN_IDENTIFIANT", "admin")
        mot_de_passe = os.getenv("ADMIN_PASSWORD", "")
        if not mot_de_passe:
            self.stdout.write("ADMIN_PASSWORD non défini : aucun compte créé.")
            return
        Utilisateur = get_user_model()
        user, cree = Utilisateur.objects.get_or_create(username=identifiant, defaults={
            "first_name": os.getenv("ADMIN_PRENOM", ""), "is_staff": True, "is_superuser": True})
        if cree or not user.has_usable_password():
            try:
                validate_password(mot_de_passe, user)
            except ValidationError as exc:
                # On ne bloque pas la mise en ligne : on prévient dans le journal du déploiement.
                self.stdout.write("Attention, mot de passe faible : " + " ".join(exc.messages)
                                  + " Change-le après ta première connexion.")
            user.set_password(mot_de_passe)
            user.save()
        user.poles.add(*Pole.objects.all())
        self.stdout.write(f"Compte « {identifiant} » {'créé' if cree else 'déjà présent (mot de passe inchangé)'}.")
