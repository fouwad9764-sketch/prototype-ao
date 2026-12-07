"""Lot 3c « Déposer » : contrôles avant dépôt et ZIP prêt pour la plateforme."""

import io
import json
import zipfile
from datetime import date, timedelta

from noyau.outils_tests import membre
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from clients.models import Client, DocumentCoffre
from marches import depot_dossier
from marches.models import Dossier, Exigence, PartieMemoire, Piece

AUJ = date.today()


def pdf(pages: int = 1) -> bytes:
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def docx(texte: str) -> bytes:
    from docx import Document
    doc = Document()
    for ligne in texte.split("\n"):
        doc.add_paragraph(ligne)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


class Deposer(TestCase):
    def setUp(self):
        self.client.force_login(membre("fouwad", password="x"))
        fiche = {"identite": {"SIRET": "732 829 320 00074", "Date de création": "01/03/2018"},
                 "chiffres": [{"Exercice": "2024", "CA global HT": "1 100 000"}],
                 "references": [{"Année": "2015", "Montant HT": "50 000"}]}
        self.c = Client.objects.create(nom="BTP Exemple", fiche_detaillee=json.dumps(fiche))
        self.d = Dossier.objects.create(nom="Voirie", client=self.c, statut="Go", date_limite=AUJ + timedelta(days=10))
        self.doc("Extrait Kbis", date_document=AUJ - timedelta(days=10))
        self.doc("Attestation de vigilance URSSAF", date_document=AUJ - timedelta(days=170), date_fin=AUJ + timedelta(days=5))
        self.doc("Attestation de régularité fiscale", date_fin=AUJ + timedelta(days=200))
        self.doc("Attestation d'assurance RC professionnelle", date_fin=AUJ + timedelta(days=200))
        self.piece("DC2_BTP_Exemple.docx", docx("F1 Chiffre d'affaires global : 1 200 000 €\nSIRET 732 829 320 00074"))
        self.piece("BPU.pdf", pdf(4))

    def doc(self, type_doc, **dates):
        d = DocumentCoffre(client=self.c, type=type_doc, **dates)
        d.fichier.save(f"{type_doc[:10]}.pdf", ContentFile(pdf(2)), save=False)
        d.save()
        return d

    def piece(self, nom, data):
        p = Piece(dossier=self.d, categorie="Pièces déposées", nom=nom)
        p.fichier.save(nom, ContentFile(data), save=False)
        p.save()

    def test_controles(self):
        c = {x.titre: x for x in depot_dossier.controles(self.d)}
        urssaf = next(t for t in c if t.startswith("Attestation de vigilance URSSAF expirée"))
        self.assertEqual(c[urssaf].niveau, "Bloquant")                         # expire avant la date limite
        ca = next(t for t in c if t.startswith("Le CA du DC2"))
        self.assertIn("1 200 000", ca)
        self.assertIn("1 100 000", ca)
        self.assertTrue(any("antérieure(s) à la création" in t for t in c))
        ok = next(x for x in c.values() if x.niveau == "OK")
        self.assertIn("SIRET valide", ok.titre)
        self.assertIn("Kbis de moins de 3 mois", ok.titre)
        niveaux = [x.niveau for x in depot_dossier.controles(self.d)]
        self.assertEqual(niveaux, sorted(niveaux, key=depot_dossier.ORDRE.get))  # bloquants d'abord

    def test_a_completer_et_memoire(self):
        self.piece("DC1_BTP_Exemple.docx", docx("Adresse : [À COMPLÉTER : adresse]"))
        PartieMemoire.objects.create(dossier=self.d, titre="Méthodologie", texte="Texte [À COMPLÉTER : nom]",
                                     statut="À relire")
        Exigence.objects.create(dossier=self.d, libelle="Kbis", couverte=False)
        titres = [x.titre for x in depot_dossier.controles(self.d)]
        self.assertTrue(any("restant(s) dans DC1_BTP_Exemple.docx" in t for t in titres))
        self.assertTrue(any(t.startswith("Mémoire : 1 [À COMPLÉTER]") for t in titres))
        self.assertTrue(any("non validée" in t for t in titres))
        self.assertTrue(any("check-list non cochée" in t for t in titres))

    def test_kbis_trop_vieux_et_siret_faux(self):
        self.c.documents.filter(type="Extrait Kbis").update(date_document=AUJ - timedelta(days=100))
        self.c.fiche_detaillee = json.dumps({"identite": {"SIRET": "12345678900011"}})
        self.c.save()
        titres = {x.titre: x.niveau for x in depot_dossier.controles(self.d)}
        self.assertEqual(titres["Kbis de plus de 3 mois"], "Bloquant")
        self.assertEqual(titres["SIRET invalide dans la fiche client"], "Bloquant")

    def test_zip_de_depot(self):
        PartieMemoire.objects.create(dossier=self.d, titre="Méthodologie", texte="Texte", statut="Validée")
        r = self.client.get(reverse("marches:dossier", args=[self.d.pk]) + "?phase=Déposer")
        self.assertContains(r, "Contrôles avant dépôt")
        self.assertContains(r, "Télécharger le ZIP de dépôt")
        pieces, _ = depot_dossier.preparer(self.d)
        noms = [p.nom_final for p in pieces]
        self.assertTrue(all(len(n) <= 30 for n in noms), noms)
        self.assertTrue(any(n.startswith("02_DC2") and n.endswith(".docx") for n in noms), noms)
        self.assertTrue(any("Kbis" in n for n in noms), noms)
        self.assertTrue(any("Memoire" in n for n in noms), noms)
        self.assertFalse(any("URSSAF" in n for n in noms), noms)   # expirée à la date limite : pas dans le ZIP
        bpu = next(p for p in pieces if "Offre_prix" in p.nom_final)
        self.assertEqual(bpu.pages, 4)
        cles = [p.cle for p in pieces if "Kbis" not in p.nom_final]
        r = self.client.post(reverse("marches:depot_zip", args=[self.d.pk]), {"piece": cles})
        self.assertEqual(r["Content-Type"], "application/zip")
        contenu = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        self.assertEqual(len(contenu), len(cles))
        self.assertFalse(any("Kbis" in n for n in contenu))

    def test_zip_sans_piece_cochee(self):
        r = self.client.post(reverse("marches:depot_zip", args=[self.d.pk]), {}, follow=True)
        self.assertContains(r, "Coche au moins une pièce")
