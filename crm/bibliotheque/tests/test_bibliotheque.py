from importlib import import_module

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from bibliotheque import services
from bibliotheque.models import Acheteur, Modification, ReponseType, RetourExperience, normaliser
from clients.models import Client
from marches.models import Avis, Dossier
from noyau.outils_tests import membre


class ReponsesTypes(TestCase):
    def setUp(self):
        self.u = membre("fouwad")
        self.client_btp = Client.objects.create(nom="BTP Dembéni")
        self.dossier = Dossier.objects.create(nom="Rénovation école", client=self.client_btp)

    def test_creer_modifier_supprimer_avec_journal(self):
        r = services.enregistrer(ReponseType(titre="Méthodologie chantier électrique en site occupé",
                                             texte="On coupe par zones…", rubrique="Méthodologie",
                                             secteur="Électricité"), par=self.u)
        r.clients.add(self.client_btp)
        r.dossiers.add(self.dossier)
        self.assertEqual(r.cree_par, self.u)
        self.assertEqual(list(self.client_btp.reponses_types.all()), [r])
        self.assertEqual(list(self.dossier.reponses_types.all()), [r])

        r.titre = "Méthodologie en site occupé"
        services.enregistrer(r, par=self.u, champs=["titre"])
        self.assertEqual(ReponseType.objects.get().titre, "Méthodologie en site occupé")

        services.supprimer(r, par=self.u)
        self.assertFalse(ReponseType.objects.exists())
        journal = list(Modification.objects.order_by("pk").values_list("action", "detail", "par"))
        self.assertEqual(journal, [("Création", "", self.u.pk), ("Modification", "Modifié : titre", self.u.pk),
                                   ("Suppression", "", self.u.pk)])

    def test_texte_chiffre_en_base(self):
        ReponseType.objects.create(titre="Sécurité", texte="Secret du client", rubrique="Sécurité", secteur="BTP")
        with connection.cursor() as c:
            c.execute("SELECT texte FROM bibliotheque_reponsetype")
            brut = c.fetchone()[0]
        self.assertNotIn("Secret", brut)
        self.assertEqual(ReponseType.objects.get().texte, "Secret du client")


class FichesAcheteur(TestCase):
    def test_normaliser(self):
        self.assertEqual(normaliser("Commune de DZAOUDZI-Labattoir"), normaliser("commune de dzaoudzi labattoir"))
        self.assertEqual(normaliser("Électricité de Mayotte"), "electricite de mayotte")

    def test_un_seul_acheteur_par_nom(self):
        Acheteur.objects.create(nom="EDM")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Acheteur.objects.create(nom=" edm ")

    def test_nouveaux_avis_et_dossiers_relies_automatiquement(self):
        a = Acheteur.objects.create(nom="Commune de Dzaoudzi-Labattoir", type="Commune")
        d = Dossier.objects.create(nom="Voirie", acheteur="COMMUNE DE DZAOUDZI LABATTOIR")
        v = Avis.objects.create(titre="Voirie", acheteur="commune de Dzaoudzi-Labattoir")
        autre = Dossier.objects.create(nom="Cantine", acheteur="Commune de Pamandzi")
        self.assertEqual(d.fiche_acheteur, a)
        self.assertEqual(v.fiche_acheteur, a)
        self.assertIsNone(autre.fiche_acheteur)
        self.assertEqual(list(a.historique()), [d])
        self.assertEqual(list(a.avis.all()), [v])

    def test_fiche_creee_apres_coup_reprend_les_dossiers_existants(self):
        d = Dossier.objects.create(nom="Formation", acheteur="GIP CARIF OREF")
        v = Avis.objects.create(titre="Formation", acheteur="Gip Carif-Oref")
        a = Acheteur.objects.create(nom="GIP CARIF OREF")
        d.refresh_from_db()
        v.refresh_from_db()
        self.assertEqual((d.fiche_acheteur, v.fiche_acheteur), (a, a))

    def test_fiche_choisie_a_la_main_jamais_remplacee(self):
        choisie = Acheteur.objects.create(nom="Département de Mayotte")
        Acheteur.objects.create(nom="Conseil départemental")
        d = Dossier.objects.create(nom="Routes", acheteur="Conseil départemental", fiche_acheteur=choisie)
        d.save()
        self.assertEqual(Dossier.objects.get().fiche_acheteur, choisie)

    def test_supprimer_la_fiche_garde_les_dossiers(self):
        a = Acheteur.objects.create(nom="EDM")
        d = Dossier.objects.create(nom="Éclairage", acheteur="EDM")
        services.supprimer(a)
        d.refresh_from_db()
        self.assertIsNone(d.fiche_acheteur)
        self.assertEqual(d.acheteur, "EDM")


