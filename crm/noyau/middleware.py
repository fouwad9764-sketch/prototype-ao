from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

PUBLIQUES = ("/connexion/", "/mot-de-passe/", "/static/", "/sante/")


class ConnexionObligatoire:
    """Toutes les pages demandent d'être connecté, sauf la connexion elle-même."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and not request.path.startswith(PUBLIQUES):
            return redirect(f"{reverse(settings.LOGIN_URL)}?next={request.path}")
        return self.get_response(request)
