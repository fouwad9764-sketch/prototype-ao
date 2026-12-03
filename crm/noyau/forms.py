from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm, UserCreationForm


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
        if commit:
            user.save()
            from .models import Pole
            user.poles.set(Pole.objects.all())
        return user


class NouveauMotDePasseForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Nouveau mot de passe provisoire"
        self.fields["new_password1"].help_text = "La personne le changera elle-même dans Réglages → Mon compte."
        self.fields["new_password2"].label = "Encore une fois"
