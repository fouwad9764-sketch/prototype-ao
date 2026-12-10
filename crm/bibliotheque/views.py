from django.contrib import messages
from django.db.models import Count, F
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from clients.models import Client
from marches.models import Dossier

from . import sens, services
from .forms import AcheteurForm, ReponseTypeForm, RetourForm
from .models import SECTEURS, Acheteur, Modification, ReponseType, RetourExperience, normaliser

SORTES = {
    "reponse": {"modele": ReponseType, "form": ReponseTypeForm, "nom": "réponse type", "onglet": "reponses"},
    "acheteur": {"modele": Acheteur, "form": AcheteurForm, "nom": "fiche acheteur", "onglet": "acheteurs"},
    "retour": {"modele": RetourExperience, "form": RetourForm, "nom": "retour d'expérience", "onglet": "retours"},
}
ONGLETS = [("reponses", "Réponses types"), ("acheteurs", "Fiches acheteur"), ("retours", "Retours d'expérience")]


def _sorte(sorte):
    if sorte not in SORTES:
        raise Http404
    return SORTES[sorte]


def _entier(valeur):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


def liste(request):
    onglet = request.GET.get("onglet", "reponses")
    if onglet not in dict(ONGLETS):
        onglet = "reponses"
    q = request.GET.get("q", "").strip()
    f = {k: request.GET.get(k, "") for k in ("secteur", "rubrique", "client", "acheteur", "type", "resultat")}
    ctx = {"onglet": onglet, "onglets": ONGLETS, "q": q, "f": f, "espace": "bibliotheque",
           "secteurs": SECTEURS, "rubriques": ReponseType.RUBRIQUES, "types": Acheteur.TYPES,
           "resultats": RetourExperience.RESULTATS,
           "clients": Client.objects.order_by("nom"), "acheteurs": Acheteur.objects.all(),
           "compte": {"reponses": ReponseType.objects.count(), "acheteurs": Acheteur.objects.count(),
                      "retours": RetourExperience.objects.count()}}
    client_id, acheteur_id = _entier(f["client"]), _entier(f["acheteur"])
    if onglet == "reponses":
        qs = ReponseType.objects.prefetch_related("clients")
        if f["secteur"]:
            qs = qs.filter(secteur=f["secteur"])
        if f["rubrique"]:
            qs = qs.filter(rubrique=f["rubrique"])
        if client_id:
            qs = qs.filter(clients=client_id)
        if acheteur_id:
            qs = qs.filter(dossiers__fiche_acheteur=acheteur_id)
        qs = qs.distinct()
    elif onglet == "acheteurs":
        qs = Acheteur.objects.annotate(nb_dossiers=Count("dossiers"))
        if f["type"]:
            qs = qs.filter(type=f["type"])
    else:
        qs = RetourExperience.objects.select_related("dossier__client", "dossier__fiche_acheteur")
        if f["resultat"]:
            qs = qs.filter(resultat=f["resultat"])
        if client_id:
            qs = qs.filter(dossier__client=client_id)
        if acheteur_id:
            qs = qs.filter(dossier__fiche_acheteur=acheteur_id)
    if q:
        ctx["resultats"], ctx["erreur_sens"] = sens.classer(qs, q)
    else:
        ctx["resultats"] = [{"fiche": x} for x in qs]
    ctx["filtre_actif"] = bool(q or any(f.values()))
    return render(request, "bibliotheque/liste.html", ctx)


