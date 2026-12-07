import uuid
from datetime import date

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Prefetch
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from clients.models import CODES_RH, Client, Prestation
from noyau.ia import IAErreur

from . import import_suivi, services
from .forms import (CalendrierForm, ImportForm, LireReleveForm, NouveauClientRHForm, ObservationsForm,
                    PrestationForm, ReleveUrssafForm, SalarieForm)
from .models import COURTS, ETAPES, LIBELLES, CalendrierRH, EvenementRH, MoisPaie, ReleveUrssaf, Salarie

CTX = {"espace": "rh"}


def _mois(request) -> date:
    try:
        a, m = request.GET.get("mois", "").split("-")
        return date(int(a), int(m), 1)
    except ValueError:
        return services.premier(timezone.localdate())


# ---------- Paie du mois ----------
def paie(request):
    mois = _mois(request)
    t = services.tableau(mois)
    return render(request, "rh/paie.html", {
        **CTX, "vue": "paie", **t, "etapes": [(c, COURTS[c]) for c, _ in ETAPES],
        "nom_mois": services.nom_mois(mois), "precedent": services.mois_precedent(mois),
        "suivant": services.mois_suivant(mois), "cdd": services.cdd_qui_finissent([l["c"] for l in t["lignes"]]),
        "calendrier": CalendrierRH.actuel(), "aujourd_hui": timezone.localdate(),
        "nb_prestations_rh": Prestation.objects.filter(code__in=CODES_RH).count()})


@require_POST
def cocher(request, pk, etape):
    mp = get_object_or_404(MoisPaie.objects.select_related("prestation__client"), pk=pk)
    if etape not in LIBELLES:
        raise Http404
    mp = services.cocher(mp, etape, request.user, fait=not mp.fait(etape))
    if request.htmx and request.POST.get("vue") == "paie":
        return render(request, "rh/_ligne_paie.html", {
            "l": services.ligne(mp), "etapes": [(c, COURTS[c]) for c, _ in ETAPES],
            "urssaf": ReleveUrssaf.objects.filter(client=mp.prestation.client).first()})
    return redirect(request.POST.get("suite") or reverse("rh:fiche", args=[mp.prestation.client_id]))


def relance(request, pk):
    mp = get_object_or_404(MoisPaie.objects.select_related("prestation__client"), pk=pk)
    r = services.relance_elements(mp, request.user.get_full_name() or request.user.prenom)
    return render(request, "rh/relance.html", {**CTX, "mp": mp, "c": mp.prestation.client, **r,
                                               "nom_mois": services.nom_mois(mp.mois)})


@require_POST
def relance_notee(request, pk):
    mp = get_object_or_404(MoisPaie.objects.select_related("prestation__client"), pk=pk)
    services.journal(mp.prestation.client, f"Relance envoyée pour les éléments de paie de "
                                           f"{services.nom_mois(mp.mois)}", request.user)
    p = mp.prestation
    p.derniere_intervention, p.derniere_intervention_quoi = timezone.localdate(), "Relance éléments de paie"
    p.save(update_fields=["derniere_intervention", "derniere_intervention_quoi", "maj_le"])
    messages.success(request, "Relance notée dans le journal du client.")
    return redirect("rh:fiche", mp.prestation.client_id)


# ---------- Clients RH ----------
def clients(request):
    q = request.GET.get("q", "").strip()
    qs = (Client.objects.filter(prestations__code__in=CODES_RH).distinct()
          .prefetch_related(Prefetch("prestations", Prestation.objects.filter(code__in=CODES_RH)
                                     .select_related("referent"))))
    if q:
        qs = qs.filter(nom__icontains=q)
    return render(request, "rh/clients.html", {**CTX, "vue": "clients", "clients": qs, "q": q,
                                               "aujourd_hui": timezone.localdate()})


def client_nouveau(request):
    form = NouveauClientRHForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        c = Client.objects.create(nom=d["nom"], id_cegid=d["id_cegid"], siret=d["siret"], contact=d["contact"])
        Prestation.objects.create(client=c, code=d["code"], tarif=d["tarif"], referent=request.user,
                                  date_debut=timezone.localdate())
        services.journal(c, f"Client créé avec la prestation {d['code']}", request.user)
        messages.success(request, f"{c.nom} ajouté au pôle RH.")
        return redirect("rh:fiche", c.pk)
    return render(request, "rh/formulaire.html", {**CTX, "vue": "clients", "form": form,
                                                  "titre": "Nouveau client RH"})


