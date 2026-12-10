from django import forms

from marches.models import Dossier

from .models import Acheteur, ReponseType, RetourExperience, normaliser


class ReponseTypeForm(forms.ModelForm):
    class Meta:
        model = ReponseType
        fields = ["titre", "rubrique", "secteur", "texte", "clients", "dossiers"]
        widgets = {"texte": forms.Textarea(attrs={"rows": 12}),
                   "clients": forms.SelectMultiple(attrs={"size": 6}),
                   "dossiers": forms.SelectMultiple(attrs={"size": 6})}
        help_texts = {"clients": "Touche pour en choisir un ou plusieurs.",
                      "dossiers": "Les dossiers où ce texte a servi."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dossiers"].queryset = Dossier.objects.select_related("client").order_by("-cree_le")
        self.fields["dossiers"].label_from_instance = lambda d: f"{d.nom} · {d.client or 'sans client'}"


class AcheteurForm(forms.ModelForm):
    class Meta:
        model = Acheteur
        fields = ["nom", "type", "plateforme", "ponderation_prix", "ponderation_technique", "pieces_exigees", "notes"]
        widgets = {"pieces_exigees": forms.Textarea(attrs={"rows": 4}), "notes": forms.Textarea(attrs={"rows": 4})}
        help_texts = {"nom": "Écrit comme dans les avis : les avis et dossiers de cet acheteur s'y relient tout seuls.",
                      "pieces_exigees": "Une pièce par ligne."}

    def clean_nom(self):
        nom = self.cleaned_data["nom"].strip()
        autre = Acheteur.objects.filter(nom_normalise=normaliser(nom)).exclude(pk=self.instance.pk).first()
        if autre:
            raise forms.ValidationError(f"Une fiche existe déjà pour « {autre.nom} ».")
        return nom

    def clean(self):
        d = super().clean()
        prix, tech = d.get("ponderation_prix"), d.get("ponderation_technique")
        if prix is not None and tech is not None and prix + tech != 100:
            raise forms.ValidationError("Prix + technique doivent faire 100 %.")
        return d


class RetourForm(forms.ModelForm):
    class Meta:
        model = RetourExperience
        fields = ["dossier", "resultat", "raison", "raison_precision", "note", "rang", "lecon"]
        widgets = {"lecon": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"lecon": "1 à 3 phrases : ce qu'il faudra refaire, ou ne plus faire."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        libres = Dossier.objects.filter(retour_experience__isnull=True)
        if self.instance.dossier_id:
            libres = libres | Dossier.objects.filter(pk=self.instance.dossier_id)
        self.fields["dossier"].queryset = libres.select_related("client").order_by("-cree_le")
        self.fields["dossier"].label_from_instance = lambda d: f"{d.nom} · {d.client or 'sans client'} · {d.statut}"
        self.fields["dossier"].required = self.instance.pk is None or self.instance.dossier_id is not None
