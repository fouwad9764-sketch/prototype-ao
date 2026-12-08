"""Règles du pôle RH : le mois de paie de chaque client, ses échéances, ses retards et la prochaine action.

Tout ici est du calcul simple (pas d'IA), pour être fiable. L'IA ne sert qu'à lire le relevé CSSM.
"""

import calendar
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.db import transaction
from django.utils import timezone

from clients.models import CODES_RH, Prestation

from .models import ETAPES, LIBELLES, CalendrierRH, EvenementRH, MoisPaie

MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
           "novembre", "décembre"]


def nom_mois(mois: date) -> str:
    return f"{MOIS_FR[mois.month - 1]} {mois.year}"


def premier(jour: date) -> date:
    return jour.replace(day=1)


def mois_suivant(mois: date) -> date:
    return (mois.replace(day=28) + timedelta(days=4)).replace(day=1)


def mois_precedent(mois: date) -> date:
    return (mois - timedelta(days=1)).replace(day=1)


def _jour_du_mois(mois: date, jour: int) -> date:
    return mois.replace(day=min(max(jour, 1), calendar.monthrange(mois.year, mois.month)[1]))


# ---------- Qui est concerné ce mois-ci ----------
def prestations_du_mois(mois: date):
    """Les prestations RH actives pendant ce mois : P01 et P02 mensuelles, et toujours P03 (validé par le pôle RH)."""
    from django.db.models import Q

    fin = _jour_du_mois(mois, 31)
    ponctuelle = Q(type_mission="Ponctuelle") | Q(periodicite="Ponctuelle")
    qs = (Prestation.objects.filter(code__in=CODES_RH, statut="Active")
          .exclude(ponctuelle & ~Q(code="P03"))
          .exclude(date_debut__gt=fin).exclude(date_fin__lt=mois)
          .select_related("client", "referent"))
    return qs


def preparer_mois(mois: date) -> list[MoisPaie]:
    """Crée (si besoin) la ligne de chaque client pour ce mois, puis renvoie toutes les lignes du mois."""
    mois = premier(mois)
    existants = set(MoisPaie.objects.filter(mois=mois).values_list("prestation_id", flat=True))
    MoisPaie.objects.bulk_create([MoisPaie(prestation=p, mois=mois)
                                  for p in prestations_du_mois(mois) if p.pk not in existants])
    return list(MoisPaie.objects.filter(mois=mois).select_related("prestation__client", "prestation__referent")
                .order_by("prestation__client__nom", "prestation__code"))


# ---------- Échéances, retards, prochaine action ----------
def echeances(mois: date, cal: CalendrierRH | None = None) -> dict[str, date]:
    """Date limite de chaque étape. Les bulletins et leur envoi doivent être faits avant la DSN."""
    cal = cal or CalendrierRH.actuel()
    dsn = _jour_du_mois(mois_suivant(mois), cal.jour_dsn)
    return {"elements": _jour_du_mois(mois, cal.jour_elements), "bulletins": dsn, "envoi": dsn, "dsn": dsn,
            "urssaf": dsn, "facture": _jour_du_mois(mois_suivant(mois), 31)}


def etat(mp: MoisPaie, etape: str, aujourd_hui: date | None = None, ech: dict | None = None) -> str:
    """« fait », « retard » ou « a_faire »."""
    if mp.fait(etape):
        return "fait"
    aujourd_hui = aujourd_hui or date.today()
    limite = (ech or echeances(mp.mois)).get(etape)
    return "retard" if limite and aujourd_hui > limite else "a_faire"


def prochaine_action(mp: MoisPaie, aujourd_hui: date | None = None, ech: dict | None = None) -> dict | None:
    """La première étape pas encore faite, avec sa date limite et si elle est en retard."""
    ech = ech or echeances(mp.mois)
    for code, libelle in ETAPES:
        if not mp.fait(code):
            return {"code": code, "libelle": libelle, "date": ech.get(code),
                    "retard": etat(mp, code, aujourd_hui, ech) == "retard"}
    return None


def ligne(mp: MoisPaie, aujourd_hui: date | None = None, ech: dict | None = None) -> dict:
    ech = ech or echeances(mp.mois)
    etats = {code: etat(mp, code, aujourd_hui, ech) for code, _ in ETAPES}
    return {"mp": mp, "p": mp.prestation, "c": mp.prestation.client, "etats": etats,
            "action": prochaine_action(mp, aujourd_hui, ech), "en_retard": "retard" in etats.values()}


