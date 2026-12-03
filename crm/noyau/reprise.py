"""Reprise des données de l'ancienne appli Streamlit (tables clients, dossiers, parametres chiffrées).

Principe :
- l'ancienne base n'est QUE lue (jamais modifiée) ;
- chaque élément repris garde son identifiant d'origine (`ancien_id`) : relancer la reprise
  n'ajoute pas de doublon, elle complète seulement ce qui manque ;
- les fichiers (rangés en base64 dans l'ancienne table `parametres`) sont décodés un par un
  et écrits dans le stockage de fichiers de la nouvelle appli.
"""

import base64
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction

from clients.models import TYPES_DOCUMENT, Client, DocumentCoffre
from marches import regles
from marches.models import Avis, Dossier, EtapeFaite, Evenement, Piece
from marches.sources.commun import lire_date, lire_montant
from marches.sources.ted import _titre as ted_titre
from marches.veille_import import definir_type

from .models import ParametreRepris

# Anciennes étapes (libellés) -> codes de la nouvelle appli
ETAPES = {libelle: code for code, libelle in regles.ETAPES_SUIVI}
# Champs d'analyse de l'ancienne appli -> pastille de la nouvelle
PASTILLES = {"dc1_dc2": "dc1_dc2", "memoire_sections": "memoire", "devis_infos": "devis", "matrice": "conformite"}
CHAMPS_ANALYSE = ("pieces", "fiche_flash", "go_no_go", "exigences", "exigences_brutes", "matrice", "checklist",
                  "mail_brouillon", "journal_mails", "type_marche", "dc1_dc2", "devis_lignes", "devis_infos",
                  "memoire_criteres", "memoire_plan", "memoire_sections", "memoire_notation", "rendu_infos",
                  "demandes")
PARAMETRES_GARDES = ("catalogue_prestations", "facturation_pole", "infos_devis", "retours_fiabilite")
STATUTS_AVIS = {"Nouveau", "Retenu", "Écarté", "Dossier créé"}


class RepriseErreur(Exception):
    pass


@dataclass
class Bilan:
    clients: int = 0
    documents: int = 0
    dossiers: int = 0
    pieces: int = 0
    evenements: int = 0
    avis: int = 0
    parametres: int = 0
    deja_repris: int = 0
    avertissements: list = field(default_factory=list)

    def lignes(self) -> list[str]:
        return [f"Clients repris : {self.clients}", f"Documents du coffre : {self.documents}",
                f"Dossiers : {self.dossiers}", f"Pièces de dossiers : {self.pieces}",
                f"Lignes de journal : {self.evenements}", f"Avis de veille : {self.avis}",
                f"Réglages gardés : {self.parametres}", f"Déjà repris (ignorés) : {self.deja_repris}"] + \
            [f"⚠ {a}" for a in self.avertissements]


class AncienneBase:
    """Lecture seule de l'ancienne base (PostgreSQL ou SQLite), avec sa clé de chiffrement."""

    def __init__(self, url: str, cle: str):
        if not url or not cle:
            raise RepriseErreur("Il faut l'adresse de l'ancienne base et son ancienne clé de chiffrement.")
        self.fernet = Fernet(cle.encode())
        self.ecrire_fichiers = True  # False en mode essai : on compte, on n'écrit rien
        self.postgres = url.startswith(("postgres://", "postgresql://"))
        if self.postgres:
            import psycopg
            self.cnx = psycopg.connect(url)
            self.cnx.read_only = True
        else:
            self.cnx = sqlite3.connect(f"file:{url.replace('sqlite:///', '')}?mode=ro", uri=True)

    def lignes(self, requete: str, params: tuple = ()) -> list[dict]:
        if self.postgres:
            requete = requete.replace("?", "%s")
        cur = self.cnx.cursor()
        cur.execute(requete, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, l)) for l in cur.fetchall()]

    def dechiffrer(self, texte: str):
        try:
            return json.loads(self.fernet.decrypt(texte.encode()).decode("utf-8"))
        except InvalidToken as exc:
            raise RepriseErreur("L'ancienne clé de chiffrement ne correspond pas à l'ancienne base.") from exc

    def parametre(self, cle: str, defaut=None):
        l = self.lignes("SELECT contenu FROM parametres WHERE cle = ?", (cle,))
        return self.dechiffrer(l[0]["contenu"]) if l else defaut

    def fichier(self, cle: str) -> tuple[str, bytes] | None:
        """(nom, octets) d'un fichier rangé dans `parametres`, ou None s'il manque."""
        p = self.parametre(cle)
        if not isinstance(p, dict) or not p.get("b64"):
            return None
        return p.get("nom") or cle, base64.b64decode(p["b64"])

    def fermer(self):
        self.cnx.close()


