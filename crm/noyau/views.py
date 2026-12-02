import calendar
from datetime import date, timedelta

from django.conf import settings
import os

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from clients.models import Client
from marches import regles
from marches.models import Avis, Dossier
from marches.veille import annoter

from . import reprise as rep


def sante(request):
    """Petite page pour que l'hébergeur vérifie que l'appli répond."""
    return HttpResponse("ok")


def _periode(request) -> tuple[date, date]:
    aujourd_hui = date.today()
    debut_defaut = aujourd_hui.replace(day=1)
    fin_defaut = aujourd_hui.replace(day=calendar.monthrange(aujourd_hui.year, aujourd_hui.month)[1])
    try:
        debut = date.fromisoformat(request.GET.get("debut", "")) if request.GET.get("debut") else debut_defaut
        fin = date.fromisoformat(request.GET.get("fin", "")) if request.GET.get("fin") else fin_defaut
    except ValueError:
        debut, fin = debut_defaut, fin_defaut
    return (debut, fin) if debut <= fin else (fin, debut)


def nb_mois(debut: date, fin: date) -> int:
    """Nombre de mois (au moins 1) couverts par la période, pour l'objectif « 4 dossiers par mois »."""
    return max(1, (fin.year - debut.year) * 12 + fin.month - debut.month + 1)


def tableau_de_bord(request):
    aujourd_hui = date.today()

    # ----- Ma journée -----
    echeances = Dossier.objects.filter(statut__in=regles.A_TRAVAILLER, date_limite__gte=aujourd_hui,
                                       date_limite__lte=aujourd_hui + timedelta(days=settings.DELAI_MIN_JOURS)) \
        .select_related("client")
    avis_prioritaires = [a for a in annoter(Avis.objects.filter(statut__in=[Avis.NOUVEAU, Avis.RETENU]))
                         if a.prioritaire]
    alertes = [(c, d) for c in Client.objects.prefetch_related("documents") for d in c.alertes_documents()]
    alertes.sort(key=lambda x: x[1].date_fin)
    relances = list(Dossier.objects.filter(echeance_action__isnull=False,
                                           echeance_action__lte=aujourd_hui + timedelta(days=3))
                    .exclude(statut__in=regles.TERMINES).select_related("client"))
    relances += [d for d in Dossier.objects.filter(statut="Déposé", date_depot__lte=aujourd_hui - timedelta(days=30))
                 .select_related("client") if d not in relances]

    # ----- Pilotage -----
    debut, fin = _periode(request)
    deposes = Dossier.objects.filter(statut__in=regles.DEPOSE_OU_PLUS, date_depot__gte=debut, date_depot__lte=fin)
    nb_deposes = deposes.count()
    gagnes = deposes.filter(statut="Gagné").count()
    perdus = deposes.filter(statut="Perdu").count()
    objectif = settings.OBJECTIF_DOSSIERS_MOIS * nb_mois(debut, fin)
    return render(request, "noyau/tableau_de_bord.html", {
        "espace": "accueil", "aujourd_hui": aujourd_hui,
        "echeances": echeances, "avis_prioritaires": avis_prioritaires, "alertes": alertes, "relances": relances,
        "debut": debut, "fin": fin, "nb_deposes": nb_deposes, "objectif": objectif,
        "pourcentage": min(100, round(100 * nb_deposes / objectif)) if objectif else 0,
        "gagnes": gagnes, "perdus": perdus, "en_attente": nb_deposes - gagnes - perdus,
        "taux": round(100 * gagnes / (gagnes + perdus)) if (gagnes + perdus) else None,
        "sans_date": Dossier.objects.filter(statut__in=regles.DEPOSE_OU_PLUS, date_depot__isnull=True).count(),
    })


# ----- Reprise des données de l'ancienne appli (réservé à l'administrateur) -----
admin_seulement = user_passes_test(lambda u: u.is_superuser)


@admin_seulement
def reprise(request):
    etat = rep.etat_reprise()
    if request.htmx and request.GET.get("partiel"):
        reponse = render(request, "noyau/_reprise_etat.html", {"etat": etat})
        if etat.get("statut") != "En cours":
            reponse["HX-Refresh"] = "true"  # fini : on recharge la page pour réactiver les boutons
        return reponse
    return render(request, "noyau/reprise.html", {
        "etat": etat,
        "url_ok": bool(os.getenv("ANCIENNE_DATABASE_URL")), "cle_ok": bool(os.getenv("ANCIENNE_CLE_CHIFFREMENT")),
    })


@admin_seulement
@require_POST
def reprise_lancer(request):
    if rep.etat_reprise().get("statut") == "En cours":
        messages.info(request, "Une reprise est déjà en cours.")
    else:
        rep.lancer_reprise(essai=request.POST.get("mode") != "reelle")
    return redirect("reprise")


def fichier(request, nom):
    """Ouvre un fichier stocké (lien utilisé par l'administration). La connexion est exigée par le middleware."""
    from django.core.files.storage import default_storage
    try:
        f = default_storage.open(nom)
    except FileNotFoundError as exc:
        raise Http404 from exc
    return FileResponse(f, filename=nom.rsplit("/", 1)[-1])
