"""Relève la boîte mail (lecture seule). Lancée toutes les 30 minutes par cron.json."""

from django.core.management.base import BaseCommand

from courrier.releve import ReleveErreur, configure, relever


class Command(BaseCommand):
    help = "Relève les nouveaux mails et garde ceux qui concernent les clients, dossiers et marchés."

    def handle(self, *args, **options):
        if not configure():
            self.stdout.write("Boîte mail non configurée : rien à faire.")
            return
        try:
            lus, gardes = relever()
        except ReleveErreur as exc:
            self.stderr.write(str(exc))
            return
        self.stdout.write(f"{lus} mail(s) lu(s), {gardes} gardé(s).")
