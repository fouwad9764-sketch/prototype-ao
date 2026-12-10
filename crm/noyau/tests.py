"""Reprise de l'ancienne appli : on fabrique une ancienne base au même format (tables + JSON chiffré)."""

import base64
import json
import sqlite3
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from cryptography.fernet import Fernet
from noyau.outils_tests import membre
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from clients.models import Client, DocumentCoffre
from marches.models import Avis, Dossier, Piece
from noyau.models import FichierStocke, ParametreRepris
import os
from unittest import mock

from noyau.reprise import RepriseErreur, etat_reprise, reprendre, sources_reprise

SCHEMA = [
    "CREATE TABLE clients (id TEXT PRIMARY KEY, nom TEXT, contenu TEXT, cree_le TEXT, maj_le TEXT, maj_par TEXT)",
    "CREATE TABLE dossiers (id TEXT PRIMARY KEY, client_id TEXT, nom TEXT, statut TEXT, date_limite TEXT, "
    "contenu TEXT, cree_le TEXT, maj_le TEXT, maj_par TEXT)",
    "CREATE TABLE parametres (cle TEXT PRIMARY KEY, contenu TEXT, maj_le TEXT, maj_par TEXT)",
]


def fabriquer_ancienne_base(chemin: Path, cle: str) -> None:
    f = Fernet(cle.encode())
    c = lambda v: f.encrypt(json.dumps(v, ensure_ascii=False).encode()).decode()  # noqa: E731
    fichier = lambda nom, octets: c({"nom": nom, "b64": base64.b64encode(octets).decode()})  # noqa: E731
    cnx = sqlite3.connect(chemin)
    for r in SCHEMA:
        cnx.execute(r)
    client = {
        "fiche": "Ancienne fiche en texte libre",
        "structure": {"identite": {"Raison sociale": "BTP Exemple", "Forme juridique": "SAS",
                                   "Activité principale": "Voirie", "E-mail de contact": "contact@btp.exemple"},
                      "chiffres": [{"Exercice": "2024", "CA global HT": "980 000 €"},
                                   {"Exercice": "2025", "CA global HT": "1 200 000 €"}],
                      "references": [{"Année": "2025", "Acheteur": "Commune A", "Objet": "Voirie"}], "notes": ""},
        "veille": {"statut": "Partiel", "mots_cles": ["voirie", "réseaux"], "manque": "URSSAF"},
        "coffre": [{"id": "c1", "type": "Extrait Kbis", "fichier": "kbis.pdf", "date_doc": "2026-11-01",
                    "fin": "2027-01-30"},
                   {"id": "c2", "type": "Certification / qualification (Qualibat, Qualifelec, Qualiopi…)",
                    "fichier": "qualibat.pdf", "date_doc": "", "fin": ""}],
    }
    cnx.execute("INSERT INTO clients VALUES ('a1', 'BTP Exemple', ?, '', '', '')", (c(client),))
    dossier = {
        "fiche_flash": "# Fiche flash\nAnalyse du DCE…", "go_no_go": "GO", "dc1_dc2": {"x": 1},
        "pieces": [{"nom": "RC.pdf", "texte": "Règlement…"}],
        "suivi": {"acheteur": "Commune B", "reference": "2026-18", "montant": "250 000 €",
                  "etapes": {"Avis repéré": "2026-10-01", "Go décidé": "2026-10-05", "Dossier déposé": "2026-11-03"},
                  "journal": [{"id": "e1", "date": "2026-11-03", "type": "Dépôt sur la plateforme",
                               "texte": "Déposé sur PLACE", "fichier": "ar.pdf", "par": "Fouwad",
                               "saisi_le": "03/11/2026 10:00"}],
                  "pieces": [{"id": "p1", "categorie": "Preuves de dépôt", "fichier": "accuse.pdf"},
                             {"id": "p2", "categorie": "Pièces déposées", "fichier": "perdu.pdf"}],
                  "prochaine_action": "Relancer", "echeance": "2026-12-10"},
    }
    cnx.execute("INSERT INTO dossiers VALUES ('d1', 'a1', 'Voirie lot 2', 'Déposé', '15/11/2026', ?, '', '', '')",
                (c(dossier),))
    params = {
        "coffre_c1": fichier("kbis.pdf", b"%PDF kbis"),
        "pdos_p1": fichier("accuse.pdf", b"%PDF ar"),
        "suivi_e1": fichier("ar.pdf", b"%PDF ar2"),
        "veille_avis": c([{"acheteur": "Commune C", "intitule": "Travaux de voirie", "date_limite": "20/12/2026 12:00",
                           "montant": "300 000 €", "source": "BOAMP", "reference": "BOAMP 26-1", "statut": "Retenu"},
                          {"acheteur": "Commune D", "intitule": "Nettoyage", "source": "FMM_2026-11-30.pdf",
                           "statut": "Écarté"}]),
        "infos_devis": c({"mentions": "TVA non applicable"}),
    }
    for k, v in params.items():
        cnx.execute("INSERT INTO parametres VALUES (?, ?, '', '')", (k, v))
    cnx.commit()
    cnx.close()


