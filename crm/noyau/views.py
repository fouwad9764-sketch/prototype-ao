import calendar
from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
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


FERMES = ("Perdu", "No-go", "Abandonné")  # plus aucune action à suivre


def echeances_a_venir(aujourd_hui: date) -> list[dict]:
    """Tout ce qui tombe dans les 10 jours (ou est en retard) : dates limites de dépôt des dossiers en cours
    ET prochaines actions prévues, y compris sur un dossier gagné (attestations à envoyer, notification…)."""
    horizon = aujourd_hui + timedelta(days=settings.DELAI_MIN_JOURS)
    lignes = []
    for d in Dossier.objects.filter(statut__in=regles.A_TRAVAILLER, date_limite__gte=aujourd_hui,
                                    date_limite__lte=horizon).select_related("client"):
        lignes.append({"date": d.date_limite, "quoi": "Dépôt du dossier", "dossier": d, "url": d.get_absolute_url()})
    for d in Dossier.objects.filter(echeance_action__isnull=False, echeance_action__lte=horizon) \
            .exclude(statut__in=FERMES).select_related("client"):
        lignes.append({"date": d.echeance_action, "quoi": d.prochaine_action or "Action prévue", "dossier": d,
                       "url": reverse("marches:suivi_dossier", args=[d.pk])})
    for l in lignes:
        l["retard"] = l["date"] < aujourd_hui
    return sorted(lignes, key=lambda l: l["date"])