def _joindre(ancienne: AncienneBase, champ, nom: str, octets: bytes) -> None:
    if ancienne.ecrire_fichiers:
        champ.save(nom, ContentFile(octets), save=False)


# ---------- Conversions ----------
def _montant(v) -> Decimal | None:
    if isinstance(v, (int, float)):
        return Decimal(int(v)) if v >= 1 else None
    return lire_montant(v)


def _cas(structure: dict, veille: dict) -> list[Decimal | None]:
    """CA N-1, N-2, N-3 depuis le tableau « chiffres » de la fiche (le plus récent d'abord)."""
    lignes = sorted((structure.get("chiffres") or []), key=lambda l: str(l.get("Exercice", "")), reverse=True)
    cas = [_montant(l.get("CA global HT")) for l in lignes]
    cas = [c for c in cas if c][:3]
    if not cas and veille.get("ca"):
        cas = [_montant(veille["ca"])]
    return (cas + [None, None, None])[:3]


def source_avis(ancienne: str) -> str:
    """L'ancienne appli notait « BOAMP », « TED », « Saisie manuelle » ou le nom du PDF du journal."""
    bas = ancienne.strip().lower()
    if bas == "boamp":
        return "BOAMP"
    if bas == "ted":
        return "TED"
    if bas.endswith(".pdf") or "fmm" in bas or "mayotte matin" in bas:
        return "FMM"
    return "AUTRE"


def _type_document(ancien: str) -> str:
    if ancien in TYPES_DOCUMENT:
        return ancien
    if ancien.startswith("Certification"):
        return "Certification / qualification"
    return "Autre"


# ---------- Reprise ----------
def reprendre_clients(ancienne: AncienneBase, bilan: Bilan) -> dict[str, Client]:
    correspondance = {}
    for ligne in ancienne.lignes("SELECT id, nom, contenu FROM clients ORDER BY nom"):
        existant = Client.objects.filter(ancien_id=ligne["id"]).first()
        if existant:
            correspondance[ligne["id"]] = existant
            bilan.deja_repris += 1
            continue
        contenu = ancienne.dechiffrer(ligne["contenu"]) or {}
        structure = contenu.get("structure") or {}
        ident = structure.get("identite") or {}
        veille = contenu.get("veille") or {}
        mots = veille.get("mots_cles") or []
        contact = "\n".join(f"{k} : {ident[k]}" for k in ("Représentant légal (nom et qualité)", "E-mail de contact",
                                                          "Téléphone", "Adresse du siège") if ident.get(k))
        notes = "\n\n".join(t for t in (structure.get("notes", ""), contenu.get("fiche", ""),
                                        f"Ce qui manque (ancienne veille) : {veille['manque']}"
                                        if veille.get("manque") else "") if t and t.strip())
        nom = (ligne["nom"] or ident.get("Raison sociale") or "Client sans nom").strip()
        if Client.objects.filter(nom=nom).exists():
            nom = f"{nom} (repris)"
            bilan.avertissements.append(f"Un client « {ligne['nom']} » existait déjà : repris sous le nom « {nom} ».")
        ca1, ca2, ca3 = _cas(structure, veille)
        client = Client.objects.create(
            nom=nom[:200], forme=str(ident.get("Forme juridique", ""))[:60], siret=str(ident.get("SIRET", ""))[:20],
            activite=str(ident.get("Activité principale", ""))[:300],
            mots_cles=", ".join(mots) if isinstance(mots, list) else str(mots), contact=contact, notes=notes,
            ca_n1=ca1, ca_n2=ca2, ca_n3=ca3, ancien_id=ligne["id"],
            fiche_detaillee=json.dumps(structure, ensure_ascii=False) if structure else "")
        correspondance[ligne["id"]] = client
        bilan.clients += 1
        for piece in contenu.get("coffre") or []:
            reprendre_document(ancienne, client, piece, bilan)
    return correspondance


def reprendre_document(ancienne, client, piece: dict, bilan: Bilan, dossier=None) -> None:
    if DocumentCoffre.objects.filter(ancien_id=piece.get("id", "")).exists():
        return
    doc = DocumentCoffre(client=client, type=_type_document(piece.get("type", "Autre")),
                         date_document=lire_date(piece.get("date_doc")), date_fin=lire_date(piece.get("fin")),
                         ancien_id=piece.get("id", ""), dossier_source=dossier)
    f = ancienne.fichier(f"coffre_{piece.get('id')}")
    if f:
        _joindre(ancienne, doc.fichier, f[0], f[1])
    else:
        bilan.avertissements.append(f"{client.nom} : fichier introuvable pour « {piece.get('type')} » "
                                    f"({piece.get('fichier', '?')}), la ligne est reprise sans fichier.")
    doc.save()
    bilan.documents += 1


