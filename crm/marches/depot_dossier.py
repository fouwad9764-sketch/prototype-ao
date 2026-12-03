"""Lot 3c « Déposer » : contrôles avant dépôt (calcul, sans IA) et dossier prêt pour la plateforme.

Les contrôles signalent, ils ne corrigent rien : la décision reste au responsable du dossier.
Le dossier de dépôt reprend les pièces finales du dossier, le mémoire exporté et les documents valables du coffre
du client, renommés au format des plateformes (30 caractères, sans accent), numérotés, dans un ZIP.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta

from clients.models import OBLIGATOIRES

from . import coherence, dce, depot
from .models import Dossier

BLOQUANT, ATTENTION, OK = "Bloquant", "Attention", "OK"
ORDRE = {BLOQUANT: 0, ATTENTION: 1, OK: 2}


@dataclass
class Controle:
    niveau: str
    titre: str
    detail: str = ""


def _texte_fichier(nom: str, data: bytes) -> str:
    return "\n".join(p.texte for p in dce.lire_fichier(nom, data))


def _lire(fichier) -> bytes:
    with fichier.open("rb") as f:
        return f.read()


def _siret(dossier: Dossier) -> str:
    client = dossier.client
    fiche = client.fiche().get("identite", {}) if client else {}
    return re.sub(r"\D", "", str((fiche.get("SIRET") if isinstance(fiche, dict) else "") or (client.siret if client else "")))


# ---------- Contrôles ----------
def controles(dossier: Dossier, aujourd_hui: date | None = None) -> list[Controle]:
    aujourd_hui = aujourd_hui or date.today()
    ref = dossier.date_limite or aujourd_hui
    quand = f"à la date limite ({ref:%d/%m/%Y})" if dossier.date_limite else "aujourd'hui"
    res: list[Controle] = []
    oks: list[str] = []
    client = dossier.client

    # Date limite
    if dossier.date_limite:
        jours = (dossier.date_limite - aujourd_hui).days
        if jours < 0:
            res.append(Controle(BLOQUANT, f"Date limite dépassée depuis le {dossier.date_limite:%d/%m/%Y}"))
        elif jours <= 1:
            res.append(Controle(ATTENTION, "Dépôt à faire aujourd'hui ou demain",
                                "Dépose avec une marge : les plateformes ralentissent avant l'heure limite."))
    else:
        res.append(Controle(ATTENTION, "Date limite non renseignée dans le dossier",
                            "Les validités des attestations sont alors vérifiées à la date d'aujourd'hui."))

    if client is None:
        res.append(Controle(BLOQUANT, "Aucun client rattaché au dossier"))
        return _trier(res, oks)

    # Coffre du client : présence et validité à la date limite
    docs = {d.type: d for d in client.documents_recents()}
    for type_doc in OBLIGATOIRES:
        doc = docs.get(type_doc)
        if doc is None:
            res.append(Controle(BLOQUANT, f"{type_doc} absente du coffre du client"))
        elif doc.date_fin and doc.date_fin < ref:
            res.append(Controle(BLOQUANT, f"{type_doc} expirée le {doc.date_fin:%d/%m/%Y}",
                                f"Elle ne sera plus valable {quand}. Demande la nouvelle au client."))
        elif type_doc == "Extrait Kbis" and doc.date_document and (ref - doc.date_document).days > 92:
            res.append(Controle(BLOQUANT, "Kbis de plus de 3 mois",
                                f"Daté du {doc.date_document:%d/%m/%Y} : il aura plus de 3 mois {quand}."))
        elif type_doc == "Extrait Kbis":
            oks.append("Kbis de moins de 3 mois" if doc.date_document else "Kbis présent (date à vérifier)")
        elif "assurance" in type_doc.lower():
            oks.append("assurance couvrant la date limite" if doc.date_fin else "assurance présente (fin à vérifier)")
    exigences = dossier.analyse.exigences_data if hasattr(dossier, "analyse") else []
    demande_decennale = any("decennale" in dce._bas(e["exigence"]) for e in exigences)
    dec = docs.get("Attestation d'assurance décennale")
    if demande_decennale and (dec is None or (dec.date_fin and dec.date_fin < ref)):
        res.append(Controle(BLOQUANT, "Assurance décennale demandée par le RC, absente ou expirée dans le coffre"))

    # SIRET
    siret = _siret(dossier)
    if len(siret) == 14 and coherence.luhn(siret):
        oks.append("SIRET valide")
    elif siret:
        res.append(Controle(BLOQUANT, "SIRET invalide dans la fiche client",
                            f"« {siret} » ne respecte pas la clé de contrôle : une erreur de saisie ?"))
    else:
        res.append(Controle(ATTENTION, "SIRET absent de la fiche client"))

    # Fiche client : chiffres et références
    fiche = client.fiche()
    for niveau, titre, detail in (coherence.references_avant_creation(fiche) + coherence.ca_et_references(fiche)
                                  + coherence.mayotte(fiche)):
        if niveau != "info":
            res.append(Controle(ATTENTION, titre, detail))
        elif "TVA" in titre:
            res.append(Controle(ATTENTION, titre, detail))

    # Pièces finales : [À COMPLÉTER] oubliés, CA du DC2, identité
    finales = list(dossier.pieces.filter(categorie="Pièces déposées"))
    textes = {}
    for p in finales:
        try:
            textes[p.nom] = _texte_fichier(p.nom, _lire(p.fichier))
        except Exception:  # noqa: BLE001
            textes[p.nom] = ""
    for nom, texte in textes.items():
        n = len(re.findall(r"\[À (?:COMPLÉTER|VALIDER)", texte))
        if n:
            res.append(Controle(BLOQUANT, f"{n} [À COMPLÉTER] ou [À VALIDER] restant(s) dans {nom}",
                                "Complète ou retire ces mentions avant le dépôt."))
    res += controle_ca_dc2(textes, fiche, client)
    for niveau, titre, detail in coherence.identite(fiche, textes):
        res.append(Controle(ATTENTION, titre, detail))
    if not finales:
        res.append(Controle(ATTENTION, "Aucune pièce dans « Pièces déposées »",
                            "Range les pièces finales (DC1, DC2, mémoire, offre de prix…) avant de préparer le dépôt."))

    # Mémoire technique
    parties = list(dossier.memoire.all())
    if parties:
        restants = sum(p.nb_a_completer() for p in parties)
        non_validees = [p.titre for p in parties if p.statut != "Validée"]
        alertes = sum(len(p.liste_alertes()) for p in parties)
        if restants:
            res.append(Controle(BLOQUANT, f"Mémoire : {restants} [À COMPLÉTER] ou [À VALIDER] restant(s)"))
        if alertes:
            res.append(Controle(ATTENTION, f"Mémoire : {alertes} chiffre(s) sans preuve signalé(s) par le garde-fou"))
        if non_validees:
            res.append(Controle(ATTENTION, f"Mémoire : {len(non_validees)} partie(s) non validée(s)",
                                " · ".join(non_validees[:5])))
        if any(re.search(r"\bréserves?\b", p.texte or "", re.I) for p in parties):
            res.append(Controle(ATTENTION, "Le mot « réserve » apparaît dans le mémoire",
                                "Hors procédure avec négociation, une réserve rend l'offre irrégulière. Vérifie le sens."))
        if not restants and not non_validees and not alertes:
            oks.append("mémoire relu et validé")

    # Check-list
    manquantes = list(dossier.exigences.filter(couverte=False).values_list("libelle", flat=True))
    if manquantes:
        res.append(Controle(ATTENTION, f"{len(manquantes)} exigence(s) de la check-list non cochée(s)",
                            " · ".join(m[:80] for m in manquantes[:5]) + (" …" if len(manquantes) > 5 else "")))
    elif dossier.exigences.exists():
        oks.append("check-list complète")
    return _trier(res, oks)


def controle_ca_dc2(textes: dict, fiche: dict, client) -> list[Controle]:
    """Le chiffre d'affaires écrit dans le DC2 doit être celui de la fiche client."""
    connus = []
    for l in fiche.get("chiffres", []) if isinstance(fiche.get("chiffres"), list) else []:
        v = coherence.montant(l.get("CA global HT"))
        if v:
            connus.append(v)
    connus += [float(c) for c in (client.ca_n1, client.ca_n2, client.ca_n3) if c]
    if not connus:
        return []
    res = []
    for nom, texte in textes.items():
        if not re.search(r"\bdc2\b", dce._bas(nom)):
            continue
        for m in re.finditer(r"\d{1,3}(?:[  \xa0.]\d{3})+(?:,\d{1,2})?\s*(?:€|euros?)", texte):
            v = coherence.montant(m.group(0))
            if v and v >= 10_000 and not any(abs(v - c) <= max(1.0, c * 0.005) for c in connus):
                proche = min(connus, key=lambda c: abs(c - v))
                res.append(Controle(ATTENTION, f"Le CA du DC2 ({_euros(v)}) diffère de la fiche client ({_euros(proche)})",
                                    f"Dans {nom}. Vérifie lequel est juste."))
    return res