class AvecAncienneBase(TestCase):
    def setUp(self):
        self.dossier_tmp = tempfile.TemporaryDirectory()
        self.media = tempfile.TemporaryDirectory()
        self.cle = Fernet.generate_key().decode()
        self.base = Path(self.dossier_tmp.name) / "ancienne.sqlite"
        fabriquer_ancienne_base(self.base, self.cle)
        self.url = f"sqlite:///{self.base}"

    def tearDown(self):
        self.dossier_tmp.cleanup()
        self.media.cleanup()


class Reprise(AvecAncienneBase):
    def test_reprise_complete(self):
        with override_settings(MEDIA_ROOT=self.media.name):
            bilan = reprendre(self.url, self.cle)
        c = Client.objects.get(ancien_id="a1")
        self.assertEqual((c.forme, c.activite), ("SAS", "Voirie"))
        self.assertEqual((c.ca_n1, c.ca_n2, c.ca_n3), (Decimal(1200000), Decimal(980000), None))
        self.assertEqual(c.liste_mots_cles(), ["voirie", "réseaux"])
        self.assertIn("contact@btp.exemple", c.contact)
        self.assertIn("Ancienne fiche", c.notes)
        self.assertEqual(c.fiche()["references"][0]["Acheteur"], "Commune A")
        self.assertEqual([x["titre"] for x in c.sections_fiche()], ["Identité", "Chiffres clés", "Références"])
        self.client.force_login(membre("t", password="x"))
        page = self.client.get(c.get_absolute_url())
        self.assertContains(page, "Commune A")
        types = set(DocumentCoffre.objects.values_list("type", flat=True))
        self.assertEqual(types, {"Extrait Kbis", "Certification / qualification"})
        self.assertTrue(DocumentCoffre.objects.get(type="Extrait Kbis").fichier)

        d = Dossier.objects.get(ancien_id="d1")
        self.assertEqual((d.client, d.statut, d.acheteur), (c, "Déposé", "Commune B"))
        self.assertEqual(d.date_limite, date(2026, 11, 15))
        self.assertEqual(d.date_depot, date(2026, 11, 3))
        self.assertEqual(d.montant, Decimal(250000))
        self.assertFalse(d.a_travailler)
        self.assertTrue(all(p.faite for p in d.pastilles()))
        self.assertIn("Fiche flash", json.loads(d.archive_analyse)["fiche_flash"])
        self.assertEqual(set(Piece.objects.values_list("nom", flat=True)), {"accuse.pdf", "ar.pdf"})
        self.assertEqual(d.journal.get().par_nom, "Fouwad")
        self.assertTrue(any("perdu.pdf" in a for a in bilan.avertissements))

        avis = {a.source: a for a in Avis.objects.all()}
        self.assertEqual(avis["BOAMP"].reference, "26-1")
        self.assertEqual(avis["BOAMP"].statut, "Retenu")
        self.assertEqual(list(avis["BOAMP"].clients_rapproches.all()), [c])
        self.assertEqual(avis["FMM"].statut, "Écarté")
        self.assertTrue(ParametreRepris.objects.filter(cle="infos_devis").exists())

    def test_relancer_ne_cree_pas_de_doublon(self):
        with override_settings(MEDIA_ROOT=self.media.name):
            reprendre(self.url, self.cle)
            bilan = reprendre(self.url, self.cle)
        self.assertEqual((bilan.clients, bilan.dossiers, bilan.avis), (0, 0, 0))
        self.assertEqual(Client.objects.count(), 1)
        self.assertEqual(Dossier.objects.count(), 1)

    def test_mode_essai_n_enregistre_rien(self):
        with override_settings(MEDIA_ROOT=self.media.name):
            bilan = reprendre(self.url, self.cle, essai=True)
        self.assertEqual(bilan.clients, 1)
        self.assertEqual(Client.objects.count(), 0)
        self.assertEqual(list(Path(self.media.name).rglob("*.pdf")), [])
        self.assertEqual(FichierStocke.objects.count(), 0)

    def test_mauvaise_cle(self):
        with self.assertRaises(RepriseErreur):
            reprendre(self.url, Fernet.generate_key().decode())


