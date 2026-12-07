"""Aides pour les tests."""
from django.contrib.auth import get_user_model


def membre(username="t", poles=("marches-publics",), **kwargs):
    """Un compte ordinaire qui a accès aux pôles indiqués (par défaut : Marchés publics)."""
    from .models import Pole

    u = get_user_model().objects.create_user(username, **kwargs)
    u.poles.set(Pole.objects.filter(code__in=poles))
    return u
