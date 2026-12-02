"""Remplit une base VIDE avec des données fictives, pour essayer l'appli. Refuse si des clients existent déjà."""

from datetime import date, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from clients.models import Client, DocumentCoffre
from marches import services
from marches.models import Avis, Dossier


class Command(BaseCommand):
    help = "Ajoute des données fictives dans une base vide (pour les essais seulement)."

    def handle(self, *args, **options):
        if Client.objects.exists():
            raise CommandError("La base contient déjà des clients : rien n'est ajouté.")
        j = date.today()
        btp = Client.objects.create(nom="BTP Exemple", forme="SAS", activite="Travaux publics, voirie",
                                    mots_cles="voirie, terrassement, réseaux", ca_n1=Decimal(1200000), ca_n2=Decimal(980000))
        verts = Client.objects.create(nom="Espaces Verts Exemple", activite="Entretien d'espaces verts",
                                      mots_cles="espaces verts, élagage", ca_n1=Decimal(1200000))
        prop = Client.objects.create(nom="Propreté Exemple", activite="Nettoyage", mots_cles="nettoyage, propreté",
                                     ca_n1=Decimal(800000))
        for c in (verts, prop):
            for t in ("Extrait Kbis", "Attestation de vigilance URSSAF", "Attestation de régularité fiscale",
                      "Attestation d'assurance RC professionnelle"):
                DocumentCoffre.objects.create(client=c, type=t, date_fin=j + timedelta(days=120))
        DocumentCoffre.objects.create(client=btp, type="Attestation de vigilance URSSAF", date_fin=j - timedelta(days=2))
        DocumentCoffre.objects.create(client=btp, type="Extrait Kbis", date_fin=j + timedelta(days=12))
        for titre, acheteur, jours, montant in [
                ("Entretien des espaces verts — accord-cadre 2027", "Commune A", 19, 180000),
                ("Travaux de voirie et réseaux — 3 lots", "Commune B", 8, None),
                ("Nettoyage des bâtiments communaux", "Établissement C", 30, 2400000)]:
            a = Avis.objects.create(titre=titre, acheteur=acheteur, source="BOAMP", date_limite=j + timedelta(days=jours),
                                    montant=Decimal(montant) if montant else None)
            a.rapprocher()
        d = Dossier.objects.create(nom="Nettoyage des écoles 2027", client=prop, acheteur="Commune A",
                                   date_limite=j + timedelta(days=4))
        services.changer_statut(d, "Go")
        Dossier.objects.create(nom="Fournitures de bureau", acheteur="Commune D", date_limite=j + timedelta(days=9))
        for nom, client, statut, il_y_a in [("Gardiennage des bâtiments", btp, "Déposé", 35),
                                            ("Entretien éclairage public", btp, "Gagné", 20),
                                            ("Élagage 2026", verts, "Perdu", 10)]:
            services.importer_dossier_depose(nom=nom, client=client, statut=statut, date_depot=j - timedelta(days=il_y_a))
        self.stdout.write("Données fictives ajoutées.")
