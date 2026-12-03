"""Les avis TED repris de l'ancienne appli gardaient le titre long « France – catégorie – titre » :
on le raccourcit comme à l'import en ligne, puis on retire les doublons TED d'un avis BOAMP déjà présent
(seulement s'ils sont encore « Nouveau » et sans dossier)."""

from django.db import migrations


def nettoyer(apps, schema_editor):
    from marches.regles import cle_doublon
    from marches.sources.ted import _titre

    Avis = apps.get_model("marches", "Avis")
    for a in Avis.objects.filter(source="TED"):
        titre = _titre(a.titre)[:500]
        cle = cle_doublon(titre, a.date_limite)[:80]
        if (titre, cle) != (a.titre, a.cle_doublon):
            Avis.objects.filter(pk=a.pk).update(titre=titre, cle_doublon=cle)
    for a in Avis.objects.filter(source="TED", statut="Nouveau", dossiers__isnull=True):
        if Avis.objects.filter(cle_doublon=a.cle_doublon).exclude(source="TED").exists():
            autre = Avis.objects.filter(cle_doublon=a.cle_doublon).exclude(source="TED").first()
            autre.clients_rapproches.add(*a.clients_rapproches.all())
            a.delete()


class Migration(migrations.Migration):
    dependencies = [("marches", "0004_reprise_ancienne_appli")]
    operations = [migrations.RunPython(nettoyer, migrations.RunPython.noop)]
