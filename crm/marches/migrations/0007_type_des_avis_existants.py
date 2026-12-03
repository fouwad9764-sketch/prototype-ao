"""Remplit le type de marché des avis déjà enregistrés (deviné, donc marqué « à vérifier »,
sauf pour les avis BOAMP dont le texte contient le type donné par BOAMP)."""

from django.db import migrations


def remplir(apps, schema_editor):
    from marches import regles

    Avis = apps.get_model("marches", "Avis")
    for a in Avis.objects.filter(type_marche=""):
        donne = ""
        if a.source == "BOAMP":
            donne = next((t for t in ("TRAVAUX", "SERVICES", "FOURNITURES") if f" {t}" in f" {a.texte}"), "")
        t = regles.type_marche(donne) or regles.deviner_type(f"{a.titre} {a.texte}")
        if t:
            Avis.objects.filter(pk=a.pk).update(type_marche=t, type_a_verifier=not donne)


class Migration(migrations.Migration):
    dependencies = [("marches", "0006_filtres_veille")]
    operations = [migrations.RunPython(remplir, migrations.RunPython.noop)]
