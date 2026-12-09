"""Le calcul de la facturation : ce qui est prêt à facturer, les brouillons, la numérotation, les relances.
Tout est du calcul simple, sauf la lecture du relevé bancaire (Mistral), toujours confirmée par une personne."""
import csv
import io
import json
import re
from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.db import transaction
from django.db.models import Q

from clients.models import CODES_RH, Prestation
from marches import regles as regles_marches
from marches.models import Dossier
from rh import services as rh
from rh.services import adresse_mail, nom_mois, premier

from .models import Facture, LigneFacture, Paiement, ReglagesFacturation, echeance

PONCTUELLE = Q(type_mission="Ponctuelle") | Q(periodicite="Ponctuelle")


def _deja_facture(qs) -> bool:
    """Une ligne existe déjà sur une facture (pas sur un avoir qui l'annule)."""
    return qs.filter(facture__type=Facture.FACTURE).exclude(facture__avoirs__statut__in=[
        Facture.VALIDEE, Facture.ENVOYEE, Facture.PAYEE]).exists()


# ---------- 1. Ce qui est à facturer ce mois-ci ----------
def candidats(mois: date) -> list[dict]:
    """Chaque prestation terminée (ou due) pour ce mois et pas encore facturée, tous pôles confondus."""
    mois = premier(mois)
    reg = ReglagesFacturation.actuels()
    fin = rh._jour_du_mois(mois, 31)
    res = []

    # RH : une ligne par client et par mois (paie du mois)
    for mp in rh.preparer_mois(mois):
        p = mp.prestation
        ponctuelle = p.type_mission == "Ponctuelle" or p.periodicite == "Ponctuelle"
        if mp.fait("facture") or _deja_facture(mp.lignes_facture.all()):
            continue
        if ponctuelle and _deja_facture(p.lignes_facture.all()):
            continue
        if ponctuelle:
            pret, raison = True, "mission ponctuelle"
        elif reg.moment_paie == reg.DEBUT_MOIS or mp.fait("dsn"):
            pret, raison = True, "DSN envoyée" if mp.fait("dsn") else "facturée en début de mois"
        else:
            pret, raison = False, "attendre la DSN"
        res.append({"cle": f"mp-{mp.pk}", "client": p.client, "pole": "RH", "prestation": p, "mois_paie": mp,
                    "designation": f"{p.code} · {p.libelle}", "periode": "" if ponctuelle else nom_mois(mois),
                    "tarif": p.tarif, "pret": pret and p.tarif is not None,
                    "raison": raison if p.tarif is not None else "tarif manquant"})

    # Autres pôles : prestations mensuelles actives (compta, juridique…) et missions ponctuelles
    autres = (Prestation.objects.filter(statut="Active").exclude(code__in=CODES_RH)
              .exclude(date_debut__gt=fin).exclude(date_fin__lt=mois).select_related("client"))
    for p in autres:
        ponctuelle = p.type_mission == "Ponctuelle" or p.periodicite == "Ponctuelle"
        lignes = p.lignes_facture.all() if ponctuelle else p.lignes_facture.filter(mois=mois)
        if _deja_facture(lignes):
            continue
        res.append({"cle": f"p-{p.pk}", "client": p.client, "pole": p.pole.capitalize() if p.pole else "Autre",
                    "prestation": p, "designation": f"{p.code} · {p.libelle}",
                    "periode": "" if ponctuelle else nom_mois(mois), "tarif": p.tarif,
                    "pret": p.tarif is not None, "raison": "" if p.tarif is not None else "tarif manquant"})

    # Marchés publics : les dossiers déposés ce mois-ci (montant à saisir)
    for d in (Dossier.objects.filter(statut__in=regles_marches.DEPOSE_OU_PLUS, client__isnull=False,
                                     date_depot__gte=mois, date_depot__lte=fin).select_related("client")):
        if _deja_facture(d.lignes_facture.all()):
            continue
        res.append({"cle": f"d-{d.pk}", "client": d.client, "pole": "Marchés", "dossier": d,
                    "designation": f"Réponse à l'appel d'offres « {d.nom[:200]} »", "periode": "",
                    "tarif": None, "pret": False, "raison": "montant à saisir", "montant_libre": True})
    res.sort(key=lambda c: (c["client"].nom.lower(), c["pole"], c["designation"]))
    return res