def fiche(request, pk):
    c = get_object_or_404(Client, pk=pk)
    prestations = list(c.prestations.filter(code__in=CODES_RH).select_related("referent"))
    if not prestations:
        messages.info(request, f"{c.nom} n'a pas encore de prestation RH : ajoute-la ci-dessous.")
        return redirect("rh:prestation_ajouter", c.pk)
    mois = _mois(request)
    services.preparer_mois(mois)
    ech = services.echeances(mois)
    mois_paie = []
    for mp in MoisPaie.objects.filter(prestation__in=prestations, mois=mois).select_related("prestation"):
        mois_paie.append({"mp": mp, "action": services.prochaine_action(mp, ech=ech),
                          "etapes": [{"code": code, "libelle": lib, "etat": services.etat(mp, code, ech=ech),
                                      "fait": mp.faits.get(code), "limite": ech.get(code)} for code, lib in ETAPES]})
    return render(request, "rh/fiche.html", {
        **CTX, "vue": "clients", "c": c, "prestations": prestations, "mois": mois,
        "nom_mois": services.nom_mois(mois), "precedent": services.mois_precedent(mois),
        "suivant": services.mois_suivant(mois), "mois_paie": mois_paie,
        "releves": list(c.releves_urssaf.all()[:5]), "form_releve": ReleveUrssafForm(),
        "form_lire": LireReleveForm(), "salaries": list(c.salaries.all()),
        "journal": list(EvenementRH.objects.filter(client=c).select_related("par")[:15]),
        "aujourd_hui": timezone.localdate(),
        "forms_obs": {p.pk: ObservationsForm(instance=p, prefix=f"p{p.pk}") for p in prestations}})


def prestation_ajouter(request, pk):
    c = get_object_or_404(Client, pk=pk)
    form = PrestationForm(request.POST or None, initial={"referent": request.user, "date_debut": timezone.localdate()})
    form.fields["code"].choices = [(k, v) for k, v in form.fields["code"].choices if k in CODES_RH]
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False)
        p.client = c
        p.save()
        services.journal(c, f"Prestation {p.code} ajoutée", request.user)
        return redirect("rh:fiche", c.pk)
    return render(request, "rh/formulaire.html", {**CTX, "vue": "clients", "form": form, "c": c,
                                                  "titre": f"Nouvelle prestation RH · {c.nom}"})


def prestation_modifier(request, pk):
    p = get_object_or_404(Prestation.objects.select_related("client"), pk=pk, code__in=CODES_RH)
    form = PrestationForm(request.POST or None, instance=p)
    if request.method == "POST" and form.is_valid():
        form.save()
        services.journal(p.client, f"Prestation {p.code} modifiée ({p.statut})", request.user)
        messages.success(request, "Prestation enregistrée.")
        return redirect("rh:fiche", p.client_id)
    return render(request, "rh/formulaire.html", {**CTX, "vue": "clients", "form": form, "c": p.client,
                                                  "titre": f"Prestation {p.code} · {p.client.nom}"})


@require_POST
def observations(request, pk):
    p = get_object_or_404(Prestation, pk=pk, code__in=CODES_RH)
    form = ObservationsForm(request.POST, instance=p, prefix=f"p{p.pk}")
    if form.is_valid():
        form.save()
        messages.success(request, "Observations enregistrées.")
    return redirect("rh:fiche", p.client_id)


