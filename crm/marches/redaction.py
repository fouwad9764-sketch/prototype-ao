"""Lot 3b « Rédiger » : DC1 / DC2 remplis depuis la fiche client, mail au client, mémoire technique.

Méthode du pôle (skill « méthode de réponse AO ») :
- le plan du mémoire suit la grille de notation du RC, sous-critère par sous-critère, avec son poids ;
- chaque partie reprend les mots de l'acheteur et répond à tous ses attendus ;
- rien n'est inventé sur le client : ce qui manque s'écrit [À COMPLÉTER : …], un engagement [À VALIDER : …] ;
- un chiffre du texte absent des documents du client et du DCE est signalé ;
- tout est relu et validé par une personne. Rien n'est envoyé : le mail s'ouvre dans l'application Mail.
"""

import json
import re
import threading
from datetime import date, timedelta
from urllib.parse import quote

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import close_old_connections, connection, transaction

from noyau import ia

from . import dce, formulaires
from .models import Dossier, PartieMemoire, Piece, Redaction

BUDGET_MEMOIRE = 120_000

P_GRILLE = """Tu es un expert de la commande publique française. Lis les pièces ci-dessous (surtout le règlement
de la consultation) et extrais la grille de notation des offres.

Réponds UNIQUEMENT par un objet JSON valide :
{{
 "criteres": [
   {{"code": "1", "intitule": "Valeur technique", "points": 60, "est_prix": false, "attendus": "",
     "sous_criteres": [
       {{"code": "1.1", "intitule": "Méthodologie et organisation", "points": 25,
         "attendus": "ce que l'acheteur dit apprécier pour ce sous-critère, avec ses mots exacts"}}
     ]}}
 ],
 "cadre_impose": "titre du cadre de réponse imposé s'il existe, sinon vide",
 "limite_pages": "limite de pages ou de format du mémoire si elle existe, sinon vide",
 "sources": "pièces et pages utilisées"
}}

Règles :
- Recopie les intitulés et les points exactement comme dans le RC. "points" est un nombre, null si absent.
- "est_prix" vaut true pour le critère prix.
- Si un cadre de réponse est imposé, ses rubriques priment : mets-les comme sous-critères.
- N'invente aucun critère. Si la grille est introuvable, renvoie "criteres": [].

PIÈCES :
{documents}
"""

P_PARTIE = """Tu rédiges une partie du mémoire technique du candidat {nom_client} pour le marché suivant : {objet}.

PARTIE À RÉDIGER : « {titre} »
Critère noté : {critere} ({points} points)
Ce que l'acheteur apprécie (mots du RC) : {attendus}
Consigne du rédacteur : {consigne}

Méthode à suivre :
- Montre d'abord que tu as compris le besoin : reprends les mots exacts de l'acheteur (CCTP, RC) et les données
  précises du dossier (sites, quantités, délais, contraintes), en les reformulant avec une valeur ajoutée, sans
  copier-coller. Cite l'article ou la page du DCE quand tu reprends une donnée.
- Réponds à TOUS les attendus, dans l'ordre, avec un intertitre (###) par attendu quand c'est utile.
- Utilise des tableaux Markdown quand ils clarifient (contrainte / réponse, phase / actions / livrables,
  rôle / nom / qualification).
- Phrases courtes. Chaque engagement est relié à la façon de le tenir (moyen, méthode, personne).
  Pas de superlatifs ni de formules creuses. Sur l'environnement : des engagements concrets et mesurables.
- Pour le candidat, utilise EXCLUSIVEMENT les éléments du dossier client ci-dessous. Tout élément du candidat
  absent du dossier s'écrit [À COMPLÉTER : ce qu'il faut fournir]. N'invente aucun nom, chiffre, effectif, délai,
  référence, certification ou moyen du candidat.
- Un choix qui engage le candidat (délai, sous-traitance, engagement chiffré) s'écrit [À VALIDER : proposition].
- N'emploie « variante », « PSE » et « réserve » que dans leur sens juridique ; n'émets aucune réserve.
- N'écris pas le titre de la partie. Commence directement par le texte.
- Termine par une dernière ligne qui commence exactement par « SOURCES : » et liste les pièces et pages utilisées.

DOSSIER CLIENT :
{fiche_client}

PIÈCES DU DCE :
{documents}
"""

