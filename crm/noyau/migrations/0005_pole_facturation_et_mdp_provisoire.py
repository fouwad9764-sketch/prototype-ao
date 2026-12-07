from django.db import migrations, models


def avancer(apps, schema_editor):
    Pole = apps.get_model("noyau", "Pole")
    Pole.objects.get_or_create(code="facturation", defaults={"nom": "Facturation", "actif": False, "ordre": 5})
    # Les comptes jamais utilisés ont encore leur mot de passe provisoire : il faudra le changer.
    Utilisateur = apps.get_model("noyau", "Utilisateur")
    Utilisateur.objects.filter(last_login__isnull=True).update(doit_changer_mdp=True)


class Migration(migrations.Migration):
    dependencies = [("noyau", "0004_fichiers_en_base")]
    operations = [
        migrations.AddField(
            model_name="utilisateur", name="doit_changer_mdp",
            field=models.BooleanField(
                default=False, verbose_name="doit changer son mot de passe",
                help_text="Mot de passe provisoire donné par un administrateur : à changer à la prochaine connexion.")),
        migrations.RunPython(avancer, migrations.RunPython.noop),
    ]
