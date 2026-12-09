import json
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.urls import reverse

from noyau.chiffrement import TexteChiffre

# type de document -> (obligatoire pour candidater, durée de validité en jours après la date du document, aide)
TYPES_DOCUMENT = {
    "Extrait Kbis": (True, 90, "Valable 3 mois pour une candidature."),
    "Attestation de vigilance URSSAF": (True, 180, "Valable 6 mois."),
    "Attestation de régularité fiscale": (True, None, "Indique la date de fin si elle figure sur l'attestation."),
    "Attestation d'assurance RC professionnelle": (True, None, "Date de fin de la période couverte."),
    "Attestation d'assurance décennale": (False, None, "Obligatoire pour les travaux de bâtiment."),
    "Certification / qualification": (False, None, "Qualibat, Qualifelec, Qualiopi…"),
    "Habilitations / titres du personnel": (False, None, ""),
    "Bilan et compte de résultat": (False, None, "Pas de date de fin."),
    "DC1 / DC2 / note de capacités": (False, None, "Sert à compléter la fiche client."),
    "RIB": (False, None, "Pas de date de fin."),
    "Autre": (False, None, ""),
}
# Types dont un client peut avoir plusieurs documents à la fois (plusieurs qualifications, un bilan par année…).
# Pour les autres (Kbis, URSSAF…), un nouveau document remplace l'ancien.
PLUSIEURS = {"Certification / qualification", "Habilitations / titres du personnel", "Bilan et compte de résultat",
             "Autre"}
OBLIGATOIRES = [t for t, (o, _, _) in TYPES_DOCUMENT.items() if o]
ALERTE_JOURS = 30