P_MAIL = """Rôle : responsable du Pôle Marchés Publics de SOLA CONSEILS, qui prépare la candidature d'un client.
Rédige l'e-mail à envoyer au client pour obtenir ce qui manque.

Format de sortie, en texte simple (pas de Markdown, pas de tableau) :
- première ligne : « Objet : … » (référence EXACTE de la consultation si elle figure dans la fiche flash, puis l'objet
  court du marché) ;
- puis le corps du message.

Contenu du corps :
1. Une phrase d'introduction : le marché, l'acheteur et la date limite de dépôt.
2. Si des points sont BLOQUANTS, une partie « Points bloquants » qui les expose simplement et pose les questions qui
   permettent de décider, en indiquant que sans réponse le pôle recommandera de ne pas candidater.
3. Une liste numérotée « Pièces et informations à nous transmettre », une ligne par élément, formulée concrètement.
   Regroupe les éléments identiques. N'y mets que ce que le client doit fournir ou confirmer.
4. La date de retour souhaitée : {date_retour}.
5. Une formule de politesse et la signature :
{signature}

Règles : ton professionnel et cordial, phrases courtes, aucune information inventée, ne demande rien que le DCE
n'exige pas. N'écris jamais de mot de passe, de clé ni de coordonnées bancaires.

MARCHÉ :
{fiche}

CLIENT : {nom_client}

ÉLÉMENTS À OBTENIR :
{elements}
"""


# ---------- Arrière-plan ----------
def en_fond(fonction, *args) -> None:
    """Lance un travail long sans faire attendre la page (immédiat pendant les tests)."""
    if getattr(settings, "VEILLE_SYNCHRONE", False):
        fonction(*args)
        return

    def tourner():
        close_old_connections()
        try:
            fonction(*args)
        finally:
            connection.close()
    transaction.on_commit(lambda: threading.Thread(target=tourner, daemon=True).start())


def redaction(dossier: Dossier) -> Redaction:
    return Redaction.objects.get_or_create(dossier=dossier)[0]


def _objet(dossier: Dossier) -> str:
    a = getattr(dossier, "analyse", None) if hasattr(dossier, "analyse") else None
    lignes = {l["cle"]: l["valeur"] for l in (a.fiche_data.get("lignes", []) if a else [])}
    return lignes.get("objet") or dossier.nom


def _fiche_texte(dossier: Dossier) -> str:
    a = getattr(dossier, "analyse", None) if hasattr(dossier, "analyse") else None
    base = (f"Dossier : {dossier.nom}\nAcheteur : {dossier.acheteur}\nRéférence : {dossier.reference}\n"
            + (f"Date limite : {dossier.date_limite:%d/%m/%Y}\n" if dossier.date_limite else ""))
    return base + (dce.fiche_en_texte(a.fiche_data) if a and a.fiche_data else "")


# ---------- Garde-fou du mémoire ----------
UNITES = (r"personnes?|compagnons?|salariés?|agents?|ouvriers?|techniciens?|ingénieurs?|collaborateurs?|équipes?|"
          r"véhicules?|camions?|engins?|machines?|ans|années?|mois|jours?|heures?|h|m²|m2|m3|m|km|tonnes?|t|"
          r"chantiers?|références?|clients?|sites?|%|€|euros?|k€|M€")
_CHIFFRE = re.compile(rf"(?<![\w,.])(\d{{1,3}}(?:[\s \xa0.]\d{{3}})*(?:,\d+)?|\d+)\s*({UNITES})(?![\w])", re.I)


def chiffres_non_prouves(texte: str, references: str) -> list[str]:
    """Extraits du texte dont le chiffre (avec son unité) ne figure ni dans le dossier du client ni dans le DCE.

    « 12 compagnons » n'est accepté que si « 12 » suivi de « compagnon… » figure dans les documents :
    un « 12 » isolé (dans une date, un article) ne suffit pas.
    """
    sans_marques = re.sub(r"\[À [^\]]*\]", " ", texte or "")
    refs = dce._sans_espaces_chiffres(references)
    alertes = []
    for m in _CHIFFRE.finditer(sans_marques):
        nombre = dce._sans_espaces_chiffres(m.group(1)).strip()
        unite = m.group(2).lower()
        racine = re.escape(unite[:5] if len(unite) > 5 else unite)
        if re.search(rf"(?<![\d,]){re.escape(nombre)}\s*{racine}", refs, re.I):
            continue
        debut = sans_marques.rfind("\n", 0, m.start()) + 1
        fin = sans_marques.find("\n", m.end())
        fin = len(sans_marques) if fin < 0 else fin
        extrait = " ".join(sans_marques[max(debut, m.start() - 50):min(fin, m.end() + 30)].split())
        alertes.append(f"« … {extrait} … » : {m.group(0).strip()} ne figure dans aucun document du client ni du DCE.")
    return list(dict.fromkeys(alertes))[:10]


