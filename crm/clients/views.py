from urllib.parse import quote

from django.contrib import messages
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from bibliotheque.models import RetourExperience
from marches import regles

from .forms import ClientForm, DocumentForm
from .models import OBLIGATOIRES, Client, DocumentCoffre


def liste(request):
    q = request.GET.get("q", "").strip()
    clients = Client.objects.prefetch_related("documents", "dossiers")
    if q:
        clients = clients.filter(Q(nom__icontains=q) | Q(activite__icontains=q) | Q(mots_cles__icontains=q))
    lignes = [{"c": c, "coffre": c.statut_coffre(), "alertes": len(c.alertes_documents()),
               "en_cours": sum(1 for d in c.dossiers.all() if regles.a_travailler(d.statut))} for c in clients]
    return render(request, "clients/liste.html", {"lignes": lignes, "q": q, "espace": "clients"})


def fiche(request, pk):
    c = get_object_or_404(Client, pk=pk)
    dossiers = list(c.dossiers.all().order_by("-date_depot", "date_limite"))
    statuts = [d.statut for d in dossiers]
    return render(request, "clients/fiche.html", {
        "c": c, "espace": "clients",
        "dossiers": dossiers,
        "nb_en_cours": sum(1 for s in statuts if regles.a_travailler(s)),
        "nb_deposes": sum(1 for s in statuts if s in regles.DEPOSE_OU_PLUS),
        "nb_gagnes": statuts.count("Gagné"), "nb_perdus": statuts.count("Perdu"),
        "documents": c.documents_recents(), "manquants": c.documents_manquants(),
        "alertes": c.alertes_documents(), "statut_coffre": c.statut_coffre(),
        "nb_obligatoires": len(OBLIGATOIRES),
        "form_doc": DocumentForm(),
        "reponses_types": list(c.reponses_types.all()),
        "retours": list(RetourExperience.objects.filter(dossier__client=c).select_related("dossier")),
    })


SECTEURS_DE_DEPART = ["BTP", "Électricité", "Espaces verts", "Ingénierie", "Nettoyage", "Restauration", "Transport"]


def secteurs_connus() -> list[str]:
    """Secteurs déjà utilisés + une liste de départ : la liste se complète toute seule."""
    deja = set(Client.objects.exclude(secteur="").values_list("secteur", flat=True))
    return sorted(deja | set(SECTEURS_DE_DEPART), key=str.lower)


def formulaire(request, pk=None):
    c = get_object_or_404(Client, pk=pk) if pk else None
    form = ClientForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        c = form.save()
        messages.success(request, "Fiche client enregistrée.")
        return redirect(c)
    fil = [("Marchés publics", ""), ("Clients", "clients:liste")] + ([(c.nom, c.get_absolute_url())] if c else [])
    return render(request, "clients/formulaire.html", {"secteurs": secteurs_connus(),
        "form": form, "c": c, "espace": "clients", "fil": fil,
        "titre": f"Modifier « {c.nom} »" if c else "Nouveau client"})


def document_ajouter(request, pk):
    c = get_object_or_404(Client, pk=pk)
    if request.method != "POST":
        return redirect(c)
    form = DocumentForm(request.POST, request.FILES)
    if form.is_valid():
        doc = form.save(commit=False)
        doc.client, doc.ajoute_par = c, request.user
        doc.save()
        messages.success(request, f"{doc.type} ajouté au coffre.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(f"{c.get_absolute_url()}#coffre")


def document_telecharger(request, pk):
    doc = get_object_or_404(DocumentCoffre, pk=pk)
    if not doc.fichier:
        raise Http404("Aucun fichier")
    return FileResponse(doc.fichier.open("rb"), filename=doc.nom_fichier)


def relance(request, pk):
    """Prépare le mail de relance. Il n'est jamais envoyé par l'appli : tu le relis puis tu l'envoies."""
    c = get_object_or_404(Client, pk=pk)
    a_renouveler = c.alertes_documents()
    manquants = [t for t in c.documents_manquants() if t not in {d.type for d in a_renouveler}]
    lignes = [f"- {d.type} (fin de validité : {d.date_fin:%d/%m/%Y})" for d in a_renouveler]
    lignes += [f"- {t} (manquant)" for t in manquants]
    objet = f"{c.nom} – documents à renouveler"
    corps = (f"Bonjour,\n\nPour que nous puissions continuer à répondre aux appels d'offres pour {c.nom}, "
             f"merci de nous transmettre les documents suivants à jour (en PDF) :\n"
             + ("\n".join(lignes) or "[À COMPLÉTER]")
             + f"\n\nMerci,\n\n{request.user}\nSOLA CONSEILS")
    return render(request, "clients/relance.html", {
        "c": c, "objet": objet, "corps": corps, "espace": "clients",
        "mailto": f"mailto:?subject={quote(objet)}&body={quote(corps)}"})


@require_POST
def document_retirer(request, pk):
    doc = get_object_or_404(DocumentCoffre, pk=pk)
    c = doc.client
    if doc.fichier:
        doc.fichier.delete(save=False)
    doc.delete()
    messages.success(request, f"« {doc.libelle} » retiré du coffre.")
    return redirect(f"{c.get_absolute_url()}#coffre")
