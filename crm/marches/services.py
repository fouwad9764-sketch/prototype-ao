"""Actions qui modifient les données (changer un statut, ranger une pièce, retenir un avis…).

Les vues appellent ces fonctions ; elles ne modifient jamais les données directement.
Chaque action est faite dans une transaction : soit tout est enregistré, soit rien.
"""

import unicodedata
import zipfile
from datetime import date
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import transaction

from clients.models import DocumentCoffre

from . import regles
from .models import Avis, Dossier, EtapeFaite, Evenement, Exigence, Piece

# mots du nom de fichier -> type de document du coffre client
VERS_COFFRE = [
    (("kbis", "k bis", "extrait"), "Extrait Kbis"),
    (("urssaf", "vigilance"), "Attestation de vigilance URSSAF"),
    (("fiscal", "impot", "dgfip", "regularite"), "Attestation de régularité fiscale"),
    (("decennale",), "Attestation d'assurance décennale"),
    (("rc pro", "rcpro", "responsabilite civile", "attestation d assurance"),
     "Attestation d'assurance RC professionnelle"),
    (("qualibat", "qualifelec", "qualiopi", "certificat", "certification"), "Certification / qualification"),
    (("habilitation", "caces", "aipr"), "Habilitations / titres du personnel"),
    (("bilan", "compte de resultat", "liasse"), "Bilan et compte de résultat"),
    (("dc1", "dc2", "dume", "note de capacite", "capacites"), "DC1 / DC2 / note de capacités"),
    (("rib",), "RIB"),
]