def separer_sources(texte: str) -> tuple[str, str]:
    lignes = (texte or "").rstrip().splitlines()
    while lignes and not lignes[-1].strip():
        lignes.pop()
    sources = ""
    if lignes and re.match(r"^\W*SOURCES\s*:", lignes[-1].strip(), re.I):
        sources = re.sub(r"^\W*SOURCES\s*:\s*", "", lignes.pop().strip(), flags=re.I)
    return "\n".join(lignes).strip(), sources


# ---------- Plan du mémoire ----------
def plan_depuis_grille(grille: dict) -> list[dict]:
    """Une partie par sous-critère technique (ou par critère sans sous-critère). Le prix est exclu."""
    plan = []
    for c in grille.get("criteres") or []:
        if not isinstance(c, dict) or c.get("est_prix") or "prix" in str(c.get("intitule", "")).lower()[:12]:
            continue
        for s in (c.get("sous_criteres") or [c]):
            if not isinstance(s, dict) or not s.get("intitule"):
                continue
            plan.append({"titre": str(s["intitule"])[:300],
                         "critere": f"{s.get('code', '')} {s['intitule']}".strip()[:300],
                         "points": "" if s.get("points") in (None, "") else str(s.get("points"))[:20],
                         "attendus": str(s.get("attendus") or "")})
    return plan


def construire_plan(dossier_pk: int) -> None:
    d = Dossier.objects.get(pk=dossier_pk)
    r = redaction(d)
    try:
        pieces = [p for p in dce.pieces_du_dossier(d) if p.texte.strip()]
        if not pieces:
            raise ia.IAErreur("Aucune pièce lisible dans le DCE : range d'abord le RC.")
        documents = dce.corpus(pieces, types=("RC", "Avis", "Annexe", "AE", "CCAP")) or dce.corpus(pieces)
        grille = dce._json(ia.demander(P_GRILLE.format(documents=documents), json_attendu=True))
        plan = plan_depuis_grille(grille)
        if not plan:
            raise ia.IAErreur("Grille de notation introuvable dans le RC. Ajoute les parties à la main.")
        with transaction.atomic():
            d.memoire.filter(texte="", statut__in=(PartieMemoire.A_REDIGER, PartieMemoire.ERREUR)).delete()
            existantes = set(d.memoire.values_list("titre", flat=True))
            depart = d.memoire.count()
            PartieMemoire.objects.bulk_create([
                PartieMemoire(dossier=d, ordre=depart + i, **p)
                for i, p in enumerate(p for p in plan if p["titre"] not in existantes)])
        r.grille = json.dumps(grille, ensure_ascii=False)
        r.plan_statut = ""
        r.plan_message = " · ".join(x for x in (grille.get("cadre_impose"), grille.get("limite_pages") and
                                               f"limite : {grille['limite_pages']}") if x)
    except ia.IAErreur as exc:
        r.plan_statut, r.plan_message = Redaction.ERREUR, str(exc)[:300]
    except Exception as exc:  # noqa: BLE001
        r.plan_statut, r.plan_message = Redaction.ERREUR, f"Plan interrompu ({exc.__class__.__name__}). Relance-le."
    r.save()


def lancer_plan(dossier: Dossier) -> None:
    r = redaction(dossier)
    r.plan_statut, r.plan_message = Redaction.EN_COURS, ""
    r.save()
    en_fond(construire_plan, dossier.pk)


