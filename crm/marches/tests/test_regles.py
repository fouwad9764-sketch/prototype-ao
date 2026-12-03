"""Tests des règles métier (sans base de données : rapides)."""

from datetime import date

from django.test import SimpleTestCase

from marches import regles

AUJ = date(2026, 12, 2)


class SuiviFaitFoi(SimpleTestCase):
    """Le bug de l'ancienne appli : un dossier importé « Déposé » redemandait le DCE et le Go."""

    def test_depose_gagne_perdu_ont_toutes_les_pastilles(self):
        for statut in ("Déposé", "Gagné", "Perdu"):
            with self.subTest(statut=statut):
                self.assertTrue(all(p.faite for p in regles.pastilles(statut, set(), set())))

    def test_depose_gagne_perdu_ne_sont_pas_a_travailler(self):
        for statut in ("Déposé", "Gagné", "Perdu", "No-go", "Abandonné"):
            self.assertFalse(regles.a_travailler(statut))
        for statut in ("En analyse", "Go", "En préparation"):
            self.assertTrue(regles.a_travailler(statut))

    def test_etapes_du_suivi_cochees_par_le_statut(self):
        faites = {e.code for e in regles.etapes_suivi("Déposé", set(), set()) if e.faite}
        self.assertEqual(faites, {"avis", "go", "dce", "offre_prete", "depose"})
        faites = {e.code for e in regles.etapes_suivi("Gagné", set(), set()) if e.faite}
        self.assertIn("resultat", faites)

    def test_pieces_rangees_mettent_au_vert(self):
        p = {x.code: x.faite for x in regles.pastilles("En analyse", set(), {"DCE reçu"})}
        self.assertTrue(p["dce"])
        self.assertFalse(p["go"])
        p = {x.code: x.faite for x in regles.pastilles("En préparation", set(), {"Pièces déposées", "Preuves de dépôt"})}
        self.assertTrue(all(p.values()) or not p["fiche_client"])  # tout sauf la fiche client, cochée à la main
        self.assertTrue(p["depot"] and p["memoire"])


class Phases(SimpleTestCase):
    def test_phase_avance_avec_le_travail(self):
        self.assertEqual(regles.phase_courante("En analyse", set(), set()), "Analyser")
        self.assertEqual(regles.phase_courante("Go", {"fiche_client"}, {"DCE reçu"}), "Rédiger")
        self.assertEqual(regles.phase_courante("Go", {"fiche_client", "dc1_dc2", "memoire", "devis"}, {"DCE reçu"}),
                         "Déposer")
        self.assertEqual(regles.phase_courante("Déposé", set(), set()), "Déposer")

    def test_le_statut_ne_recule_jamais(self):
        self.assertEqual(regles.statut_apres_etape("En analyse", "depose"), "Déposé")
        self.assertEqual(regles.statut_apres_etape("Déposé", "go"), "Déposé")
        self.assertEqual(regles.statut_apres_etape("Gagné", "depose"), "Gagné")


class Priorite(SimpleTestCase):
    def p(self, **kw):
        base = dict(date_limite=date(2026, 12, 21), statut_coffre="Complet", aujourd_hui=AUJ)
        base.update(kw)
        return regles.priorite(**base)

    def test_prioritaire_quand_tout_est_bon(self):
        r = self.p()
        self.assertTrue(r.prioritaire)
        self.assertEqual(r.raisons_ok, ["coffre complet", "J-19"])

    def test_chaque_condition_compte(self):
        self.assertFalse(self.p(statut_coffre="Partiel").prioritaire)
        self.assertFalse(self.p(date_limite=date(2026, 12, 10)).prioritaire)  # J-8
        self.assertTrue(self.p(date_limite=date(2026, 12, 12)).prioritaire)   # J-10 : limite incluse

    def test_date_inconnue_jamais_prioritaire(self):
        self.assertIn("date limite inconnue", self.p(date_limite=None).raisons_ko)


class MotsCles(SimpleTestCase):
    def test_mot_entier_sans_accents(self):
        t = regles.normaliser("Travaux de VOIRIE et réseaux – Bâtiment scolaire")
        self.assertTrue(regles.mot_cle_present("voirie", t))
        self.assertTrue(regles.mot_cle_present("batiment", t))
        self.assertTrue(regles.mot_cle_present("Réseaux", t))
        self.assertFalse(regles.mot_cle_present("bati", t))
        self.assertTrue(regles.mot_cle_present("batiment scolaire", t))
        self.assertFalse(regles.mot_cle_present("", t))

    def test_singulier_et_pluriel(self):
        t = regles.normaliser("Acquisition de véhicules utilitaires et d'un réseau")
        self.assertTrue(regles.mot_cle_present("véhicule", t))
        self.assertTrue(regles.mot_cle_present("vehicules", t))
        self.assertTrue(regles.mot_cle_present("réseaux", t))
        self.assertFalse(regles.mot_cle_present("vehiculier", t))