class Client(models.Model):
    nom = models.CharField(max_length=200, unique=True)
    forme = models.CharField("forme juridique", max_length=60, blank=True)
    siret = models.CharField(max_length=20, blank=True)
    id_cegid = models.CharField("identifiant Cegid", max_length=30, blank=True, db_index=True)
    activite = models.CharField("activité", max_length=300, blank=True)
    secteur = models.CharField(max_length=80, blank=True, help_text="Sert à filtrer la veille (BTP, nettoyage…).")
    mots_cles = models.TextField("mots-clés de veille", blank=True,
                                 help_text="Séparés par des virgules. Servent à rapprocher les avis de ce client.")
    contact = TexteChiffre("contact (nom, mail, téléphone)", blank=True)
    adresse = models.TextField("adresse de facturation", blank=True)
    notes = TexteChiffre(blank=True)
    ca_n1 = models.DecimalField("CA N-1 (€)", max_digits=14, decimal_places=0, null=True, blank=True)
    ca_n2 = models.DecimalField("CA N-2 (€)", max_digits=14, decimal_places=0, null=True, blank=True)
    ca_n3 = models.DecimalField("CA N-3 (€)", max_digits=14, decimal_places=0, null=True, blank=True)
    fiche_detaillee = TexteChiffre(blank=True, editable=False,
                                   help_text="Identité, références, équipe, qualifications… (JSON, repris de l'ancienne appli).")
    ancien_id = models.CharField(max_length=40, blank=True, db_index=True, editable=False)
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom

    def fiche(self) -> dict:
        """Fiche détaillée (identité et tableaux). Vide si rien n'a été repris."""
        try:
            return json.loads(self.fiche_detaillee) if self.fiche_detaillee else {}
        except ValueError:
            return {}

    def sections_fiche(self) -> list[dict]:
        """La fiche détaillée prête à afficher : des couples « libellé : valeur » ou des tableaux."""
        titres = {"identite": "Identité", "chiffres": "Chiffres clés", "references": "Références",
                  "equipe": "Équipe", "qualifications": "Qualifications", "moyens": "Moyens matériels"}
        sections = []
        for cle, valeur in self.fiche().items():
            titre = titres.get(cle, cle.replace("_", " ").capitalize())
            if isinstance(valeur, dict):
                couples = [(k, v) for k, v in valeur.items() if str(v).strip()]
                if couples:
                    sections.append({"titre": titre, "couples": couples})
            elif isinstance(valeur, list) and valeur and all(isinstance(l, dict) for l in valeur):
                colonnes = list(dict.fromkeys(k for l in valeur for k in l))
                lignes = [[l.get(k, "") for k in colonnes] for l in valeur if any(str(v).strip() for v in l.values())]
                if lignes:
                    sections.append({"titre": titre, "colonnes": colonnes, "lignes": lignes})
            elif isinstance(valeur, str) and valeur.strip() and cle != "notes":
                sections.append({"titre": titre, "texte": valeur})
        return sections

    def get_absolute_url(self):
        return reverse("clients:fiche", args=[self.pk])

    # ----- Veille -----
    def liste_mots_cles(self) -> list[str]:
        return [m.strip() for m in self.mots_cles.replace(";", ",").split(",") if m.strip()]

    def ca_reference(self) -> Decimal | None:
        """Moyenne des chiffres d'affaires connus (N-1, N-2, N-3). None si aucun n'est renseigné."""
        connus = [c for c in (self.ca_n1, self.ca_n2, self.ca_n3) if c]
        return (sum(connus) / len(connus)) if connus else None

    # ----- Coffre -----
    def documents_recents(self) -> list["DocumentCoffre"]:
        """Le document le plus récent de chaque type (un document renouvelé remplace l'ancien).
        Pour les types où l'on peut en avoir plusieurs, chaque intitulé compte à part (Qualibat, Qualifelec…)."""
        recents: dict[tuple, DocumentCoffre] = {}
        for doc in self.documents.all():
            if doc.type in PLUSIEURS:
                cle = (doc.type, doc.intitule.strip().lower() or f"#{doc.pk}")
            else:
                cle = (doc.type, "")
            ancien = recents.get(cle)
            if ancien is None or (doc.date_fin or date.max) > (ancien.date_fin or date.max) or (
                    doc.date_fin == ancien.date_fin and doc.ajoute_le > ancien.ajoute_le):
                recents[cle] = doc
        return sorted(recents.values(), key=lambda d: (list(TYPES_DOCUMENT).index(d.type)
                                                       if d.type in TYPES_DOCUMENT else 99, d.intitule.lower()))

    def documents_manquants(self, aujourd_hui: date | None = None) -> list[str]:
        valables = {d.type for d in self.documents_recents() if d.etat(aujourd_hui) != "Expiré"}
        return [t for t in OBLIGATOIRES if t not in valables]

    def statut_coffre(self, aujourd_hui: date | None = None) -> str:
        if not self.documents.exists():
            return "À demander"
        return "Complet" if not self.documents_manquants(aujourd_hui) else "Partiel"

    def alertes_documents(self, aujourd_hui: date | None = None) -> list["DocumentCoffre"]:
        return [d for d in self.documents_recents() if d.etat(aujourd_hui) in ("Expiré", "Expire bientôt")]


def chemin_document(instance, nom):
    return f"clients/{instance.client_id}/coffre/{nom}"


class DocumentCoffre(models.Model):
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="documents")
    type = models.CharField(max_length=80, choices=[(t, t) for t in TYPES_DOCUMENT])
    intitule = models.CharField("intitulé", max_length=150, blank=True,
                                help_text="Pour s'y retrouver quand il y en a plusieurs : « Qualibat 1311 », "
                                          "« Bilan 2025 », « CACES R489 – M. X »…")
    fichier = models.FileField(upload_to=chemin_document, blank=True)
    date_document = models.DateField("date du document", null=True, blank=True)
    date_fin = models.DateField("fin de validité", null=True, blank=True)
    ajoute_le = models.DateTimeField(auto_now_add=True)
    ajoute_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    dossier_source = models.ForeignKey("marches.Dossier", on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="documents_coffre",
                                       help_text="Dossier dont ce document a été tiré, le cas échéant.")
    ancien_id = models.CharField(max_length=40, blank=True, db_index=True, editable=False)

    class Meta:
        ordering = ["type", "-date_fin"]
        verbose_name = "document du coffre"
        verbose_name_plural = "documents du coffre"

    def __str__(self):
        return f"{self.type}{f' ({self.intitule})' if self.intitule else ''} – {self.client}"

    @property
    def libelle(self) -> str:
        return f"{self.type} · {self.intitule}" if self.intitule else self.type

    def save(self, *args, **kwargs):
        if self.date_fin is None and self.date_document:
            duree = TYPES_DOCUMENT.get(self.type, (False, None, ""))[1]
            if duree:
                self.date_fin = self.date_document + timedelta(days=duree)
        super().save(*args, **kwargs)

    @property
    def nom_fichier(self) -> str:
        return self.fichier.name.rsplit("/", 1)[-1] if self.fichier else ""

    def jours_restants(self, aujourd_hui: date | None = None) -> int | None:
        if self.date_fin is None:
            return None
        return (self.date_fin - (aujourd_hui or date.today())).days

    def etat(self, aujourd_hui: date | None = None) -> str:
        j = self.jours_restants(aujourd_hui)
        if j is None:
            return "Sans date de fin"
        if j < 0:
            return "Expiré"
        if j <= ALERTE_JOURS:
            return "Expire bientôt"
        return "Valable"