def _euros(v: float) -> str:
    return f"{v:,.0f} €".replace(",", " ")


def _trier(res: list[Controle], oks: list[str]) -> list[Controle]:
    if oks:
        res.append(Controle(OK, " · ".join(dict.fromkeys(oks))))
    return sorted(res, key=lambda c: ORDRE[c.niveau])


# ---------- Dossier de dépôt ----------
def pieces_candidates(dossier: Dossier, aujourd_hui: date | None = None) -> list[dict]:
    """Ce qui peut partir dans le ZIP : pièces finales, mémoire exporté, documents valables du coffre."""
    ref = dossier.date_limite or aujourd_hui or date.today()
    out = [{"cle": f"p-{p.pk}", "nom": p.nom, "origine": "Pièces déposées", "fichier": p.fichier}
           for p in dossier.pieces.filter(categorie="Pièces déposées").order_by("nom")]
    noms = {dce._bas(x["nom"]) for x in out}
    if dossier.memoire.exists() and not any("memoire" in n for n in noms):
        out.append({"cle": "memoire", "nom": "Memoire_technique.docx", "origine": "Mémoire du CRM", "fichier": None})
    if dossier.client:
        exigences = dossier.analyse.exigences_data if hasattr(dossier, "analyse") else []
        demandes = {dce.type_coffre_exigence(e["exigence"] + " " + e.get("preuve", "")) for e in exigences}
        for d in dossier.client.documents_recents():
            if not d.fichier or (d.date_fin and d.date_fin < ref):
                continue
            if d.type in OBLIGATOIRES or d.type in demandes:
                out.append({"cle": f"c-{d.pk}", "nom": d.nom_fichier or d.type, "origine": f"Coffre : {d.type}",
                            "fichier": d.fichier, "type": d.type})
    return out


