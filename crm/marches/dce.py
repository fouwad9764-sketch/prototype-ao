"""Lecture du DCE par l'IA : fiche flash, exigences du RC, aide au go/no-go.

Tout ce que l'IA produit est une PROPOSITION à relire : chaque information porte sa source (pièce, page),
ce qui manque est marqué [À VÉRIFIER], et la décision go / no-go reste humaine.
Les prompts reprennent la bibliothèque de Sola Conseil (P1 fiche flash, P2 go/no-go, P3 exigences, P7 type de marché).
"""

import io
import json
import re
import threading
import zipfile
from datetime import date
from html import unescape

from django.conf import settings
from django.db import close_old_connections, connection, transaction
from django.utils import timezone

from noyau import ia

from . import regles
from .models import AnalyseDCE, Dossier
from .services import VERS_COFFRE, _bas, _trouve

BUDGET_FICHE = 200_000      # caractères envoyés pour la fiche flash et les exigences
BUDGET_AVIS = 40_000        # fiche client envoyée pour le go/no-go
TAILLE_MAX_FICHIER = 40 * 1024 * 1024
A_VERIFIER = "[À VÉRIFIER]"

# Ordre de lecture : les pièces qui fixent les règles d'abord, le reste ensuite.
ORDRE_TYPES = ["Avis", "RC", "AE", "CCAP", "CCTP", "Prix", "Annexe", "Autre"]
MOTS_TYPES = [
    ("Avis", ("avis", "aapc", "annonce", "boamp", "joue")),
    ("RC", ("rc", "reglement de consultation", "reglement de la consultation", "reglement")),
    ("AE", ("ae", "acte d engagement", "atri")),
    ("CCAP", ("ccap", "cahier des clauses administratives", "cap")),
    ("CCTP", ("cctp", "cahier des clauses techniques", "ctp", "programme")),
    ("Prix", ("bpu", "dqe", "dpgf", "decomposition", "bordereau", "detail estimatif")),
    ("Annexe", ("annexe", "dc1", "dc2", "dume", "cadre de reponse", "memoire")),
]


class Piece:
    def __init__(self, nom: str, texte: str, alerte: str = ""):
        self.nom, self.texte, self.alerte = nom, texte, alerte
        self.type = type_piece(nom)


def type_piece(nom: str) -> str:
    bas = _bas(nom.rsplit(".", 1)[0])
    for type_, mots in MOTS_TYPES:
        if _trouve(bas, mots):
            return type_
    return "Autre"


# ---------- Lecture des fichiers ----------
def _xml_texte(xml: str, sauts=("</w:p>", "</text:p>", "</a:p>", "</row>", "</si>")) -> str:
    for s in sauts:
        xml = xml.replace(s, s + "\n")
    xml = re.sub(r"<w:tab/>|</c>|</v>", " ", xml)
    return unescape(re.sub(r"<[^>]+>", "", xml))