def montant(texte) -> Decimal | None:
    brut = re.sub(r"[^\d,.\-]", "", str(texte or "")).replace(",", ".")
    if brut.count(".") > 1:
        brut = brut.replace(".", "", brut.count(".") - 1)
    try:
        return Decimal(brut).quantize(Decimal("0.01")) if brut else None
    except InvalidOperation:
        return None


@transaction.atomic
def preparer_brouillons(mois: date, cles: list[str], montants: dict[str, Decimal], par=None) -> list[Facture]:
    """Un brouillon par client avec toutes ses lignes cochées (plusieurs pôles = une seule facture)."""
    mois = premier(mois)
    par_client = OrderedDict()
    for c in candidats(mois):
        if c["cle"] not in cles:
            continue
        prix = montants.get(c["cle"]) if c.get("montant_libre") else c["tarif"]
        if prix is None:
            continue
        par_client.setdefault(c["client"], []).append((c, prix))
    factures = []
    for client, lignes in par_client.items():
        f = (Facture.objects.filter(client=client, mois=mois, statut=Facture.BROUILLON, type=Facture.FACTURE).first()
             or Facture.objects.create(client=client, mois=mois, cree_par=par))
        ordre = f.lignes.count()
        for i, (c, prix) in enumerate(lignes):
            LigneFacture.objects.create(
                facture=f, ordre=ordre + i, designation=c["designation"], periode=c["periode"], prix_unitaire=prix,
                prestation=c.get("prestation"), mois_paie=c.get("mois_paie"), dossier=c.get("dossier"), mois=mois)
        factures.append(f)
    return factures


# ---------- 2. Valider (numéro définitif) ----------
def problemes(f: Facture) -> list[str]:
    """Ce qui empêche de valider la facture."""
    reg = ReglagesFacturation.actuels()
    out = [f"Réglages de SOLA CONSEILS à compléter : {', '.join(reg.manquants())}."] if reg.manquants() else []
    if not (f.client.adresse or "").strip():
        out.append("Adresse du client manquante.")
    lignes = list(f.lignes.all())
    if not lignes:
        out.append("La facture n'a aucune ligne.")
    if f.type == Facture.FACTURE and any(l.prix_unitaire <= 0 for l in lignes):
        out.append("Une ligne n'a pas de prix.")
    return out


def avertissements(f: Facture) -> list[str]:
    out = []
    if not re.sub(r"\D", "", f.client.siret or ""):
        out.append("SIREN du client absent : il devient obligatoire avec la facture électronique.")
    return out


@transaction.atomic
def valider(f: Facture, par=None, aujourd_hui: date | None = None) -> Facture:
    f = Facture.objects.select_for_update().get(pk=f.pk)
    if f.statut != Facture.BROUILLON:
        return f
    erreurs = problemes(f)
    if erreurs:
        raise ValueError(" ".join(erreurs))
    jour = aujourd_hui or date.today()
    reg = ReglagesFacturation.objects.select_for_update().get(pk=ReglagesFacturation.actuels().pk)
    if reg.annee_compteur != jour.year:
        reg.annee_compteur, reg.prochain_numero = jour.year, 1
    prefixe = "AV" if f.type == Facture.AVOIR else "FA"
    f.numero = f"{prefixe}-{jour.year}-{reg.prochain_numero:04d}"
    reg.prochain_numero += 1
    reg.save(update_fields=["annee_compteur", "prochain_numero"])
    f.statut, f.date_facture, f.valide_par = Facture.VALIDEE, jour, par
    f.date_echeance = echeance(jour, reg.delai_paiement) if f.type == Facture.FACTURE else None
    f.save()
    if f.type == Facture.FACTURE:
        for l in f.lignes.select_related("mois_paie"):
            if l.mois_paie and not l.mois_paie.fait("facture"):
                rh.cocher(l.mois_paie, "facture", par)
    return f


