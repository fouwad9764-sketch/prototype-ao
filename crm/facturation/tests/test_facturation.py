"""Tests du pôle Facturation (clients et montants inventés)."""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from clients.models import Client, Prestation
from facturation import services
from facturation.models import Facture, ReglagesFacturation
from marches.models import Dossier
from noyau.outils_tests import membre
from rh import services as rh

MOIS = date(2026, 11, 1)


def reglages_complets():
    reg = ReglagesFacturation.actuels()
    reg.forme, reg.adresse, reg.siren, reg.rcs, reg.iban = "SAS", "1 rue Test, Mamoudzou", "123456789", "Mamoudzou", \
        "FR7600000000000000000000000"
    reg.penalites, reg.annee_compteur, reg.prochain_numero = "trois fois le taux légal", 2026, 12
    reg.save()
    return reg


class AFacturer(TestCase):
    def setUp(self):
        self.c = Client.objects.create(nom="Boulangerie Test", adresse="Rue A", contact="g@exemple.fr",
                                       siret="12345678900011")
        self.paie = Prestation.objects.create(client=self.c, code="P01", statut="Active", tarif=Decimal("150"))
        self.compta = Prestation.objects.create(client=self.c, code="P05", statut="Active", tarif=Decimal("200"))
        self.sans_tarif = Prestation.objects.create(client=Client.objects.create(nom="Garage"), code="P02",
                                                    statut="Active")

    def test_paie_attend_la_dsn(self):
        cands = {c["cle"]: c for c in services.candidats(MOIS)}
        mp = rh.preparer_mois(MOIS)[0]
        self.assertFalse(cands[f"mp-{mp.pk}"]["pret"])
        rh.cocher(mp, "dsn")
        cands = {c["cle"]: c for c in services.candidats(MOIS)}
        self.assertTrue(cands[f"mp-{mp.pk}"]["pret"])
        self.assertTrue(cands[f"p-{self.compta.pk}"]["pret"])
        garage = [c for c in cands.values() if c["client"].nom == "Garage"][0]
        self.assertEqual(garage["raison"], "tarif manquant")

    def test_debut_de_mois(self):
        reg = ReglagesFacturation.actuels()
        reg.moment_paie = reg.DEBUT_MOIS
        reg.save()
        self.assertTrue(all(c["pret"] for c in services.candidats(MOIS) if c["client"] == self.c))

    def test_brouillon_puis_validation_et_numero(self):
        reglages_complets()
        mp = rh.preparer_mois(MOIS)[0]
        rh.cocher(mp, "dsn")
        cles = [c["cle"] for c in services.candidats(MOIS) if c["pret"]]
        [f] = services.preparer_brouillons(MOIS, cles, {})
        self.assertEqual(f.total, Decimal("350.00"))
        self.assertEqual(services.candidats(MOIS)[0]["client"].nom, "Garage")  # plus rien à facturer pour la boulangerie
        f = services.valider(f, aujourd_hui=date(2026, 12, 9))
        self.assertEqual(f.numero, "FA-2026-0012")
        self.assertEqual(f.date_echeance, date(2027, 1, 8))
        self.assertEqual(ReglagesFacturation.actuels().prochain_numero, 13)
        mp.refresh_from_db()
        self.assertTrue(mp.fait("facture"))  # la case « Facturé » du RH se coche
        # Nouvelle année : la numérotation repart à 1
        f2 = Facture.objects.create(client=self.c)
        f2.lignes.create(designation="Conseil", prix_unitaire=Decimal("50"))
        self.assertEqual(services.valider(f2, aujourd_hui=date(2027, 1, 3)).numero, "FA-2027-0001")

    def test_validation_refusee_si_incomplet(self):
        f = Facture.objects.create(client=Client.objects.create(nom="Sans adresse"))
        f.lignes.create(designation="X", prix_unitaire=Decimal("0"))
        with self.assertRaises(ValueError) as e:
            services.valider(f)
        self.assertIn("Adresse du client manquante", str(e.exception))
        self.assertIn("Réglages", str(e.exception))
        f.refresh_from_db()
        self.assertEqual(f.numero, "")

    def test_avoir_rend_la_prestation_refacturable(self):
        reglages_complets()
        [f] = services.preparer_brouillons(MOIS, [f"p-{self.compta.pk}"], {})
        f = services.valider(f)
        self.assertNotIn(f"p-{self.compta.pk}", [c["cle"] for c in services.candidats(MOIS)])
        a = services.valider(services.creer_avoir(f))
        self.assertTrue(a.numero.startswith("AV-"))
        self.assertEqual(a.total, Decimal("-200.00"))
        self.assertIn(f"p-{self.compta.pk}", [c["cle"] for c in services.candidats(MOIS)])

    def test_dossier_depose_avec_montant_saisi(self):
        d = Dossier.objects.create(nom="Gymnase", client=self.c, statut="Déposé", date_depot=date(2026, 11, 20))
        [f] = services.preparer_brouillons(MOIS, [f"d-{d.pk}"], {f"d-{d.pk}": Decimal("900")})
        self.assertEqual(f.lignes.get().dossier, d)


