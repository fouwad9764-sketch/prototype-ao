from datetime import date

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from clients.models import Client
from noyau.ia import IAErreur
from rh.services import mois_precedent, mois_suivant, nom_mois, premier

from . import services
from .forms import ClientFacturationForm, LigneForm, NouvelleFactureForm, PayeeForm, ReglagesForm, ReleveForm
from .models import Facture, LigneFacture, ReglagesFacturation
from .pdf import facture_pdf

CTX = {"espace": "facturation"}


def _mois(request) -> date:
    try:
        a, m = (request.GET.get("mois") or request.POST.get("mois") or "").split("-")
        return date(int(a), int(m), 1)
    except ValueError:
        return premier(timezone.localdate())


# ---------- À facturer ----------
def a_facturer(request):
    mois = _mois(request)
    cands = services.candidats(mois)
    brouillons = list(Facture.objects.filter(statut=Facture.BROUILLON).select_related("client")
                      .prefetch_related("lignes"))
    ouvertes = services.a_encaisser()
    return render(request, "facturation/a_facturer.html", {
        **CTX, "vue": "a_facturer", "mois": mois, "nom_mois": nom_mois(mois),
        "precedent": mois_precedent(mois), "suivant": mois_suivant(mois), "candidats": cands,
        "nb_prets": sum(1 for c in cands if c["pret"]),
        "total_prets": services.euros(sum((c["tarif"] for c in cands if c["pret"] and c["tarif"]), 0)),
        "brouillons": brouillons, "nb_retard": sum(1 for f in ouvertes if f.jours_de_retard()),
        "reglages_manquants": ReglagesFacturation.actuels().manquants()})


@require_POST
def preparer(request):
    mois = _mois(request)
    cles = request.POST.getlist("cle")
    montants = {k[8:]: services.montant(v) for k, v in request.POST.items() if k.startswith("montant_") and v.strip()}
    factures = services.preparer_brouillons(mois, cles, montants, request.user)
    if factures:
        messages.success(request, f"{len(factures)} brouillon(s) préparé(s) : vérifie-les puis valide-les.")
    else:
        messages.warning(request, "Rien de coché (ou montant manquant) : aucun brouillon préparé.")
    return redirect(reverse("facturation:a_facturer") + f"?mois={mois:%Y-%m}#brouillons")


def facture_nouvelle(request):
    form = NouvelleFactureForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        f = Facture.objects.create(client=form.cleaned_data["client"], cree_par=request.user)
        return redirect("facturation:facture", f.pk)
    return render(request, "facturation/formulaire.html", {**CTX, "form": form, "titre": "Facture libre",
                                                           "bouton": "Créer le brouillon"})


# ---------- Une facture ----------
def facture(request, pk):
    f = get_object_or_404(Facture.objects.select_related("client", "avoir_de"), pk=pk)
    lignes = [(l, LigneForm(instance=l, prefix=f"l{l.pk}")) for l in f.lignes.all()]
    return render(request, "facturation/facture.html", {
        **CTX, "f": f, "lignes": lignes, "nouvelle": LigneForm(prefix="n"), "total": services.euros(f.total),
        "problemes": services.problemes(f) if f.modifiable else [], "avertissements": services.avertissements(f),
        "mail": services.mail_facture(f, request.user) if f.numero else None,
        "payee_form": PayeeForm(initial={"le": timezone.localdate()}), "euros": services.euros,
        "reglages": ReglagesFacturation.actuels()})


def _brouillon(pk) -> Facture:
    f = get_object_or_404(Facture, pk=pk)
    if not f.modifiable:
        raise PermissionError
    return f


@require_POST
def ligne_ajouter(request, pk):
    f = get_object_or_404(Facture, pk=pk, statut=Facture.BROUILLON)
    form = LigneForm(request.POST, prefix="n")
    if form.is_valid():
        l = form.save(commit=False)
        l.facture, l.ordre, l.mois = f, f.lignes.count(), f.mois
        l.save()
    else:
        messages.error(request, "Ligne incomplète : désignation et prix.")
    return redirect("facturation:facture", f.pk)


@require_POST
def ligne_modifier(request, pk):
    l = get_object_or_404(LigneFacture, pk=pk, facture__statut=Facture.BROUILLON)
    if request.POST.get("supprimer"):
        l.delete()
    else:
        form = LigneForm(request.POST, instance=l, prefix=f"l{l.pk}")
        if form.is_valid():
            form.save()
            messages.success(request, "Ligne enregistrée.")
        else:
            messages.error(request, "Ligne incomplète.")
    return redirect("facturation:facture", l.facture_id)


@require_POST
def note(request, pk):
    f = get_object_or_404(Facture, pk=pk, statut=Facture.BROUILLON)
    f.note = request.POST.get("note", "")[:300]
    f.save(update_fields=["note"])
    return redirect("facturation:facture", f.pk)


