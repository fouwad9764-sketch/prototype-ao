"""Filtres de l'écran Veille et type de marché."""

from datetime import date, timedelta

from noyau.outils_tests import membre
from django.contrib.auth import get_user_model
from django.test import TestCase

from clients.models import Client
from marches import regles
from marches.models import Avis
from marches.veille_import import definir_type

URL = "/marches-publics/veille/"


class TypeDeMarche(TestCase):
    def test_libelles_des_sources(self):
        self.assertEqual(regles.type_marche(["SERVICES"]), "Services")
        self.assertEqual(regles.type_marche(["supplies", "supplies"]), "Fournitures")
        self.assertEqual(regles.type_marche("works"), "Travaux")
        self.assertEqual(regles.type_marche("Prestations diverses"), "")

    def test_deviner(self):
        self.assertEqual(regles.deviner_type("Lot unique CPV 45233140"), "Travaux")
        self.assertEqual(regles.deviner_type("CPV 90910000 nettoyage"), "Services")
        self.assertEqual(regles.deviner_type("Fourniture de mobilier scolaire"), "Fournitures")
        self.assertEqual(regles.deviner_type("Réhabilitation de l'école"), "Travaux")
        self.assertEqual(regles.deviner_type("Lot 3"), "")

    def test_type_devine_marque_a_verifier(self):
        a = Avis(titre="Entretien des espaces verts", source="TED")
        definir_type(a, "")
        self.assertEqual((a.type_marche, a.type_a_verifier), ("Services", True))
        definir_type(a, "works", certain=True)
        self.assertEqual((a.type_marche, a.type_a_verifier), ("Travaux", False))


class FiltresVeille(TestCase):
    def setUp(self):
        self.client.force_login(membre("t", password="x"))
        j = lambda n: date.today() + timedelta(days=n)  # noqa: E731
        self.btp = Client.objects.create(nom="BTP Exemple", secteur="BTP", mots_cles="voirie")
        self.vert = Client.objects.create(nom="Vert", secteur="Espaces verts", mots_cles="espaces verts")
        self.voirie = Avis.objects.create(source="BOAMP", reference="1", titre="Réfection de voirie à Mamoudzou",
                                          type_marche="Travaux", date_limite=j(25))
        self.urgent = Avis.objects.create(source="TED", reference="2", titre="Entretien des espaces verts",
                                          type_marche="Services", date_limite=j(4))
        self.retenu = Avis.objects.create(source="FMM", reference="3", titre="Fourniture de bancs", statut="Retenu",
                                          type_marche="Fournitures", date_limite=j(3))
        self.voirie.rapprocher()
        self.urgent.rapprocher()

    def titres(self, **params):
        rep = self.client.get(URL, params)
        return {a.avis.titre for a in rep.context["annotes"]}, rep

    def test_par_defaut_au_moins_10_jours_mais_les_retenus_restent(self):
        titres, rep = self.titres()
        self.assertEqual(titres, {"Réfection de voirie à Mamoudzou", "Fourniture de bancs"})
        self.assertContains(rep, "1 masqué par les filtres")

    def test_chaque_filtre(self):
        base = {"applique": 1, "delai": "0"}
        self.assertEqual(self.titres(**base, type="Services")[0], {"Entretien des espaces verts"})
        self.assertEqual(self.titres(**base, source="FMM")[0], {"Fourniture de bancs"})
        self.assertEqual(self.titres(**base, client="sans")[0], {"Fourniture de bancs"})
        self.assertEqual(self.titres(**base, client=self.btp.pk)[0], {"Réfection de voirie à Mamoudzou"})
        self.assertEqual(self.titres(**base, secteur="Espaces verts")[0], {"Entretien des espaces verts"})
        self.assertEqual(self.titres(**base, mot="MAMOUDZOU")[0], {"Réfection de voirie à Mamoudzou"})
        self.assertEqual(self.titres(**base, mot="refection")[0], {"Réfection de voirie à Mamoudzou"})

    def test_filtres_gardes_puis_effaces(self):
        self.titres(applique=1, delai="0", type="Services")
        self.assertEqual(self.titres()[0], {"Entretien des espaces verts"})  # gardé en revenant
        self.assertEqual(self.titres(filtre="a_traiter")[0], {"Entretien des espaces verts"})  # gardé en changeant d'onglet
        titres, rep = self.titres(raz=1)
        self.assertEqual(len(titres), 3)
        self.assertNotContains(rep, "Tout effacer")

    def test_compteurs_des_onglets_suivent_les_filtres(self):
        rep = self.client.get(URL, {"applique": 1, "delai": "0", "type": "Travaux"})
        self.assertContains(rep, "À traiter · 1")
        self.assertContains(rep, 'TRAVAUX</span>')
