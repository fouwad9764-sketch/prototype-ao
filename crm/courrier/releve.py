"""Relève de la boîte mail en IMAP, en LECTURE SEULE : rien n'est supprimé, déplacé ni marqué « lu ».

Réglages (variables Scalingo, jamais dans le code) : IMAP_HOST, IMAP_USER, IMAP_PASSWORD, IMAP_PORT (993),
IMAP_DOSSIER (INBOX). Sans IMAP_…, on reprend SMTP_HOST / SMTP_USER / SMTP_PASSWORD de l'ancienne appli
(chez LWS, la même adresse sert à envoyer et à lire).
"""

import email
import imaplib
import os
import re
import ssl
from datetime import datetime, timedelta, timezone as dt_tz
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from html import unescape

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from clients.models import Client
from marches.models import Dossier

from .analyse import analyser
from .models import EtatBoite, Mail, PieceJointe

JOURS_PREMIERE_LECTURE = 30
MAX_PAR_RELEVE = 300
TAILLE_MAX_PJ = 10 * 1024 * 1024
TAILLE_MAX_CORPS = 20_000


class ReleveErreur(Exception):
    pass


def reglages() -> dict:
    hote = os.getenv("IMAP_HOST") or os.getenv("SMTP_HOST", "")
    if hote and not os.getenv("IMAP_HOST"):
        hote = re.sub(r"^smtp\.", "imap.", hote)  # smtp.exemple.fr -> imap.exemple.fr ; mail.exemple.fr reste tel quel
    return {
        "hote": hote,
        "port": int(os.getenv("IMAP_PORT") or 993),
        "utilisateur": os.getenv("IMAP_USER") or os.getenv("SMTP_USER", ""),
        "mot_de_passe": os.getenv("IMAP_PASSWORD") or os.getenv("SMTP_PASSWORD", ""),
        "dossier": os.getenv("IMAP_DOSSIER") or "INBOX",
    }


def configure() -> bool:
    r = reglages()
    return bool(r["hote"] and r["utilisateur"] and r["mot_de_passe"])


def _decoder(valeur) -> str:
    if not valeur:
        return ""
    try:
        return str(make_header(decode_header(valeur)))
    except Exception:  # noqa: BLE001 — en-tête mal formé : on garde le brut
        return str(valeur)


