"""Lecture du DCE par l'IA (simulée) : fiche flash, exigences, go/no-go, temps de travail, check-list."""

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

from clients.models import Client, DocumentCoffre
from marches import dce, regles
from marches.models import AnalyseDCE, Dossier, Piece
from noyau.ia import IAErreur

RC = ("REGLEMENT DE CONSULTATION\nArticle 6 : date limite le 18/12/2026 à 12h00.\n"
      "Article 8 : prix 40 %, valeur technique 60 %.\nArticle 4 : visite obligatoire le 9 décembre.\n"
      "Les candidats fournissent un Kbis de moins de 3 mois et une attestation URSSAF.")

FICHE = {"rubriques": {"objet": {"valeur": "Réfection de voirie, 650 m", "source": "CCTP p. 3"},
                       "date_limite": {"valeur": "18/12/2026 à 12h00", "source": "RC art. 6"},
                       "criteres": {"valeur": "Prix 40 % · Valeur technique 60 %", "source": "RC art. 8"},
                       "montant": {"valeur": "250 000 € HT", "source": "RC"},
                       "visite": {"valeur": "non trouvé", "source": ""}},
         "vigilance": ["Visite obligatoire le 9 décembre"],
         "caracteristiques": {"nature": "Travaux", "nb_lots": 1, "memoire_technique": "oui", "poids_technique": 60,
                              "type_prix": "BPU/DQE", "visite_obligatoire": "oui"}}
EXIGENCES = {"exigences": [
    {"exigence": "Extrait Kbis de moins de 3 mois", "source": "RC art. 5", "phase": "Candidature", "caractere": "Obligatoire"},
    {"exigence": "Attestation de vigilance URSSAF", "source": "RC art. 5", "phase": "Candidature", "caractere": "Obligatoire"},
    {"exigence": "Qualification FNTP 1111", "source": "RC art. 5", "phase": "Candidature", "caractere": "Obligatoire"},
    {"exigence": "Qualification FNTP 1111", "source": "doublon", "phase": "Candidature", "caractere": "Obligatoire"}]}
AVIS = {"points_forts": ["Coffre complet"], "risques": ["Visite à caler"], "arguments_contre": [],
        "notation": [{"critere": "Adéquation", "note": 4, "justification": "voirie"}],
        "recommandation": "go", "inverseurs": ["FNTP absente"]}


def reponses(*args, **kwargs):
    prompt = args[0]
    if "fiche flash" in prompt:
        return "```json\n" + json.dumps(FICHE) + "\n```"
    if "OBLIGATIONS" in prompt:
        return json.dumps(EXIGENCES)
    return json.dumps(AVIS)


def docx(texte: str) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{texte}</w:t></w:r></w:p></w:body></w:document>")
    return tampon.getvalue()


class Lecture(TestCase):
    def test_types_et_zip(self):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as z:
            z.writestr("DCE/RC_voirie.txt", RC)
            z.writestr("DCE/CCTP.docx", docx("Chaussée &amp; trottoirs"))
            z.writestr("DCE/plan.dwg", b"\x00\x01")
        pieces = dce.lire_fichier("dce.zip", tampon.getvalue())
        par_nom = {p.nom: p for p in pieces}
        self.assertEqual(par_nom["RC_voirie.txt"].type, "RC")
        self.assertIn("Chaussée & trottoirs", par_nom["CCTP.docx"].texte)
        self.assertEqual(par_nom["CCTP.docx"].type, "CCTP")
        self.assertTrue(par_nom["plan.dwg"].alerte)

    def test_chiffre_invente_signale(self):
        self.assertEqual(dce.chiffres_introuvables("Prix 40 % · technique 60 %", RC), [])
        self.assertEqual(dce.chiffres_introuvables("250 000 € HT", RC), ["250 000 €"])
        self.assertEqual(dce.chiffres_introuvables("250 000 € HT", "montant estimé : 250.000 € HT"), [])