@transaction.atomic
def creer_avoir(f: Facture, par=None) -> Facture:
    """Pour corriger une facture validée : un avoir qui l'annule (à valider à son tour)."""
    a = Facture.objects.create(type=Facture.AVOIR, client=f.client, mois=f.mois, avoir_de=f, cree_par=par,
                               note=f"Avoir sur la facture {f.numero}")
    for l in f.lignes.all():
        LigneFacture.objects.create(facture=a, ordre=l.ordre, designation=l.designation, periode=l.periode,
                                    quantite=l.quantite, prix_unitaire=-l.prix_unitaire)
    return a


# ---------- 3. Mails (préparés : c'est la personne qui envoie) ----------
def _signature(par) -> str:
    return f"{getattr(par, 'prenom', '') or '[Signature]'}\nSOLA CONSEILS"


def mail_facture(f: Facture, par=None) -> dict:
    dest = adresse_mail(f.client.contact)
    objet = f"{f.type} {f.numero} – SOLA CONSEILS"
    corps = (f"Bonjour,\n\nVeuillez trouver ci-jointe notre {f.type.lower()} {f.numero} d'un montant de "
             f"{euros(f.total)}" + (f", à régler avant le {f.date_echeance:%d/%m/%Y}." if f.date_echeance else ".")
             + f"\n\nBien cordialement,\n{_signature(par)}")
    return {"destinataire": dest, "objet": objet, "corps": corps,
            "mailto": f"mailto:{quote(dest)}?subject={quote(objet)}&body={quote(corps)}"}


def niveau_relance(f: Facture, aujourd_hui: date | None = None) -> int:
    """0 = pas encore, 1 = relance courtoise, 2 = relance ferme."""
    reg = ReglagesFacturation.actuels()
    j = f.jours_de_retard(aujourd_hui)
    if j >= reg.relance2_jours and f.nb_relances >= 1:
        return 2
    return 1 if j >= reg.relance1_jours else 0


def mail_relance(f: Facture, par=None, aujourd_hui: date | None = None) -> dict:
    dest = adresse_mail(f.client.contact)
    j = f.jours_de_retard(aujourd_hui)
    ferme = niveau_relance(f, aujourd_hui) == 2
    objet = f"{'Deuxième relance' if ferme else 'Rappel'} : facture {f.numero}"
    if ferme:
        texte = (f"Sauf erreur de notre part, notre facture {f.numero} de {euros(f.total)}, échue le "
                 f"{f.date_echeance:%d/%m/%Y}, reste impayée malgré notre précédent rappel ({j} jours de retard).\n\n"
                 "Merci de procéder à son règlement sous 8 jours, ou de nous contacter si un problème la concerne.")
    else:
        texte = (f"Sauf erreur de notre part, notre facture {f.numero} de {euros(f.total)}, échue le "
                 f"{f.date_echeance:%d/%m/%Y}, n'a pas encore été réglée.\n\n"
                 "Si le paiement est déjà parti, merci de ne pas tenir compte de ce message.")
    corps = f"Bonjour,\n\n{texte}\n\nBien cordialement,\n{_signature(par)}"
    return {"destinataire": dest, "objet": objet, "corps": corps, "ferme": ferme,
            "mailto": f"mailto:{quote(dest)}?subject={quote(objet)}&body={quote(corps)}"}


def euros(m) -> str:
    m = Decimal(m or 0).quantize(Decimal("0.01"))
    entier, dec = f"{abs(m):.2f}".split(".")
    groupes = re.sub(r"(?<=\d)(?=(\d{3})+$)", " ", entier)
    return f"{'-' if m < 0 else ''}{groupes},{dec} €"


# ---------- 4. Paiements ----------
@transaction.atomic
def marquer_payee(f: Facture, le: date, par=None, montant_recu: Decimal | None = None, libelle: str = "") -> None:
    Paiement.objects.create(facture=f, date=le, montant=montant_recu if montant_recu is not None else f.total,
                            libelle=libelle[:300], saisi_par=par)
    f.statut, f.payee_le = Facture.PAYEE, le
    f.save(update_fields=["statut", "payee_le"])


P_RELEVE = """Voici le texte d'un relevé de compte bancaire d'entreprise.
Liste UNIQUEMENT les opérations au crédit (argent reçu : virements, remises de chèques).
Réponds en JSON : {{"credits": [{{"date": "AAAA-MM-JJ", "montant": "1234.56", "libelle": "texte de l'opération"}}]}}
N'invente rien : si une information manque, mets "".

RELEVÉ :
<<<
{texte}
>>>"""


