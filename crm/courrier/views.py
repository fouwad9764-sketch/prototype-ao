import threading
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from marches.models import Dossier

from . import services
from .models import EtatBoite, Mail, PieceJointe
from .releve import ReleveErreur, configure, relever, reglages


def liste(request):
    onglet = request.GET.get("vue", "a_traiter")
    mails = Mail.objects.select_related("dossier", "client").prefetch_related("pieces_jointes")
    mails = {"traites": mails.exclude(statut=Mail.A_TRAITER)}.get(onglet, mails.filter(statut=Mail.A_TRAITER))
    r = reglages()
    return render(request, "courrier/liste.html", {
        "espace": "courrier", "onglet": onglet, "mails": mails[:200],
        "nb_a_traiter": Mail.objects.filter(statut=Mail.A_TRAITER).count(),
        "configure": configure(), "boite": r["utilisateur"], "etat": EtatBoite.objects.order_by("-derniere_lecture").first(),
        "dossiers": Dossier.objects.exclude(statut__in=("Perdu", "Abandonné", "No-go")).select_related("client")
        .order_by("nom"),
        "aujourd_hui": date.today(),
    })


def _relever_en_fond():
    from django.db import close_old_connections, connection
    close_old_connections()
    try:
        relever()
    except ReleveErreur:
        pass  # l'erreur est enregistrée dans EtatBoite et affichée sur la page
    finally:
        connection.close()


@require_POST
def relever_maintenant(request):
    if not configure():
        messages.error(request, "La boîte mail n'est pas encore configurée sur Scalingo.")
    elif getattr(settings, "VEILLE_SYNCHRONE", False):
        try:
            lus, gardes = relever()
            messages.success(request, f"{lus} mail(s) lu(s), {gardes} gardé(s).")
        except ReleveErreur as exc:
            messages.error(request, str(exc))
    else:
        threading.Thread(target=_relever_en_fond, daemon=True).start()
        messages.info(request, "Relève lancée. Recharge la page dans une minute.")
    return redirect("courrier:liste")


@require_POST
def traiter(request, pk):
    mail = get_object_or_404(Mail, pk=pk)
    choix = request.POST.get("choix")
    if choix == "ignorer":
        services.ignorer(mail, request.user)
        messages.info(request, "Mail ignoré. Tu le retrouves dans « Traités ».")
    elif choix == "remettre":
        services.remettre(mail)
    else:
        dossier = Dossier.objects.filter(pk=request.POST.get("dossier") or 0).first()
        if dossier is None:
            messages.error(request, "Choisis le dossier auquel rattacher ce mail.")
            return redirect("courrier:liste")
        action = request.POST.get("action", "").strip() if choix == "action" else ""
        try:
            echeance = date.fromisoformat(request.POST.get("echeance", "")) if action and request.POST.get("echeance") else None
        except ValueError:
            echeance = None
        services.traiter(mail, request.user, dossier=dossier, action=action, echeance=echeance)
        messages.success(request, f"Mail rangé dans le journal de « {dossier.nom} »"
                                  + (f", action « {action} » ajoutée." if action else "."))
    return redirect("courrier:liste")


def piece_jointe(request, pk):
    pj = get_object_or_404(PieceJointe, pk=pk)
    return FileResponse(pj.fichier.open("rb"), filename=pj.nom)