# ---------- Prestations souscrites (communes à tous les pôles) ----------
# Catalogue de SOLA CONSEILS (référentiel du fichier « Suivi clients par prestation »).
CATALOGUE = {
    "P01": ("Appui mensuel à la gestion administrative comptable et RH (préparation, conseils, suivi)", "rh"),
    "P02": ("Appui mensuel à la gestion RH (conseils, suivi)", "rh"),
    "P03": ("Mission d'accompagnement RH (sans suivi)", "rh"),
    "P04": ("Accompagnement individuel pour piloter votre entreprise avec clarté et confiance", ""),
    "P05": ("Déclaration chiffre d'affaires (mensuel / trimestriel)", "compta"),
    "P06": ("Autres prestations", ""),
}
CODES_RH = [c for c, (_, pole) in CATALOGUE.items() if pole == "rh"]


class Prestation(models.Model):
    """Une prestation souscrite par un client (une ligne du fichier de suivi)."""

    TYPES = [(t, t) for t in ("Mensuelle", "Ponctuelle", "Autre")]
    PERIODICITES = [(t, t) for t in ("Mensuelle", "Trimestrielle", "Ponctuelle", "Autre")]
    STATUTS = [(t, t) for t in ("À qualifier", "Active", "En attente", "Suspendue", "Terminée")]
    FACTURATIONS = [(t, t) for t in ("À facturer", "Facturée", "Non facturable", "À vérifier")]

    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="prestations")
    code = models.CharField(max_length=3, choices=[(c, f"{c} · {l}") for c, (l, _) in CATALOGUE.items()])
    precision = models.CharField("précision / autres prestations", max_length=200, blank=True)
    type_mission = models.CharField("type de mission", max_length=20, choices=TYPES, default="Mensuelle")
    periodicite = models.CharField("périodicité", max_length=20, choices=PERIODICITES, default="Mensuelle")
    date_debut = models.DateField("date de début", null=True, blank=True)
    date_fin = models.DateField("date de fin", null=True, blank=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default="Active")
    referent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="prestations_suivies", verbose_name="référent SOLA")
    referent_nom = models.CharField("référent (nom du fichier)", max_length=120, blank=True)
    tarif = models.DecimalField("tarif convenu (€)", max_digits=10, decimal_places=2, null=True, blank=True)
    facturation = models.CharField(max_length=20, choices=FACTURATIONS, default="À facturer")
    derniere_intervention = models.DateField("dernière intervention", null=True, blank=True)
    derniere_intervention_quoi = models.CharField(max_length=200, blank=True)
    prochaine_echeance = models.DateField("prochaine échéance", null=True, blank=True)
    prochaine_echeance_quoi = models.CharField(max_length=200, blank=True)
    observations = TexteChiffre("observations / actions", blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["client__nom", "code"]

    def __str__(self):
        return f"{self.client} · {self.code}"

    @property
    def libelle(self) -> str:
        return CATALOGUE.get(self.code, ("", ""))[0]

    @property
    def pole(self) -> str:
        return CATALOGUE.get(self.code, ("", ""))[1]

    @property
    def nom_referent(self) -> str:
        return (self.referent.prenom if self.referent else "") or self.referent_nom

    def active_le(self, jour: date) -> bool:
        """Active ce jour-là : statut « Active » et dans ses dates."""
        return (self.statut == "Active" and (self.date_debut is None or self.date_debut <= jour)
                and (self.date_fin is None or self.date_fin >= jour))
