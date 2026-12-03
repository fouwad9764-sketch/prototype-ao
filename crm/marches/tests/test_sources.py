"""Tests des sources de veille, sur de vrais extraits BOAMP / TED enregistrés (pas d'appel Internet)."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

from clients.models import Client
from marches import veille_import
from marches.models import Avis, LectureJournal
from marches.sources import boamp, commun, fmm, ted

DONNEES = Path(__file__).parent / "donnees"
JOUR = date(2026, 12, 2)


def reponse(fichier):
    rep = mock.Mock(status_code=200)
    rep.json.return_value = json.loads((DONNEES / fichier).read_text(encoding="utf-8"))
    return rep


class Lecture(TestCase):
    def test_dates_et_montants(self):
        self.assertEqual(commun.lire_date("2027-01-04T11:00:00+00:00"), date(2027, 1, 4))
        self.assertEqual(commun.lire_date("2026-12-07+03:00"), date(2026, 12, 7))
        self.assertEqual(commun.lire_date("24/12/2026 17:00"), date(2026, 12, 24))
        self.assertIsNone(commun.lire_date("à définir"))
        self.assertEqual(commun.lire_montant("1 280 000,00 €"), Decimal(1280000))
        self.assertEqual(commun.lire_montant("288000"), Decimal(288000))
        self.assertEqual(commun.lire_montant("1.280.000"), Decimal(1280000))
        self.assertEqual(commun.lire_montant("210 000 € HT"), Decimal(210000))
        self.assertIsNone(commun.lire_montant("non communiqué"))


@mock.patch("marches.sources.commun.aujourdhui", return_value=JOUR)
@mock.patch("marches.sources.boamp.aujourdhui", return_value=JOUR)
@mock.patch("marches.sources.ted.aujourdhui", return_value=JOUR)
class Sources(TestCase):
    def test_boamp(self, *_):
        with mock.patch("marches.sources.commun.requests.request", return_value=reponse("boamp_extrait.json")):
            avis = {a.reference: a for a in boamp.recuperer()}
        self.assertEqual(len(avis), 3)
        a = avis["26-116253"]
        self.assertEqual(a.acheteur, "Collège de Dembéni")
        self.assertEqual(a.date_limite, date(2027, 1, 4))
        self.assertEqual(a.montant, Decimal(288000))
        self.assertIn("Nettoyage", a.texte)
        self.assertIsNone(avis["26-115861"].montant)  # montant non publié : on n'invente rien

    def test_ted(self, *_):
        with mock.patch("marches.sources.commun.requests.request", return_value=reponse("ted_extrait.json")):
            avis = {a.reference: a for a in ted.recuperer()}
        a = avis["747770-2026"]
        self.assertFalse(a.titre.startswith("France"))
        self.assertEqual(a.montant, Decimal(577000))  # somme des lots
        self.assertEqual(a.date_limite, date(2026, 12, 4))
        self.assertIn("ted.europa.eu", a.lien)

    def test_enregistrement_et_doublons(self, *_):
        client = Client.objects.create(nom="Propreté Exemple", mots_cles="nettoyage")
        with mock.patch("marches.sources.commun.requests.request",
                        side_effect=lambda m, *a, **k: reponse("boamp_extrait.json" if m == "GET" else "ted_extrait.json")):
            bilan, erreurs = veille_import.actualiser_en_ligne()
            self.assertEqual(erreurs, [])
            self.assertEqual(bilan.nouveaux, Avis.objects.count())
            self.assertGreaterEqual(bilan.nouveaux, 5)
            encore, _ = veille_import.actualiser_en_ligne()
        self.assertEqual(encore.nouveaux, 0)
        self.assertTrue(Avis.objects.filter(source="BOAMP", reference="26-116253", clients_rapproches=client).exists())

    def test_source_en_panne(self, *_):
        import requests
        with mock.patch("marches.sources.commun.requests.request", side_effect=requests.ConnectionError()), \
                mock.patch("marches.sources.commun.time.sleep"):
            bilan, erreurs = veille_import.actualiser_en_ligne()
        self.assertEqual(bilan.nouveaux, 0)
        self.assertEqual(len(erreurs), 2)
        self.assertIn("Réessaie", erreurs[0])

    def test_doublon_entre_sources(self, *_):
        a = commun.AvisSource(source="BOAMP", reference="1", titre="Nettoyage des locaux du collège",
                              date_limite=date(2027, 1, 4))
        b = commun.AvisSource(source="TED", reference="X", titre="NETTOYAGE des locaux du collège",
                              date_limite=date(2027, 1, 4))
        self.assertEqual(veille_import.enregistrer([a, b]).doublons, 1)


REPONSE_IA = json.dumps({"avis": [
    {"acheteur": "Commune de Sada", "intitule": "Réhabilitation de salles de classe", "description": "3 lots",
     "type": "Travaux", "date_limite": "24/12/2026 17:00", "montant": "", "plateforme": "https://exemple.fr",
     "reference": "2026/18", "page": "14"},
    {"acheteur": "", "intitule": "", "page": "15"}]})


@override_settings(VEILLE_SYNCHRONE=True)
class JournalFMM(TestCase):
    def test_lecture_complete(self):
        import tempfile
        from django.core.files.base import ContentFile
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media), \
                mock.patch.object(fmm, "pages_annonces", return_value=[(14, "Avis d'appel public… date limite")]), \
                mock.patch.object(fmm.ia, "demander", return_value=REPONSE_IA):
            lecture = LectureJournal(nom="FMM-2026-12-02.pdf")
            lecture.fichier.save("FMM-2026-12-02.pdf", ContentFile(b"%PDF"), save=False)
            lecture.save()
            veille_import.lancer_lecture(lecture)
            lecture.refresh_from_db()
        self.assertEqual(lecture.statut, "Terminée", lecture.message)
        self.assertEqual(lecture.nb_nouveaux, 1)
        avis = Avis.objects.get(source="FMM")
        self.assertEqual(avis.date_limite, date(2026, 12, 24))
        self.assertIsNone(avis.montant)

    def test_erreur_ia_affichee(self):
        import tempfile
        from django.core.files.base import ContentFile
        from noyau.ia import IAErreur
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media), \
                mock.patch.object(fmm, "pages_annonces", return_value=[(1, "x")]), \
                mock.patch.object(fmm.ia, "demander", side_effect=IAErreur("La clé Mistral n'est pas configurée")):
            lecture = LectureJournal(nom="j.pdf")
            lecture.fichier.save("j.pdf", ContentFile(b"%PDF"), save=False)
            lecture.save()
            veille_import.lancer_lecture(lecture)
            lecture.refresh_from_db()
        self.assertEqual(lecture.statut, "Erreur")
        self.assertIn("Mistral", lecture.message)


class NettoyageAvisRepris(TestCase):
    def test_titre_ted_raccourci_et_doublon_retire(self):
        import importlib

        from django.apps import apps as vraies_apps

        from clients.models import Client
        boamp = Avis.objects.create(source="BOAMP", reference="26-1", titre="MAITRE D'ŒUVRE DE LA CASERNE",
                                    date_limite=date(2026, 12, 2))
        ted = Avis.objects.create(source="TED", reference="825986-2026",
                                  titre="France – Services d'architecture – MAITRE D'ŒUVRE DE LA CASERNE",
                                  date_limite=date(2026, 12, 2))
        c = Client.objects.create(nom="Infinity")
        ted.clients_rapproches.add(c)
        autre = Avis.objects.create(source="TED", reference="9-2026", titre="France – Nettoyage – Bureaux")
        importlib.import_module("marches.migrations.0005_nettoyage_avis_ted_repris").nettoyer(vraies_apps, None)
        self.assertFalse(Avis.objects.filter(pk=ted.pk).exists())
        self.assertEqual(list(boamp.clients_rapproches.all()), [c])
        self.assertEqual(Avis.objects.get(pk=autre.pk).titre, "Bureaux")


class TypeDepuisLesSources(TestCase):
    def test_boamp_donne_le_type(self):
        donnees = json.loads((Path(__file__).parent / "donnees" / "boamp_extrait.json").read_text())
        lignes = donnees["results"] if isinstance(donnees, dict) else donnees
        a = boamp.vers_avis(lignes[0])
        self.assertEqual(a.type_marche, "Services")

    def test_ted_donne_le_type(self):
        a = ted.vers_avis({"publication-number": "1-2026", "notice-title": {"fra": "France – Services – Nettoyage"},
                           "contract-nature": ["services", "services"]})
        self.assertEqual(a.type_marche, "Services")