def _chiffres(t: str) -> str:
    return re.sub(r"[\s  .,]", "", t)


def lire_releve_bancaire(nom: str, data: bytes) -> list[dict]:
    """Les crédits du relevé, lus par Mistral ; un montant introuvable dans le relevé est écarté."""
    from marches.dce import lire_fichier
    from noyau.ia import IAErreur, demander

    texte = "\n".join(p.texte for p in lire_fichier(nom, data)).strip()
    if len(texte) < 40:
        raise IAErreur("Le relevé ne contient pas de texte lisible (scan ou photo ?).")
    reponse = demander(P_RELEVE.format(texte=texte[:40000]), json_attendu=True, tentatives=2, delai=120)
    try:
        brut = json.loads(reponse[reponse.find("{"):reponse.rfind("}") + 1]).get("credits") or []
    except (ValueError, AttributeError) as exc:
        raise IAErreur("Réponse de Mistral illisible.") from exc
    chiffres = _chiffres(texte)
    credits = []
    for c in brut:
        m = montant(c.get("montant"))
        if m is None or m <= 0 or f"{m:.2f}".replace(".", "") not in chiffres:
            continue  # garde-fou : le montant doit figurer dans le relevé
        try:
            le = date.fromisoformat(str(c.get("date") or ""))
        except ValueError:
            le = None
        credits.append({"date": le, "montant": m, "libelle": str(c.get("libelle") or "")[:300]})
    return credits


def rapprocher(credits: list[dict]) -> list[dict]:
    """Propose pour chaque crédit la facture en attente de même montant (le nom du client départage)."""
    from rh.import_suivi import normaliser as normaliser_nom

    ouvertes = [f for f in Facture.objects.filter(type=Facture.FACTURE, statut__in=[Facture.VALIDEE, Facture.ENVOYEE])
                .select_related("client").prefetch_related("lignes")]
    prises = set()
    out = []
    for c in credits:
        memes = [f for f in ouvertes if f.total == c["montant"] and f.pk not in prises]
        lib = normaliser_nom(c["libelle"])
        nommees = [f for f in memes if normaliser_nom(f.client.nom) and normaliser_nom(f.client.nom) in lib]
        choix = (nommees or memes)
        f = choix[0] if len(choix) == 1 or nommees else None
        if f:
            prises.add(f.pk)
        out.append({**c, "facture": f, "possibles": memes if not f else []})
    return out


# ---------- 5. Tableaux ----------
def a_encaisser(aujourd_hui: date | None = None) -> list[Facture]:
    return [f for f in Facture.objects.filter(type=Facture.FACTURE, statut__in=[Facture.VALIDEE, Facture.ENVOYEE])
            .select_related("client").prefetch_related("lignes")]


def export_oxygene(debut: date, fin: date) -> bytes:
    """Journal des ventes en CSV (une ligne par facture) à importer dans Oxygène. [À VALIDER] : le format exact
    attendu par Oxygène (comptes, colonnes) reste à confirmer."""
    tampon = io.StringIO()
    w = csv.writer(tampon, delimiter=";")
    w.writerow(["Date", "Numéro", "Type", "Client", "Identifiant Cegid", "SIREN", "Montant", "Échéance"])
    for f in (Facture.objects.exclude(statut=Facture.BROUILLON).filter(date_facture__gte=debut, date_facture__lte=fin)
              .select_related("client").prefetch_related("lignes").order_by("date_facture", "numero")):
        w.writerow([f"{f.date_facture:%d/%m/%Y}", f.numero, f.type, f.client.nom, f.client.id_cegid,
                    re.sub(r"\D", "", f.client.siret or "")[:9], f"{f.total:.2f}".replace(".", ","),
                    f"{f.date_echeance:%d/%m/%Y}" if f.date_echeance else ""])
    return ("﻿" + tampon.getvalue()).encode("utf-8")


def mois_precedent_fin(jour: date) -> date:
    return premier(jour) - timedelta(days=1)