def tableau(mois: date, aujourd_hui: date | None = None) -> dict:
    """Tout ce qu'affiche l'écran « Paie du mois »."""
    from .models import ReleveUrssaf

    mois = premier(mois)
    ech = echeances(mois)
    lignes = [ligne(mp, aujourd_hui, ech) for mp in preparer_mois(mois)]
    lignes.sort(key=lambda l: (not l["en_retard"], l["action"] is None, l["c"].nom.lower()))
    derniers = {}
    for r in ReleveUrssaf.objects.filter(client__in=[l["c"] for l in lignes]).order_by("client_id", "-date_releve",
                                                                                         "-saisi_le"):
        derniers.setdefault(r.client_id, r)
    for l in lignes:
        l["urssaf"] = derniers.get(l["c"].pk)
    return {
        "mois": mois, "echeances": ech, "lignes": lignes,
        "nb_clients": len(lignes),
        "nb_elements_manquants": sum(1 for l in lignes if not l["mp"].fait("elements")),
        "nb_bulletins_a_faire": sum(1 for l in lignes if not l["mp"].fait("bulletins")),
        "nb_dsn_a_faire": sum(1 for l in lignes if not l["mp"].fait("dsn")),
        "nb_urssaf_a_surveiller": sum(1 for l in lignes if l["urssaf"] and l["urssaf"].a_surveiller),
        "nb_retard": sum(1 for l in lignes if l["en_retard"]),
    }


# ---------- Cocher une étape ----------
def journal(client, texte: str, par=None) -> EvenementRH:
    return EvenementRH.objects.create(client=client, texte=texte, par=par)


def mettre_a_jour_suivi(p: Prestation, mp: MoisPaie, quoi: str | None) -> None:
    """Remplit « dernière intervention » et « prochaine échéance » de la prestation (colonnes du fichier Excel)."""
    champs = []
    if quoi:
        p.derniere_intervention = timezone.localdate()
        p.derniere_intervention_quoi = quoi[:200]
        champs += ["derniere_intervention", "derniere_intervention_quoi"]
    action = prochaine_action(mp)
    if action is None:
        mp_suivant = mois_suivant(mp.mois)
        action = {"libelle": LIBELLES["elements"], "date": echeances(mp_suivant)["elements"]}
        action["libelle"] = f"{action['libelle']} ({nom_mois(mp_suivant)})"
    else:
        action = {"libelle": f"{action['libelle']} ({nom_mois(mp.mois)})", "date": action["date"]}
    p.prochaine_echeance, p.prochaine_echeance_quoi = action["date"], action["libelle"][:200]
    p.save(update_fields=champs + ["prochaine_echeance", "prochaine_echeance_quoi", "maj_le"])


@transaction.atomic
def cocher(mp: MoisPaie, etape: str, par=None, fait: bool = True) -> MoisPaie:
    if etape not in LIBELLES:
        raise ValueError(etape)
    mp = MoisPaie.objects.select_for_update().get(pk=mp.pk)
    if fait and etape not in mp.faits:
        mp.faits[etape] = {"le": timezone.localdate().isoformat(), "par": getattr(par, "prenom", "") or ""}
        quoi = f"{LIBELLES[etape]} ({nom_mois(mp.mois)})"
        journal(mp.prestation.client, quoi, par)
    elif not fait and etape in mp.faits:
        del mp.faits[etape]
        quoi = None
        journal(mp.prestation.client, f"Décoché : {LIBELLES[etape]} ({nom_mois(mp.mois)})", par)
    else:
        return mp
    mp.save(update_fields=["faits"])
    mettre_a_jour_suivi(mp.prestation, mp, quoi)
    return mp


# ---------- Relance du client ----------
def adresse_mail(texte: str) -> str:
    m = re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", texte or "")
    return m.group(0) if m else ""


def relance_elements(mp: MoisPaie, signature: str = "") -> dict:
    """Le mail de relance pour les éléments de paie (préparé : c'est la personne qui l'envoie)."""
    client = mp.prestation.client
    limite = echeances(mp.mois)["elements"]
    objet = f"Fiche navette de {nom_mois(mp.mois)} – {client.nom}"
    corps = (
        "Bonjour,\n\n"
        f"Pour préparer les bulletins de paie de {nom_mois(mp.mois)}, merci de nous retourner la fiche navette "
        f"complétée {'dès que possible' if date.today() > limite else f'avant le {limite:%d/%m/%Y}'}, avec :\n"
        "- heures travaillées et heures supplémentaires ;\n"
        "- absences (maladie, congés, autres) ;\n"
        "- primes et avantages ;\n"
        "- embauches et départs éventuels.\n\n"
        "S'il n'y a aucun changement ce mois-ci, un simple mail pour nous le confirmer suffit.\n\n"
        "Bien cordialement,\n"
        f"{signature or '[Signature]'}\nSOLA CONSEILS"
    )
    dest = adresse_mail(client.contact)
    return {"destinataire": dest, "objet": objet, "corps": corps,
            "mailto": f"mailto:{quote(dest)}?subject={quote(objet)}&body={quote(corps)}"}


