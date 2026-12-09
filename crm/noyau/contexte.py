from .models import Pole


def espaces(request):
    """Pôles affichés dans la barre du haut : seulement ceux de la personne (les inactifs portent « bientôt »)."""
    if not request.user.is_authenticated:
        return {}
    codes = request.user.codes_poles()
    ctx = {"acces_marches": "marches-publics" in codes, "acces_rh": "rh" in codes,
           "acces_facturation": "facturation" in codes,
           "poles_inactifs": [p for p in Pole.objects.all()
                              if not p.actif and p.code not in ("marches-publics", "rh", "facturation") and p.code in codes]}
    if ctx["acces_marches"]:
        from courrier.models import Mail
        ctx["nb_mails_a_traiter"] = Mail.objects.filter(statut=Mail.A_TRAITER).count()
    return ctx