class Relances(TestCase):
    def test_niveaux(self):
        c = Client.objects.create(nom="Client R", contact="Mme X · x@exemple.fr")
        f = Facture.objects.create(client=c, numero="FA-2026-0001", statut=Facture.VALIDEE,
                                   date_facture=date(2026, 10, 1), date_echeance=date(2026, 10, 31))
        f.lignes.create(designation="X", prix_unitaire=Decimal("100"))
        self.assertEqual(services.niveau_relance(f, date(2026, 11, 3)), 0)
        self.assertEqual(services.niveau_relance(f, date(2026, 11, 8)), 1)
        self.assertEqual(services.niveau_relance(f, date(2026, 12, 9)), 1)  # 1re relance pas encore faite
        f.nb_relances = 1
        self.assertEqual(services.niveau_relance(f, date(2026, 12, 9)), 2)
        m = services.mail_relance(f, aujourd_hui=date(2026, 12, 9))
        self.assertEqual(m["destinataire"], "x@exemple.fr")
        self.assertIn("100,00 €", m["corps"])


class Releve(TestCase):
    def test_mistral_propose_le_rapprochement(self):
        c = Client.objects.create(nom="Pressing Demo")
        f = Facture.objects.create(client=c, numero="FA-2026-0003", statut=Facture.ENVOYEE,
                                   date_echeance=date(2026, 12, 30))
        f.lignes.create(designation="X", prix_unitaire=Decimal("1250.50"))

        class Page:
            texte = "Relevé décembre 2026. 05/12/2026 VIR PRESSING DEMO FA-2026-0003 1 250,50 EUR. Solde 9 999,00"

        rep = '{"credits": [{"date": "2026-12-05", "montant": "1250.50", "libelle": "VIR PRESSING DEMO"},' \
              ' {"date": "2026-12-06", "montant": "777.00", "libelle": "invente"}]}'
        with mock.patch("marches.dce.lire_fichier", return_value=[Page()]), \
                mock.patch("noyau.ia.demander", return_value=rep):
            credits = services.lire_releve_bancaire("r.pdf", b"%PDF")
        self.assertEqual(len(credits), 1)  # le montant inventé est écarté
        [p] = services.rapprocher(credits)
        self.assertEqual(p["facture"], f)


class Ecrans(TestCase):
    def test_parcours_zaina(self):
        reglages_complets()
        c = Client.objects.create(nom="Client Écran", adresse="Rue B")
        Prestation.objects.create(client=c, code="P05", statut="Active", tarif=Decimal("80"))
        self.client.force_login(membre("zaina", poles=("facturation",), first_name="Zaina"))
        self.assertRedirects(self.client.get("/"), "/facturation/")
        self.assertEqual(self.client.get("/rh/").status_code, 403)
        r = self.client.get("/facturation/?mois=2026-11")
        self.assertContains(r, "Client Écran")
        cle = services.candidats(MOIS)[0]["cle"]
        self.client.post("/facturation/preparer/", {"mois": "2026-11", "cle": [cle]})
        f = Facture.objects.get()
        self.assertContains(self.client.get(f"/facturation/factures/{f.pk}/"), "Valider la facture")
        pdf = self.client.get(f"/facturation/factures/{f.pk}/pdf/")
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.client.post(f"/facturation/factures/{f.pk}/valider/")
        f.refresh_from_db()
        self.assertEqual(f.numero, "FA-2026-0012")
        self.assertEqual(self.client.get("/facturation/paiements/?filtre=toutes").status_code, 200)
        self.client.post(f"/facturation/factures/{f.pk}/payee/", {"le": "2026-12-09"})
        f.refresh_from_db()
        self.assertEqual(f.statut, Facture.PAYEE)
        csv = self.client.get("/facturation/export/?mois=2026-12")
        self.assertIn("FA-2026-0012", csv.content.decode("utf-8"))
        self.assertEqual(self.client.get("/facturation/reglages/").status_code, 200)
        self.assertEqual(self.client.get(f"/facturation/clients/{c.pk}/").status_code, 200)

    def test_releve_ecran(self):
        self.client.force_login(membre("zaina", poles=("facturation",)))
        with mock.patch("facturation.services.lire_releve_bancaire", return_value=[]):
            r = self.client.post("/facturation/paiements/releve/",
                                 {"fichier": SimpleUploadedFile("r.pdf", b"%PDF", content_type="application/pdf")})
        self.assertContains(r, "Aucun virement")