TYPE_VERS_RUBRIQUE = {
    "Extrait Kbis": "Extrait Kbis", "Attestation de vigilance URSSAF": "Attestation URSSAF",
    "Attestation de régularité fiscale": "Attestation fiscale",
    "Attestation d'assurance RC professionnelle": "Attestation d'assurance",
    "Attestation d'assurance décennale": "Attestation d'assurance",
    "Certification / qualification": "Qualification (Qualifelec, Qualibat…)",
    "Habilitations / titres du personnel": "Habilitations électriques / TST",
    "Bilan et compte de résultat": "Bilan / chiffre d'affaires", "RIB": "RIB",
}
RUBRIQUES_EN_PLUS = {"Offre de prix": (15, "Offre_prix", []), "Acte d'engagement": (14, "AE", [])}


def _rubrique(nom: str, type_coffre: str = "") -> str:
    if type_coffre in TYPE_VERS_RUBRIQUE:
        return TYPE_VERS_RUBRIQUE[type_coffre]
    bas = dce._bas(nom)
    if re.search(r"\b(bpu|dpgf|dqe|bordereau|offre financiere|devis)\b", bas):
        return "Offre de prix"
    if re.search(r"\b(ae|acte d engagement|attri1?)\b", bas):
        return "Acte d'engagement"
    return depot.deviner_rubrique(nom)


def preparer(dossier: Dossier, cles: set[str] | None = None) -> tuple[list, list[str]]:
    """Renvoie (pièces numérotées et renommées, alertes de forme). `cles` limite aux pièces choisies."""
    from .redaction import exporter_memoire
    for rub, valeur in RUBRIQUES_EN_PLUS.items():
        depot.RUBRIQUES.setdefault(rub, valeur)
    client = re.sub(r"[^A-Za-z0-9]+", "_", dce._bas(dossier.client.nom) if dossier.client else "")[:10]
    pieces, alertes = [], []
    for c in pieces_candidates(dossier):
        if cles is not None and c["cle"] not in cles:
            continue
        data = exporter_memoire(dossier) if c["cle"] == "memoire" else _lire(c["fichier"])
        ext = "." + c["nom"].rsplit(".", 1)[-1].lower() if "." in c["nom"] else ""
        p = depot.PieceDepot(nom=c["nom"], data=data, rubrique=_rubrique(c["nom"], c.get("type", "")))
        p.cle, p.origine, p.ext = c["cle"], c["origine"], ext
        if not p.est_pdf and ext in (".jpg", ".jpeg", ".png", ".heic", ".webp", ".tif", ".tiff", ".bmp"):
            pdf, alerte = depot.vers_pdf(p.nom, p.data)
            if pdf:
                p.data, p.ext = pdf, ".pdf"
            p.alertes.append(alerte)
        elif not p.est_pdf:
            p.alertes.append("Word : à exporter en PDF (Pages › Exporter › PDF) si la plateforme ou la signature l'exige.")
        pieces.append(p)
    depot.numeroter(pieces, client)
    for p in pieces:  # garder la vraie extension (un Word reste un Word)
        if not p.est_pdf and p.ext and p.nom_final.endswith(".pdf"):
            p.nom_final = p.nom_final[:-4][:depot.LIMITE_NOM - len(p.ext)].rstrip("_") + p.ext
        p.pages = depot.nb_pages(p.data) if p.est_pdf else None
    for groupe in depot.doublons(pieces):
        alertes.append("Pièces en double : " + ", ".join(pieces[i].nom for i in groupe))
    for niveau, texte in depot.verifier(pieces):
        if "n'est pas un PDF" not in texte:
            alertes.append(texte)
    return sorted(pieces, key=lambda p: p.nom_final), alertes


def archive(pieces: list) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in pieces:
            z.writestr(p.nom_final, p.data)
    return out.getvalue()
