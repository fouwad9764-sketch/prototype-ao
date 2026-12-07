"""Lot 3b « Rédiger » : DC1 rempli depuis la fiche client, mail au client, plan et parties du mémoire, export Word."""

import io
import json
import zipfile
from datetime import date, timedelta
from unittest import mock

from noyau.outils_tests import membre
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from clients.models import Client
from marches import redaction
from marches.models import AnalyseDCE, Dossier, PartieMemoire, Piece

RC = ("REGLEMENT DE CONSULTATION. Article 8 : valeur technique 60 points dont méthodologie 25 points, "
      "moyens humains 20 points, environnement 15 points ; prix 40 points. Chantier de 650 m de voirie.")
GRILLE = {"criteres": [
    {"code": "1", "intitule": "Valeur technique", "points": 60, "est_prix": False, "sous_criteres": [
        {"code": "1.1", "intitule": "Méthodologie et organisation du chantier", "points": 25, "attendus": "phasage"},
        {"code": "1.2", "intitule": "Moyens humains et matériels", "points": 20, "attendus": "équipe"}]},
    {"code": "2", "intitule": "Prix", "points": 40, "est_prix": True, "sous_criteres": []}],
    "limite_pages": "20 pages"}
PARTIE = ("### Organisation\nLe chantier de 650 m est découpé en 3 phases.\n"
          "Une équipe de 12 compagnons sera mobilisée. Chef de chantier : [À COMPLÉTER : nom]\n"
          "SOURCES : RC art. 8, CCTP p. 3")


def dc1_docx() -> bytes:
    from docx import Document
    doc = Document()
    for texte in ["C - Objet de la candidature",
                  "☐ La candidature est présentée pour le marché public (en cas de non allotissement) ;",
                  "D - Présentation du candidat", "☐ Le candidat se présente seul :",
                  "Nom commercial et dénomination sociale du candidat individuel :", "",
                  "Adresses postale et du siège social :", "", "Adresse électronique :", "",
                  "Numéros de téléphone et de télécopie :", "", "Numéro SIRET :", ""]:
        doc.add_paragraph(texte)
    tampon = io.BytesIO()
    doc.save(tampon)
    return tampon.getvalue()


