from .models import Pole


def espaces(request):
    """Pôles à afficher dans le menu « Espaces » (les inactifs portent la mention « bientôt »)."""
    if not request.user.is_authenticated:
        return {}
    return {"poles_inactifs": [p for p in Pole.objects.all() if not p.actif and p.code != "marches-publics"]}