def reprendre_dossiers(ancienne: AncienneBase, clients: dict, bilan: Bilan) -> None:
    for ligne in ancienne.lignes("SELECT id, client_id, nom, statut, date_limite, contenu FROM dossiers"):
        if Dossier.objects.filter(ancien_id=ligne["id"]).exists():
            bilan.deja_repris += 1
            continue
        contenu = ancienne.dechiffrer(ligne["contenu"]) or {}
        s = contenu.get("suivi") or {}
        etapes = s.get("etapes") or {}
        statut = ligne["statut"] if ligne["statut"] in dict(Dossier.STATUTS) else "En analyse"
        dossier = Dossier.objects.create(
            nom=(ligne["nom"] or "Dossier sans nom")[:300], client=clients.get(ligne["client_id"]), statut=statut,
            acheteur=str(s.get("acheteur", ""))[:300], reference=str(s.get("reference", ""))[:120],
            plateforme=str(s.get("plateforme", ""))[:200], montant=_montant(s.get("montant")),
            date_limite=lire_date(ligne["date_limite"]), date_depot=lire_date(etapes.get("Dossier déposé")),
            prochaine_action=str(s.get("prochaine_action", ""))[:300], echeance_action=lire_date(s.get("echeance")),
            ancien_id=ligne["id"],
            archive_analyse=json.dumps({k: contenu[k] for k in CHAMPS_ANALYSE if contenu.get(k)}, ensure_ascii=False,
                                       default=str))
        bilan.dossiers += 1
        # Étapes du suivi et pastilles de travail déjà faites
        codes = {f"suivi:{ETAPES[e]}" for e in etapes if e in ETAPES}
        codes |= {code for champ, code in PASTILLES.items() if contenu.get(champ)}
        if contenu.get("pieces"):
            codes.add("dce")
        EtapeFaite.objects.bulk_create([EtapeFaite(dossier=dossier, code=c) for c in codes], ignore_conflicts=True)
        # Pièces rangées (fichiers)
        for p in s.get("pieces") or []:
            f = ancienne.fichier(f"pdos_{p.get('id')}")
            if not f:
                bilan.avertissements.append(f"Dossier « {dossier.nom} » : fichier introuvable « {p.get('fichier')} ».")
                continue
            piece = Piece(dossier=dossier, categorie=p.get("categorie") if p.get("categorie") in regles.CATEGORIES_PIECES
                          else "Pièces déposées", nom=f[0][:255], ancien_id=p.get("id", ""))
            _joindre(ancienne, piece.fichier, f[0], f[1])
            piece.save()
            bilan.pieces += 1
        # Journal (et ses pièces jointes)
        for ev in s.get("journal") or []:
            Evenement.objects.create(dossier=dossier, date=lire_date(ev.get("date")) or date.today(),
                                     type=str(ev.get("type") or "Note interne")[:40], texte=str(ev.get("texte", "")),
                                     par_nom=str(ev.get("par", ""))[:120])
            bilan.evenements += 1
            if ev.get("fichier"):
                f = ancienne.fichier(f"suivi_{ev.get('id')}")
                if f:
                    piece = Piece(dossier=dossier, categorie="Courriers et échanges", nom=f[0][:255],
                                  ancien_id=f"suivi_{ev.get('id')}")
                    _joindre(ancienne, piece.fichier, f[0], f[1])
                    piece.save()
                    bilan.pieces += 1


def reprendre_avis(ancienne: AncienneBase, clients: dict, bilan: Bilan) -> None:
    for a in ancienne.parametre("veille_avis", []) or []:
        if not isinstance(a, dict) or not (a.get("intitule") or a.get("acheteur")):
            continue
        source = source_avis(str(a.get("source") or ""))
        ref = str(a.get("reference") or "").replace("BOAMP ", "").replace("TED ", "").strip()
        ref = ref or f"ancien|{regles.normaliser(a.get('acheteur', '') + ' ' + a.get('intitule', '')).strip()[:150]}"
        if Avis.objects.filter(source=source, reference=ref[:200]).exists():
            bilan.deja_repris += 1
            continue
        avis = Avis.objects.create(
            source=source, reference=ref[:200],
            titre=((ted_titre(a.get("intitule")) if source == "TED" else a.get("intitule")) or "[Intitulé à compléter]")[:500],
            acheteur=str(a.get("acheteur", ""))[:300], date_limite=lire_date(a.get("date_limite")),
            montant=lire_montant(a.get("montant")),
            lien=a["plateforme"][:500] if str(a.get("plateforme", "")).startswith("http") else "",
            texte=" ".join(str(a.get(c) or "") for c in ("description", "type", "procedure", "cpv")).strip(),
            publie_le=lire_date(a.get("parution")),
            statut=a.get("statut") if a.get("statut") in STATUTS_AVIS else "Nouveau")
        definir_type(avis)
        avis.save(update_fields=["type_marche", "type_a_verifier"])
        avis.rapprocher()
        bilan.avis += 1


