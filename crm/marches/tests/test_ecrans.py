"""Chaque écran s'affiche, et le parcours principal fonctionne de bout en bout."""

import shutil
import tempfile
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from clients.models import Client
from marches.models import Avis, Dossier

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class Ecrans(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = get_user_model().objects.create_user("fouwad", password="un-mot-de-passe-solide-42",
                                                         first_name="Fouwad")
        self.client.force_login(self.user)
        self.c = Client.objects.create(nom="BTP Exemple", mots_cles="voirie", notes="secret client")

    def test_connexion_obligatoire(self):
        self.client.logout()
        r = self.client.get(reverse("marches:dossiers"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("connexion"), r["Location"])
        self.assertEqual(self.client.get(reverse("connexion")).status_code, 200)

    def test_tous_les_ecrans_s_affichent(self):
        d = Dossier.objects.create(nom="Voirie lot 2", client=self.c, date_limite=date.today() + timedelta(days=4))
        Avis.objects.create(titre="Travaux de voirie")
        urls = [reverse("tableau_de_bord"), reverse("clients:liste"), reverse("clients:nouveau"),
                reverse("clients:fiche", args=[self.c.pk]), reverse("clients:relance", args=[self.c.pk]),
                reverse("marches:veille"), reverse("marches:veille") + "?filtre=retenus&prioritaires=1",
                reverse("marches:avis_nouveau"), reverse("marches:dossiers"), reverse("marches:dossier_nouveau"),
                reverse("marches:suivi"), reverse("marches:suivi_import"),
                reverse("marches:compte_rendu") + f"?client={self.c.pk}",
                reverse("marches:suivi_dossier", args=[d.pk]), reverse("marches:dossier_modifier", args=[d.pk])]
        urls += [reverse("marches:dossier", args=[d.pk]) + f"?phase={p}" for p in ("Analyser", "Rédiger", "Déposer")]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_parcours_avis_vers_depot(self):
        avis = Avis.objects.create(titre="Travaux de voirie communale", date_limite=date.today() + timedelta(days=20))
        avis.rapprocher()
        r = self.client.post(reverse("marches:avis_retenir", args=[avis.pk]))
        d = Dossier.objects.get(avis=avis)
        self.assertRedirects(r, d.get_absolute_url())
        self.assertEqual(d.client, self.c)
        self.client.post(reverse("marches:dossier_piece", args=[d.pk]),
                         {"categorie": "DCE reçu", "fichier": SimpleUploadedFile("RC.pdf", b"%PDF")})
        self.client.post(reverse("marches:dossier_statut", args=[d.pk]), {"statut": "Go"})
        d.refresh_from_db()
        self.assertEqual(d.statut, "Go")
        self.assertTrue(d.exigences.exists())
        self.assertContains(self.client.get(reverse("marches:dossiers")), "Travaux de voirie communale")
        r = self.client.post(reverse("marches:dossier_statut", args=[d.pk]),
                             {"statut": "Déposé", "date_depot": date.today().isoformat()})
        self.assertRedirects(r, reverse("marches:suivi_dossier", args=[d.pk]))
        self.assertNotContains(self.client.get(reverse("marches:dossiers")), "Travaux de voirie communale")
        self.assertContains(self.client.get(reverse("marches:suivi")), "Travaux de voirie communale")

    def test_import_zip_par_l_ecran(self):
        import io
        import zipfile
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as z:
            z.writestr("DCE/RC.pdf", b"x")
            z.writestr("Kbis.pdf", b"x")
        r = self.client.post(reverse("marches:suivi_import"), {
            "nom": "Gardiennage", "client": self.c.pk, "statut": "Déposé", "date_depot": "2026-11-03",
            "archive": SimpleUploadedFile("dossier.zip", tampon.getvalue(), content_type="application/zip")})
        d = Dossier.objects.get(nom="Gardiennage")
        self.assertRedirects(r, reverse("marches:suivi_dossier", args=[d.pk]))
        self.assertNotContains(self.client.get(reverse("marches:dossiers")), "Gardiennage")
        r = self.client.get(reverse("marches:dossier", args=[d.pk]))
        self.assertNotContains(r, 'class="pastille "')  # aucune pastille grise

    def test_zip_abime_affiche_un_message(self):
        r = self.client.post(reverse("marches:suivi_import"), {
            "nom": "Abîmé", "statut": "Déposé",
            "archive": SimpleUploadedFile("x.zip", b"pas un zip", content_type="application/zip")}, follow=True)
        self.assertContains(r, "Import impossible")
        self.assertFalse(Dossier.objects.filter(nom="Abîmé").exists())

    def test_notes_chiffrees_en_base(self):
        with connection.cursor() as cur:
            cur.execute("SELECT notes FROM clients_client WHERE id = %s", [self.c.pk])
            brut = cur.fetchone()[0]
        self.assertTrue(brut.startswith("fernet:"))
        self.assertNotIn("secret", brut)
        self.assertEqual(Client.objects.get(pk=self.c.pk).notes, "secret client")

    def test_ecarter_en_htmx(self):
        avis = Avis.objects.create(titre="Fournitures")
        r = self.client.post(reverse("marches:avis_ecarter", args=[avis.pk]), HTTP_HX_REQUEST="true")
        self.assertContains(r, "Écarté")
        avis.refresh_from_db()
        self.assertEqual(avis.statut, Avis.ECARTE)


class CorrectionsDu3Decembre(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user("t", password="x"))

    def test_avis_depasse_hors_de_a_traiter_et_bouton_fichier(self):
        from datetime import date, timedelta

        from marches.models import Avis
        Avis.objects.create(source="BOAMP", reference="1", titre="Avis passé", date_limite=date.today() - timedelta(days=1))
        Avis.objects.create(source="BOAMP", reference="2", titre="Avis à venir", date_limite=date.today() + timedelta(days=20))
        page = self.client.get("/marches-publics/veille/")
        self.assertNotContains(page, "Avis passé")
        self.assertContains(page, "Avis à venir")
        self.assertContains(page, "À traiter · 1")
        self.assertContains(page, 'class="choix-fichier"')
        self.assertNotContains(page, 'Bouton « Choisir')
        self.assertContains(page, 'accept=".pdf,application/pdf"')

    def test_libelle_date_depassee(self):
        from datetime import date, timedelta

        from marches import regles
        p = regles.priorite(date.today() - timedelta(days=1), "Complet")
        self.assertIn("date limite dépassée", p.raisons_ko)
