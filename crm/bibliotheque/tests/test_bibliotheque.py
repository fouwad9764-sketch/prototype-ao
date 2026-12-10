from importlib import import_module
from unittest import mock

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from bibliotheque import sens, services
from noyau import ia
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


class Ecrans(TestCase):
    def setUp(self):
        self.u = membre("fouwad")
        self.client.force_login(self.u)
        self.cli = Client.objects.create(nom="Elec Mayotte")
        self.ach = Acheteur.objects.create(nom="EDM", type="Entreprise publique")
        self.dossier = Dossier.objects.create(nom="Éclairage public", client=self.cli, acheteur="EDM", statut="Perdu")

    def test_liste_vide_puis_creer_une_reponse_type(self):
        r = self.client.get("/bibliotheque/")
        self.assertContains(r, "Pas encore de réponse type")
        r = self.client.post("/bibliotheque/reponse/nouvelle/", {
            "titre": "Méthodologie chantier électrique en site occupé", "rubrique": "Méthodologie",
            "secteur": "Électricité", "texte": "On travaille par zones.", "clients": [self.cli.pk],
            "dossiers": [self.dossier.pk]})
        rt = ReponseType.objects.get()
        self.assertRedirects(r, f"/bibliotheque/reponse/{rt.pk}/")
        self.assertEqual(list(rt.clients.all()), [self.cli])
        page = self.client.get(f"/bibliotheque/reponse/{rt.pk}/")
        self.assertContains(page, "On travaille par zones.")
        self.assertContains(page, "Éclairage public")
        self.assertContains(page, "création")
        self.assertContains(self.client.get(self.cli.get_absolute_url()), "Méthodologie chantier électrique")

    def test_modifier_note_les_champs_changes(self):
        rt = services.enregistrer(ReponseType(titre="Planning", texte="x", rubrique="Planning", secteur="BTP"))
        self.client.post(f"/bibliotheque/reponse/{rt.pk}/modifier/", {
            "titre": "Planning par phases", "texte": "x", "rubrique": "Planning", "secteur": "BTP"})
        self.assertEqual(Modification.de(rt).first().detail, "Modifié : titre")
        self.assertContains(self.client.get(f"/bibliotheque/reponse/{rt.pk}/"), "modifié : titre")

    @mock.patch.object(ia, "empreintes", side_effect=ia.IAErreur("clé absente"))
    def test_recherche_par_mots_cles_et_filtres(self, _):
        ReponseType.objects.create(titre="Chantier électrique en site occupé", texte="Coupures planifiées",
                                   rubrique="Méthodologie", secteur="Électricité")
        ReponseType.objects.create(titre="Équipe de nettoyage", texte="Deux agents", rubrique="Moyens humains",
                                   secteur="Services")
        r = self.client.get("/bibliotheque/?q=electricite+SITE")
        self.assertContains(r, "Chantier électrique")
        self.assertNotContains(r, "Équipe de nettoyage")
        r = self.client.get("/bibliotheque/?q=coupures")  # cherche aussi dans le texte (chiffré en base)
        self.assertContains(r, "Chantier électrique")
        self.assertContains(r, "Recherche par le sens indisponible")
        r = self.client.get("/bibliotheque/?secteur=Services")
        self.assertContains(r, "Équipe de nettoyage")
        self.assertNotContains(r, "Chantier électrique")

    def test_copier_compte_les_utilisations(self):
        rt = ReponseType.objects.create(titre="T", texte="x", rubrique="Autre", secteur="Autre")
        r = self.client.post(f"/bibliotheque/reponse/{rt.pk}/copiee/")
        self.assertContains(r, "Copiée 1 fois")

    def test_fiche_acheteur_et_doublon_refuse(self):
        page = self.client.get(f"/bibliotheque/acheteur/{self.ach.pk}/")
        self.assertContains(page, "Éclairage public")
        r = self.client.post("/bibliotheque/acheteur/nouvelle/", {"nom": "edm"})
        self.assertContains(r, "Une fiche existe déjà")
        r = self.client.post("/bibliotheque/acheteur/nouvelle/", {"nom": "Rectorat", "ponderation_prix": 40,
                                                                  "ponderation_technique": 50})
        self.assertContains(r, "doivent faire 100")
        self.assertContains(self.client.get(self.dossier.get_absolute_url()), f"/bibliotheque/acheteur/{self.ach.pk}/")

    def test_retour_depuis_le_dossier(self):
        page = self.client.get(self.dossier.get_absolute_url())
        self.assertContains(page, f"/bibliotheque/retour/nouvelle/?dossier={self.dossier.pk}")
        r = self.client.get(f"/bibliotheque/retour/nouvelle/?dossier={self.dossier.pk}")
        self.assertContains(r, '<option value="Perdu" selected>')
        self.client.post("/bibliotheque/retour/nouvelle/", {"dossier": self.dossier.pk, "resultat": "Perdu",
                                                            "raison": "Prix", "lecon": "Trop cher."})
        retour = RetourExperience.objects.get()
        self.assertContains(self.client.get(f"/bibliotheque/acheteur/{self.ach.pk}/"), "Trop cher.")
        # le dossier n'est plus proposé pour un second retour
        self.assertNotContains(self.client.get("/bibliotheque/retour/nouvelle/"), "Éclairage public")
        self.assertContains(self.client.get(f"/bibliotheque/retour/{retour.pk}/modifier/"), "Éclairage public")

    def test_supprimer_garde_la_trace(self):
        self.client.post(f"/bibliotheque/acheteur/{self.ach.pk}/supprimer/")
        self.assertFalse(Acheteur.objects.exists())
        self.assertTrue(Modification.objects.filter(action="Suppression", libelle="EDM").exists())
        self.dossier.refresh_from_db()
        self.assertIsNone(self.dossier.fiche_acheteur)

    def test_reserve_au_pole_marches(self):
        self.client.force_login(membre("zaina", poles=("facturation",)))
        self.assertEqual(self.client.get("/bibliotheque/").status_code, 403)


