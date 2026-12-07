from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm, UserCreationForm

from .models import Pole


def champ_poles():
    return forms.ModelMultipleChoiceField(
        Pole.objects.all(), required=False, widget=forms.CheckboxSelectMultiple, label="Pôles qu'elle peut ouvrir",
        help_text="Un administrateur voit tous les pôles, cochés ou non.")


class NouveauCompteForm(UserCreationForm):
    """Création d'un compte par l'administrateur. Le mot de passe est provisoire : la personne le change
    elle-même dans Réglages → Mon compte (il ne doit jamais être envoyé par mail)."""

    class Meta:
        model = get_user_model()
        fields = ["first_name", "last_name", "username", "email", "is_superuser"]
        labels = {"first_name": "Prénom", "last_name": "Nom", "username": "Identifiant de connexion",
                  "email": "E-mail (facultatif)", "is_superuser": "Administrateur (peut créer des comptes)"}
        help_texts = {"username": "Sans espace, ex. « ziyadi ».", "is_superuser": ""}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["poles"] = champ_poles()
        self.fields["password1"].label = "Mot de passe provisoire"
        self.fields["password1"].help_text = ("Au moins 8 caractères, pas seulement des chiffres. "
                                              "Donne-le en face à face ou par téléphone, jamais par mail.")
        self.fields["password2"].label = "Mot de passe provisoire (encore une fois)"
        self.fields["password2"].help_text = ""
        for f in ("password1", "password2"):  # pas de fonction « suggérer » ni de champ trop petit sur iPad
            self.fields[f].widget.attrs.pop("autocomplete", None)
            self.fields[f].widget.attrs["autocomplete"] = "new-password"

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser  # l'accès à /administration/ suit le droit administrateur
        user.doit_changer_mdp = True
        if commit:
            user.save()
            user.poles.set(self.cleaned_data["poles"])
        return user


class DroitsForm(forms.ModelForm):
    """Ce qu'une personne peut ouvrir : ses pôles, et si elle est administratrice."""

    class Meta:
        model = get_user_model()
        fields = ["poles", "is_superuser"]
        labels = {"is_superuser": "Administrateur (voit tout, crée les comptes, change les réglages)"}
        help_texts = {"is_superuser": ""}

    def __init__(self, *args, moi=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["poles"] = champ_poles()
        self.moi = moi

    def clean_is_superuser(self):
        admin = self.cleaned_data["is_superuser"]
        if self.instance == self.moi and not admin:
            raise forms.ValidationError("Tu ne peux pas retirer tes propres droits d'administrateur.")
        return admin

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser
        if commit:
            user.save()
            self.save_m2m()
        return user


class NouveauMotDePasseForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Nouveau mot de passe provisoire"
        self.fields["new_password1"].help_text = "La personne le changera elle-même dans Réglages → Mon compte."
        self.fields["new_password2"].label = "Encore une fois"

    def save(self, commit=True):
        self.user.doit_changer_mdp = True  # provisoire : la personne devra le changer à sa prochaine connexion
        return super().save(commit)


class MdpProvisoireForm(SetPasswordForm):
    """Première connexion : la personne remplace le mot de passe provisoire par le sien."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Ton nouveau mot de passe"
        self.fields["new_password1"].help_text = "Au moins 8 caractères, pas seulement des chiffres, pas un mot courant."
        self.fields["new_password2"].label = "Encore une fois"

    def save(self, commit=True):
        self.user.doit_changer_mdp = False
        return super().save(commit)
