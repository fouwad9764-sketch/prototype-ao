"""Reprend les données de l'ancienne appli Streamlit.

    ANCIENNE_DATABASE_URL=postgres://… ANCIENNE_CLE_CHIFFREMENT=… python manage.py reprendre_ancienne_base --essai
    (puis sans --essai pour enregistrer vraiment)

L'ancienne base est seulement lue. Relancer la commande ne crée pas de doublon.
"""

import os

from django.core.management.base import BaseCommand, CommandError

from noyau.reprise import RepriseErreur, reprendre


class Command(BaseCommand):
    help = "Reprend clients, coffre, dossiers, suivi, pièces et veille de l'ancienne appli."

    def add_arguments(self, parser):
        parser.add_argument("--essai", action="store_true", help="Montre le bilan sans rien enregistrer.")

    def handle(self, *args, essai=False, **options):
        try:
            bilan = reprendre(os.getenv("ANCIENNE_DATABASE_URL", ""), os.getenv("ANCIENNE_CLE_CHIFFREMENT", ""),
                              essai=essai)
        except RepriseErreur as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("ESSAI — rien n'a été enregistré." if essai else "Reprise terminée.")
        for ligne in bilan.lignes():
            self.stdout.write(f"  {ligne}")
