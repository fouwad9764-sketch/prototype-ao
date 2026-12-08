"""Tests du pôle RH (noms et coordonnées inventés pour les tests)."""
import io
from datetime import date
from decimal import Decimal
from unittest import mock

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from clients.models import Client, Prestation
from noyau.outils_tests import membre
from rh import import_suivi, services
from rh.models import EvenementRH, MoisPaie, ReleveUrssaf, Salarie


def classeur_actualise():
    """Un classeur au format de la feuille « Suivi prestations actualisé »."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Suivi prestations actualisé"
    ws.append(["Suivi des clients"])
    ws.append([])
    ws.append([])
    ws.append(["Identifiant Cegid", "Nom du client", "Prestations", None, None, None, None, None,
               "Précision / autres prestations", "Type de mission", "Date de début", "Date de fin", "Périodicité",
               "Statut de la prestation", "Référent SOLA CONSEILS", "Tarif convenu (€)", "Facturation",
               "Dernière intervention", "Prochaine échéance", "Observations / actions", "N° Siret / Siren",
               "Activités", "Coordonnées", None])
    ws.append([None, None, "P01", "P02", "P03", "P04", "P05", "P06"])
    ws.append(["C001", "Boulangerie Test", "x", None, None, None, "x", None, "", "Mensuelle",
               date(2025, 1, 1), None, "Mensuelle", "Active", "M. DUPONT", 150, "À facturer", None, None,
               "Rien", "12345678900011", "Boulangerie", "0600000000", "test@exemple.fr"])
    ws.append(["C002", "Garage Essai", None, "x", None, None, None, None, "", "Bizarre", None, None, "Mensuelle",
               "Active", "Mme MARTIN", "200,50", "À facturer", None, None, "", "", "", "", ""])
    ws.append([None, "", None, None, None, None, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def classeur_ancien():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Suivi prestations"
    ws.append(["Titre"])
    ws.append([])
    ws.append([])
    ws.append(["Identifiant Cegid", "Nom du client", "Prestations", "Statut de la prestation",
               "Référent SOLA CONSEILS"])
    ws.append(["C009", "Pressing Demo", "P01 - Paie mensuelle", "Active", "M. DUPONT"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class ImportFichier(TestCase):
    def test_lecture_format_actualise(self):
        rows = import_suivi.lire(classeur_actualise())
        self.assertEqual(len(rows), 2)
        r = rows[0]
        self.assertEqual(r["nom"], "Boulangerie Test")
        self.assertEqual(r["codes"], ["P01", "P05"])
        self.assertEqual(r["siret"], "12345678900011")
        self.assertEqual(r["mail"], "test@exemple.fr")
        self.assertEqual(r["tarif"], Decimal("150.00"))
        self.assertEqual(rows[1]["tarif"], Decimal("200.50"))

    def test_lecture_ancien_format(self):
        rows = import_suivi.lire(classeur_ancien())
        self.assertEqual(rows[0]["codes"], ["P01"])

    def test_fichier_illisible(self):
        with self.assertRaises(import_suivi.ImportErreur):
            import_suivi.lire(b"pas un excel")

    def test_preparer_relie_et_proche(self):
        existant = Client.objects.create(nom="Boulangerie Test", siret="")
        Client.objects.create(nom="Garage Esai")
        plan = import_suivi.preparer(import_suivi.lire(classeur_actualise()))
        self.assertEqual(plan[0].action, "relie")
        self.assertEqual(plan[0].client, existant)
        self.assertEqual(plan[1].action, "proche")
        self.assertTrue(any("Type" in a for a in plan[1].alertes))

    def test_importer_sans_ecraser(self):
        existant = Client.objects.create(nom="Boulangerie Test", activite="Déjà renseigné")
        proche = Client.objects.create(nom="Garage Esai")
        u = membre("dupont", poles=("rh",), last_name="Dupont")
        rows = import_suivi.lire(classeur_actualise())
        self.assertEqual(import_suivi.deviner_compte("M. DUPONT"), u)
        plan = import_suivi.preparer(rows)
        bilan = import_suivi.importer(plan, {plan[1].n: f"relier:{proche.pk}"}, {"M. DUPONT": u})
        self.assertEqual(bilan["clients_crees"], 0)
        self.assertEqual(bilan["prestations_creees"], 3)
        existant.refresh_from_db()
        self.assertEqual(existant.activite, "Déjà renseigné")
        self.assertEqual(existant.id_cegid, "C001")
        self.assertEqual(Prestation.objects.get(client=existant, code="P01").referent, u)
        self.assertEqual(Prestation.objects.get(client=proche, code="P02").type_mission, "Mensuelle")
        # Un second import met à jour au lieu de dupliquer.
        bilan = import_suivi.importer(import_suivi.preparer(rows), {}, {})
        self.assertEqual(bilan["prestations_maj"], 3)
        self.assertEqual(Prestation.objects.count(), 3)
        # …sans effacer le référent déjà attribué.
        self.assertEqual(Prestation.objects.get(client=existant, code="P01").referent, u)

    def test_proche_laisse_de_cote(self):
        Client.objects.create(nom="Garage Esai")
        plan = import_suivi.preparer(import_suivi.lire(classeur_actualise()))
        bilan = import_suivi.importer(plan, {}, {})
        self.assertEqual(bilan["ignorees"], 1)
        self.assertEqual(bilan["clients_crees"], 1)

    def test_ecran_import_deux_etapes(self):
        self.client.force_login(membre("rh1", poles=("rh",)))
        f = SimpleUploadedFile("suivi.xlsx", classeur_actualise())
        r = self.client.post(reverse("rh:importer"), {"etape": "essai", "fichier": f})
        self.assertContains(r, "Boulangerie Test")
        self.assertEqual(Client.objects.count(), 0)  # rien d'enregistré avant confirmation
        r = self.client.post(reverse("rh:importer"), {"etape": "confirmer"})
        self.assertRedirects(r, reverse("rh:clients"))
        self.assertEqual(Client.objects.count(), 2)
        self.assertNotIn("rh_import_fichier", self.client.session)


class PaieDuMois(TestCase):
    def setUp(self):
        self.u = membre("rh1", poles=("rh",), first_name="Ambdil")
        self.c = Client.objects.create(nom="Client Paie", contact="Gérant · gerant@exemple.fr")
        self.p = Prestation.objects.create(client=self.c, code="P01", statut="Active", type_mission="Mensuelle",
                                           periodicite="Mensuelle", date_debut=date(2025, 1, 1))
        Prestation.objects.create(client=self.c, code="P05", statut="Active")  # compta : pas dans la paie
        Prestation.objects.create(client=Client.objects.create(nom="Fini"), code="P01", statut="Terminée")
        self.mois = date(2026, 11, 1)

    def test_preparer_mois(self):
        lignes = services.preparer_mois(self.mois)
        self.assertEqual([mp.prestation for mp in lignes], [self.p])
        services.preparer_mois(self.mois)
        self.assertEqual(MoisPaie.objects.count(), 1)
        self.assertEqual(services.preparer_mois(date(2024, 12, 1)), [])

    def test_p03_toujours_dans_la_paie(self):
        p3 = Prestation.objects.create(client=self.c, code="P03", statut="Active", type_mission="Ponctuelle")
        self.assertIn(p3, [mp.prestation for mp in services.preparer_mois(self.mois)])

    def test_fiche_navette_le_20(self):
        self.assertEqual(services.echeances(self.mois)["elements"], date(2026, 11, 20))
        mp = services.preparer_mois(self.mois)[0]
        self.assertIn("fiche navette", services.relance_elements(mp)["corps"])

    def test_retard_et_prochaine_action(self):
        mp = services.preparer_mois(self.mois)[0]
        self.assertEqual(services.etat(mp, "elements", date(2026, 11, 20)), "a_faire")
        self.assertEqual(services.etat(mp, "elements", date(2026, 11, 21)), "retard")
        self.assertEqual(services.etat(mp, "elements", date(2026, 11, 26)), "retard")
        self.assertEqual(services.prochaine_action(mp, date(2026, 11, 26))["code"], "elements")
        self.assertEqual(services.echeances(self.mois)["dsn"], date(2026, 12, 15))

    def test_cocher_et_decocher(self):
        mp = services.preparer_mois(self.mois)[0]
        mp = services.cocher(mp, "elements", self.u)
        self.assertTrue(mp.fait("elements"))
        self.assertEqual(mp.faits["elements"]["par"], "Ambdil")
        self.p.refresh_from_db()
        self.assertIsNotNone(self.p.derniere_intervention)
        self.assertIn("Bulletins", self.p.prochaine_echeance_quoi)
        mp = services.cocher(mp, "elements", self.u, fait=False)
        self.assertFalse(mp.fait("elements"))
        self.assertEqual(EvenementRH.objects.filter(client=self.c).count(), 2)

    def test_ecran_et_coche_htmx(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("rh:paie") + "?mois=2026-11")
        self.assertContains(r, "Client Paie")
        mp = MoisPaie.objects.get()
        r = self.client.post(reverse("rh:cocher", args=[mp.pk, "elements"]), {"vue": "paie"}, HTTP_HX_REQUEST="true")
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, "rh/_ligne_paie.html")
        mp.refresh_from_db()
        self.assertTrue(mp.fait("elements"))

    def test_relance_prepare_le_mail(self):
        mp = services.preparer_mois(self.mois)[0]
        rel = services.relance_elements(mp, "Ambdil")
        self.assertEqual(rel["destinataire"], "gerant@exemple.fr")
        self.assertTrue(rel["mailto"].startswith("mailto:gerant%40exemple.fr"))
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("rh:relance", args=[mp.pk])).status_code, 200)

    def test_fiche(self):
        self.client.force_login(self.u)
        self.assertContains(self.client.get(reverse("rh:fiche", args=[self.c.pk])), "Client Paie")
        self.assertEqual(self.client.get(reverse("rh:clients")).status_code, 200)
        self.assertEqual(self.client.get(reverse("rh:calendrier")).status_code, 200)


class Droits(TestCase):
    def test_facturation_seule_refusee(self):
        self.client.force_login(membre("zaina", poles=("facturation",)))
        self.assertEqual(self.client.get(reverse("rh:paie")).status_code, 403)

    def test_rh_sans_marches_arrive_sur_la_paie(self):
        self.client.force_login(membre("rh1", poles=("rh",)))
        self.assertRedirects(self.client.get("/"), reverse("rh:paie"))
        self.assertEqual(self.client.get("/marches-publics/").status_code, 403)


class CompteUrssaf(TestCase):
    def setUp(self):
        self.u = membre("rh1", poles=("rh",))
        self.client.force_login(self.u)
        self.c = Client.objects.create(nom="Client Urssaf")
        p = Prestation.objects.create(client=self.c, code="P01", statut="Active")
        self.mp = MoisPaie.objects.create(prestation=p, mois=date(2026, 11, 1))

    def test_saisie_a_la_main(self):
        self.client.post(reverse("rh:urssaf_ajouter", args=[self.c.pk]),
                         {"date_releve": "2026-11-20", "situation": "Débiteur", "montant_du": "120.00",
                          "actions": ""})
        r = ReleveUrssaf.objects.get()
        self.assertTrue(r.a_surveiller)
        self.mp.refresh_from_db()
        self.assertTrue(self.mp.fait("urssaf"))

    def test_garde_fou_montant(self):
        texte = "Relevé de compte au 20/11/2026. Reste à payer : 1 234,56 euros."
        ok = services.nettoyer_releve({"situation": "Débiteur", "montant_du": "1234.56",
                                       "date_releve": "2026-11-20", "actions": ["Payer"]}, texte)
        self.assertEqual(ok["situation"], "Débiteur")
        self.assertEqual(ok["alertes"], [])
        faux = services.nettoyer_releve({"situation": "Débiteur", "montant_du": "9999.00"}, texte)
        self.assertEqual(faux["situation"], "À vérifier")
        self.assertTrue(faux["alertes"])
        self.assertEqual(services.nettoyer_releve({"situation": "N'importe"}, texte)["situation"], "À vérifier")

    def test_lecture_par_mistral(self):
        texte = "Relevé de compte cotisations au 20/11/2026. Montant restant dû : 450,00 euros. " * 2

        class Page:
            pass

        page = Page()
        page.texte = texte
        reponse = '{"date_releve": "2026-11-20", "situation": "Débiteur", "montant_du": "450.00", "actions": []}'
        with mock.patch("marches.dce.lire_fichier", return_value=[page]), \
                mock.patch("noyau.ia.demander", return_value=reponse):
            r = self.client.post(reverse("rh:urssaf_lire", args=[self.c.pk]),
                                 {"fichier": SimpleUploadedFile("releve.pdf", b"%PDF-1.4 test",
                                                                content_type="application/pdf")})
        rel = ReleveUrssaf.objects.get()
        self.assertRedirects(r, reverse("rh:urssaf_modifier", args=[rel.pk]))
        self.assertTrue(rel.lu_par_ia)
        self.assertEqual(rel.montant_du, Decimal("450.00"))
        self.assertEqual(self.client.get(reverse("rh:urssaf_fichier", args=[rel.pk])).status_code, 200)


class Salaries(TestCase):
    def test_cdd_qui_finit(self):
        c = Client.objects.create(nom="Client CDD")
        Salarie.objects.create(client=c, nom="Salarié Un", contrat="CDD", date_entree=date(2026, 1, 1),
                               date_fin_prevue=date(2026, 12, 20))
        Salarie.objects.create(client=c, nom="Salarié Deux", contrat="CDI", date_entree=date(2026, 1, 1))
        self.assertEqual(len(services.cdd_qui_finissent([c], date(2026, 12, 7))), 1)
        self.assertEqual(len(services.cdd_qui_finissent([c], date(2026, 10, 1))), 0)
