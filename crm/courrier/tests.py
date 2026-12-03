"""Courrier : tri des mails, délais, rattachement, relève IMAP (simulée) et validation humaine."""

import os
from datetime import date, datetime, timezone as dt_tz
from email.message import EmailMessage
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from clients.models import Client
from marches.models import Dossier, Evenement, Piece

from .analyse import analyser, echeance_ecrite
from .models import EtatBoite, Mail
from .releve import enregistrer_message, relever

BOITE = {"IMAP_HOST": "imap.exemple.test", "IMAP_USER": "pole@exemple.test", "IMAP_PASSWORD": "factice"}
RECU = date(2026, 12, 1)


def message(expediteur="acheteur@mairie.test", objet="Bonjour", corps="Texte", pj=None, mid="<1@test>"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = expediteur, BOITE["IMAP_USER"], objet, mid
    m["Date"] = "Tue, 01 Dec 2026 09:00:00 +0300"
    m.set_content(corps)
    if pj:
        m.add_attachment(pj[1], maintype="application", subtype="pdf", filename=pj[0])
    return m.as_bytes()


class Analyse(TestCase):
    def setUp(self):
        self.c = Client.objects.create(nom="BTP Exemple", contact="Ali, ali@btp-exemple.test, 0639")
        self.d = Dossier.objects.create(nom="Réfection voirie Mamoudzou", client=self.c, reference="2026-VR-014",
                                        acheteur="Commune de Mamoudzou")

    def a(self, expediteur, objet, corps=""):
        return analyser(expediteur, objet, corps, RECU, [self.c], [self.d])

    def test_mail_sans_rapport_ecarte(self):
        self.assertFalse(self.a("promo@boutique.test", "Soldes d'hiver", "-50 % sur tout").garder)

    def test_client_reconnu_par_son_domaine(self):
        r = self.a("compta@btp-exemple.test", "Facture")
        self.assertTrue(r.garder)
        self.assertEqual(r.client, self.c)

    def test_domaine_generique_ne_suffit_pas(self):
        c2 = Client.objects.create(nom="Perso", contact="x@gmail.com")
        r = analyser("inconnu@gmail.com", "Salut", "", RECU, [c2], [])
        self.assertFalse(r.garder)

    def test_reference_du_dossier_et_complement(self):
        r = self.a("acheteur@mairie.test", "Marché 2026-VR-014 : demande de complément",
                   "Merci de nous transmettre les pièces manquantes sous 3 jours.")
        self.assertEqual(r.dossier, self.d)
        self.assertEqual(r.client, self.c)
        self.assertEqual(r.categorie, "Demande de complément")
        self.assertEqual(r.echeance, date(2026, 12, 4))
        self.assertFalse(r.echeance_a_verifier)

    def test_plateforme_et_offre_non_retenue(self):
        r = self.a("noreply@marches-publics.gouv.fr", "Information", "Votre offre n'a pas été retenue.")
        self.assertTrue(r.garder)
        self.assertEqual(r.categorie, "Offre non retenue")
        self.assertTrue(r.echeance_a_verifier)  # aucun délai écrit : proposition à vérifier

    def test_attestations_avec_date_ecrite(self):
        r = self.a("acheteur@mairie.test", "Marché 2026-VR-014 attribution",
                   "Vous êtes attributaire. Merci d'envoyer vos attestations d'assurance avant le 10 décembre 2026.")
        self.assertEqual(r.categorie, "Attribution")
        self.assertEqual(r.echeance, date(2026, 12, 10))

    def test_formats_de_delai(self):
        self.assertEqual(echeance_ecrite("au plus tard le 15/01/2027", RECU), date(2027, 1, 15))
        self.assertEqual(echeance_ecrite("dans un délai de 8 jours", RECU), date(2026, 12, 9))
        self.assertEqual(echeance_ecrite("avant le 5 janvier", RECU), date(2027, 1, 5))
        self.assertIsNone(echeance_ecrite("rien de daté", RECU))


@mock.patch.dict(os.environ, BOITE)
@override_settings(VEILLE_SYNCHRONE=True)
class Releve(TestCase):
    def setUp(self):
        self.c = Client.objects.create(nom="BTP Exemple", contact="ali@btp-exemple.test")

    def imap(self, messages, uidvalidity=b"7"):
        faux = mock.MagicMock()
        faux.select.return_value = ("OK", [b"2"])
        faux.response.return_value = ("UIDVALIDITY", [uidvalidity])

        def uid(commande, *args):
            if commande == "SEARCH":
                return "OK", [b" ".join(str(u).encode() for u in messages)]
            return "OK", [(b"1 (BODY[] {1}", messages[int(args[0])]), b")"]
        faux.uid.side_effect = uid
        return mock.patch("imaplib.IMAP4_SSL", return_value=faux), faux

    def test_releve_garde_les_utiles_en_lecture_seule(self):
        msgs = {11: message("ali@btp-exemple.test", "Pièces", "Voici le Kbis", pj=("kbis.pdf", b"%PDF-1"), mid="<a>"),
                12: message("promo@boutique.test", "Soldes", "Promo", mid="<b>"),
                13: message(BOITE["IMAP_USER"], "Copie envoyée", "consultation", mid="<c>")}
        patch, faux = self.imap(msgs)
        with patch:
            self.assertEqual(relever(), (3, 1))
        faux.select.assert_called_once_with('"INBOX"', readonly=True)
        self.assertTrue(all("PEEK" in c.args[2] for c in faux.uid.call_args_list if c.args[0] == "FETCH"))
        mail = Mail.objects.get()
        self.assertEqual((mail.client, mail.pieces_jointes.get().nom), (self.c, "kbis.pdf"))
        self.assertEqual(EtatBoite.objects.get().dernier_uid, 13)
        # Deuxième relève : on repart après le dernier UID, rien en double.
        with patch:
            relever()
        self.assertIn("UID 14:*", [c.args[2] for c in faux.uid.call_args_list if c.args[0] == "SEARCH"][-1])
        self.assertEqual(Mail.objects.count(), 1)

    def test_mauvais_mot_de_passe_enregistre_l_erreur(self):
        import imaplib
        faux = mock.MagicMock()
        faux.login.side_effect = imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        with mock.patch("imaplib.IMAP4_SSL", return_value=faux):
            from .releve import ReleveErreur
            with self.assertRaises(ReleveErreur):
                relever()
        self.assertIn("mot de passe", EtatBoite.objects.get().derniere_erreur)
        self.assertNotIn("factice", EtatBoite.objects.get().derniere_erreur)


@mock.patch.dict(os.environ, BOITE)
@override_settings(VEILLE_SYNCHRONE=True)
class Ecran(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("fouwad", password="x", is_superuser=True, is_staff=True)
        self.client.force_login(self.user)
        self.c = Client.objects.create(nom="BTP Exemple", contact="ali@btp-exemple.test")
        self.d = Dossier.objects.create(nom="Voirie lot 2", client=self.c, reference="2026-VR-014", statut="Gagné")
        self.mail = enregistrer_message(message("acheteur@mairie.test", "2026-VR-014 : attestations",
                                                "Merci d'envoyer les attestations sous 5 jours.",
                                                pj=("courrier.pdf", b"%PDF-1")), "boite")

    def test_liste_et_badge(self):
        r = self.client.get(reverse("courrier:liste"))
        self.assertContains(r, "2026-VR-014 : attestations")
        self.assertContains(r, "badge-compte")
        self.assertContains(r, "Envoyer les attestations demandées")
        self.assertNotContains(r, "factice")
        self.assertContains(self.client.get(reverse("tableau_de_bord")), "Mails à traiter")
        self.assertContains(self.client.get(reverse("reglages")), "pole@exemple.test")
        self.assertNotContains(self.client.get(reverse("reglages")), "factice")

    def test_valider_l_action(self):
        r = self.client.post(reverse("courrier:traiter", args=[self.mail.pk]),
                             {"choix": "action", "dossier": self.d.pk, "action": "Envoyer les attestations",
                              "echeance": "2026-12-06"}, follow=True)
        self.assertContains(r, "Rien à traiter")
        self.d.refresh_from_db(); self.mail.refresh_from_db()
        self.assertEqual((self.d.prochaine_action, self.d.echeance_action), ("Envoyer les attestations", date(2026, 12, 6)))
        self.assertEqual(self.mail.statut, Mail.TRAITE)
        ev = Evenement.objects.get(dossier=self.d)
        self.assertEqual(ev.type, "Demande de complément")
        self.assertIn("attestations", ev.texte)
        self.assertEqual(Piece.objects.get(dossier=self.d).categorie, "Courriers et échanges")

    def test_journal_seulement_ne_touche_pas_l_action(self):
        self.client.post(reverse("courrier:traiter", args=[self.mail.pk]),
                         {"choix": "journal", "dossier": self.d.pk, "action": "X", "echeance": "2026-12-06"})
        self.d.refresh_from_db()
        self.assertEqual(self.d.prochaine_action, "")
        self.assertEqual(Evenement.objects.filter(dossier=self.d).count(), 1)

    def test_sans_dossier_refuse(self):
        self.client.post(reverse("courrier:traiter", args=[self.mail.pk]), {"choix": "action", "dossier": ""})
        self.mail.refresh_from_db()
        self.assertEqual(self.mail.statut, Mail.A_TRAITER)

    def test_ignorer_puis_remettre(self):
        url = reverse("courrier:traiter", args=[self.mail.pk])
        self.client.post(url, {"choix": "ignorer"})
        self.mail.refresh_from_db(); self.assertEqual(self.mail.statut, Mail.IGNORE)
        self.client.post(url, {"choix": "remettre"})
        self.mail.refresh_from_db(); self.assertEqual(self.mail.statut, Mail.A_TRAITER)

    def test_relever_maintenant(self):
        with mock.patch("courrier.views.relever", return_value=(4, 1)) as rel:
            r = self.client.post(reverse("courrier:relever"), follow=True)
        rel.assert_called_once()
        self.assertContains(r, "4 mail(s) lu(s)")

    def test_piece_jointe(self):
        pj = self.mail.pieces_jointes.get()
        r = self.client.get(reverse("courrier:piece_jointe", args=[pj.pk]))
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1")