# ---------- Rédaction d'une partie ----------
def rediger_partie(partie_pk: int) -> None:
    p = PartieMemoire.objects.select_related("dossier", "dossier__client").get(pk=partie_pk)
    d = p.dossier
    try:
        pieces = [x for x in dce.pieces_du_dossier(d) if x.texte.strip()]
        types = ("RC", "CCTP", "Annexe", "Autre", "CCAP", "Avis", "AE", "Prix")
        pieces.sort(key=lambda x: types.index(x.type) if x.type in types else 99)
        documents = "\n\n".join(f"===== {x.nom} ({x.type}) =====\n{x.texte}" for x in pieces)[:BUDGET_MEMOIRE]
        profil = dce.profil_client(d.client)
        reponse = ia.demander(P_PARTIE.format(
            nom_client=d.client.nom if d.client else "[À COMPLÉTER : client]", objet=_objet(d), titre=p.titre,
            critere=p.critere or p.titre, points=p.points or "?", attendus=p.attendus or "non précisé",
            consigne=p.consigne or "aucune", fiche_client=profil, documents=documents or "aucune pièce lisible"))
        texte, sources = separer_sources(reponse)
        p.texte, p.sources = texte, sources[:500]
        p.alertes = "\n".join(chiffres_non_prouves(texte, profil + "\n" + "\n".join(x.texte for x in pieces)))
        p.statut, p.message = PartieMemoire.A_RELIRE, ""
    except ia.IAErreur as exc:
        p.statut, p.message = PartieMemoire.ERREUR, str(exc)[:300]
    except Exception as exc:  # noqa: BLE001
        p.statut, p.message = PartieMemoire.ERREUR, f"Rédaction interrompue ({exc.__class__.__name__}). Relance-la."
    p.save()


def lancer_partie(partie: PartieMemoire) -> None:
    partie.statut, partie.message = PartieMemoire.EN_COURS, ""
    partie.save(update_fields=["statut", "message", "maj_le"])
    en_fond(rediger_partie, partie.pk)


def verifier_texte(partie: PartieMemoire) -> None:
    """Après une modification à la main : on refait le contrôle des chiffres."""
    d = partie.dossier
    pieces = [x for x in dce.pieces_du_dossier(d) if x.texte.strip()]
    partie.alertes = "\n".join(chiffres_non_prouves(
        partie.texte, dce.profil_client(d.client) + "\n" + "\n".join(x.texte for x in pieces)))


def exporter_memoire(dossier: Dossier) -> bytes:
    from noyau.word import markdown_vers_docx
    parties = [(f"{i}. {p.titre}", p.texte or "[À COMPLÉTER : partie non rédigée]")
               for i, p in enumerate(dossier.memoire.all(), start=1)]
    client = dossier.client.nom if dossier.client else ""
    return markdown_vers_docx(parties, titre="Mémoire technique",
                              sous_titre=f"**{_objet(dossier)}**\n" + (f"Candidat : {client}" if client else ""),
                              note=None)


# ---------- Mail au client ----------
def adresse_client(client) -> str:
    if client is None:
        return ""
    ident = client.fiche().get("identite", {}) if isinstance(client.fiche().get("identite"), dict) else {}
    for valeur in (ident.get("E-mail de contact"), client.contact):
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", str(valeur or ""))
        if m:
            return m.group(0)
    return ""


def date_retour(dossier: Dossier, aujourd_hui: date | None = None) -> date:
    aujourd_hui = aujourd_hui or date.today()
    cible = (dossier.date_limite - timedelta(days=7)) if dossier.date_limite else aujourd_hui + timedelta(days=5)
    return max(cible, aujourd_hui + timedelta(days=2))


def elements_a_obtenir(dossier: Dossier) -> list[str]:
    a = getattr(dossier, "analyse", None) if hasattr(dossier, "analyse") else None
    if not a:
        return []
    elements = [f"BLOQUANT : {b}" for b in a.avis_data.get("points_bloquants", [])]
    for e in dce.chez_le_client(a.exigences_data, dossier.client):
        if e["phase"] in ("Candidature", "Offre") and e["classe"] != "ok":
            etat = e["coffre"] or "à vérifier avec le client"
            elements.append(f"{e['exigence']} ({e['source']}) : {etat}")
    return elements


def preparer_mail(dossier_pk: int, signature: str) -> None:
    d = Dossier.objects.select_related("client").get(pk=dossier_pk)
    r = redaction(d)
    try:
        elements = elements_a_obtenir(d)
        if not elements:
            raise ia.IAErreur("Rien à demander au client d'après la lecture du DCE (ou DCE pas encore lu).")
        texte = ia.demander(P_MAIL.format(
            date_retour=date_retour(d).strftime("%d/%m/%Y"), signature=signature, fiche=_fiche_texte(d),
            nom_client=d.client.nom if d.client else "le client", elements="\n".join(f"- {e}" for e in elements)))
        lignes = texte.strip().splitlines()
        objet = ""
        if lignes and re.match(r"^\W*objet\s*:", lignes[0], re.I):
            objet = re.sub(r"^\W*objet\s*:\s*", "", lignes.pop(0), flags=re.I).strip()
        r.mail_objet, r.mail_corps = objet or f"{d.nom} : pièces à nous transmettre", "\n".join(lignes).strip()
        r.mail_statut, r.mail_message = "", ""
    except ia.IAErreur as exc:
        r.mail_statut, r.mail_message = Redaction.ERREUR, str(exc)[:300]
    except Exception as exc:  # noqa: BLE001
        r.mail_statut, r.mail_message = Redaction.ERREUR, f"Brouillon interrompu ({exc.__class__.__name__})."
    r.save()


