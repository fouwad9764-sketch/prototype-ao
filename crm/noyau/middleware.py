from django.conf import settings
from django.shortcuts import redirect, render
from django.urls import reverse

PUBLIQUES = ("/connexion/", "/static/", "/sante/")

# Chaque partie de l'appli appartient à un pôle. Clients, Courrier et les fichiers rangés sont pour l'instant
# ceux des marchés publics ; ils deviendront communs quand les autres pôles arriveront.
POLE_PAR_CHEMIN = {
    "/marches-publics/": "marches-publics",
    "/clients/": "marches-publics",
    "/courrier/": "marches-publics",
    "/fichiers/": "marches-publics",
    "/rh/": "rh",
    "/facturation/": "facturation",
    "/bibliotheque/": "marches-publics",
}
LIBRES_PENDANT_CHANGEMENT = ("/mot-de-passe-provisoire/", "/deconnexion/", "/static/", "/sante/")


class ConnexionObligatoire:
    """Toutes les pages demandent d'être connecté, sauf la connexion elle-même."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and not request.path.startswith(PUBLIQUES):
            return redirect(f"{reverse(settings.LOGIN_URL)}?next={request.path}")
        return self.get_response(request)


class DroitsParPole:
    """1. Un mot de passe provisoire doit être changé avant tout le reste.
    2. On n'ouvre que les pôles cochés pour la personne (un administrateur voit tout)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = request.user
        if u.is_authenticated:
            if u.doit_changer_mdp and not request.path.startswith(LIBRES_PENDANT_CHANGEMENT):
                return redirect("mdp_provisoire")
            for debut, code in POLE_PAR_CHEMIN.items():
                if request.path.startswith(debut) and not u.a_acces(code):
                    from .models import Pole
                    pole = Pole.objects.filter(code=code).first()
                    return render(request, "noyau/acces_refuse.html",
                                  {"pole": pole.nom if pole else code}, status=403)
        return self.get_response(request)