@override_settings(VEILLE_SYNCHRONE=True)
class EcranReprise(AvecAncienneBase):
    def test_reserve_a_l_administrateur(self):
        self.client.force_login(membre("simple", password="x"))
        self.assertEqual(self.client.get("/reprise/").status_code, 302)

    def test_essai_puis_reprise_depuis_l_ecran(self):
        self.client.force_login(get_user_model().objects.create_superuser("chef", password="x"))
        page = self.client.get("/reprise/")
        self.assertContains(page, "Aucune reprise lancée")
        self.assertContains(page, "❌")
        env = {"ANCIENNE_DATABASE_URL": self.url, "ANCIENNE_CLE_CHIFFREMENT": self.cle}
        with mock.patch.dict(os.environ, env), override_settings(MEDIA_ROOT=self.media.name):
            self.client.post("/reprise/lancer/", {"mode": "essai"})
            self.assertEqual(Client.objects.count(), 0)
            page = self.client.get("/reprise/")
            self.assertContains(page, "Essai — Terminée")
            self.assertContains(page, "Clients repris : 1")
            self.client.post("/reprise/lancer/", {"mode": "reelle"})
        self.assertEqual(Client.objects.count(), 1)
        self.assertEqual(etat_reprise()["statut"], "Terminée")

    def test_erreur_affichee(self):
        self.client.force_login(get_user_model().objects.create_superuser("chef", password="x"))
        env = {"ANCIENNE_DATABASE_URL": self.url, "ANCIENNE_CLE_CHIFFREMENT": Fernet.generate_key().decode()}
        with mock.patch.dict(os.environ, env):
            self.client.post("/reprise/lancer/", {"mode": "essai"})
        self.assertContains(self.client.get("/reprise/"), "Erreur")


class StockageEnBase(TestCase):
    def test_fichier_chiffre_relu_et_servi(self):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage
        nom = default_storage.save("clients/1/coffre/kbis.pdf", ContentFile(b"%PDF secret du client"))
        ligne = FichierStocke.objects.get(nom=nom)
        self.assertNotIn(b"secret du client", bytes(ligne.contenu))  # chiffré dans la base
        self.assertEqual(default_storage.size(nom), 21)
        self.assertEqual(default_storage.open(nom).read(), b"%PDF secret du client")
        # même nom : le second fichier ne remplace pas le premier
        autre = default_storage.save("clients/1/coffre/kbis.pdf", ContentFile(b"autre"))
        self.assertNotEqual(autre, nom)
        self.assertEqual(default_storage.listdir("clients/1/coffre")[1], ["kbis.pdf", autre.rsplit("/", 1)[-1]]
                         if autre > nom else [autre.rsplit("/", 1)[-1], "kbis.pdf"])
        self.client.force_login(membre("t", password="x"))
        reponse = self.client.get(default_storage.url(nom))
        self.assertEqual(b"".join(reponse.streaming_content), b"%PDF secret du client")
        self.assertEqual(self.client.get("/fichiers/inconnu.pdf").status_code, 404)
        default_storage.delete(nom)
        self.assertFalse(default_storage.exists(nom))