# ---------- Relevé CSSM lu par Mistral ----------
P_CSSM = """Voici le texte d'un relevé de compte de cotisations sociales (CSSM, caisse de sécurité sociale de Mayotte) \
d'une entreprise cliente.
Réponds en JSON avec exactement ces clés :
- "date_releve" : date du relevé au format AAAA-MM-JJ, ou "" ;
- "situation" : "À jour" si rien n'est dû, "Débiteur" si une somme reste à payer, "Créditeur" si l'entreprise \
a un crédit, "À vérifier" si ce n'est pas clair ;
- "montant_du" : montant total restant dû, en chiffres avec un point décimal (ex. "1234.56"), ou "" ;
- "actions" : liste de 0 à 5 actions concrètes à faire pour le cabinet (payer une échéance, demander un délai, \
régulariser une déclaration, contester une majoration…), chacune en une phrase courte, uniquement si le relevé \
le justifie.

TEXTE DU RELEVÉ :
<<<
{texte}
>>>"""


def _montant(valeur) -> Decimal | None:
    brut = re.sub(r"[^\d,.\-]", "", str(valeur or "")).replace(",", ".")
    if brut.count(".") > 1:
        brut = brut.replace(".", "", brut.count(".") - 1)
    try:
        return Decimal(brut).quantize(Decimal("0.01")) if brut else None
    except InvalidOperation:
        return None


def _chiffres(texte: str) -> str:
    return re.sub(r"[\s  .,]", "", texte)


def nettoyer_releve(brut: dict, texte: str) -> dict:
    """Garde-fou : la situation doit être une valeur connue et le montant doit figurer dans le relevé."""
    from .models import ReleveUrssaf

    situations = [s for s, _ in ReleveUrssaf.SITUATIONS]
    situation = brut.get("situation") if brut.get("situation") in situations else "À vérifier"
    montant = _montant(brut.get("montant_du"))
    alertes = []
    if montant is not None:
        entier = f"{montant:.2f}".replace(".", "")
        if entier.rstrip("0") and entier not in _chiffres(texte) and f"{int(montant)}" not in _chiffres(texte):
            alertes.append(f"Montant {montant} € introuvable dans le relevé : vérifie-le.")
            situation = "À vérifier"
    try:
        date_releve = date.fromisoformat(str(brut.get("date_releve") or ""))
    except ValueError:
        date_releve = None
    actions = brut.get("actions") or []
    if isinstance(actions, str):
        actions = [actions]
    actions = [str(a).strip() for a in actions if str(a).strip()][:5]
    return {"situation": situation, "montant_du": montant, "date_releve": date_releve,
            "actions": "\n".join(f"- {a}" for a in actions), "alertes": alertes}


def lire_releve(nom: str, data: bytes) -> dict:
    """Lit un relevé (PDF, photo exclue) avec Mistral. Lève IAErreur si la lecture est impossible."""
    from marches.dce import lire_fichier
    from noyau.ia import CONSIGNES_RH, IAErreur, demander

    texte = "\n".join(p.texte for p in lire_fichier(nom, data)).strip()
    if len(texte) < 40:
        raise IAErreur("Le relevé ne contient pas de texte lisible (scan ou photo ?). Remplis les cases à la main.")
    reponse = demander(P_CSSM.format(texte=texte[:30000]), json_attendu=True, tentatives=2, delai=90,
                       consignes=CONSIGNES_RH)
    try:
        brut = json.loads(reponse[reponse.find("{"):reponse.rfind("}") + 1])
    except ValueError as exc:
        raise IAErreur("Réponse de Mistral illisible : remplis les cases à la main.") from exc
    return nettoyer_releve(brut, texte)


# ---------- Salariés ----------
def cdd_qui_finissent(clients, aujourd_hui: date | None = None, jours: int = 30) -> list:
    from .models import Salarie

    return [s for s in Salarie.objects.filter(client__in=clients, date_fin_prevue__isnull=False,
                                              date_sortie__isnull=True).select_related("client")
            if s.fin_proche(aujourd_hui, jours)]
