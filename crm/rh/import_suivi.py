"""Import du fichier Excel « Suivi clients par prestation » dans la base.

Les données vont dans la base (chiffrée), jamais dans le code. On lit de préférence la feuille
« Suivi prestations actualisé » (une colonne par prestation P01…P06, SIRET, coordonnées), sinon
« Suivi prestations » (une colonne « Prestations » en texte).
"""

import difflib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction

from clients.models import CATALOGUE, Client, Prestation

from .services import journal

FEUILLES = ("Suivi prestations actualisé", "Suivi prestations")


class ImportErreur(Exception):
    """Fichier illisible ou pas au bon format (message à afficher)."""


def normaliser(texte) -> str:
    t = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return re.sub(r"\b(sarl|sas|sasu|eurl|ets|ste|societe|ei|eirl)\b", "", t).strip() or t


def _choix(valeur, choix: list[str], defaut: str) -> tuple[str, bool]:
    v = str(valeur or "").strip()
    for c in choix:
        if normaliser(c) == normaliser(v):
            return c, True
    return defaut, not v


def _date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v).strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def _montant(v) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace("€", "").replace(" ", "").replace(" ", "").replace(",", ".")).quantize(
            Decimal("0.01"))
    except InvalidOperation:
        return None


def _code_depuis_texte(texte: str) -> str | None:
    n = normaliser(texte)
    if not n:
        return None
    m = re.match(r"p0?([1-6])\b", n)
    if m:
        return f"P0{m.group(1)}"
    for code, (libelle, _) in CATALOGUE.items():
        if normaliser(libelle)[:40] == n[:40]:
            return code
    meilleur = difflib.get_close_matches(n, {normaliser(l): c for c, (l, _) in CATALOGUE.items()}, n=1, cutoff=0.6)
    return {normaliser(l): c for c, (l, _) in CATALOGUE.items()}[meilleur[0]] if meilleur else None


# ---------- 1. Lire le fichier ----------
ENTETES = {
    "identifiant cegid": "id_cegid", "nom du client": "nom", "prestations": "prestations",
    "precision autres prestations": "precision", "type de mission": "type", "date de debut": "debut",
    "date de fin": "fin", "periodicite": "periodicite", "statut de la prestation": "statut",
    "referent sola conseils": "referent", "tarif convenu": "tarif", "facturation": "facturation",
    "derniere intervention": "derniere", "prochaine echeance": "prochaine", "observations actions": "observations",
    "n siret siren": "siret", "activites": "activite", "coordonnees": "telephone",
}


def lire(data: bytes) -> list[dict]:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)
    except Exception as exc:  # fichier abîmé, pas un Excel…
        raise ImportErreur("Ce fichier n'est pas un Excel lisible (.xlsx).") from exc
    feuille = next((wb[n] for n in FEUILLES if n in wb.sheetnames), None)
    if feuille is None:
        raise ImportErreur(f"Je ne trouve ni la feuille « {FEUILLES[0]} » ni « {FEUILLES[1]} ».")
    lignes = list(feuille.iter_rows(values_only=True))
    i_entete = next((i for i, l in enumerate(lignes[:20]) if any(normaliser(c) == "identifiant cegid" for c in l)),
                    None)
    if i_entete is None:
        raise ImportErreur("Je ne trouve pas la ligne de titres (« Identifiant Cegid », « Nom du client »…).")
    colonnes = {}
    for j, titre in enumerate(lignes[i_entete]):
        cle = ENTETES.get(re.sub(r"\s+", " ", normaliser(titre).replace(" eur", "")).strip())
        if cle and cle not in colonnes:
            colonnes[cle] = j
    if "telephone" in colonnes:
        colonnes["mail"] = colonnes["telephone"] + 1
    debut = i_entete + 1
    codes = {}
    if debut < len(lignes):
        codes = {j: str(v).strip().upper() for j, v in enumerate(lignes[debut]) if re.fullmatch(r"P0[1-6]", str(v or "").strip().upper())}
        if codes:
            debut += 1
    if "nom" not in colonnes:
        raise ImportErreur("Colonne « Nom du client » introuvable.")

    res = []
    for n, l in enumerate(lignes[debut:], start=debut + 1):
        val = lambda cle: l[colonnes[cle]] if cle in colonnes and colonnes[cle] < len(l) else None  # noqa: E731
        nom = str(val("nom") or "").strip()
        if not nom:
            continue
        if codes:
            liste = [c for j, c in codes.items() if j < len(l) and str(l[j] or "").strip()]
        else:
            c = _code_depuis_texte(val("prestations"))
            liste = [c] if c else []
        siret = re.sub(r"\D", "", str(val("siret") or ""))
        res.append({
            "ligne": n, "id_cegid": str(val("id_cegid") or "").strip(), "nom": nom, "codes": liste,
            "precision": str(val("precision") or "").strip(), "type": val("type"), "debut": _date(val("debut")),
            "fin": _date(val("fin")), "periodicite": val("periodicite"), "statut": val("statut"),
            "referent": str(val("referent") or "").strip(), "tarif": _montant(val("tarif")),
            "facturation": val("facturation"), "derniere": _date(val("derniere")),
            "prochaine": _date(val("prochaine")), "observations": str(val("observations") or "").strip(),
            "siret": siret if len(siret) in (9, 14) else "", "activite": str(val("activite") or "").strip(),
            "telephone": str(val("telephone") or "").strip(), "mail": str(val("mail") or "").strip(),
        })
    if not res:
        raise ImportErreur("Aucune ligne de client trouvée dans le fichier.")
    return res