def nouvelle(request, sorte):
    s = _sorte(sorte)
    initial = {}
    if sorte == "retour" and (d := Dossier.objects.filter(pk=_entier(request.GET.get("dossier"))).first()):
        initial = {"dossier": d, "resultat": RetourExperience.resultat_depuis_statut(d.statut)}
    if sorte == "acheteur" and request.GET.get("nom"):
        initial = {"nom": request.GET["nom"][:300]}
    if sorte == "reponse" and (c := Client.objects.filter(pk=_entier(request.GET.get("client"))).first()):
        initial = {"clients": [c]}
    form = s["form"](request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        fiche = form.save(commit=False)
        services.enregistrer(fiche, par=request.user)
        form.save_m2m()
        messages.success(request, f"{s['nom'].capitalize()} enregistrée.")
        return redirect("bibliotheque:fiche", sorte=sorte, pk=fiche.pk)
    ctx = {"form": form, "titre": f"Nouvelle {s['nom']}", "espace": "bibliotheque",
           "retour": reverse("bibliotheque:liste") + f"?onglet={s['onglet']}"}
    if sorte == "retour" and request.GET.get("apres") and initial.get("dossier"):
        d = initial["dossier"]
        ctx["intro"] = (f"Le dossier « {d.nom} » vient de passer en « {d.statut} ». Note la leçon tant qu'elle "
                        "est fraîche : elle ressortira sur les prochains marchés proches et chez le même acheteur.")
        ctx["retour"] = reverse("marches:suivi_dossier", args=[d.pk])
        ctx["annuler"] = "Plus tard"
    return render(request, "bibliotheque/formulaire.html", ctx)


def modifier(request, sorte, pk):
    s = _sorte(sorte)
    fiche = get_object_or_404(s["modele"], pk=pk)
    form = s["form"](request.POST or None, instance=fiche)
    if request.method == "POST" and form.is_valid():
        champs = [str(form.fields[n].label).lower() for n in form.changed_data]
        if champs:
            fiche = form.save(commit=False)
            services.enregistrer(fiche, par=request.user, champs=champs)
            form.save_m2m()
            messages.success(request, "Modifications enregistrées.")
        return redirect("bibliotheque:fiche", sorte=sorte, pk=fiche.pk)
    return render(request, "bibliotheque/formulaire.html", {
        "form": form, "titre": f"Modifier : {fiche}", "espace": "bibliotheque",
        "retour": reverse("bibliotheque:fiche", args=[sorte, pk])})


def fiche(request, sorte, pk):
    s = _sorte(sorte)
    objet = get_object_or_404(s["modele"], pk=pk)
    ctx = {"objet": objet, "sorte": sorte, "nom_sorte": s["nom"], "onglet": s["onglet"],
           "historique": Modification.de(objet).select_related("par")[:30], "espace": "bibliotheque"}
    if sorte == "reponse":
        dossiers = list(objet.dossiers.select_related("client", "retour_experience"))
        ctx["dossiers"] = dossiers
        ctx["lecons"] = [d.retour_experience for d in dossiers if hasattr(d, "retour_experience")]
    elif sorte == "acheteur":
        historique = list(objet.historique())
        ctx["dossiers"] = historique
        ctx["gagnes"] = sum(1 for d in historique if d.statut == Dossier.GAGNE)
        ctx["retours"] = list(objet.retours())
        ctx["pieces"] = [p.strip() for p in objet.pieces_exigees.splitlines() if p.strip()]
    return render(request, f"bibliotheque/fiche_{sorte}.html", ctx)


@require_POST
def supprimer(request, sorte, pk):
    s = _sorte(sorte)
    objet = get_object_or_404(s["modele"], pk=pk)
    services.supprimer(objet, par=request.user)
    messages.success(request, f"« {objet} » supprimée. Le journal garde sa trace.")
    return redirect(reverse("bibliotheque:liste") + f"?onglet={s['onglet']}")


@require_POST
def copiee(request, pk):
    """Le texte a été copié pour un mémoire : on compte l'utilisation (et, depuis un dossier, on l'y relie)."""
    r = get_object_or_404(ReponseType, pk=pk)
    ReponseType.objects.filter(pk=pk).update(nb_utilisations=F("nb_utilisations") + 1)
    if (d := Dossier.objects.filter(pk=_entier(request.POST.get("dossier"))).first()):
        r.dossiers.add(d)
    r.refresh_from_db()
    return HttpResponse(f"Copiée {r.nb_utilisations} fois")


def suggestions_dossier(request, pk):
    from . import suggestions

    d = get_object_or_404(Dossier.objects.select_related("avis", "fiche_acheteur"), pk=pk)
    ctx = suggestions.calculer(suggestions.texte_dossier(d), fiche_acheteur=d.fiche_acheteur,
                               nom_acheteur=d.acheteur, dossier=d)
    return render(request, "bibliotheque/_suggestions.html", ctx)


def suggestions_avis(request, pk):
    from marches.models import Avis

    from . import suggestions

    a = get_object_or_404(Avis.objects.select_related("fiche_acheteur"), pk=pk)
    ctx = suggestions.calculer(suggestions.texte_avis(a), fiche_acheteur=a.fiche_acheteur, nom_acheteur=a.acheteur)
    return render(request, "bibliotheque/_suggestions.html", ctx)


def garder(request, pk):
    """Après « Déposé » : choisir 1 à 3 parties du mémoire à garder comme réponses types."""
    from . import declencheurs as dec

    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    deja = dec.deja_gardees(d)
    lignes = [{"p": p, "rubrique": dec.rubrique_probable(p), "deja": normaliser(p.texte) in deja,
               "coche": bool(request.POST.get(f"garder-{p.pk}"))} for p in dec.parties_a_garder(d)]
    secteur = dec.secteur_probable(d)
    suite = reverse("marches:suivi_dossier", args=[d.pk])
    erreur = ""
    if request.method == "POST":
        choisies = [l for l in lignes if request.POST.get(f"garder-{l['p'].pk}") and not l["deja"]]
        secteur = request.POST.get("secteur") if request.POST.get("secteur") in SECTEURS else secteur
        if len(choisies) > dec.MAX_A_GARDER:
            erreur = f"Choisis {dec.MAX_A_GARDER} parties au plus : les meilleures, celles qui resserviront."
        else:
            for l in choisies:
                p = l["p"]
                rubrique = request.POST.get(f"rubrique-{p.pk}")
                titre = (request.POST.get(f"titre-{p.pk}") or p.titre).strip()[:300]
                rt = services.enregistrer(ReponseType(
                    titre=titre, texte=p.texte, secteur=secteur,
                    rubrique=rubrique if rubrique in ReponseType.RUBRIQUES else l["rubrique"]),
                    par=request.user, detail=f"Depuis le mémoire du dossier « {d.nom} »")
                rt.dossiers.add(d)
                if d.client_id:
                    rt.clients.add(d.client)
            if choisies:
                n = len(choisies)
                messages.success(request, "1 réponse type ajoutée à la Bibliothèque." if n == 1
                                 else f"{n} réponses types ajoutées à la Bibliothèque.")
            return redirect(suite)
    return render(request, "bibliotheque/garder.html", {
        "d": d, "lignes": lignes, "secteur": secteur, "secteurs": SECTEURS, "rubriques": ReponseType.RUBRIQUES,
        "max": dec.MAX_A_GARDER, "suite": suite, "erreur": erreur, "espace": "bibliotheque"})
