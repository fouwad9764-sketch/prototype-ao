from django.db import migrations

POLES = [("marches-publics", "Marchés publics", True, 1), ("rh", "RH", False, 2),
         ("juridique", "Juridique", False, 3), ("compta", "Compta", False, 4)]


def creer(apps, schema_editor):
    Pole = apps.get_model("noyau", "Pole")
    for code, nom, actif, ordre in POLES:
        Pole.objects.get_or_create(code=code, defaults={"nom": nom, "actif": actif, "ordre": ordre})


class Migration(migrations.Migration):
    dependencies = [("noyau", "0001_initial")]
    operations = [migrations.RunPython(creer, migrations.RunPython.noop)]