class RetoursExperience(TestCase):
    def setUp(self):
        self.acheteur = Acheteur.objects.create(nom="EDM")
        self.cli = Client.objects.create(nom="Elec Mayotte")
        self.dossier = Dossier.objects.create(nom="Éclairage public", client=self.cli, acheteur="EDM", statut="Perdu")

    def test_liens_par_le_dossier(self):
        r = services.enregistrer(RetourExperience(dossier=self.dossier, resultat="Perdu", raison="Prix",
                                                  note="12/20", rang=3, lecon="Trop cher de 15 %."))
        self.assertEqual(r.dossier_nom, "Éclairage public")
        self.assertEqual((r.client, r.acheteur), (self.cli, self.acheteur))
        self.assertEqual(self.dossier.retour_experience, r)
        self.assertEqual(list(self.acheteur.retours()), [r])

    def test_un_seul_retour_par_dossier(self):
        RetourExperience.objects.create(dossier=self.dossier, resultat="Perdu")
        with self.assertRaises(IntegrityError), transaction.atomic():
            RetourExperience.objects.create(dossier=self.dossier, resultat="Perdu")

    def test_garde_la_lecon_si_le_dossier_est_supprime(self):
        RetourExperience.objects.create(dossier=self.dossier, resultat="Perdu", lecon="Soigner le planning.")
        self.dossier.delete()
        r = RetourExperience.objects.get()
        self.assertIsNone(r.dossier)
        self.assertEqual((r.dossier_nom, r.lecon), ("Éclairage public", "Soigner le planning."))

    def test_resultat_propose_selon_le_statut(self):
        f = RetourExperience.resultat_depuis_statut
        self.assertEqual([f("Gagné"), f("Perdu"), f("No-go"), f("Abandonné")],
                         ["Gagné", "Perdu", "No-go", "Sans suite"])


class MigrationDesDossiersExistants(TestCase):
    def test_cree_une_fiche_par_acheteur_des_dossiers(self):
        Dossier.objects.create(nom="A", acheteur="Commune de Sada", plateforme="marches-securises.fr")
        Dossier.objects.create(nom="B", acheteur="COMMUNE DE SADA")
        Avis.objects.create(titre="C", acheteur="commune de sada")
        Avis.objects.create(titre="D", acheteur="Rectorat")  # un avis seul ne crée pas de fiche
        Acheteur.objects.all().delete()  # repartir d'avant la Bibliothèque
        migration = import_module("bibliotheque.migrations.0002_fiches_acheteur_des_dossiers")
        migration.creer(django_apps, None)
        a = Acheteur.objects.get()
        self.assertEqual((a.nom, a.plateforme), ("Commune de Sada", "marches-securises.fr"))
        self.assertEqual(a.dossiers.count(), 2)
        self.assertEqual(a.avis.count(), 1)


class Acces(TestCase):
    def test_reserve_au_pole_marches_publics(self):
        from noyau.middleware import POLE_PAR_CHEMIN
        self.assertEqual(POLE_PAR_CHEMIN["/bibliotheque/"], "marches-publics")