def _bas(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    return " ".join(t.replace("_", " ").replace("-", " ").replace("'", " ").split())


def _trouve(bas: str, mots) -> bool:
    """Cherche des mots, pas des bouts de mots (« rib » ne trouve pas « attribution »).

    - mot court (3 lettres ou moins, ex. « rc », « rib ») : doit être un mot entier ;
    - mot plus long : doit commencer un mot (« preuve » trouve « preuves ») ;
    - expression de plusieurs mots : doit commencer à un début de mot.
    """
    liste = bas.split()
    for m in mots:
        if " " in m:
            if f" {m}" in f" {bas}":
                return True
        elif any(w == m if len(m) <= 3 else w.startswith(m) for w in liste):
            return True
    return False


def type_coffre(nom_fichier: str) -> str | None:
    """Devine le type de document du coffre d'après le nom du fichier (None si ce n'en est pas un)."""
    bas = _bas(nom_fichier.rsplit(".", 1)[0])
    for mots, type_doc in VERS_COFFRE:
        if _trouve(bas, mots):
            return type_doc
    return None


@transaction.atomic
def changer_statut(dossier: Dossier, nouveau: str, par=None, *, date_depot: date | None = None) -> Dossier:
    """Change le statut, trace le changement au journal, et crée la check-list au passage en « Go »."""
    ancien = dossier.statut
    if nouveau == ancien and not date_depot:
        return dossier
    dossier.statut = nouveau
    if nouveau in regles.DEPOSE_OU_PLUS and date_depot:
        dossier.date_depot = date_depot
    dossier.save()
    if nouveau != ancien:
        Evenement.objects.create(dossier=dossier, date=date.today(), type="Changement de statut",
                                 texte=f"{ancien} → {nouveau}", par=par)
    if nouveau in regles.GO_OU_PLUS and nouveau not in regles.DEPOSE_OU_PLUS:
        creer_checklist(dossier)
    return dossier


def creer_checklist(dossier: Dossier) -> int:
    """Crée la check-list de base si le dossier n'en a pas encore. Renvoie le nombre de lignes créées."""
    if dossier.exigences.exists():
        return 0
    from .dce import mettre_dans_checklist
    ajoutees, _ = mettre_dans_checklist(dossier)  # exigences du RC lues par l'IA, si le DCE a été lu
    if ajoutees:
        return ajoutees
    Exigence.objects.bulk_create([Exigence(dossier=dossier, libelle=l, ordre=i)
                                  for i, l in enumerate(regles.EXIGENCES_DE_BASE)])
    return len(regles.EXIGENCES_DE_BASE)


def basculer_etape(dossier: Dossier, code: str, par=None) -> bool:
    """Coche ou décoche une étape manuelle. Renvoie True si elle est maintenant cochée."""
    existante = dossier.etapes.filter(code=code).first()
    libelle = dict((c, l) for c, l, _ in regles.PASTILLES).get(code)
    if libelle:  # on garde une trace : qui a coché ou décoché quoi
        Evenement.objects.create(dossier=dossier, date=date.today(), type="Note interne", par=par,
                                 texte=f"Pastille « {libelle} » {'décochée' if existante else 'cochée'}.")
    if existante:
        existante.delete()
        return False
    EtapeFaite.objects.create(dossier=dossier, code=code, par=par)
    if code.startswith("suivi:"):
        nouveau = regles.statut_apres_etape(dossier.statut, code.removeprefix("suivi:"))
        if nouveau != dossier.statut:
            changer_statut(dossier, nouveau, par)
    if code == "conformite":
        dossier.exigences.update(couverte=True)
    return True


@transaction.atomic
def ranger_piece(dossier: Dossier, categorie: str, nom: str, contenu, par=None) -> Piece:
    """Range un fichier dans le dossier. Une pièce administrative déposée met aussi à jour le coffre du client."""
    piece = Piece(dossier=dossier, categorie=categorie, nom=nom, ajoute_par=par)
    piece.fichier.save(nom, contenu, save=False)
    piece.save()
    if categorie == "Pièces déposées" and dossier.client_id:
        type_doc = type_coffre(nom)
        if type_doc:
            doc = DocumentCoffre(client_id=dossier.client_id, type=type_doc, ajoute_par=par, dossier_source=dossier,
                                 date_document=dossier.date_depot)
            piece.fichier.open("rb")
            doc.fichier.save(nom, ContentFile(piece.fichier.read()), save=False)
            piece.fichier.close()
            doc.save()
    return piece


# Dossiers d'un ZIP -> catégorie de pièce
_DOSSIERS_ZIP = [
    (("dce", "consultation", "rc", "cctp", "ccap", "reglement"), "DCE reçu"),
    (("preuve", "accuse", "recepisse", "ar depot", "certificat de depot"), "Preuves de dépôt"),
    (("courrier", "mail", "echange", "notification", "rejet", "attribution"), "Courriers et échanges"),
]


def categorie_depuis_chemin(chemin: str) -> str:
    """Catégorie d'un fichier du ZIP : d'abord d'après ses dossiers, sinon d'après son nom."""
    morceaux = chemin.split("/")
    dossiers = _bas(" ".join(morceaux[:-1]))
    if not any(_trouve(dossiers, mots) for mots, _ in _DOSSIERS_ZIP) and type_coffre(morceaux[-1]):
        return "Pièces déposées"  # « RC pro.pdf » est une attestation, pas le règlement de consultation
    for texte in (" ".join(morceaux[:-1]), morceaux[-1].rsplit(".", 1)[0]):
        bas = _bas(texte)
        for mots, categorie in _DOSSIERS_ZIP:
            if bas and _trouve(bas, mots):
                return categorie
    return "Pièces déposées"


def lire_zip(archive, taille_max: int = 25 * 1024 * 1024, nb_max: int = 300):
    """Donne un par un (chemin, contenu) des fichiers d'un ZIP, sans dossiers cachés ni fichiers trop gros.

    `archive` est un fichier ouvert (ou des octets). Les fichiers sont lus un par un pour ne pas
    charger tout le ZIP en mémoire (c'est ce qui faisait planter l'ancienne appli sur iPad).
    """
    source = BytesIO(archive) if isinstance(archive, bytes) else archive
    with zipfile.ZipFile(source) as z:
        lus = 0
        for info in z.infolist():
            nom = info.filename
            base = nom.rsplit("/", 1)[-1]
            if info.is_dir() or not base or base.startswith(".") or "__MACOSX" in nom or info.file_size > taille_max:
                continue
            yield nom, z.read(info)
            lus += 1
            if lus >= nb_max:
                break


@transaction.atomic
def importer_dossier_depose(*, nom: str, client, statut: str, date_depot: date | None, acheteur: str = "",
                            date_limite: date | None = None, archive=None, par=None) -> Dossier:
    """Crée un dossier déjà déposé hors de l'appli et range ses pièces (ZIP facultatif).

    Le statut (Déposé, Gagné ou Perdu) suffit à mettre toutes les pastilles au vert :
    le dossier n'apparaîtra jamais dans « Dossiers » comme un dossier à faire.
    """
    if statut not in regles.DEPOSE_OU_PLUS:
        raise ValueError("Un dossier importé doit être Déposé, Gagné ou Perdu.")
    dossier = Dossier.objects.create(nom=nom, client=client, statut=statut, date_depot=date_depot,
                                     acheteur=acheteur, date_limite=date_limite, cree_par=par)
    Evenement.objects.create(dossier=dossier, date=date.today(), type="Note interne",
                             texte=f"Dossier importé (déjà {statut.lower()} hors de l'appli).", par=par)
    for chemin, contenu in (lire_zip(archive) if archive else []):
        ranger_piece(dossier, categorie_depuis_chemin(chemin), chemin.rsplit("/", 1)[-1], ContentFile(contenu), par)
    return dossier


@transaction.atomic
def retenir_avis(avis: Avis, client=None, par=None) -> Dossier:
    """Crée le dossier à partir d'un avis retenu (une seule fois par avis)."""
    existant = avis.dossiers.first()
    if existant:
        return existant
    if client is None:
        rapproches = list(avis.clients_rapproches.all())
        client = rapproches[0] if len(rapproches) == 1 else None
    dossier = Dossier.objects.create(nom=avis.titre[:300], client=client, avis=avis, acheteur=avis.acheteur,
                                     reference=avis.reference, montant=avis.montant, date_limite=avis.date_limite,
                                     cree_par=par)
    EtapeFaite.objects.create(dossier=dossier, code="suivi:avis", par=par)
    avis.statut = Avis.DOSSIER_CREE
    avis.save(update_fields=["statut"])
    return dossier