class RemplacementDeLAncienneAppli(TestCase):
    def test_sans_variables_anciennes_on_lit_la_meme_base_avec_la_meme_cle(self):
        env = {"SCALINGO_POSTGRESQL_URL": "postgres://base-commune", "CLE_CHIFFREMENT": "cle-commune"}
        with mock.patch.dict(os.environ, env, clear=False):
            for v in ("ANCIENNE_DATABASE_URL", "ANCIENNE_CLE_CHIFFREMENT", "DATABASE_URL"):
                os.environ.pop(v, None)
            self.assertEqual(sources_reprise(), ("postgres://base-commune", "cle-commune", True))
            os.environ["ANCIENNE_DATABASE_URL"] = "postgres://autre"
            self.assertEqual(sources_reprise(), ("postgres://autre", "cle-commune", False))

    def test_mot_de_passe_faible_ne_bloque_pas_la_mise_en_ligne(self):
        from io import StringIO

        from django.core.management import call_command
        sortie = StringIO()
        with mock.patch.dict(os.environ, {"ADMIN_IDENTIFIANT": "fouwad", "ADMIN_PASSWORD": "1234"}):
            call_command("creer_admin", stdout=sortie)
        self.assertIn("mot de passe faible", sortie.getvalue())
        self.assertTrue(get_user_model().objects.get(username="fouwad").check_password("1234"))


class Reglages(TestCase):
    def setUp(self):
        self.chef = get_user_model().objects.create_superuser("fouwad", password="Mot-de-passe-1", first_name="Fouwad")

    def test_creer_un_compte_puis_le_desactiver(self):
        self.client.force_login(self.chef)
        rep = self.client.post("/reglages/comptes/nouveau/", {
            "first_name": "Ziyadi", "last_name": "", "username": "ziyadi", "email": "",
            "password1": "Provisoire-2026", "password2": "Provisoire-2026"})
        self.assertRedirects(rep, "/reglages/")
        z = get_user_model().objects.get(username="ziyadi")
        self.assertFalse(z.is_superuser)
        self.assertTrue(z.check_password("Provisoire-2026"))
        self.assertContains(self.client.get("/reglages/"), "ziyadi")
        self.client.post(f"/reglages/comptes/{z.pk}/activer/")
        z.refresh_from_db()
        self.assertFalse(z.is_active)
        self.client.post(f"/reglages/comptes/{self.chef.pk}/activer/")  # pas soi-même
        self.chef.refresh_from_db()
        self.assertTrue(self.chef.is_active)

    def test_un_utilisateur_change_son_mot_de_passe_mais_ne_cree_pas_de_compte(self):
        u = membre("ziyadi", password="Provisoire-2026")
        self.client.force_login(u)
        page = self.client.get("/reglages/")
        self.assertNotContains(page, "Créer un compte")
        self.assertEqual(self.client.get("/reglages/comptes/nouveau/").status_code, 302)
        rep = self.client.post("/reglages/", {"old_password": "Provisoire-2026", "new_password1": "Mon-Nouveau-77",
                                              "new_password2": "Mon-Nouveau-77"})
        self.assertRedirects(rep, "/reglages/")
        u.refresh_from_db()
        self.assertTrue(u.check_password("Mon-Nouveau-77"))


