from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model

from clients.models import CODES_RH, Client, Prestation

from .models import CalendrierRH, ReleveUrssaf, Salarie

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class PrestationForm(forms.ModelForm):
    class Meta:
        model = Prestation
        fields = ["code", "statut", "type_mission", "periodicite", "date_debut", "date_fin", "referent", "tarif",
                  "facturation", "precision"]
        widgets = {"date_debut": DATE, "date_fin": DATE}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["code"].label = "Prestation"
        self.fields["referent"].queryset = get_user_model().objects.filter(is_active=True).order_by("first_name")
        self.fields["referent"].label_from_instance = lambda u: u.prenom


class NouveauClientRHForm(forms.Form):
    nom = forms.CharField(label="Nom du client", max_length=200)
    id_cegid = forms.CharField(label="Identifiant Cegid", max_length=30, required=False)
    siret = forms.CharField(label="SIRET", max_length=20, required=False)
    contact = forms.CharField(label="Contact (nom, mail, téléphone)", required=False,
                              widget=forms.Textarea(attrs={"rows": 2}))
    code = forms.ChoiceField(label="Prestation", choices=[(c, l) for c, l in Prestation._meta.get_field("code").choices
                                                          if c in CODES_RH])
    tarif = forms.DecimalField(label="Tarif convenu (€ / mois)", required=False, max_digits=10, decimal_places=2)

    def clean_nom(self):
        nom = self.cleaned_data["nom"].strip()
        if Client.objects.filter(nom__iexact=nom).exists():
            raise forms.ValidationError("Ce client existe déjà : ouvre sa fiche et ajoute-lui la prestation.")
        return nom


class ObservationsForm(forms.ModelForm):
    class Meta:
        model = Prestation
        fields = ["observations"]
        widgets = {"observations": forms.Textarea(attrs={"rows": 3})}
        labels = {"observations": "Observations"}


class ReleveUrssafForm(forms.ModelForm):
    class Meta:
        model = ReleveUrssaf
        fields = ["date_releve", "situation", "montant_du", "actions"]
        widgets = {"date_releve": DATE, "actions": forms.Textarea(attrs={"rows": 3})}


class LireReleveForm(forms.Form):
    fichier = forms.FileField(label="Relevé du compte (PDF)", widget=forms.ClearableFileInput(attrs={"accept": ".pdf,application/pdf"}))

    def clean_fichier(self):
        f = self.cleaned_data["fichier"]
        if f.size > settings.TAILLE_MAX_FICHIER:
            raise forms.ValidationError("Fichier trop gros.")
        if not f.name.lower().endswith(".pdf"):
            raise forms.ValidationError("Dépose le relevé en PDF (téléchargé depuis le site, pas une photo).")
        return f


class SalarieForm(forms.ModelForm):
    class Meta:
        model = Salarie
        fields = ["nom", "poste", "contrat", "date_entree", "date_fin_prevue", "date_sortie"]
        widgets = {"nom": forms.TextInput(), "date_entree": DATE, "date_fin_prevue": DATE, "date_sortie": DATE}


class CalendrierForm(forms.ModelForm):
    class Meta:
        model = CalendrierRH
        fields = ["jour_elements", "jour_dsn", "relance_jours"]

    def clean(self):
        d = super().clean()
        for champ in ("jour_elements", "jour_dsn"):
            if d.get(champ) is not None and not 1 <= d[champ] <= 31:
                self.add_error(champ, "Un jour entre 1 et 31.")
        return d


class ImportForm(forms.Form):
    fichier = forms.FileField(label="Fichier Excel (.xlsx)")

    def clean_fichier(self):
        f = self.cleaned_data["fichier"]
        if not f.name.lower().endswith((".xlsx", ".xlsm")):
            raise forms.ValidationError("Il faut le fichier Excel (.xlsx).")
        if f.size > settings.TAILLE_MAX_FICHIER:
            raise forms.ValidationError("Fichier trop gros.")
        return f
