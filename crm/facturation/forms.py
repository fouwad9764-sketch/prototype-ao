from django import forms

from clients.models import Client

from .models import LigneFacture, ReglagesFacturation

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class ReglagesForm(forms.ModelForm):
    class Meta:
        model = ReglagesFacturation
        fields = ["raison_sociale", "forme", "capital", "adresse", "siren", "rcs", "telephone", "email", "iban", "bic",
                  "mention_tva", "penalites", "delai_paiement", "annee_compteur", "prochain_numero", "moment_paie",
                  "relance1_jours", "relance2_jours"]
        widgets = {"adresse": forms.Textarea(attrs={"rows": 2}), "iban": forms.TextInput()}


class LigneForm(forms.ModelForm):
    class Meta:
        model = LigneFacture
        fields = ["designation", "periode", "quantite", "prix_unitaire"]


class ClientFacturationForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ["adresse", "siret", "contact"]
        widgets = {"adresse": forms.Textarea(attrs={"rows": 3}), "contact": forms.Textarea(attrs={"rows": 2})}
        help_texts = {"contact": "Le mail du client sert à préparer l'envoi des factures et des relances."}


class NouvelleFactureForm(forms.Form):
    client = forms.ModelChoiceField(Client.objects.order_by("nom"), label="Client")


class PayeeForm(forms.Form):
    le = forms.DateField(label="Payée le", widget=DATE)


class ReleveForm(forms.Form):
    fichier = forms.FileField(label="Relevé bancaire (PDF)",
                              widget=forms.ClearableFileInput(attrs={"accept": ".pdf,application/pdf"}))

    def clean_fichier(self):
        f = self.cleaned_data["fichier"]
        if not f.name.lower().endswith(".pdf"):
            raise forms.ValidationError("Dépose le relevé en PDF.")
        return f