@require_POST
def valider(request, pk):
    f = get_object_or_404(Facture, pk=pk)
    try:
        f = services.valider(f, request.user)
        messages.success(request, f"{f.type} validée : n° {f.numero}. Elle ne peut plus être modifiée.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("facturation:facture", f.pk)


@require_POST
def supprimer(request, pk):
    f = get_object_or_404(Facture, pk=pk, statut=Facture.BROUILLON)
    f.delete()
    messages.success(request, "Brouillon supprimé.")
    return redirect("facturation:a_facturer")


@require_POST
def avoir(request, pk):
    f = get_object_or_404(Facture, pk=pk, type=Facture.FACTURE)
    if f.modifiable:
        return redirect("facturation:facture", f.pk)
    a = services.creer_avoir(f, request.user)
    messages.success(request, "Avoir préparé : vérifie-le puis valide-le.")
    return redirect("facturation:facture", a.pk)


def pdf(request, pk):
    f = get_object_or_404(Facture.objects.select_related("client", "avoir_de"), pk=pk)
    nom = f"{f.type}_{f.numero or 'brouillon'}_{f.client.nom}"[:80].replace(" ", "_").replace("/", "-")
    r = HttpResponse(facture_pdf(f), content_type="application/pdf")
    r["Content-Disposition"] = f'inline; filename="{nom}.pdf"'
    return r


@require_POST
def envoyee(request, pk):
    f = get_object_or_404(Facture, pk=pk, statut=Facture.VALIDEE)
    f.statut, f.envoyee_le = Facture.ENVOYEE, timezone.localdate()
    f.save(update_fields=["statut", "envoyee_le"])
    messages.success(request, "Notée comme envoyée.")
    return redirect(request.POST.get("suite") or "facturation:paiements")


@require_POST
def payee(request, pk):
    f = get_object_or_404(Facture, pk=pk, type=Facture.FACTURE, statut__in=[Facture.VALIDEE, Facture.ENVOYEE])
    form = PayeeForm(request.POST)
    le = form.cleaned_data["le"] if form.is_valid() else timezone.localdate()
    services.marquer_payee(f, le, request.user, services.montant(request.POST.get("montant")),
                           request.POST.get("libelle", ""))
    messages.success(request, f"Facture {f.numero} marquée payée.")
    return redirect(request.POST.get("suite") or "facturation:paiements")


# ---------- Paiements et relances ----------
FILTRES = {"relancer": "À relancer", "attente": "En attente", "payees": "Payées", "toutes": "Toutes"}


def paiements(request):
    filtre = request.GET.get("filtre", "relancer")
    if filtre not in FILTRES:
        filtre = "relancer"
    aujourd_hui = timezone.localdate()
    qs = (Facture.objects.exclude(statut=Facture.BROUILLON).select_related("client").prefetch_related("lignes"))
    toutes = list(qs)
    ouvertes = [f for f in toutes if f.a_encaisser]
    a_relancer = [f for f in ouvertes if services.niveau_relance(f, aujourd_hui)]
    liste = {"relancer": a_relancer, "attente": ouvertes, "payees": [f for f in toutes if f.statut == Facture.PAYEE],
             "toutes": toutes}[filtre]
    annee = [f for f in toutes if f.date_facture and f.date_facture.year == aujourd_hui.year]
    return render(request, "facturation/paiements.html", {
        **CTX, "vue": "paiements", "filtre": filtre, "filtres": [(k, v, len({"relancer": a_relancer,
                                                                             "attente": ouvertes}.get(k, [])))
                                                                 for k, v in FILTRES.items()],
        "factures": [{"f": f, "retard": f.jours_de_retard(aujourd_hui), "total": services.euros(f.total),
                      "niveau": services.niveau_relance(f, aujourd_hui)} for f in liste],
        "facture_annee": services.euros(sum((f.total for f in annee), 0)),
        "en_attente": services.euros(sum((f.total for f in ouvertes), 0)),
        "en_retard": services.euros(sum((f.total for f in ouvertes if f.jours_de_retard(aujourd_hui)), 0)),
        "releve_form": ReleveForm(), "aujourd_hui": aujourd_hui})


def relance(request, pk):
    f = get_object_or_404(Facture.objects.select_related("client"), pk=pk)
    return render(request, "facturation/relance.html", {**CTX, "f": f, **services.mail_relance(f, request.user)})


@require_POST
def relance_faite(request, pk):
    f = get_object_or_404(Facture, pk=pk)
    f.nb_relances += 1
    f.derniere_relance = timezone.localdate()
    f.save(update_fields=["nb_relances", "derniere_relance"])
    messages.success(request, f"Relance n° {f.nb_relances} notée pour la facture {f.numero}.")
    return redirect("facturation:paiements")


@require_POST
def releve(request):
    form = ReleveForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        return redirect("facturation:paiements")
    f = form.cleaned_data["fichier"]
    try:
        credits = services.lire_releve_bancaire(f.name, f.read())
    except IAErreur as exc:
        messages.error(request, f"Lecture impossible : {exc}")
        return redirect("facturation:paiements")
    return render(request, "facturation/releve.html", {**CTX, "vue": "paiements",
                                                      "propositions": services.rapprocher(credits)})


# ---------- Clients, réglages, export ----------
def client(request, pk):
    c = get_object_or_404(Client, pk=pk)
    form = ClientFacturationForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Coordonnées de facturation enregistrées.")
        return redirect(request.GET.get("suite") or "facturation:a_facturer")
    return render(request, "facturation/formulaire.html", {
        **CTX, "form": form, "titre": f"Facturation · {c.nom}", "bouton": "Enregistrer",
        "factures": c.factures.exclude(statut=Facture.BROUILLON)[:20]})


def reglages(request):
    reg = ReglagesFacturation.actuels()
    form = ReglagesForm(request.POST or None, instance=reg)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Réglages de facturation enregistrés.")
        return redirect("facturation:a_facturer")
    return render(request, "facturation/formulaire.html", {
        **CTX, "vue": "reglages", "form": form, "titre": "Réglages de facturation", "bouton": "Enregistrer",
        "aide": "Ces informations sont imprimées sur chaque facture. Saisis l'IBAN ici, jamais par mail ou par chat."})


def export(request):
    mois = _mois(request)
    data = services.export_oxygene(mois, services.mois_precedent_fin(mois_suivant(mois)))
    r = HttpResponse(data, content_type="text/csv; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="ventes_{mois:%Y-%m}.csv"'
    return r