def fausses_empreintes(textes):
    """Faux Mistral : une dimension par idée (électricité, lieu occupé, nettoyage)."""
    idees = [("electri", "tension", "cablage"), ("occupe", "ouvert au public", "en activite"), ("nettoy", "menage")]
    sortie = []
    for t in textes:
        t = normaliser(t)
        sortie.append([1.0 if any(m in t for m in mots) else 0.0 for mots in idees] + [0.05])
    return sortie


@mock.patch.object(ia, "empreintes", side_effect=fausses_empreintes)
class RechercheParLeSens(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.client.force_login(membre("fouwad"))
        self.bonne = ReponseType.objects.create(
            titre="Travaux sous tension dans un bâtiment ouvert au public", rubrique="Sécurité", secteur="BTP",
            texte="Consignation des circuits pendant les heures d'ouverture.")
        self.autre = ReponseType.objects.create(titre="Équipe de ménage", rubrique="Moyens humains",
                                                secteur="Services", texte="Deux agents le soir.")

    def test_retrouve_la_bonne_reponse_avec_d_autres_mots(self, faux):
        r = self.client.get("/bibliotheque/?q=électricité+site+occupé")
        self.assertContains(r, "Travaux sous tension")
        self.assertContains(r, "Proche par le sens")
        self.assertNotContains(r, "Équipe de ménage")

    def test_empreintes_calculees_une_seule_fois_et_chiffrees(self, faux):
        self.client.get("/bibliotheque/?q=tension")
        appels = faux.call_count
        self.client.get("/bibliotheque/?q=tension")
        self.assertEqual(faux.call_count, appels)  # fiches déjà faites, question gardée en mémoire
        with connection.cursor() as c:
            c.execute("SELECT empreinte FROM bibliotheque_reponsetype")
            self.assertTrue(all(v.startswith("fernet:") for (v,) in c.fetchall()))

    def test_texte_modifie_empreinte_recalculee_sans_toucher_au_journal(self, faux):
        sens.mettre_a_jour(ReponseType.objects.all())
        maj = ReponseType.objects.get(pk=self.autre.pk).maj_le
        self.autre.texte = "Nettoyage des locaux électriques"
        self.autre.save()
        self.assertEqual(sens.mettre_a_jour(ReponseType.objects.all()), 1)
        self.assertFalse(Modification.objects.exists())
        self.assertGreaterEqual(ReponseType.objects.get(pk=self.autre.pk).maj_le, maj)

    def test_proches_pour_les_suggestions(self, faux):
        res = sens.proches("Rénovation électrique d'une école en activité", ReponseType.objects.all())
        self.assertEqual([f for f, _ in res], [self.bonne])


@mock.patch.object(ia, "empreintes", side_effect=fausses_empreintes)
class Suggestions(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.client.force_login(membre("fouwad"))
        self.edm = Acheteur.objects.create(nom="EDM", ponderation_prix=40, ponderation_technique=60)
        self.bonne = ReponseType.objects.create(titre="Travaux sous tension en site occupé", rubrique="Sécurité",
                                                secteur="Électricité", texte="Consignation des circuits.")
        ReponseType.objects.create(titre="Équipe de ménage", rubrique="Moyens humains", secteur="Services",
                                   texte="Deux agents le soir.")
        ancien = Dossier.objects.create(nom="Éclairage public", acheteur="EDM", statut="Perdu")
        self.lecon = RetourExperience.objects.create(dossier=ancien, resultat="Perdu", raison="Prix",
                                                     lecon="Préciser la durée des coupures.")
        self.avis = Avis.objects.create(titre="Rénovation électrique d'un collège en activité", acheteur="EDM")
        self.dossier = Dossier.objects.create(nom="Rénovation électrique du collège", acheteur="EDM", avis=self.avis)

    def test_bloc_sur_le_dossier(self, _):
        page = self.client.get(self.dossier.get_absolute_url())
        self.assertContains(page, f"/bibliotheque/suggestions/dossier/{self.dossier.pk}/")
        r = self.client.get(f"/bibliotheque/suggestions/dossier/{self.dossier.pk}/")
        self.assertContains(r, "Travaux sous tension en site occupé")
        self.assertNotContains(r, "Équipe de ménage")
        self.assertContains(r, "Prix 40 %")
        self.assertContains(r, "Préciser la durée des coupures.")
        self.assertContains(r, "Consignation des circuits.")  # texte prêt à copier

    def test_copier_depuis_le_dossier_le_relie(self, _):
        r = self.client.post(f"/bibliotheque/reponse/{self.bonne.pk}/copiee/", {"dossier": self.dossier.pk})
        self.assertContains(r, "Copiée 1 fois")
        self.assertEqual(list(self.bonne.dossiers.all()), [self.dossier])

    def test_bloc_sur_l_avis_sans_fiche_acheteur(self, _):
        a = Avis.objects.create(titre="Câblage d'une mairie en activité", acheteur="Commune de Sada")
        r = self.client.get(f"/bibliotheque/suggestions/avis/{a.pk}/")
        self.assertContains(r, "Travaux sous tension")
        self.assertContains(r, "Créer la fiche acheteur")
        self.assertContains(r, "nom=Commune%20de%20Sada")

    def test_un_seul_appel_pour_la_question(self, faux):
        self.client.get(f"/bibliotheque/suggestions/dossier/{self.dossier.pk}/")
        avant = faux.call_count
        self.client.get(f"/bibliotheque/suggestions/dossier/{self.dossier.pk}/")
        self.assertEqual(faux.call_count, avant)

    def test_mistral_indisponible(self, faux):
        faux.side_effect = ia.IAErreur("Clé absente")
        r = self.client.get(f"/bibliotheque/suggestions/dossier/{self.dossier.pk}/")
        self.assertContains(r, "Suggestions indisponibles")
        self.assertContains(r, "Préciser la durée des coupures.")  # la leçon du même acheteur reste

    def test_bibliotheque_vide(self, _):
        ReponseType.objects.all().delete()
        RetourExperience.objects.all().delete()
        r = self.client.get(f"/bibliotheque/suggestions/avis/{self.avis.pk}/")
        self.assertContains(r, "encore vide")


class RemplissageSelonLeStatut(TestCase):
    def setUp(self):
        from marches.models import PartieMemoire
        self.client.force_login(membre("fouwad"))
        self.cli = Client.objects.create(nom="Elec Mayotte", secteur="Électricité")
        self.d = Dossier.objects.create(nom="Éclairage du stade", client=self.cli, acheteur="EDM",
                                        statut="En préparation")
        self.parties = [PartieMemoire.objects.create(dossier=self.d, ordre=i, titre=t, texte=x)
                        for i, (t, x) in enumerate([("Moyens humains affectés", "Un chef de chantier, deux électriciens."),
                                                    ("Planning d'exécution", "Trois semaines, travaux de nuit."),
                                                    ("Méthodologie", "Par zones."),
                                                    ("Gestion des déchets", "Tri sur place."),
                                                    ("Partie vide", "")])]

    def statut(self, s):
        return self.client.post(f"/marches-publics/dossiers/{self.d.pk}/statut/", {"statut": s, "date_depot": "2026-12-10"})

    def test_depose_propose_de_garder_le_memoire(self):
        r = self.statut("Déposé")
        self.assertRedirects(r, f"/bibliotheque/garder/{self.d.pk}/")
        page = self.client.get(r["Location"])
        self.assertContains(page, "Planning d&#x27;exécution")
        self.assertNotContains(page, "Partie vide")
        self.assertContains(page, '<option value="Moyens humains" selected>')
        self.assertContains(page, '<option value="Électricité" selected>')

    def test_garder_cree_les_reponses_types_reliees(self):
        p1, p2 = self.parties[0], self.parties[1]
        r = self.client.post(f"/bibliotheque/garder/{self.d.pk}/", {
            "secteur": "Électricité", f"garder-{p1.pk}": "1", f"titre-{p1.pk}": "Équipe type éclairage",
            f"rubrique-{p1.pk}": "Moyens humains", f"garder-{p2.pk}": "1", f"titre-{p2.pk}": p2.titre,
            f"rubrique-{p2.pk}": "Planning"})
        self.assertRedirects(r, f"/marches-publics/suivi/{self.d.pk}/", fetch_redirect_response=False)
        rt = ReponseType.objects.get(titre="Équipe type éclairage")
        self.assertEqual((rt.texte, rt.rubrique, rt.secteur), ("Un chef de chantier, deux électriciens.",
                                                              "Moyens humains", "Électricité"))
        self.assertEqual((list(rt.clients.all()), list(rt.dossiers.all())), ([self.cli], [self.d]))
        self.assertIn("Depuis le mémoire", Modification.de(rt).first().detail)
        # déjà gardée : plus proposée une seconde fois (même renommée)
        self.assertContains(self.client.get(f"/bibliotheque/garder/{self.d.pk}/"), "Déjà dans la Bibliothèque", count=2)

    def test_pas_plus_de_trois(self):
        donnees = {"secteur": "Électricité"}
        for p in self.parties[:4]:
            donnees[f"garder-{p.pk}"] = "1"
        r = self.client.post(f"/bibliotheque/garder/{self.d.pk}/", donnees)
        self.assertContains(r, "3 parties au plus")
        self.assertFalse(ReponseType.objects.exists())

    def test_ne_rien_garder(self):
        self.client.post(f"/bibliotheque/garder/{self.d.pk}/", {"secteur": "Autre"})
        self.assertFalse(ReponseType.objects.exists())

    def test_depose_sans_memoire_dans_l_appli(self):
        self.d.memoire.all().delete()
        r = self.statut("Déposé")
        self.assertEqual(r["Location"], f"/marches-publics/suivi/{self.d.pk}/")

    def test_perdu_ouvre_le_retour_d_experience(self):
        self.d.statut = "Déposé"
        self.d.save()
        r = self.statut("Perdu")
        self.assertRedirects(r, f"/bibliotheque/retour/nouvelle/?dossier={self.d.pk}&apres=1")
        page = self.client.get(r["Location"])
        self.assertContains(page, "vient de passer en « Perdu »")
        self.assertContains(page, "Plus tard")
        self.assertContains(page, '<option value="Perdu" selected>')

    def test_no_go_aussi_mais_pas_deux_fois(self):
        self.assertIn("/bibliotheque/retour/nouvelle/", self.statut("No-go")["Location"])
        RetourExperience.objects.create(dossier=self.d, resultat="No-go")
        self.statut("En analyse")
        self.assertNotIn("/bibliotheque/", self.statut("No-go")["Location"])

    def test_depose_par_le_suivi(self):
        r = self.client.post(f"/marches-publics/dossiers/{self.d.pk}/etape/suivi:depose/")
        self.assertEqual(r["Location"], f"/bibliotheque/garder/{self.d.pk}/")