class EcheancesDuTableauDeBord(TestCase):
    def test_action_d_un_dossier_gagne_et_action_en_retard_affichees(self):
        from datetime import timedelta

        from django.utils import timezone

        from marches.models import Dossier
        aujourd_hui = timezone.localdate()
        Dossier.objects.create(nom="Voirie lot 2", statut="Gagné", prochaine_action="Envoyer les attestations d'assurance",
                               echeance_action=aujourd_hui + timedelta(days=6))
        Dossier.objects.create(nom="École", statut="Déposé", prochaine_action="Répondre à la demande de complément",
                               echeance_action=aujourd_hui - timedelta(days=1))
        Dossier.objects.create(nom="Perdu", statut="Perdu", prochaine_action="Rien", echeance_action=aujourd_hui)
        self.client.force_login(membre("t", password="x"))
        page = self.client.get("/")
        self.assertContains(page, "Envoyer les attestations d&#x27;assurance")
        self.assertContains(page, "en retard depuis le")
        self.assertNotContains(page, "Rien</a>")


class DroitsParPole(TestCase):
    def setUp(self):
        self.chef = get_user_model().objects.create_superuser("fouwad", password="Mot-de-passe-1", first_name="Fouwad")

    def test_facturation_seule_ne_voit_pas_les_marches(self):
        z = membre("zaina", poles=("facturation",), password="x", first_name="Zaina")
        self.client.force_login(z)
        self.assertRedirects(self.client.get("/"), "/facturation/")
        accueil = self.client.get("/facturation/")
        self.assertContains(accueil, "Facturation")
        self.assertNotContains(accueil, "Marchés publics")
        for url in ("/marches-publics/dossiers/", "/clients/", "/courrier/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_administrateur_voit_tout(self):
        self.client.force_login(self.chef)
        self.assertEqual(self.client.get("/clients/").status_code, 200)
        self.assertContains(self.client.get("/"), "Marchés publics")

    def test_creer_un_compte_avec_ses_poles_puis_changer_ses_droits(self):
        from .models import Pole
        self.client.force_login(self.chef)
        fact = Pole.objects.get(code="facturation")
        self.client.post("/reglages/comptes/nouveau/", {
            "first_name": "Zaina", "last_name": "", "username": "zaina", "email": "",
            "password1": "Provisoire-2026", "password2": "Provisoire-2026", "poles": [fact.pk]})
        z = get_user_model().objects.get(username="zaina")
        self.assertEqual(z.codes_poles(), {"facturation"})
        self.assertTrue(z.doit_changer_mdp)
        mp = Pole.objects.get(code="marches-publics")
        self.client.post(f"/reglages/comptes/{z.pk}/droits/", {"poles": [fact.pk, mp.pk]})
        z = get_user_model().objects.get(username="zaina")
        self.assertEqual(z.codes_poles(), {"facturation", "marches-publics"})
        self.assertFalse(z.is_superuser)

    def test_on_ne_retire_pas_ses_propres_droits_admin(self):
        self.client.force_login(self.chef)
        rep = self.client.post(f"/reglages/comptes/{self.chef.pk}/droits/", {"poles": []})
        self.assertContains(rep, "propres droits")
        self.chef.refresh_from_db()
        self.assertTrue(self.chef.is_superuser)

    def test_un_non_admin_ne_change_pas_les_droits(self):
        u = membre("ambdil", password="x")
        self.client.force_login(u)
        self.client.post(f"/reglages/comptes/{u.pk}/droits/", {"poles": [], "is_superuser": "on"})
        u.refresh_from_db()
        self.assertFalse(u.is_superuser)


class MotDePasseProvisoire(TestCase):
    def test_premiere_connexion_oblige_a_changer(self):
        u = membre("ziyadi", password="Provisoire-2026")
        u.doit_changer_mdp = True
        u.save()
        self.client.force_login(u)
        self.assertRedirects(self.client.get("/marches-publics/dossiers/"), "/mot-de-passe-provisoire/")
        self.assertRedirects(self.client.get("/reglages/"), "/mot-de-passe-provisoire/")
        rep = self.client.post("/mot-de-passe-provisoire/", {"new_password1": "Mon-Secret-2027",
                                                             "new_password2": "Mon-Secret-2027"})
        self.assertRedirects(rep, "/")
        u.refresh_from_db()
        self.assertFalse(u.doit_changer_mdp)
        self.assertTrue(u.check_password("Mon-Secret-2027"))
        self.assertEqual(self.client.get("/marches-publics/dossiers/").status_code, 200)

    def test_mot_de_passe_remis_par_l_admin_est_provisoire(self):
        chef = get_user_model().objects.create_superuser("chef", password="x")
        u = membre("zaina", password="x")
        self.client.force_login(chef)
        self.client.post(f"/reglages/comptes/{u.pk}/mot-de-passe/", {"new_password1": "Autre-Provisoire-9",
                                                                     "new_password2": "Autre-Provisoire-9"})
        u.refresh_from_db()
        self.assertTrue(u.doit_changer_mdp)


class IdeesEtSoucis(TestCase):
    def test_signaler_puis_copier_pour_claude(self):
        from noyau.models import Retour
        from noyau.outils_tests import membre
        self.client.force_login(membre("zaina", poles=("facturation",), first_name="Zaina"))
        r = self.client.post("/idees-et-soucis/nouveau/", {"texte": "Le bouton X ne marche pas", "page": "/rh/"})
        self.assertEqual(r.status_code, 302)
        ret = Retour.objects.get()
        self.assertEqual(ret.page, "/rh/")
        page = self.client.get("/idees-et-soucis/")
        self.assertContains(page, "Copier pour Claude")
        self.assertContains(page, "Le bouton X ne marche pas")
        self.client.post(f"/idees-et-soucis/{ret.pk}/traite/")
        ret.refresh_from_db()
        self.assertEqual(ret.statut, "Traité")
        self.assertNotContains(self.client.get("/idees-et-soucis/"), "Copier pour Claude")

    def test_page_externe_refusee(self):
        from noyau.outils_tests import membre
        self.client.force_login(membre("u"))
        r = self.client.post("/idees-et-soucis/nouveau/", {"texte": "x", "page": "https://ailleurs.example/"})
        self.assertEqual(r.url, "/idees-et-soucis/")


class PageExpiree(TestCase):
    """Un formulaire envoyé depuis un vieil onglet (jeton CSRF périmé) affiche une explication en français."""

    def setUp(self):
        from django.test import Client as Navigateur
        self.nav = Navigateur(enforce_csrf_checks=True)
        self.nav.force_login(membre("fouwad"))

    def test_formulaire_perime(self):
        r = self.nav.post("/idees-et-soucis/nouveau/", {"texte": "x"}, HTTP_REFERER="http://testserver/clients/")
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "restée ouverte trop longtemps", status_code=403)
        self.assertContains(r, 'href="http://testserver/clients/"', status_code=403)
        self.assertNotContains(r, "La vérification CSRF", status_code=403)

    def test_retour_vers_un_autre_site_refuse(self):
        r = self.nav.post("/idees-et-soucis/nouveau/", {"texte": "x"}, HTTP_REFERER="https://exemple.com/")
        self.assertContains(r, 'href="/"', status_code=403)

    def test_formulaire_htmx(self):
        r = self.nav.post("/idees-et-soucis/nouveau/", {"texte": "x"}, HTTP_HX_REQUEST="true",
                          HTTP_REFERER="http://testserver/clients/")
        self.assertEqual(r["HX-Redirect"], "/page-expiree/?retour=http%3A%2F%2Ftestserver%2Fclients%2F")
        r = self.nav.get(r["HX-Redirect"])
        self.assertContains(r, 'href="http://testserver/clients/"')
