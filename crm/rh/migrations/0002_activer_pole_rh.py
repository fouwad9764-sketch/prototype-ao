from django.db import migrations


def activer(apps, schema_editor):
    apps.get_model("noyau", "Pole").objects.filter(code="rh").update(actif=True)


def desactiver(apps, schema_editor):
    apps.get_model("noyau", "Pole").objects.filter(code="rh").update(actif=False)


class Migration(migrations.Migration):
    dependencies = [("rh", "0001_initial"), ("noyau", "0005_pole_facturation_et_mdp_provisoire")]
    operations = [migrations.RunPython(activer, desactiver)]
