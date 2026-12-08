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

    def test_plusieurs_qualifications_restent_toutes(self):
        for i in ("Qualibat 1311", "Qualifelec", ""):
            DocumentCoffre.objects.create(client=self.c, type="Certification / qualification", intitule=i)
        DocumentCoffre.objects.create(client=self.c, type="Certification / qualification", intitule="qualibat 1311 ",
                                      date_fin=AUJ + timedelta(days=300))  # renouvellement de la même
        quals = [d for d in self.c.documents_recents() if d.type == "Certification / qualification"]
        self.assertEqual(len(quals), 3)
        self.ajouter("Extrait Kbis", AUJ)
        self.ajouter("Extrait Kbis", AUJ + timedelta(days=60))
        self.assertEqual(len([d for d in self.c.documents_recents() if d.type == "Extrait Kbis"]), 1)

    def test_retirer_un_document(self):
        from noyau.outils_tests import membre
        d = DocumentCoffre.objects.create(client=self.c, type="Autre", intitule="Plaquette")
        self.client.force_login(membre("u"))
        self.assertContains(self.client.get(self.c.get_absolute_url()), "Autre · Plaquette")
        self.client.post(f"/clients/document/{d.pk}/retirer/")
        self.assertFalse(DocumentCoffre.objects.filter(pk=d.pk).exists())

    def test_date_de_fin_calculee(self):
        d = DocumentCoffre.objects.create(client=self.c, type="Extrait Kbis", date_document=AUJ)
        self.assertEqual(d.date_fin, AUJ + timedelta(days=90))

    def test_ca_de_reference_moyenne_des_ca_connus(self):
        self.assertEqual(self.c.ca_reference(), Decimal(1090000))
        self.assertIsNone(Client(nom="Vide").ca_reference())
