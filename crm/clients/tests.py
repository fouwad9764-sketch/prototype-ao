from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from clients.models import Client, DocumentCoffre

AUJ = date(2026, 12, 2)


class Coffre(TestCase):
    def setUp(self):
        self.c = Client.objects.create(nom="Propreté Exemple", ca_n1=Decimal(1200000), ca_n2=Decimal(980000))

    def ajouter(self, type_doc, fin):
        return DocumentCoffre.objects.create(client=self.c, type=type_doc, date_fin=fin)

    def test_statut_du_coffre(self):
        self.assertEqual(self.c.statut_coffre(AUJ), "À demander")
        self.ajouter("Extrait Kbis", AUJ + timedelta(days=60))
        self.assertEqual(self.c.statut_coffre(AUJ), "Partiel")
        for t in ("Attestation de vigilance URSSAF", "Attestation de régularité fiscale",
                  "Attestation d'assurance RC professionnelle"):
            self.ajouter(t, AUJ + timedelta(days=200))
        self.assertEqual(self.c.statut_coffre(AUJ), "Complet")

    def test_document_renouvele_efface_l_alerte(self):
        self.ajouter("Attestation de vigilance URSSAF", AUJ - timedelta(days=2))
        self.assertEqual(len(self.c.alertes_documents(AUJ)), 1)
        self.ajouter("Attestation de vigilance URSSAF", AUJ + timedelta(days=180))
        self.assertEqual(self.c.alertes_documents(AUJ), [])

    def test_date_de_fin_calculee(self):
        d = DocumentCoffre.objects.create(client=self.c, type="Extrait Kbis", date_document=AUJ)
        self.assertEqual(d.date_fin, AUJ + timedelta(days=90))

    def test_ca_de_reference_moyenne_des_ca_connus(self):
        self.assertEqual(self.c.ca_reference(), Decimal(1090000))
        self.assertIsNone(Client(nom="Vide").ca_reference())