def texte_docx(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


class GardeFou(TestCase):
    def test_chiffre_avec_son_unite(self):
        refs = "Date limite : 18/12/2026. Effectif : 12 compagnons en 2025. Chantier de 1 200 m²."
        self.assertEqual(redaction.chiffres_non_prouves("Nous mobilisons 12 compagnons.", refs), [])
        self.assertEqual(redaction.chiffres_non_prouves("Surface de 1200 m² traitée.", refs), [])
        alertes = redaction.chiffres_non_prouves("Une équipe de 18 compagnons\net 4 camions.", refs)
        self.assertEqual(len(alertes), 2)
        self.assertTrue(all("\n" not in a for a in alertes))
        self.assertEqual(redaction.chiffres_non_prouves("[À COMPLÉTER : 5 personnes]", refs), [])


@override_settings(VEILLE_SYNCHRONE=True)
class Rediger(TestCase):
    def setUp(self):
        self.user = membre("fouwad", password="x", first_name="Fouwad",
                                                         last_name="M.")
        self.client.force_login(self.user)
        self.c = Client.objects.create(nom="BTP Exemple", siret="12345678900012", forme="SARL",
                                       contact="Ali, ali@btp-exemple.test")
        self.d = Dossier.objects.create(nom="Voirie", client=self.c, statut="Go", acheteur="Commune",
                                        date_limite=date.today() + timedelta(days=20))
        for nom, contenu in (("RC.txt", RC.encode()), ("DC1.docx", dc1_docx())):
            p = Piece(dossier=self.d, categorie="DCE reçu", nom=nom)
            p.fichier.save(nom, ContentFile(contenu), save=False)
            p.save()
        self.url = reverse("marches:dossier", args=[self.d.pk]) + "?phase=Rédiger"

    def test_dc1_rempli_depuis_la_fiche(self):
        r = self.client.post(reverse("marches:dc_remplir", args=[self.d.pk]), {"lots": "unique"}, follow=True)
        self.assertContains(r, "DC1_BTP_Exemple.docx")
        piece = self.d.pieces.get(categorie="Pièces déposées", nom="DC1_BTP_Exemple.docx")
        with piece.fichier.open("rb") as f:
            xml = texte_docx(f.read())
        self.assertIn("BTP Exemple", xml)
        self.assertIn("123 456 789 00012", xml)
        self.assertIn("ali@btp-exemple.test", xml)
        self.assertIn("☒", xml)                              # cases cochées
        self.assertIn("[À COMPLÉTER : adresse]", xml)        # rien d'inventé
        rapport = self.d.redaction.rapport_dc_data["dc1"]
        self.assertTrue(rapport["a_completer"])

    def test_sans_formulaire(self):
        self.d.pieces.filter(nom="DC1.docx").delete()
        r = self.client.post(reverse("marches:dc_remplir", args=[self.d.pk]), {"lots": "unique"}, follow=True)
        self.assertContains(r, "Aucun formulaire DC1 ou DC2")

    def test_plan_puis_partie_avec_garde_fou_puis_export(self):
        with mock.patch.object(redaction.ia, "demander", return_value=json.dumps(GRILLE)):
            self.client.post(reverse("marches:plan_construire", args=[self.d.pk]))
        parties = list(self.d.memoire.all())
        self.assertEqual([p.titre for p in parties], ["Méthodologie et organisation du chantier",
                                                       "Moyens humains et matériels"])  # prix exclu
        self.assertEqual(parties[0].points, "25")
        p = parties[0]
        with mock.patch.object(redaction.ia, "demander", return_value=PARTIE) as demande:
            self.client.post(reverse("marches:partie_action", args=[p.pk]), {"action": "rediger", "consigne": "sécurité"})
        self.assertIn("sécurité", demande.call_args.args[0])
        self.assertIn("phasage", demande.call_args.args[0])
        p.refresh_from_db()
        self.assertEqual(p.statut, PartieMemoire.A_RELIRE)
        self.assertNotIn("SOURCES", p.texte)
        self.assertEqual(p.sources, "RC art. 8, CCTP p. 3")
        self.assertTrue(any("12 compagnons" in a for a in p.liste_alertes()))   # inventé
        self.assertFalse(any("650 m" in a for a in p.liste_alertes()))          # présent dans le RC
        self.assertEqual(len(p.liste_alertes()), 1)                             # seulement 12 compagnons
        self.assertEqual(p.nb_a_completer(), 1)
        r = self.client.get(self.url)
        self.assertContains(r, "Garde-fou")
        self.assertContains(r, "25 points")
        # Correction à la main : l'alerte disparaît, puis validation.
        self.client.post(reverse("marches:partie_action", args=[p.pk]),
                         {"action": "enregistrer", "texte": p.texte.replace("12 compagnons", "[À COMPLÉTER : effectif]")})
        p.refresh_from_db()
        self.assertEqual(p.liste_alertes(), [])
        self.client.post(reverse("marches:partie_action", args=[p.pk]), {"action": "valider"})
        p.refresh_from_db()
        self.assertEqual(p.statut, PartieMemoire.VALIDEE)
        r = self.client.get(reverse("marches:memoire_exporter", args=[self.d.pk]))
        self.assertEqual(r.status_code, 200)
        xml = texte_docx(r.content)
        self.assertIn("Méthodologie et organisation du chantier", xml)
        self.assertIn("partie non rédigée", xml)

    def test_erreur_grille(self):
        with mock.patch.object(redaction.ia, "demander", return_value=json.dumps({"criteres": []})):
            r = self.client.post(reverse("marches:plan_construire", args=[self.d.pk]), follow=True)
        self.assertContains(r, "Grille de notation introuvable")
        self.assertFalse(self.d.memoire.exists())

    def test_mail_au_client(self):
        AnalyseDCE.objects.create(dossier=self.d, statut="Terminée", exigences=json.dumps([
            {"exigence": "Attestation de vigilance URSSAF", "source": "RC art. 5", "phase": "Candidature",
             "caractere": "Obligatoire", "preuve": ""}]), avis=json.dumps({"points_bloquants": ["Qualification FNTP absente"]}))
        reponse = "Objet : Voirie : pièces à nous transmettre\nBonjour,\n1. Attestation URSSAF\nCordialement"
        with mock.patch.object(redaction.ia, "demander", return_value=reponse) as demande:
            r = self.client.post(reverse("marches:mail_preparer", args=[self.d.pk]), follow=True)
        prompt = demande.call_args.args[0]
        self.assertIn("BLOQUANT : Qualification FNTP absente", prompt)
        self.assertIn("Manquant dans le coffre", prompt)
        self.assertIn("Fouwad M.", prompt)
        self.assertContains(r, "Ouvrir dans Mail")
        self.assertContains(r, "mailto:ali%40btp-exemple.test?subject=Voirie")
        self.assertEqual(self.d.redaction.mail_objet, "Voirie : pièces à nous transmettre")
        self.client.post(reverse("marches:mail_enregistrer", args=[self.d.pk]), {"objet": "Nouveau", "corps": "Texte"})
        self.d.redaction.refresh_from_db()
        self.assertEqual(self.d.redaction.mail_corps, "Texte")

    def test_page_rediger_s_affiche(self):
        r = self.client.get(self.url)
        self.assertContains(r, "DC1 et DC2")
        self.assertContains(r, "Construire le plan depuis le RC")
        self.assertContains(r, "Lis d'abord le DCE")
