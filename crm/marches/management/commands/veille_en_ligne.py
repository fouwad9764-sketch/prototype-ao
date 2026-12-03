"""Consulte BOAMP et TED et enregistre les nouveaux avis. Lancée chaque matin par l'hébergeur (cron.json)."""

from django.core.management.base import BaseCommand

from marches.veille_import import actualiser_en_ligne


class Command(BaseCommand):
    help = "Consulte BOAMP et TED et enregistre les nouveaux avis."

    def handle(self, *args, **options):
        bilan, erreurs = actualiser_en_ligne()
        self.stdout.write(f"Veille en ligne : {bilan}.")
        for e in erreurs:
            self.stderr.write(e)