# ---------- 2. Préparer (sans rien enregistrer) ----------
@dataclass
class Ligne:
    donnees: dict
    action: str = "nouveau"            # nouveau / relie / proche / ignore
    client: Client | None = None
    proches: list = field(default_factory=list)
    alertes: list = field(default_factory=list)

    @property
    def n(self):
        return self.donnees["ligne"]


def preparer(rows: list[dict]) -> list[Ligne]:
    clients = list(Client.objects.all())
    par_cegid = {c.id_cegid: c for c in clients if c.id_cegid}
    par_siren = {re.sub(r"\D", "", c.siret)[:9]: c for c in clients if len(re.sub(r"\D", "", c.siret)) >= 9}
    par_nom = {normaliser(c.nom): c for c in clients}
    noms = list(par_nom)
    plan = []
    for r in rows:
        lg = Ligne(r)
        c = (par_cegid.get(r["id_cegid"]) or (par_siren.get(r["siret"][:9]) if r["siret"] else None)
             or par_nom.get(normaliser(r["nom"])))
        if c:
            lg.action, lg.client = "relie", c
        else:
            proches = difflib.get_close_matches(normaliser(r["nom"]), noms, n=3, cutoff=0.8)
            if proches:
                lg.action, lg.proches = "proche", [par_nom[p] for p in proches]
        if not r["codes"]:
            lg.alertes.append("Aucune prestation cochée (P01 à P06) : seule la fiche client sera créée ou complétée.")
        for cle, choix, defaut in (("statut", Prestation.STATUTS, "Active"), ("type", Prestation.TYPES, "Mensuelle"),
                                   ("periodicite", Prestation.PERIODICITES, "Mensuelle"),
                                   ("facturation", Prestation.FACTURATIONS, "À facturer")):
            v, ok = _choix(r[cle], [c for c, _ in choix], defaut)
            if not ok:
                lg.alertes.append(f"{cle.capitalize()} « {r[cle]} » inconnu : « {v} » retenu.")
        plan.append(lg)
    return plan


def referents(rows: list[dict]) -> list[str]:
    return sorted({r["referent"] for r in rows if r["referent"]})


def deviner_compte(nom: str):
    """Le compte de l'appli qui correspond à un référent du fichier (nom de famille ou prénom), s'il est sûr."""
    n = set(normaliser(nom).replace("m ", " ").split())
    trouves = [u for u in get_user_model().objects.filter(is_active=True)
               if n & {normaliser(x) for x in (u.first_name, u.last_name, u.username) if x}]
    return trouves[0] if len(trouves) == 1 else None


# ---------- 3. Importer pour de vrai ----------
@transaction.atomic
def importer(plan: list[Ligne], choix: dict[int, str], comptes: dict[str, object], par=None) -> dict:
    """choix : n° de ligne -> « creer » ou « relier:<pk> » pour les noms proches.
    comptes : nom du référent dans le fichier -> compte de l'appli (ou None)."""
    bilan = {"clients_crees": 0, "clients_relies": 0, "prestations_creees": 0, "prestations_maj": 0, "ignorees": 0}
    for lg in plan:
        r = lg.donnees
        client = lg.client
        if lg.action == "proche":
            ch = choix.get(lg.n, "")
            if ch.startswith("relier:"):
                client = next((c for c in lg.proches if str(c.pk) == ch.split(":", 1)[1]), None)
            elif ch != "creer":
                bilan["ignorees"] += 1
                continue
        if client is None:
            nom = r["nom"]
            if Client.objects.filter(nom=nom).exists():
                nom = f"{nom} ({r['id_cegid'] or r['ligne']})"
            client = Client.objects.create(nom=nom)
            bilan["clients_crees"] += 1
        else:
            bilan["clients_relies"] += 1
        # On complète la fiche sans écraser ce qui est déjà rempli.
        maj = []
        for champ, valeur in (("id_cegid", r["id_cegid"]), ("siret", r["siret"]), ("activite", r["activite"][:300])):
            if valeur and not getattr(client, champ):
                setattr(client, champ, valeur)
                maj.append(champ)
        coord = " · ".join(x for x in (r["telephone"], r["mail"]) if x)
        if coord and coord not in (client.contact or ""):
            client.contact = f"{client.contact}\n{coord}".strip() if client.contact else coord
            maj.append("contact")
        if maj:
            client.save(update_fields=maj + ["maj_le"])

        for code in r["codes"]:
            valeurs = {
                "precision": r["precision"][:200],
                "type_mission": _choix(r["type"], [c for c, _ in Prestation.TYPES], "Mensuelle")[0],
                "periodicite": _choix(r["periodicite"], [c for c, _ in Prestation.PERIODICITES], "Mensuelle")[0],
                "date_debut": r["debut"], "date_fin": r["fin"],
                "statut": _choix(r["statut"], [c for c, _ in Prestation.STATUTS], "Active")[0],
                "referent_nom": r["referent"][:120],
                "tarif": r["tarif"],
                "facturation": _choix(r["facturation"], [c for c, _ in Prestation.FACTURATIONS], "À facturer")[0],
            }
            if comptes.get(r["referent"]):  # sans compte choisi, on garde celui déjà attribué
                valeurs["referent"] = comptes[r["referent"]]
            if r["derniere"]:
                valeurs["derniere_intervention"] = r["derniere"]
            if r["prochaine"]:
                valeurs["prochaine_echeance"] = r["prochaine"]
            if r["observations"]:
                valeurs["observations"] = r["observations"]
            p, cree = Prestation.objects.update_or_create(client=client, code=code, defaults=valeurs)
            bilan["prestations_creees" if cree else "prestations_maj"] += 1
        journal(client, "Importé depuis le fichier de suivi Excel", par)
    return bilan
