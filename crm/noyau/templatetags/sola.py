from datetime import date

from django import template

register = template.Library()

CLASSES_STATUT = {
    "En analyse": "", "Go": "accent", "En préparation": "alerte", "Déposé": "accent",
    "Gagné": "ok", "Perdu": "", "No-go": "", "Abandonné": "",
    "Complet": "ok", "Partiel": "alerte", "À demander": "danger",
    "Valable": "ok", "Expire bientôt": "alerte", "Expiré": "danger", "Sans date de fin": "",
}


@register.filter
def classe(valeur):
    """Classe de couleur d'une étiquette selon le statut affiché."""
    return CLASSES_STATUT.get(valeur, "")


@register.filter
def jours(echeance):
    """« J-4 », « aujourd'hui » ou « dépassée » à partir d'une date."""
    if not echeance:
        return ""
    j = (echeance - date.today()).days
    if j < 0:
        return "dépassée"
    return "aujourd'hui" if j == 0 else f"J-{j}"


@register.filter
def urgent(echeance):
    return bool(echeance) and (echeance - date.today()).days <= 10


@register.filter
def euros(valeur):
    if valeur in (None, ""):
        return ""
    return f"{int(valeur):,}".replace(",", " ") + " €"


@register.filter
def get(dico, cle):
    """Valeur d'un dictionnaire dans un gabarit : {{ d|get:cle }}."""
    return dico.get(cle) if hasattr(dico, "get") else None


@register.filter
def prix(valeur):
    """Montant avec centimes : « 1 234,50 € »."""
    if valeur in (None, ""):
        return ""
    from facturation.services import euros as _euros
    return _euros(valeur)
