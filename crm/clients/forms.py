from django import forms
from django.conf import settings

from .models import Client, DocumentCoffre

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ["nom", "forme", "siret", "secteur", "activite", "mots_cles", "contact", "adresse", "ca_n1", "ca_n2", "ca_n3", "notes"]
        widgets = {
            "secteur": forms.TextInput(attrs={"list": "secteurs", "placeholder": "BTP, nettoyage, espaces verts…"}),
            "mots_cles": forms.Textarea(attrs={"rows": 2, "placeholder": "voirie, terrassement, réseaux"}),
            "contact": forms.Textarea(attrs={"rows": 2}), "adresse": forms.Textarea(attrs={"rows": 2}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }


class DocumentForm(forms.ModelForm):
    class Meta:
        model = DocumentCoffre
        fields = ["type", "intitule", "fichier", "date_document", "date_fin"]
        widgets = {"date_document": DATE, "date_fin": DATE}
        help_texts = {"date_fin": "Laisse vide pour un Kbis ou une URSSAF : elle est calculée à partir de la date du document."}

    def clean_fichier(self):
        f = self.cleaned_data.get("fichier")
        if f and f.size > settings.TAILLE_MAX_FICHIER:
            raise forms.ValidationError("Fichier trop lourd (25 Mo maximum).")
        return f