# ---------- Compte URSSAF ----------
@require_POST
def urssaf_ajouter(request, pk):
    c = get_object_or_404(Client, pk=pk)
    form = ReleveUrssafForm(request.POST)
    if form.is_valid():
        r = form.save(commit=False)
        r.client, r.saisi_par = c, request.user
        r.save()
        _apres_releve(r, request.user)
        messages.success(request, "Situation URSSAF enregistrée.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(reverse("rh:fiche", args=[c.pk]) + "#urssaf")


def _apres_releve(r: ReleveUrssaf, par):
    services.journal(r.client, f"Compte URSSAF relevé : {r.situation}"
                               + (f", {r.montant_du} € dû" if r.montant_du else ""), par)
    mois = services.premier(r.date_releve)
    for mp in MoisPaie.objects.filter(prestation__client=r.client, mois=mois):
        services.cocher(mp, "urssaf", par)


@require_POST
def urssaf_lire(request, pk):
    c = get_object_or_404(Client, pk=pk)
    form = LireReleveForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        return redirect(reverse("rh:fiche", args=[c.pk]) + "#urssaf")
    f = form.cleaned_data["fichier"]
    data = f.read()
    try:
        lu = services.lire_releve(f.name, data)
    except IAErreur as exc:
        messages.error(request, f"Lecture impossible : {exc}")
        return redirect(reverse("rh:fiche", args=[c.pk]) + "#urssaf")
    r = ReleveUrssaf(client=c, saisi_par=request.user, lu_par_ia=True, situation=lu["situation"],
                     montant_du=lu["montant_du"], actions=lu["actions"],
                     date_releve=lu["date_releve"] or timezone.localdate())
    r.fichier.save(f"{c.pk}_{uuid.uuid4().hex[:8]}.pdf", ContentFile(data), save=False)
    r.save()
    _apres_releve(r, request.user)
    for a in lu["alertes"]:
        messages.warning(request, a)
    messages.success(request, "Relevé lu par Mistral : vérifie les cases et corrige-les si besoin.")
    return redirect("rh:urssaf_modifier", r.pk)


def urssaf_modifier(request, pk):
    r = get_object_or_404(ReleveUrssaf.objects.select_related("client"), pk=pk)
    form = ReleveUrssafForm(request.POST or None, instance=r)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Situation URSSAF enregistrée.")
        return redirect(reverse("rh:fiche", args=[r.client_id]) + "#urssaf")
    return render(request, "rh/formulaire.html", {**CTX, "vue": "clients", "form": form, "c": r.client,
                                                  "releve": r, "titre": f"Compte URSSAF · {r.client.nom}"})


def urssaf_fichier(request, pk):
    r = get_object_or_404(ReleveUrssaf, pk=pk)
    if not r.fichier:
        raise Http404
    return FileResponse(r.fichier.open("rb"), filename=f"releve_urssaf_{r.date_releve:%Y-%m-%d}.pdf")


# ---------- Salariés ----------
def salarie(request, pk=None, client_pk=None):
    s = get_object_or_404(Salarie.objects.select_related("client"), pk=pk) if pk else None
    c = s.client if s else get_object_or_404(Client, pk=client_pk)
    form = SalarieForm(request.POST or None, instance=s)
    if request.method == "POST" and form.is_valid():
        nouveau = form.save(commit=False)
        nouveau.client = c
        nouveau.save()
        services.journal(c, f"Salarié {'modifié' if s else 'ajouté'} : {nouveau.nom}", request.user)
        return redirect(reverse("rh:fiche", args=[c.pk]) + "#salaries")
    return render(request, "rh/formulaire.html", {**CTX, "vue": "clients", "form": form, "c": c,
                                                  "titre": f"{'Salarié' if s else 'Nouveau salarié'} · {c.nom}"})


# ---------- Dates limites ----------
def calendrier(request):
    cal = CalendrierRH.actuel()
    form = CalendrierForm(request.POST or None, instance=cal)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dates limites enregistrées.")
        return redirect("rh:paie")
    return render(request, "rh/formulaire.html", {**CTX, "vue": "calendrier", "form": form,
                                                  "titre": "Dates limites du pôle RH"})


# ---------- Import du fichier Excel ----------
CLE_SESSION = "rh_import_fichier"


def importer(request):
    etape = request.POST.get("etape")
    if request.method == "POST" and etape == "confirmer":
        nom = request.session.get(CLE_SESSION)
        if not nom or not default_storage.exists(nom):
            messages.error(request, "Le fichier n'est plus disponible : choisis-le à nouveau.")
            return redirect("rh:importer")
        with default_storage.open(nom) as f:
            rows = import_suivi.lire(f.read())
        plan = import_suivi.preparer(rows)
        choix = {lg.n: request.POST.get(f"choix_{lg.n}", "") for lg in plan if lg.action == "proche"}
        comptes = {}
        for i, ref in enumerate(import_suivi.referents(rows)):
            pk = request.POST.get(f"referent_{i}")
            comptes[ref] = get_user_model().objects.filter(pk=pk).first() if pk else None
        bilan = import_suivi.importer(plan, choix, comptes, request.user)
        default_storage.delete(nom)
        request.session.pop(CLE_SESSION, None)
        messages.success(request, f"Import terminé : {bilan['clients_crees']} client(s) créé(s), "
                                  f"{bilan['clients_relies']} relié(s), {bilan['prestations_creees']} prestation(s) "
                                  f"créée(s), {bilan['prestations_maj']} mise(s) à jour"
                                  + (f", {bilan['ignorees']} ligne(s) laissée(s) de côté" if bilan["ignorees"] else "")
                                  + ".")
        return redirect("rh:clients")

    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data["fichier"].read()
        try:
            rows = import_suivi.lire(data)
        except import_suivi.ImportErreur as exc:
            form.add_error("fichier", str(exc))
        else:
            ancien = request.session.get(CLE_SESSION)
            if ancien:
                default_storage.delete(ancien)
            nom = default_storage.save(f"rh/import/{uuid.uuid4().hex}.xlsx", ContentFile(data))
            request.session[CLE_SESSION] = nom
            plan = import_suivi.preparer(rows)
            refs = [{"i": i, "nom": r, "devine": import_suivi.deviner_compte(r)}
                    for i, r in enumerate(import_suivi.referents(rows))]
            return render(request, "rh/importer.html", {
                **CTX, "vue": "importer", "plan": plan, "referents": refs,
                "comptes": get_user_model().objects.filter(is_active=True).order_by("first_name"),
                "nb_nouveaux": sum(1 for l in plan if l.action == "nouveau"),
                "nb_relies": sum(1 for l in plan if l.action == "relie"),
                "nb_proches": sum(1 for l in plan if l.action == "proche"),
                "nb_prestations": sum(len(l.donnees["codes"]) for l in plan)})
    return render(request, "rh/importer.html", {**CTX, "vue": "importer", "form": form})