def _texte(msg) -> tuple[str, list]:
    """Corps en texte simple + pièces jointes [(nom, octets)]."""
    morceaux_texte, morceaux_html, pjs = [], [], []
    for partie in msg.walk():
        if partie.is_multipart():
            continue
        nom = partie.get_filename()
        dispo = (partie.get("Content-Disposition") or "").lower()
        if nom or "attachment" in dispo:
            octets = partie.get_payload(decode=True) or b""
            if octets and len(octets) <= TAILLE_MAX_PJ:
                pjs.append((_decoder(nom) or "piece-jointe", octets))
            continue
        charset = partie.get_content_charset() or "utf-8"
        try:
            contenu = (partie.get_payload(decode=True) or b"").decode(charset, errors="replace")
        except LookupError:
            contenu = (partie.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
        if partie.get_content_type() == "text/plain":
            morceaux_texte.append(contenu)
        elif partie.get_content_type() == "text/html":
            morceaux_html.append(contenu)
    if morceaux_texte:
        texte = "\n".join(morceaux_texte)
    else:
        html = "\n".join(morceaux_html)
        html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
        html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
        texte = unescape(re.sub(r"<[^>]+>", " ", html))
    texte = re.sub(r"[ \t\xa0]+", " ", texte)
    texte = re.sub(r"\n\s*\n\s*\n+", "\n\n", texte).strip()
    return texte[:TAILLE_MAX_CORPS], pjs


def enregistrer_message(brut: bytes, boite: str, clients=None, dossiers=None) -> Mail | None:
    """Analyse un message ; le garde (et ses pièces jointes) s'il est utile. Renvoie le Mail ou None."""
    msg = email.message_from_bytes(brut)
    message_id = (msg.get("Message-ID") or "").strip()[:300]
    nom, adresse = parseaddr(_decoder(msg.get("From")))
    objet = _decoder(msg.get("Subject"))
    try:
        recu = parsedate_to_datetime(msg.get("Date"))
        recu = recu if recu.tzinfo else recu.replace(tzinfo=dt_tz.utc)
    except (TypeError, ValueError):
        recu = timezone.now()
    if not message_id:
        message_id = f"<sans-id-{adresse}-{recu.isoformat()}-{hash(objet)}>"[:300]
    if Mail.objects.filter(message_id=message_id).exists():
        return None
    if adresse.lower() == reglages()["utilisateur"].lower():
        return None  # mail envoyé par soi-même (copie) : pas une demande reçue
    corps, pjs = _texte(msg)
    clients = list(Client.objects.all()) if clients is None else clients
    dossiers = list(Dossier.objects.exclude(statut__in=("Perdu", "Abandonné", "No-go"))) if dossiers is None else dossiers
    r = analyser(adresse, objet, corps, timezone.localtime(recu).date(), clients, dossiers)
    if not r.garder:
        return None
    with transaction.atomic():
        mail = Mail.objects.create(
            message_id=message_id, boite=boite, expediteur_nom=nom[:200], expediteur=adresse[:200], objet=objet,
            corps=corps, recu_le=recu, client=r.client, dossier=r.dossier, categorie=r.categorie,
            action_proposee=r.action[:300], echeance_proposee=r.echeance, echeance_a_verifier=r.echeance_a_verifier,
            raison=r.raison[:300])
        for nom_pj, octets in pjs:
            pj = PieceJointe(mail=mail, nom=nom_pj[:255], taille=len(octets))
            pj.fichier.save(nom_pj[:120], ContentFile(octets), save=False)
            pj.save()
    return mail


def _connexion(r: dict):
    try:
        cnx = imaplib.IMAP4_SSL(r["hote"], r["port"], ssl_context=ssl.create_default_context(), timeout=30)
        cnx.login(r["utilisateur"], r["mot_de_passe"])
    except imaplib.IMAP4.error as exc:
        raise ReleveErreur("Connexion refusée par la boîte mail : vérifie l'adresse et le mot de passe "
                           "(variables IMAP_… ou SMTP_… sur Scalingo).") from exc
    except OSError as exc:
        raise ReleveErreur(f"Serveur mail injoignable ({r['hote']}:{r['port']}). Vérifie IMAP_HOST.") from exc
    return cnx


def relever() -> tuple[int, int]:
    """Lit les nouveaux messages. Renvoie (nb lus, nb gardés). Ne modifie jamais la boîte."""
    if not configure():
        raise ReleveErreur("La boîte mail n'est pas configurée (variables IMAP_… ou SMTP_… sur Scalingo).")
    r = reglages()
    boite = f"{r['utilisateur']}/{r['dossier']}"
    etat, _ = EtatBoite.objects.get_or_create(boite=boite)
    try:
        cnx = _connexion(r)
    except ReleveErreur as exc:
        etat.derniere_erreur, etat.derniere_lecture = str(exc), timezone.now()
        etat.save()
        raise
    lus = gardes = 0
    try:
        typ, donnees = cnx.select(f'"{r["dossier"]}"', readonly=True)
        if typ != "OK":
            raise ReleveErreur(f"Dossier « {r['dossier']} » introuvable dans la boîte.")
        typ, val = cnx.response("UIDVALIDITY")
        uidvalidity = (val[0].decode() if val and val[0] else "")
        if uidvalidity != etat.uidvalidity:  # première lecture, ou boîte réorganisée : on repart des 30 derniers jours
            etat.uidvalidity, etat.dernier_uid = uidvalidity, 0
        if etat.dernier_uid:
            typ, res = cnx.uid("SEARCH", None, f"UID {etat.dernier_uid + 1}:*")
        else:
            depuis = (timezone.now() - timedelta(days=JOURS_PREMIERE_LECTURE)).strftime("%d-%b-%Y")
            typ, res = cnx.uid("SEARCH", None, f"SINCE {depuis}")
        uids = sorted(int(u) for u in (res[0] or b"").split() if int(u) > etat.dernier_uid)[:MAX_PAR_RELEVE]
        clients = list(Client.objects.all())
        dossiers = list(Dossier.objects.exclude(statut__in=("Perdu", "Abandonné", "No-go")))
        for uid in uids:
            typ, morceaux = cnx.uid("FETCH", str(uid), "(BODY.PEEK[])")  # PEEK : le mail reste « non lu »
            brut = next((m[1] for m in morceaux or [] if isinstance(m, tuple)), None)
            if brut:
                lus += 1
                if enregistrer_message(brut, boite, clients, dossiers):
                    gardes += 1
            etat.dernier_uid = uid
        etat.derniere_erreur = ""
    except ReleveErreur as exc:
        etat.derniere_erreur = str(exc)
        raise
    finally:
        etat.derniere_lecture = timezone.now()
        etat.nb_gardes = gardes
        etat.save()
        try:
            cnx.logout()
        except Exception:  # noqa: BLE001
            pass
    return lus, gardes
