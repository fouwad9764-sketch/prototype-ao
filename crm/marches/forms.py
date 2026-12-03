from django import forms
from django.conf import settings

from clients.models import Client

from . import regles
from .models import Avis, Dossier, Evenement

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _taille(f):
    if f and f.size > settings.TAILLE_MAX_FICHIER:
        raise forms.ValidationError("Fichier trop lourd (25 Mo maximum).")
    return f


class AvisForm(forms.ModelForm):
    class Meta:
        model = Avis
        fields = ["titre", "acheteur", "source", "type_marche", "reference", "date_limite", "montant", "lien", "texte"]
        widgets = {"date_limite": DATE, "texte": forms.Textarea(attrs={"rows": 4})}


class DossierForm(forms.ModelForm):
    class Meta:
        model = Dossier
        fields = ["nom", "client", "acheteur", "reference", "plateforme", "montant", "date_limite",
                  "prochaine_action", "echeance_action", "notes"]
        widgets = {"date_limite": DATE, "echeance_action": DATE, "notes": forms.Textarea(attrs={"rows": 3})}
        labels = {"nom": "Nom du dossier"}


class StatutForm(forms.Form):
    statut = forms.ChoiceField(choices=Dossier.STATUTS)
    date_depot = forms.DateField(required=False, widget=DATE, label="Déposé le")


class PieceForm(forms.Form):
    categorie = forms.ChoiceField(choices=[(c, c) for c in regles.CATEGORIES_PIECES], label="Ranger dans")
    fichier = forms.FileField()

    def clean_fichier(self):
        return _taille(self.cleaned_data.get("fichier"))


class EvenementForm(forms.ModelForm):
    class Meta:
        model = Evenement
        fields = ["date", "type", "texte"]
        widgets = {"date": DATE, "texte": forms.Textarea(attrs={"rows": 2})}


class ImportForm(forms.Form):
    """Import d'un dossier déjà déposé hors de l'appli."""

    nom = forms.CharField(max_length=300, label="Nom du dossier")
    client = forms.ModelChoiceField(Client.objects.all(), required=False, empty_label="— sans client pour l'instant —")
    acheteur = forms.CharField(max_length=300, required=False)
    statut = forms.ChoiceField(choices=[(s, s) for s in regles.DEPOSE_OU_PLUS], initial="Déposé")
    date_depot = forms.DateField(required=False, widget=DATE, label="Déposé le")
    date_limite = forms.DateField(required=False, widget=DATE)
    archive = forms.FileField(required=False, label="Pièces du dossier (fichier ZIP, facultatif)",
                              widget=forms.ClearableFileInput(attrs={"accept": ".zip,application/zip"}))

    def clean_archive(self):
        f = self.cleaned_data.get("archive")
        if f and f.size > 60 * 1024 * 1024:
            raise forms.ValidationError("ZIP trop lourd (60 Mo maximum). Découpe-le en plusieurs dossiers.")
        if f and not f.name.lower().endswith(".zip"):
            raise forms.ValidationError("Choisis un fichier .zip.")
        return f


class JournalForm(forms.Form):
    fichier = forms.FileField(label="Journal FMM (PDF)", widget=forms.ClearableFileInput(attrs={"accept": ".pdf,application/pdf"}))

    def clean_fichier(self):
        f = _taille(self.cleaned_data.get("fichier"))
        if f and not f.name.lower().endswith(".pdf"):
            raise forms.ValidationError("Choisis un fichier PDF.")
        return f