def tableau_de_bord(request):
    aujourd_hui = date.today()
    if not request.user.a_acces("marches-publics") and request.user.a_acces("rh"):
        return redirect("rh:paie")
    if not request.user.a_acces("marches-publics") and request.user.a_acces("facturation"):
        return redirect("facturation:a_facturer")
    if not request.user.a_acces("marches-publics"):
        # Pour l'instant, seul le pôle Marchés publics a des écrans : les autres ont un accueil simple.
        from .models import Pole
        return render(request, "noyau/accueil_simple.html", {
            "espace": "accueil", "poles": Pole.objects.filter(code__in=request.user.codes_poles())})

    # ----- Ma journée -----
    echeances = echeances_a_venir(aujourd_hui)
    avis_prioritaires = [a for a in annoter(Avis.objects.filter(statut__in=[Avis.NOUVEAU, Avis.RETENU]))
                         if a.prioritaire]
    alertes = [(c, d) for c in Client.objects.prefetch_related("documents") for d in c.alertes_documents()]
    alertes.sort(key=lambda x: x[1].date_fin)
    # Résultat jamais reçu : déposé depuis plus de 30 jours, sans prochaine action prévue
    relances = list(Dossier.objects.filter(statut="Déposé", date_depot__lte=aujourd_hui - timedelta(days=30),
                                           echeance_action__isnull=True).select_related("client"))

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
    url, cle, meme_base = rep.sources_reprise()
    if request.htmx and request.GET.get("partiel"):
        reponse = render(request, "noyau/_reprise_etat.html", {"etat": etat})
        if etat.get("statut") != "En cours":
            reponse["HX-Refresh"] = "true"  # fini : on recharge la page pour réactiver les boutons
        return reponse
    return render(request, "noyau/reprise.html", {
        "etat": etat,
        "url_ok": bool(url), "cle_ok": bool(cle), "meme_base": meme_base,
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


# ----- Réglages : mon compte (tout le monde) et comptes de l'équipe (administrateur) -----
def reglages(request):
    from django.contrib.auth import get_user_model, update_session_auth_hash
    from django.contrib.auth.forms import PasswordChangeForm

    form_mdp = PasswordChangeForm(request.user, request.POST or None)
    for f, label in (("old_password", "Mot de passe actuel"), ("new_password1", "Nouveau mot de passe"),
                     ("new_password2", "Nouveau mot de passe (encore une fois)")):
        form_mdp.fields[f].label = label
    form_mdp.fields["new_password1"].help_text = "Au moins 8 caractères, pas seulement des chiffres, pas un mot courant."
    if request.method == "POST" and form_mdp.is_valid():
        update_session_auth_hash(request, form_mdp.save())
        messages.success(request, "Ton mot de passe est changé.")
        return redirect("reglages")
    comptes = get_user_model().objects.prefetch_related("poles").order_by("-is_active", "first_name", "username") if request.user.is_superuser else []
    from courrier.models import EtatBoite
    from courrier.releve import configure, reglages as reglages_mail
    r = reglages_mail()
    return render(request, "noyau/reglages.html", {
        "form_mdp": form_mdp, "comptes": comptes, "espace": "reglages",
        "mail_configure": configure(), "mail_boite": r["utilisateur"], "mail_hote": r["hote"],
        "mail_etat": EtatBoite.objects.order_by("-derniere_lecture").first()})


@admin_seulement
def compte_nouveau(request):
    from .forms import NouveauCompteForm

    form = NouveauCompteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        u = form.save()
        messages.success(request, f"Compte de {u.prenom} créé. Donne-lui son identifiant « {u.username} » et son "
                                  "mot de passe provisoire en face à face ou par téléphone (jamais par mail).")
        return redirect("reglages")
    return render(request, "noyau/compte_form.html", {"form": form, "titre": "Nouveau compte"})


@admin_seulement
def compte_mot_de_passe(request, pk):
    from django.contrib.auth import get_user_model

    from .forms import NouveauMotDePasseForm

    u = get_object_or_404(get_user_model(), pk=pk)
    form = NouveauMotDePasseForm(u, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Nouveau mot de passe provisoire enregistré pour {u.prenom}.")
        return redirect("reglages")
    return render(request, "noyau/compte_form.html", {"form": form, "titre": f"Nouveau mot de passe pour {u.prenom}"})


@admin_seulement
def compte_droits(request, pk):
    from django.contrib.auth import get_user_model

    from .forms import DroitsForm

    u = get_object_or_404(get_user_model(), pk=pk)
    form = DroitsForm(request.POST if request.method == "POST" else None, instance=u, moi=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Droits de {u.prenom} enregistrés.")
        return redirect("reglages")
    return render(request, "noyau/compte_form.html", {"form": form, "titre": f"Droits de {u.prenom}"})


def mdp_provisoire(request):
    """Première connexion (ou mot de passe remis à zéro) : on choisit son propre mot de passe."""
    from django.contrib.auth import update_session_auth_hash

    from .forms import MdpProvisoireForm

    if not request.user.doit_changer_mdp:
        return redirect("tableau_de_bord")
    form = MdpProvisoireForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        update_session_auth_hash(request, form.save())
        messages.success(request, "C'est fait : ton mot de passe est à toi seul. Ne le donne à personne.")
        return redirect("tableau_de_bord")
    return render(request, "noyau/mdp_provisoire.html", {"form": form})


@admin_seulement
@require_POST
def compte_activer(request, pk):
    from django.contrib.auth import get_user_model

    u = get_object_or_404(get_user_model(), pk=pk)
    if u == request.user:
        messages.error(request, "Tu ne peux pas désactiver ton propre compte.")
    else:
        u.is_active = not u.is_active
        u.save(update_fields=["is_active"])
        messages.success(request, f"Compte de {u.prenom} {'réactivé' if u.is_active else 'désactivé : il ne peut plus se connecter'}.")
    return redirect("reglages")


# ----- Idées et soucis (bouton sur toutes les pages) -----
@require_POST
def retour_nouveau(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    from .models import Retour

    texte = (request.POST.get("texte") or "").strip()
    page = request.POST.get("page", "")[:300]
    if texte:
        Retour.objects.create(par=request.user, page=page, texte=texte[:5000])
        messages.success(request, "Merci ! C'est noté dans « Idées et soucis ».")
    if page and url_has_allowed_host_and_scheme(page, allowed_hosts={request.get_host()}):
        return redirect(page)
    return redirect("retours")


def retours(request):
    from .models import Retour

    tous = list(Retour.objects.select_related("par")[:200])
    nouveaux = [r for r in tous if r.statut == Retour.NOUVEAU]
    pour_claude = "Retours de l'équipe sur l'appli SOLA :\n\n" + "\n\n".join(
        f"- [{r.cree_le:%d/%m/%Y}] {r.par.prenom if r.par else '?'}, page {r.page or '?'} :\n  {r.texte}"
        for r in reversed(nouveaux))
    return render(request, "noyau/retours.html", {"retours": tous, "nb_nouveaux": len(nouveaux),
                                                  "pour_claude": pour_claude, "espace": "accueil"})


@require_POST
def retour_traite(request, pk):
    from django.utils import timezone

    from .models import Retour

    r = get_object_or_404(Retour, pk=pk)
    if r.statut == Retour.NOUVEAU:
        r.statut, r.traite_le = Retour.TRAITE, timezone.now()
    else:
        r.statut, r.traite_le = Retour.NOUVEAU, None
    r.save(update_fields=["statut", "traite_le"])
    return redirect("retours")


def page_expiree(request, reason=""):
    """Remplace la page technique « Vérification CSRF échouée » par une explication en français.

    Cas habituel : un onglet resté ouvert depuis avant la dernière connexion.
    Sert aussi de page normale (GET /page-expiree/?retour=…) pour les formulaires HTMX."""
    from urllib.parse import quote

    from django.utils.http import url_has_allowed_host_and_scheme

    accueil = reverse("tableau_de_bord")
    retour = request.GET.get("retour", "") if request.method == "GET" else request.META.get("HTTP_REFERER", "")
    if not url_has_allowed_host_and_scheme(retour, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        retour = accueil
    if request.method != "GET" and request.headers.get("HX-Request"):
        # Formulaire HTMX : on affiche l'explication en pleine page plutôt que dans un morceau de page.
        reponse = HttpResponse(status=403)
        reponse["HX-Redirect"] = reverse("page_expiree") + "?retour=" + quote(retour, safe="")
        return reponse
    return render(request, "noyau/page_expiree.html", {"retour": retour, "accueil": accueil},
                  status=200 if request.method == "GET" else 403)