def reprendre_parametres(ancienne: AncienneBase, bilan: Bilan) -> None:
    for cle in PARAMETRES_GARDES:
        valeur = ancienne.parametre(cle)
        if valeur is None or ParametreRepris.objects.filter(cle=cle).exists():
            continue
        ParametreRepris.objects.create(cle=cle, contenu=json.dumps(valeur, ensure_ascii=False, default=str))
        bilan.parametres += 1


def reprendre(url: str, cle: str, *, essai: bool = False) -> Bilan:
    """Reprend tout. En mode essai, tout est calculé puis annulé : rien n'est enregistré, aucun fichier écrit."""
    ancienne = AncienneBase(url, cle)
    ancienne.ecrire_fichiers = not essai
    bilan = Bilan()
    try:
        with transaction.atomic():
            clients = reprendre_clients(ancienne, bilan)
            reprendre_dossiers(ancienne, clients, bilan)
            reprendre_avis(ancienne, clients, bilan)
            reprendre_parametres(ancienne, bilan)
            if essai:
                transaction.set_rollback(True)
    finally:
        ancienne.fermer()
    return bilan


# ----- Lancement depuis l'écran « Reprise des données » (sans console, depuis l'iPad) -----

CLE_ETAT = "reprise_etat"
DUREE_MAX_MINUTES = 30  # au-delà, une reprise « en cours » est considérée comme interrompue (redémarrage du serveur)


def etat_reprise() -> dict:
    from django.utils import timezone

    ligne = ParametreRepris.objects.filter(cle=CLE_ETAT).first()
    etat = json.loads(ligne.contenu) if ligne else {}
    if etat.get("statut") == "En cours":
        if timezone.now() - datetime.fromisoformat(etat["debut"]) > timedelta(minutes=DUREE_MAX_MINUTES):
            etat.update(statut="Erreur", message="La reprise s'est interrompue (serveur redémarré ?). Relance-la : "
                                                 "ce qui a déjà été repris ne sera pas recopié.")
    return etat


def _noter(**etat) -> None:
    ParametreRepris.objects.update_or_create(cle=CLE_ETAT, defaults={"contenu": json.dumps(etat, ensure_ascii=False)})


def sources_reprise() -> tuple[str, str, bool]:
    """Adresse et clé de l'ancienne base. Sans variables ANCIENNE_…, on lit la base de l'appli elle-même
    avec sa propre clé : c'est le cas quand la nouvelle appli a remplacé l'ancienne sur Scalingo
    (les anciennes tables « clients », « dossiers »… sont restées dans la même base)."""
    import os

    url = os.getenv("ANCIENNE_DATABASE_URL", "")
    cle = os.getenv("ANCIENNE_CLE_CHIFFREMENT", "")
    meme_base = not url
    if meme_base:
        url = os.getenv("DATABASE_URL") or os.getenv("SCALINGO_POSTGRESQL_URL") or ""
    if not cle:
        cle = os.getenv("CLE_CHIFFREMENT", "")
    return url, cle, meme_base


def executer_reprise(essai: bool) -> None:
    """Fait la reprise avec les variables ANCIENNE_* et enregistre le bilan pour l'écran."""
    from django.db import close_old_connections, connection
    from django.utils import timezone

    close_old_connections()
    debut = timezone.now().isoformat()
    _noter(statut="En cours", essai=essai, debut=debut)
    try:
        url, cle, _ = sources_reprise()
        bilan = reprendre(url, cle, essai=essai)
        _noter(statut="Terminée", essai=essai, debut=debut, fin=timezone.now().isoformat(), lignes=bilan.lignes())
    except RepriseErreur as exc:
        _noter(statut="Erreur", essai=essai, debut=debut, message=str(exc))
    except Exception as exc:  # noqa: BLE001 — on affiche l'erreur au lieu de laisser l'écran bloqué
        _noter(statut="Erreur", essai=essai, debut=debut,
               message=f"Erreur inattendue ({type(exc).__name__}). Vérifie les deux variables ANCIENNE_… "
                       f"puis relance. Détail : {str(exc)[:300]}")
    finally:
        if not getattr(settings, "VEILLE_SYNCHRONE", False):
            connection.close()


def lancer_reprise(essai: bool) -> None:
    import threading

    if getattr(settings, "VEILLE_SYNCHRONE", False):
        executer_reprise(essai)
        return
    threading.Thread(target=executer_reprise, args=(essai,), daemon=True).start()
