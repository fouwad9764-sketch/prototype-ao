"""Crée une fiche acheteur pour chaque acheteur des dossiers existants, et y relie dossiers et avis.

Les avis de la veille ne créent pas de fiche (trop nombreux) : ils sont seulement reliés
quand leur acheteur a déjà une fiche."""

from django.db import migrations

from bibliotheque.models import normaliser


def creer(apps, schema_editor):
    Acheteur = apps.get_model("bibliotheque", "Acheteur")
    Dossier = apps.get_model("marches", "Dossier")
    Avis = apps.get_model("marches", "Avis")
    fiches = {}
    for d in Dossier.objects.exclude(acheteur="").order_by("cree_le", "pk"):
        cle = normaliser(d.acheteur)
        if not cle:
            continue
        if cle not in fiches:
            fiches[cle] = Acheteur.objects.create(nom=d.acheteur.strip()[:300], nom_normalise=cle)
        if d.plateforme and not fiches[cle].plateforme:
            fiches[cle].plateforme = d.plateforme[:200]
            fiches[cle].save(update_fields=["plateforme"])
        Dossier.objects.filter(pk=d.pk).update(fiche_acheteur=fiches[cle])
    for pk, nom in Avis.objects.exclude(acheteur="").values_list("pk", "acheteur"):
        fiche = fiches.get(normaliser(nom))
        if fiche:
            Avis.objects.filter(pk=pk).update(fiche_acheteur=fiche)


class Migration(migrations.Migration):
    dependencies = [("bibliotheque", "0001_initial"), ("marches", "0010_fiche_acheteur")]
    operations = [migrations.RunPython(creer, migrations.RunPython.noop)]