class Charge(TestCase):
    def test_regles_de_l_ancienne_appli(self):
        e = regles.estimer_charge({"nature": "Travaux", "poids_technique": 60, "type_prix": "BPU/DQE",
                                   "visite_obligatoire": "oui"}, nb_caracteres=50_000)
        postes = {p: h for p, h, _ in e["postes"]}
        self.assertEqual(postes["Mémoire technique"], 15.0)  # 10 h × 1,5 (technique 60 %)
        self.assertEqual(postes["Visite obligatoire"], 3.0)
        self.assertEqual(e["total"], 29.0)
        self.assertEqual(e["niveau"], "Moyen")

    def test_jours_ouvres(self):
        self.assertEqual(regles.jours_ouvres(date(2026, 12, 11), date(2026, 12, 4)), 5)  # vendredi → vendredi
        self.assertIsNone(regles.jours_ouvres(None))


@override_settings(VEILLE_SYNCHRONE=True)
class Parcours(TestCase):
    def setUp(self):
        self.client.force_login(membre("fouwad", password="x", first_name="Fouwad"))
        self.c = Client.objects.create(nom="BTP Exemple")
        DocumentCoffre.objects.create(client=self.c, type="Extrait Kbis", date_document=date.today())
        self.d = Dossier.objects.create(nom="Voirie rue du Commerce", client=self.c,
                                        date_limite=date.today() + timedelta(days=15))
        p = Piece(dossier=self.d, categorie="DCE reçu", nom="RC.txt")
        p.fichier.save("RC.txt", ContentFile(RC.encode()), save=False)
        p.save()

    def lancer(self, **kwargs):
        with mock.patch.object(dce.ia, "demander", **(kwargs or {"side_effect": reponses})):
            return self.client.post(reverse("marches:analyse_lancer", args=[self.d.pk]), follow=True)

    def test_lecture_complete_et_affichage(self):
        r = self.lancer()
        a = AnalyseDCE.objects.get(dossier=self.d)
        self.assertEqual(a.statut, AnalyseDCE.TERMINEE, a.message)
        lignes = {l["cle"]: l for l in a.fiche_data["lignes"]}
        self.assertEqual(lignes["date_limite"]["valeur"], "18/12/2026 à 12h00")
        self.assertTrue(lignes["visite"]["a_verifier"])           # « non trouvé » → [À VÉRIFIER]
        self.assertIn("introuvable", lignes["montant"]["alerte"])  # 250 000 € absent du DCE
        self.assertEqual(len(a.exigences_data), 3)                 # doublon retiré
        self.assertEqual(a.avis_data["recommandation"], "GO")
        self.assertContains(r, "Fiche flash")
        self.assertContains(r, "RC art. 6")
        self.assertContains(r, "[À VÉRIFIER]")
        self.assertContains(r, "Décider GO")
        self.assertContains(r, "Temps de travail estimé")
        self.assertContains(r, "Dans le coffre")              # Kbis
        self.assertContains(r, "Manquant dans le coffre")     # URSSAF
        self.assertNotContains(r, "RC.txt\tRC")

    def test_go_remplit_la_check_list_avec_le_rc(self):
        self.lancer()
        self.client.post(reverse("marches:dossier_statut", args=[self.d.pk]), {"statut": "Go"})
        libelles = list(self.d.exigences.values_list("libelle", flat=True))
        self.assertEqual(len(libelles), 3)
        self.assertTrue(any("FNTP" in l for l in libelles))
        self.assertTrue(all(e.a_valider for e in self.d.exigences.all()))

    def test_check_list_existante_remplacee_si_rien_coche(self):
        self.client.post(reverse("marches:dossier_statut", args=[self.d.pk]), {"statut": "Go"})
        self.assertEqual(self.d.exigences.count(), len(regles.EXIGENCES_DE_BASE))
        self.lancer()
        self.client.post(reverse("marches:analyse_checklist", args=[self.d.pk]))
        self.assertEqual(self.d.exigences.count(), 3)

    def test_erreur_ia_affichee(self):
        r = self.lancer(side_effect=IAErreur("La clé Mistral (MISTRAL_API_KEY) n'est pas configurée sur l'hébergement."))
        self.assertEqual(AnalyseDCE.objects.get().statut, AnalyseDCE.ERREUR)
        self.assertContains(r, "MISTRAL_API_KEY")
        self.assertContains(r, "Relire le DCE")

    def test_sans_dce_refuse(self):
        self.d.pieces.all().delete()
        r = self.lancer()
        self.assertFalse(AnalyseDCE.objects.exists())
        self.assertContains(r, "Range d&#x27;abord les pièces du DCE")