def lire_fichier(nom: str, data: bytes, profondeur: int = 0) -> list[Piece]:
    """Texte d'un fichier du DCE. Un ZIP est ouvert et chaque fichier lu. Plans et images sont mis de côté."""
    ext = nom.lower().rsplit(".", 1)[-1] if "." in nom else ""
    try:
        if ext == "zip" and profondeur < 2:
            pieces = []
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if info.is_dir() or info.file_size > TAILLE_MAX_FICHIER or "__MACOSX" in info.filename:
                        continue
                    pieces += lire_fichier(info.filename.rsplit("/", 1)[-1], z.read(info), profondeur + 1)
            return pieces
        if ext == "pdf":
            from pypdf import PdfReader
            pages = []
            for i, page in enumerate(PdfReader(io.BytesIO(data)).pages, start=1):
                texte = (page.extract_text() or "").strip()
                if texte:
                    pages.append(f"[page {i}]\n{texte}")
            texte = "\n\n".join(pages)
            return [Piece(nom, texte, "" if texte.strip() else "PDF scanné (image) : à lire à la main")]
        if ext in ("docx", "odt", "xlsx", "ods"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                noms = z.namelist()
                if ext == "docx":
                    parties = [n for n in noms if n == "word/document.xml" or re.match(r"word/(header|footer)\d*\.xml", n)]
                elif ext in ("odt", "ods"):
                    parties = ["content.xml"]
                else:
                    parties = [n for n in noms if n == "xl/sharedStrings.xml" or n.startswith("xl/worksheets/sheet")]
                texte = "\n".join(_xml_texte(z.read(n).decode("utf-8", "replace")) for n in parties if n in noms)
            return [Piece(nom, re.sub(r"[ \t]+", " ", texte).strip())]
        if ext in ("txt", "csv", "md", "html", "htm", "xml"):
            texte = data.decode("utf-8", "replace")
            if ext in ("html", "htm", "xml"):
                texte = unescape(re.sub(r"<[^>]+>", " ", texte))
            return [Piece(nom, texte.strip())]
    except Exception as exc:  # noqa: BLE001 — un fichier abîmé ne doit pas arrêter toute la lecture
        return [Piece(nom, "", f"illisible ({exc.__class__.__name__})")]
    return [Piece(nom, "", "plan, image ou format non lu (à consulter à la main)")]


def pieces_du_dossier(dossier: Dossier) -> list[Piece]:
    pieces = []
    for p in dossier.pieces.filter(categorie="DCE reçu"):
        try:
            with p.fichier.open("rb") as f:
                data = f.read(TAILLE_MAX_FICHIER + 1)
        except Exception:  # noqa: BLE001
            pieces.append(Piece(p.nom, "", "fichier introuvable"))
            continue
        pieces += lire_fichier(p.nom, data)
    pieces.sort(key=lambda p: ORDRE_TYPES.index(p.type))
    return pieces


def corpus(pieces: list[Piece], budget: int = BUDGET_FICHE, types: tuple | None = None) -> str:
    morceaux, total = [], 0
    for p in pieces:
        if not p.texte or (types and p.type not in types):
            continue
        reste = budget - total
        if reste <= 0:
            break
        morceaux.append(f"===== {p.nom} ({p.type}) =====\n{p.texte[:reste]}")
        total += min(len(p.texte), reste)
    return "\n\n".join(morceaux)


# ---------- Consignes données à l'IA ----------
RUBRIQUES = [
    ("objet", "Objet du marché (une phrase)"),
    ("acheteur", "Acheteur"),
    ("procedure", "Procédure"),
    ("lots", "Allotissement et lots"),
    ("date_limite", "Date et heure limite de remise des offres"),
    ("date_questions", "Date limite des questions"),
    ("duree", "Durée et reconductions"),
    ("montant", "Montant estimé ou maximum"),
    ("criteres", "Critères d'attribution et pondérations"),
    ("notation_prix", "Formule de notation du prix"),
    ("conditions", "Conditions de participation (CA minimum, références, certifications, assurances)"),
    ("visite", "Visite obligatoire"),
    ("negociation", "Négociation prévue"),
    ("variantes", "Variantes et PSE"),
    ("depot", "Modalités de dépôt et de signature"),
]

P_FICHE = """Rôle : chargé d'affaires marchés publics chez Sola Conseil.
À partir des pièces du DCE ci-dessous, produis la fiche flash du marché et ses caractéristiques.

Réponds UNIQUEMENT par un objet JSON valide avec ces clés :
{{
 "rubriques": {{ {rubriques} }},
 "vigilance": ["trois points de vigilance au maximum, une phrase chacun"],
 "caracteristiques": {{
   "nature": "Travaux" | "Fournitures" | "Services" | "Prestations intellectuelles" | "Mixte",
   "procedure": "Procédure adaptée (MAPA)" | "Appel d'offres ouvert" | "Appel d'offres restreint" | "Procédure avec négociation" | "Dialogue compétitif" | "Concours" | "non trouvé",
   "forme": "Marché ordinaire" | "Accord-cadre à bons de commande" | "Accord-cadre à marchés subséquents" | "Accord-cadre mixte" | "Marché à tranches" | "non trouvé",
   "nb_lots": nombre entier (1 si non alloti),
   "date_limite": "JJ/MM/AAAA HH:MM en heure LOCALE de l'acheteur, sinon non trouvé",
   "memoire_technique": "oui" | "non" | "non trouvé",
   "poids_technique": pourcentage entier de la valeur technique, ou null,
   "type_prix": "DPGF" | "BPU/DQE" | "Forfait (acte d'engagement seul)" | "Mixte" | "non trouvé",
   "visite_obligatoire": "oui" | "non" | "non trouvé",
   "echantillons": "oui" | "non" | "non trouvé",
   "variantes": "exigées" | "autorisées" | "interdites" | "non trouvé"
 }}
}}

Chaque rubrique vaut {{"valeur": "information courte", "source": "pièce et article ou page"}}.
Règles :
- Une information absente vaut {{"valeur": "", "source": ""}}. N'invente jamais rien.
- Recopie à l'identique les dates, heures, montants et pourcentages écrits dans les pièces.
- Date limite en heure LOCALE de l'acheteur ; si l'avis donne aussi l'heure de Paris, ajoute-la entre parenthèses.
- Maîtrise d'œuvre, études, AMO, conseil, OPC, CSPS, contrôle technique = "Prestations intellectuelles".
- Si l'avis et le règlement de consultation se contredisent, retiens le règlement et signale-le en vigilance.
- Pas de commentaire commercial.

PIÈCES DU DCE :
{documents}
"""

P_EXIGENCES = """Rôle : juriste de la commande publique qui prépare une check-list de candidature claire et courte.

Liste les OBLIGATIONS qui s'imposent au candidat dans les pièces ci-dessous : pièces à fournir, capacités à
démontrer (chiffre d'affaires, références, habilitations, qualifications, certifications, moyens, assurances),
règles de forme et de dépôt, engagements d'exécution.

Réponds UNIQUEMENT par un objet JSON valide :
{{"exigences": [{{"exigence": "reformulée en une ligne", "source": "pièce et article ou page",
  "phase": "Candidature" | "Offre" | "Dépôt" | "Exécution",
  "caractere": "Obligatoire" | "Si applicable" | "Souhaitée",
  "preuve": "pièce ou document attendu"}}]}}

Règles :
- Ne liste PAS les simples informations sur la procédure (nombre de titulaires, CPV, montant, déroulé),
  ni ce qui ne concerne que l'acheteur, ni le droit applicable.
- Une capacité distincte = une ligne distincte (ex. habilitation B1V, TST et CACES nacelle = trois lignes).
- Une déclaration sur l'honneur et tous ses cas d'exclusion = UNE seule ligne.
- Pas de doublon : fusionne et regroupe les sources.
- Garde les exigences de capacité opérationnelle (équipes, délai d'intervention, moyens matériels) en Candidature.
- Vise entre 10 et 40 lignes. N'invente aucune exigence absente des pièces.

PIÈCES :
{documents}
"""

P_AVIS = """Rôle : analyste chargé de protéger le temps de l'équipe. Tu cherches les raisons de NE PAS répondre
autant que celles de répondre. Date du jour : {date_du_jour}. Calcule les délais restants à partir de cette date.

Réponds UNIQUEMENT par un objet JSON valide :
{{
 "arguments_contre": ["à exposer en premier, une phrase chacun"],
 "points_forts": ["une phrase chacun, avec la preuve tirée de la fiche client"],
 "risques": ["une phrase chacun"],
 "notation": [{{"critere": "…", "note": entier de 0 à 5, "justification": "une ligne"}}],
 "points_bloquants": ["…"],
 "groupement": "besoin de groupement ou de sous-traitance, ou vide",
 "recommandation": "GO" | "NO-GO" | "À ARBITRER",
 "inverseurs": ["les deux faits qui inverseraient la décision"]
}}

Les critères de notation sont, dans cet ordre : Adéquation entre le besoin et le savoir-faire du client ;
Capacités exigées atteintes ; Références comparables disponibles ; Compétitivité prix probable au regard de la
pondération du prix ; Délai restant face à la charge de travail ; Intérêt stratégique.

Règles : ne te fonde que sur la fiche client fournie. Ne déclare « manquante » qu'une capacité que le DCE exige
explicitement. Distingue ce qui est obligatoire de ce qui est seulement utile. Si une information manque dans la
fiche client, écris « à demander au client » au lieu de supposer. La décision finale reste humaine.

FICHE FLASH DU MARCHÉ :
{fiche}

EXIGENCES DU DCE :
{exigences}

FICHE CLIENT :
{client}
"""


def _json(reponse: str) -> dict:
    debut, fin = (reponse or "").find("{"), (reponse or "").rfind("}")
    if debut < 0 or fin <= debut:
        raise ia.IAErreur("L'IA n'a pas renvoyé de données exploitables. Relance la lecture.")
    try:
        return json.loads(reponse[debut:fin + 1])
    except json.JSONDecodeError as exc:
        raise ia.IAErreur("Réponse de l'IA mal formée. Relance la lecture.") from exc


# ---------- Garde-fous ----------
def _sans_espaces_chiffres(texte: str) -> str:
    return re.sub(r"(?<=\d)[\s \xa0.](?=\d{3}\b)", "", texte or "")


def chiffres_introuvables(valeur: str, texte_dce: str) -> list[str]:
    """Montants et pourcentages de la valeur qui ne figurent nulle part dans le DCE (risque d'invention)."""
    dce = _sans_espaces_chiffres(texte_dce)
    manquants = []
    for m in re.finditer(r"\d[\d\s \xa0.]*(?:,\d+)?\s*(?:%|€|euros?|k€|M€)", valeur or ""):
        nombre = _sans_espaces_chiffres(re.sub(r"\s*(%|€|euros?|k€|M€)$", "", m.group(0).strip())).strip()
        if nombre and not re.search(rf"(?<![\d,]){re.escape(nombre)}(?![\d,])", dce):
            manquants.append(m.group(0).strip())
    return manquants


def nettoyer_fiche(brut: dict, texte_dce: str) -> dict:
    rub = brut.get("rubriques") if isinstance(brut.get("rubriques"), dict) else {}
    lignes = []
    for cle, libelle in RUBRIQUES:
        r = rub.get(cle) if isinstance(rub.get(cle), dict) else {"valeur": rub.get(cle) or ""}
        valeur, source = str(r.get("valeur") or "").strip(), str(r.get("source") or "").strip()
        if valeur.lower() in ("non trouvé", "non trouve", "non précisé", "n/a", "-", "—"):
            valeur = ""
        douteux = chiffres_introuvables(valeur, texte_dce)
        lignes.append({"cle": cle, "rubrique": libelle, "valeur": valeur, "source": source,
                       "a_verifier": not valeur or bool(douteux),
                       "alerte": (f"{', '.join(douteux)} introuvable dans le DCE" if douteux else "")})
    carac = brut.get("caracteristiques") if isinstance(brut.get("caracteristiques"), dict) else {}
    vigilance = [str(v) for v in (brut.get("vigilance") or []) if str(v).strip()][:3]
    return {"lignes": lignes, "caracteristiques": carac, "vigilance": vigilance}


def nettoyer_exigences(brut: dict) -> list[dict]:
    propres, vues = [], set()
    for e in brut.get("exigences") or []:
        if not isinstance(e, dict):
            continue
        texte = " ".join(str(e.get("exigence") or "").split())
        if not texte or texte.lower() in vues:
            continue
        vues.add(texte.lower())
        propres.append({"exigence": texte[:300], "source": str(e.get("source") or "")[:120],
                        "phase": str(e.get("phase") or ""), "caractere": str(e.get("caractere") or "Obligatoire"),
                        "preuve": str(e.get("preuve") or "")[:200]})
    return propres[:60]


def type_coffre_exigence(texte: str) -> str | None:
    bas = _bas(texte)
    for mots, type_doc in VERS_COFFRE:
        if _trouve(bas, mots):
            return type_doc
    return None


def chez_le_client(exigences: list[dict], client, aujourd_hui: date | None = None) -> list[dict]:
    """Ajoute à chaque exigence ce que le coffre du client en dit (calcul, sans IA)."""
    docs = {d.type: d for d in client.documents_recents()} if client else {}
    lignes = []
    for e in exigences:
        type_doc, etat, classe = type_coffre_exigence(e["exigence"] + " " + e.get("preuve", "")), "", ""
        if type_doc and client:
            doc = docs.get(type_doc)
            if doc is None:
                etat, classe = "Manquant dans le coffre", "danger"
            elif doc.etat(aujourd_hui) == "Expiré":
                etat, classe = f"Expiré le {doc.date_fin:%d/%m/%Y}", "danger"
            elif doc.etat(aujourd_hui) == "Expire bientôt":
                etat, classe = f"Dans le coffre, expire le {doc.date_fin:%d/%m/%Y}", "alerte"
            else:
                etat, classe = "Dans le coffre", "ok"
        lignes.append({**e, "coffre": etat, "classe": classe})
    return lignes


def profil_client(client) -> str:
    if client is None:
        return "Aucun client rattaché au dossier : tout est « à demander au client »."
    lignes = [f"Nom : {client.nom}", f"Forme : {client.forme}", f"Activité : {client.activite}",
              f"Secteur : {client.secteur}"]
    for libelle, ca in (("CA N-1", client.ca_n1), ("CA N-2", client.ca_n2), ("CA N-3", client.ca_n3)):
        if ca:
            lignes.append(f"{libelle} : {ca} €")
    docs = client.documents_recents()
    lignes.append("Documents du coffre : " + ("; ".join(
        f"{d.libelle} ({d.etat()}{', fin ' + d.date_fin.strftime('%d/%m/%Y') if d.date_fin else ''})" for d in docs)
        or "aucun"))
    fiche = client.fiche()
    if fiche:
        lignes.append("Fiche détaillée : " + json.dumps(fiche, ensure_ascii=False))
    if client.notes:
        lignes.append(f"Notes : {client.notes}")
    return "\n".join(l for l in lignes if not l.endswith(": "))[:BUDGET_AVIS]


def fiche_en_texte(fiche: dict) -> str:
    lignes = [f"- {l['rubrique']} : {l['valeur'] or 'non trouvé'}" + (f" ({l['source']})" if l["source"] else "")
              for l in fiche["lignes"]]
    return "\n".join(lignes + [f"Vigilance : {v}" for v in fiche["vigilance"]])


def nettoyer_avis(brut: dict) -> dict:
    def liste(cle):
        return [str(x) for x in (brut.get(cle) or []) if str(x).strip()][:8]
    notation = []
    for n in brut.get("notation") or []:
        if isinstance(n, dict):
            try:
                note = max(0, min(5, int(n.get("note"))))
            except (TypeError, ValueError):
                note = None
            notation.append({"critere": str(n.get("critere") or ""), "note": note,
                             "justification": str(n.get("justification") or "")})
    reco = str(brut.get("recommandation") or "").upper().replace("Á", "À")
    reco = reco if reco in ("GO", "NO-GO", "À ARBITRER") else "À ARBITRER"
    return {"arguments_contre": liste("arguments_contre"), "points_forts": liste("points_forts"),
            "risques": liste("risques"), "points_bloquants": liste("points_bloquants"), "notation": notation,
            "groupement": str(brut.get("groupement") or ""), "recommandation": reco, "inverseurs": liste("inverseurs")}


# ---------- Déroulé ----------
def _etape(a: AnalyseDCE, texte: str):
    a.avancement = texte
    a.save(update_fields=["avancement", "maj_le"])


def analyser(pk: int) -> None:
    """Lit le DCE et enregistre fiche flash, exigences et avis. Toute erreur est affichée sur la page du dossier."""
    a = AnalyseDCE.objects.select_related("dossier", "dossier__client").get(pk=pk)
    a.statut, a.message = AnalyseDCE.EN_COURS, ""
    _etape(a, "Lecture des pièces")
    try:
        pieces = pieces_du_dossier(a.dossier)
        lisibles = [p for p in pieces if p.texte.strip()]
        a.pieces_lues = "\n".join(f"{p.nom}\t{p.type}\t{len(p.texte)}\t{p.alerte}" for p in pieces)
        a.nb_caracteres = sum(len(p.texte) for p in lisibles)
        if not lisibles:
            raise ia.IAErreur("Aucun texte lisible dans les pièces du DCE (PDF scannés ?). Range le RC en PDF texte.")
        documents = corpus(lisibles)
        texte_dce = "\n".join(p.texte for p in lisibles)

        _etape(a, "Fiche flash (1/3)")
        rubriques = ", ".join(f'"{c}": {{"valeur": "…", "source": "…"}}' for c, _ in RUBRIQUES)
        fiche = nettoyer_fiche(_json(ia.demander(P_FICHE.format(rubriques=rubriques, documents=documents),
                                                 json_attendu=True)), texte_dce)
        a.fiche = json.dumps(fiche, ensure_ascii=False)
        _etape(a, "Exigences de l'acheteur (2/3)")
        regles_ = corpus(lisibles, types=("Avis", "RC", "AE", "CCAP", "Annexe")) or documents
        exigences = nettoyer_exigences(_json(ia.demander(P_EXIGENCES.format(documents=regles_), json_attendu=True)))
        a.exigences = json.dumps(exigences, ensure_ascii=False)
        _etape(a, "Aide au go / no-go (3/3)")
        liste = "\n".join(f"- {e['exigence']} ({e['caractere']}, {e['source']})" for e in exigences) or "aucune"
        avis = nettoyer_avis(_json(ia.demander(P_AVIS.format(
            date_du_jour=date.today().strftime("%d/%m/%Y"), fiche=fiche_en_texte(fiche), exigences=liste,
            client=profil_client(a.dossier.client)), json_attendu=True)))
        a.avis = json.dumps(avis, ensure_ascii=False)
        a.statut, a.avancement = AnalyseDCE.TERMINEE, ""
        illisibles = [p.nom for p in pieces if p.alerte]
        a.message = (f"{len(lisibles)} pièce(s) lue(s)"
                     + (f" · non lues : {', '.join(illisibles[:6])}" if illisibles else ""))
    except ia.IAErreur as exc:
        a.statut, a.message = AnalyseDCE.ERREUR, str(exc)
    except Exception as exc:  # noqa: BLE001
        a.statut, a.message = AnalyseDCE.ERREUR, f"Lecture interrompue ({exc.__class__.__name__}). Relance-la."
    a.save()


def _en_fond(pk: int) -> None:
    close_old_connections()
    try:
        analyser(pk)
    finally:
        connection.close()


def lancer(dossier: Dossier, par=None) -> AnalyseDCE:
    a, _ = AnalyseDCE.objects.update_or_create(dossier=dossier, defaults={
        "statut": AnalyseDCE.EN_ATTENTE, "avancement": "", "message": "", "par": par, "lancee_le": timezone.now()})
    if getattr(settings, "VEILLE_SYNCHRONE", False):
        analyser(a.pk)
        a.refresh_from_db()
    else:
        transaction.on_commit(lambda: threading.Thread(target=_en_fond, args=(a.pk,), daemon=True).start())
    return a


def mettre_dans_checklist(dossier: Dossier) -> tuple[int, int]:
    """Remplace la check-list par les exigences du RC (ou les ajoute si des lignes sont déjà cochées).
    Renvoie (lignes ajoutées, lignes retirées)."""
    from .models import Exigence
    exigences = dossier.analyse.exigences_data if hasattr(dossier, "analyse") else []
    if not exigences:
        return 0, 0
    retirees = 0
    if not dossier.exigences.filter(couverte=True).exists():
        retirees = dossier.exigences.count()
        dossier.exigences.all().delete()
    deja = {e.libelle for e in dossier.exigences.all()}
    depart = dossier.exigences.count()
    nouvelles = []
    for e in exigences:
        libelle = e["exigence"] + (f" ({e['source']})" if e["source"] else "")
        if e["caractere"] and e["caractere"] != "Obligatoire":
            libelle += f" · {e['caractere'].lower()}"
        libelle = libelle[:400]
        if libelle not in deja:
            nouvelles.append(Exigence(dossier=dossier, libelle=libelle, ordre=depart + len(nouvelles), a_valider=True))
    Exigence.objects.bulk_create(nouvelles)
    return len(nouvelles), retirees


def tableau_charge(dossier: Dossier, analyse: AnalyseDCE, lots_vises: int = 1) -> dict | None:
    carac = analyse.fiche_data.get("caracteristiques") if analyse else None
    if not carac:
        return None
    client_nouveau = bool(dossier.client) and not dossier.client.dossiers.exclude(pk=dossier.pk).exists()
    estimation = regles.estimer_charge(carac, lots_vises, analyse.nb_caracteres, client_nouveau)
    jours = regles.jours_ouvres(dossier.date_limite)
    estimation.update(jours=jours, client_nouveau=client_nouveau, lots_vises=lots_vises,
                      nb_lots=max(1, int(carac.get("nb_lots") or 1)) if str(carac.get("nb_lots") or "1").isdigit() else 1,
                      serre=jours is not None and estimation["total"] > jours * 4,
                      tres_court=jours is not None and jours <= 2)
    return estimation