def lancer_mail(dossier: Dossier, user) -> None:
    r = redaction(dossier)
    r.mail_statut, r.mail_message = Redaction.EN_COURS, ""
    r.save()
    nom = (user.get_full_name() or user.username) if user else ""
    en_fond(preparer_mail, dossier.pk, f"{nom}\nPôle Marchés Publics · SOLA CONSEILS")


def lien_mailto(destinataire: str, objet: str, corps: str) -> str:
    return f"mailto:{quote(destinataire)}?subject={quote(objet)}&body={quote(corps)}"


# ---------- DC1 / DC2 ----------
def formulaires_du_dce(dossier: Dossier) -> dict:
    """Les formulaires DC1 / DC2 (Word) rangés dans le DCE du dossier, ou dans ses pièces."""
    trouves = {}
    for p in dossier.pieces.filter(categorie__in=("DCE reçu", "Courriers et échanges")).order_by("-ajoute_le"):
        bas = dce._bas(p.nom)
        for code in ("dc1", "dc2"):
            if code not in trouves and re.search(rf"\b{code}\b", bas) and p.nom.lower().endswith((".docx", ".doc")):
                trouves[code] = p
    return trouves


def donnees_candidat(client) -> dict:
    d = formulaires.donnees_depuis_fiche(client.fiche() if client else {})
    if client:
        if d["nom"].startswith("[À"):
            d["nom"] = client.nom
        siret = re.sub(r"\D", "", client.siret or "")
        if d["siret"].startswith("[À") and len(siret) == 14:
            d["siret"] = f"{siret[:3]} {siret[3:6]} {siret[6:9]} {siret[9:]}"
            d["registre"] = (f"Inscrite au Registre du commerce et des sociétés sous le n° {siret[:3]} {siret[3:6]} "
                             f"{siret[6:9]} (extrait Kbis joint).")
        if d["forme"].startswith("[À") and client.forme:
            d["forme"] = client.forme
        if d["email"].startswith("[À") and adresse_client(client):
            d["email"] = adresse_client(client)
    return d


def remplir_dc(dossier: Dossier, *, lots: str = "unique", lot_txt: str = "", pme: bool | None = None,
               assurance: bool = False, par=None) -> dict:
    """Remplit les DC1 / DC2 du DCE avec la fiche client et les range dans « Pièces déposées »."""
    formes = formulaires_du_dce(dossier)
    if not formes:
        raise ValueError("Aucun formulaire DC1 ou DC2 en Word dans le DCE. Range celui de l'acheteur "
                         "(ou le modèle officiel) dans « DCE reçu », avec DC1 ou DC2 dans son nom.")
    donnees = {**donnees_candidat(dossier.client), "lots": lots, "lot_txt": lot_txt, "pme": pme,
               "assurance": assurance}
    client = re.sub(r"[^\w]+", "_", dossier.client.nom if dossier.client else "client").strip("_")[:40]
    rapport = {}
    for code, piece in sorted(formes.items()):
        with piece.fichier.open("rb") as f:
            source = formulaires.vers_docx(piece.nom, f.read())
        rempli, lignes = (formulaires.remplir_dc1 if code == "dc1" else formulaires.remplir_dc2)(source, donnees)
        nom = f"{code.upper()}_{client}.docx"
        dossier.pieces.filter(categorie="Pièces déposées", nom=nom).delete()
        p = Piece(dossier=dossier, categorie="Pièces déposées", nom=nom, ajoute_par=par)
        p.fichier.save(nom, ContentFile(rempli), save=False)
        p.save()
        rapport[code] = {"piece": p.pk, "nom": nom,
                         "ok": sum(1 for etat, _ in lignes if etat == "ok"),
                         "a_completer": [t for etat, t in lignes if etat == "a_completer"],
                         "absent": [t for etat, t in lignes if etat == "absent"]}
    r = redaction(dossier)
    r.rapport_dc = json.dumps(rapport, ensure_ascii=False)
    r.save()
    return rapport
