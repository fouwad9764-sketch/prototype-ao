"""Tests des actions (avec base de données de test et fichiers dans un dossier temporaire)."""

import io
import shutil
import tempfile
import zipfile
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from clients.models import Client, DocumentCoffre
from marches import services
from marches.models import Avis, Dossier

MEDIA = tempfile.mkdtemp()


def faire_zip(fichiers: dict) -> io.BytesIO:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        for nom, contenu in fichiers.items():
            z.writestr(nom, contenu)
    tampon.seek(0)
    return tampon


@override_settings(MEDIA_ROOT=MEDIA)
class ImportDossierDepose(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def test_import_zip_range_les_pieces_et_met_a_jour_le_coffre(self):
        client = Client.objects.create(nom="BTP Exemple")
        archive = faire_zip({
            "DCE/RC.pdf": b"rc", "DCE/CCTP.pdf": b"cctp",
            "Offre/DC1.pdf": b"dc1", "Offre/Kbis.pdf": b"kbis", "Offre/attestation URSSAF.pdf": b"u",
            "Preuves de depot/accuse.pdf": b"ar", "Courriers/notification.pdf": b"n",
            "__MACOSX/._x": b"", ".DS_Store": b"",
        })
        d = services.importer_dossier_depose(nom="Voirie", client=client, statut="Déposé",
                                             date_depot=date(2026, 11, 3), archive=archive)
        cats = {p.nom: p.categorie for p in d.pieces.all()}
        self.assertEqual(len(cats), 7)
        self.assertEqual(cats["RC.pdf"], "DCE reçu")
        self.assertEqual(cats["DC1.pdf"], "Pièces déposées")
        self.assertEqual(cats["accuse.pdf"], "Preuves de dépôt")
        self.assertEqual(cats["notification.pdf"], "Courriers et échanges")
        types = set(DocumentCoffre.objects.filter(client=client).values_list("type", flat=True))
        self.assertEqual(types, {"Extrait Kbis", "Attestation de vigilance URSSAF", "DC1 / DC2 / note de capacités"})
        kbis = DocumentCoffre.objects.get(client=client, type="Extrait Kbis")
        self.assertEqual(kbis.date_fin, date(2026, 11, 3) + timedelta(days=90))
        # Le bug : il ne doit pas réapparaître comme dossier à faire
        self.assertFalse(d.a_travailler)
        self.assertTrue(all(p.faite for p in d.pastilles()))

    def test_import_refuse_un_statut_en_cours(self):
        with self.assertRaises(ValueError):
            services.importer_dossier_depose(nom="X", client=None, statut="Go", date_depot=None)


class Statuts(TestCase):
    def test_go_cree_la_checklist_une_seule_fois(self):
        d = Dossier.objects.create(nom="Nettoyage")
        services.changer_statut(d, "Go")
        n = d.exigences.count()
        self.assertGreater(n, 5)
        services.changer_statut(d, "En préparation")
        self.assertEqual(d.exigences.count(), n)
        self.assertTrue(d.journal.filter(type="Changement de statut").exists())

    def test_pastille_cochee_puis_decochee_laisse_une_trace(self):
        d = Dossier.objects.create(nom="X")
        services.basculer_etape(d, "memoire")
        services.basculer_etape(d, "memoire")
        textes = list(d.journal.filter(type="Note interne").values_list("texte", flat=True))
        self.assertIn("Pastille « Mémoire » cochée.", textes)
        self.assertIn("Pastille « Mémoire » décochée.", textes)
        self.assertNotIn("memoire", d.codes_faits())

    def test_cocher_une_etape_du_suivi_fait_avancer_le_statut(self):
        d = Dossier.objects.create(nom="X")
        self.assertTrue(services.basculer_etape(d, "suivi:depose"))
        d.refresh_from_db()
        self.assertEqual(d.statut, "Déposé")
        self.assertFalse(services.basculer_etape(d, "suivi:depose"))  # décocher
        d.refresh_from_db()
        self.assertEqual(d.statut, "Déposé")  # le statut ne recule pas


class RetenirAvis(TestCase):
    def test_retenir_cree_un_seul_dossier(self):
        client = Client.objects.create(nom="Espaces Verts Exemple", mots_cles="espaces verts, élagage")
        avis = Avis.objects.create(titre="Entretien des espaces verts", acheteur="Commune A",
                                   date_limite=date.today() + timedelta(days=19), montant=Decimal(180000))
        avis.rapprocher()
        self.assertEqual(list(avis.clients_rapproches.all()), [client])
        d1 = services.retenir_avis(avis)
        d2 = services.retenir_avis(avis)
        self.assertEqual(d1, d2)
        self.assertEqual(d1.client, client)
        self.assertEqual(d1.date_limite, avis.date_limite)
        avis.refresh_from_db()
        self.assertEqual(avis.statut, Avis.DOSSIER_CREE)


class Reconnaissance(TestCase):
    def test_type_coffre(self):
        self.assertEqual(services.type_coffre("Extrait_K-bis_2026.pdf"), "Extrait Kbis")
        self.assertEqual(services.type_coffre("RIB.pdf"), "RIB")
        self.assertIsNone(services.type_coffre("lettre d'attribution.pdf"))
        self.assertIsNone(services.type_coffre("memoire technique.docx"))

    def test_rc_pro_n_est_pas_le_reglement(self):
        self.assertEqual(services.categorie_depuis_chemin("RC pro.pdf"), "Pièces déposées")
        self.assertEqual(services.categorie_depuis_chemin("RC.pdf"), "DCE reçu")
        self.assertEqual(services.categorie_depuis_chemin("Marché/offre.pdf"), "Pièces déposées")

    def test_piece_deposee_sans_client_ne_plante_pas(self):
        d = Dossier.objects.create(nom="Sans client")
        with override_settings(MEDIA_ROOT=MEDIA):
            services.ranger_piece(d, "Pièces déposées", "Kbis.pdf", ContentFile(b"x"))
        self.assertEqual(DocumentCoffre.objects.count(), 0)
