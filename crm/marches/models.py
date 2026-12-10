from django.conf import settings
from django.db import models
from django.urls import reverse

from noyau.chiffrement import TexteChiffre

from . import regles


def rattacher_fiche_acheteur(objet):
    """Relie un avis ou un dossier à la fiche acheteur du même nom (accents et majuscules ignorés).

    Une fiche déjà choisie n'est jamais remplacée."""
    if objet.acheteur and not objet.fiche_acheteur_id:
        from bibliotheque.models import Acheteur
        objet.fiche_acheteur = Acheteur.trouver(objet.acheteur)


class Avis(models.Model):
    """Un avis de marché repéré par la veille (BOAMP, TED, journal FMM ou saisi à la main)."""

    SOURCES = [("BOAMP", "BOAMP"), ("TED", "TED"), ("FMM", "Journal FMM"), ("AUTRE", "Autre")]
    NOUVEAU, RETENU, ECARTE, DOSSIER_CREE = "Nouveau", "Retenu", "Écarté", "Dossier créé"
    STATUTS = [(s, s) for s in (NOUVEAU, RETENU, ECARTE, DOSSIER_CREE)]

    source = models.CharField(max_length=10, choices=SOURCES, default="AUTRE")
    reference = models.CharField("référence", max_length=200, blank=True)
    titre = models.CharField(max_length=500)
    acheteur = models.CharField(max_length=300, blank=True)
    date_limite = models.DateField("date limite", null=True, blank=True)
    montant = models.DecimalField("montant estimé (€)", max_digits=14, decimal_places=0, null=True, blank=True)
    lien = models.URLField(max_length=500, blank=True)
    texte = models.TextField("résumé / texte de l'avis", blank=True)
    publie_le = models.DateField("publié le", null=True, blank=True)
    repere_le = models.DateTimeField(auto_now_add=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default=NOUVEAU)
    type_marche = models.CharField("type de marché", max_length=12, blank=True,
                                   choices=[(t, t) for t in regles.TYPES_MARCHE])
    type_a_verifier = models.BooleanField(default=False, help_text="Type deviné (pas donné par la source).")
    fiche_acheteur = models.ForeignKey("bibliotheque.Acheteur", on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="avis", verbose_name="fiche acheteur")
    clients_rapproches = models.ManyToManyField("clients.Client", blank=True, related_name="avis_rapproches")
    cle_doublon = models.CharField(max_length=80, blank=True, db_index=True, editable=False)

    class Meta:
        ordering = ["date_limite", "-repere_le"]
        verbose_name_plural = "avis"
        constraints = [models.UniqueConstraint(fields=["source", "reference"], condition=~models.Q(reference=""),
                                               name="avis_unique_par_source")]

    def __str__(self):
        return self.titre

    def save(self, *args, **kwargs):
        self.cle_doublon = regles.cle_doublon(self.titre, self.date_limite)[:80]
        rattacher_fiche_acheteur(self)
        super().save(*args, **kwargs)

    def rapprocher(self):
        """Rattache l'avis aux clients dont un mot-clé apparaît dans le titre ou le texte."""
        from clients.models import Client
        self.clients_rapproches.set(regles.clients_correspondants(f"{self.titre} {self.texte}", Client.objects.all()))


class Dossier(models.Model):
    """Une réponse à un appel d'offres, pour le compte d'un client."""

    EN_ANALYSE, GO, NO_GO, EN_PREPARATION = "En analyse", "Go", "No-go", "En préparation"
    DEPOSE, GAGNE, PERDU, ABANDONNE = "Déposé", "Gagné", "Perdu", "Abandonné"
    STATUTS = [(s, s) for s in (EN_ANALYSE, GO, NO_GO, EN_PREPARATION, DEPOSE, GAGNE, PERDU, ABANDONNE)]

    nom = models.CharField(max_length=300)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, null=True, blank=True,
                               related_name="dossiers")
    avis = models.ForeignKey(Avis, on_delete=models.SET_NULL, null=True, blank=True, related_name="dossiers")
    acheteur = models.CharField(max_length=300, blank=True)
    fiche_acheteur = models.ForeignKey("bibliotheque.Acheteur", on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="dossiers", verbose_name="fiche acheteur")
    reference = models.CharField("référence du marché", max_length=120, blank=True)
    plateforme = models.CharField("plateforme de dépôt", max_length=200, blank=True)
    montant = models.DecimalField("montant (€)", max_digits=14, decimal_places=0, null=True, blank=True)
    date_limite = models.DateField("date limite", null=True, blank=True)
    date_depot = models.DateField("déposé le", null=True, blank=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default=EN_ANALYSE)
    prochaine_action = models.CharField("prochaine action", max_length=300, blank=True)
    echeance_action = models.DateField("échéance de l'action", null=True, blank=True)
    notes = TexteChiffre(blank=True)
    archive_analyse = TexteChiffre(blank=True, editable=False,
                                   help_text="Analyses de l'ancienne appli (fiche flash, go/no-go, mémoire…), en JSON.")
    ancien_id = models.CharField(max_length=40, blank=True, db_index=True, editable=False)
    cree_le = models.DateTimeField(auto_now_add=True)
    maj_le = models.DateTimeField(auto_now=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["date_limite", "nom"]

    def __str__(self):
        return self.nom

    def save(self, *args, **kwargs):
        rattacher_fiche_acheteur(self)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("marches:dossier", args=[self.pk])

    # ----- Règles (toutes dans regles.py, ici seulement des raccourcis) -----
    @property
    def a_travailler(self) -> bool:
        return regles.a_travailler(self.statut)

    def codes_faits(self) -> set[str]:
        return {e.code for e in self.etapes.all()}

    def categories_pieces(self) -> set[str]:
        return {p.categorie for p in self.pieces.all()}

    def faits_auto(self) -> set[str]:
        """Les pastilles que le travail réellement fait dans l'appli suffit à mettre au vert."""
        import unicodedata

        def bas(t):
            return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()

        faits = set()
        if self.client_id and not self.client.documents_manquants():
            faits.add("fiche_client")
        deposees = [p for p in self.pieces.all() if p.categorie == "Pièces déposées"]
        noms = [bas(p.nom) for p in deposees]
        dc = [p for p, n in zip(deposees, noms) if "dc1" in n or "dc2" in n]
        if dc:
            redac = Redaction.objects.filter(dossier=self).first()
            rapport = redac.rapport_dc_data if redac else {}
            restes = {x.get("piece") for x in rapport.values() if x.get("a_completer") or x.get("absent")}
            # Un DC rangé à la main (pas celui que l'IA a laissé incomplet) compte comme fait.
            if any(p.pk not in restes for p in dc):
                faits.add("dc1_dc2")
        parties = list(self.memoire.all())
        if (parties and all(p.statut == PartieMemoire.VALIDEE for p in parties)) or any("memoire" in n for n in noms):
            faits.add("memoire")
        if any(m in n for n in noms for m in ("devis", "bpu", "dpgf", "dqe", "bordereau", "decomposition")):
            faits.add("devis")
        exigences = list(self.exigences.all())
        if exigences and all(e.couverte for e in exigences):
            faits.add("conformite")
        return faits

    def pastilles(self):
        return regles.pastilles(self.statut, self.codes_faits(), self.categories_pieces(), self.faits_auto())

    def phase(self) -> str:
        return regles.phase_courante(self.statut, self.codes_faits(), self.categories_pieces(), self.faits_auto())

    def etapes_suivi(self):
        return regles.etapes_suivi(self.statut, self.codes_faits(), self.categories_pieces())

    def jours_restants(self):
        return regles.jours_avant(self.date_limite)


class EtapeFaite(models.Model):
    """Une étape cochée à la main (pastille de travail ou étape du suivi)."""

    dossier = models.ForeignKey(Dossier, on_delete=models.CASCADE, related_name="etapes")
    code = models.CharField(max_length=40)
    faite_le = models.DateTimeField(auto_now_add=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["dossier", "code"], name="etape_unique")]


def chemin_piece(instance, nom):
    return f"dossiers/{instance.dossier_id}/{nom}"


class Piece(models.Model):
    """Un fichier rangé dans un dossier."""

    CATEGORIES = [(c, c) for c in regles.CATEGORIES_PIECES]

    dossier = models.ForeignKey(Dossier, on_delete=models.CASCADE, related_name="pieces")
    categorie = models.CharField("catégorie", max_length=40, choices=CATEGORIES)
    fichier = models.FileField(upload_to=chemin_piece)
    nom = models.CharField(max_length=255)
    ajoute_le = models.DateTimeField(auto_now_add=True)
    ajoute_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    ancien_id = models.CharField(max_length=40, blank=True, db_index=True, editable=False)

    class Meta:
        ordering = ["categorie", "nom"]
        verbose_name = "pièce"

    def __str__(self):
        return self.nom


class Evenement(models.Model):
    """Une ligne du journal d'un dossier (échange, dépôt, résultat, note…)."""

    TYPES = [(t, t) for t in ("Échange avec l'acheteur", "Échange avec le client", "Dépôt sur la plateforme",
                              "Demande de complément", "Réponse envoyée", "Résultat", "Note interne",
                              "Changement de statut")]

    dossier = models.ForeignKey(Dossier, on_delete=models.CASCADE, related_name="journal")
    date = models.DateField()
    type = models.CharField(max_length=40, choices=TYPES)
    texte = TexteChiffre()
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    par_nom = models.CharField("saisi par (ancienne appli)", max_length=120, blank=True)
    saisi_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-saisi_le"]
        verbose_name = "événement"


class Exigence(models.Model):
    """Une ligne de la check-list de conformité, créée au passage en « Go »."""

    dossier = models.ForeignKey(Dossier, on_delete=models.CASCADE, related_name="exigences")
    libelle = models.CharField("exigence", max_length=400)
    couverte = models.BooleanField(default=False)
    ordre = models.PositiveSmallIntegerField(default=0)
    a_valider = models.BooleanField(default=True, help_text="Ligne proposée automatiquement, à vérifier avec le RC.")

    class Meta:
        ordering = ["ordre", "pk"]


def chemin_journal(instance, nom):
    return f"veille/journaux/{nom}"


class LectureJournal(models.Model):
    """Lecture d'un journal FMM (PDF) par l'IA, faite en arrière-plan : on suit son avancement."""

    EN_ATTENTE, EN_COURS, TERMINEE, ERREUR = "En attente", "En cours", "Terminée", "Erreur"

    fichier = models.FileField(upload_to=chemin_journal)
    nom = models.CharField(max_length=255)
    statut = models.CharField(max_length=20, default=EN_ATTENTE)
    avancement = models.CharField(max_length=100, blank=True)
    message = models.TextField(blank=True)
    nb_nouveaux = models.PositiveIntegerField(default=0)
    cree_le = models.DateTimeField(auto_now_add=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "lecture de journal"

    @property
    def finie(self) -> bool:
        return self.statut in (self.TERMINEE, self.ERREUR)


class AnalyseDCE(models.Model):
    """Lecture du DCE d'un dossier par l'IA (fiche flash, exigences, avis go/no-go), faite en arrière-plan."""

    EN_ATTENTE, EN_COURS, TERMINEE, ERREUR = "En attente", "En cours", "Terminée", "Erreur"

    dossier = models.OneToOneField(Dossier, on_delete=models.CASCADE, related_name="analyse")
    statut = models.CharField(max_length=20, default=EN_ATTENTE)
    avancement = models.CharField(max_length=120, blank=True)
    message = models.TextField(blank=True)
    fiche = TexteChiffre(blank=True, help_text="Fiche flash et caractéristiques, en JSON.")
    exigences = TexteChiffre(blank=True, help_text="Exigences du RC, en JSON.")
    avis = TexteChiffre(blank=True, help_text="Aide au go/no-go, en JSON.")
    pieces_lues = models.TextField(blank=True)
    nb_caracteres = models.PositiveIntegerField(default=0)
    lancee_le = models.DateTimeField(null=True, blank=True)
    maj_le = models.DateTimeField(auto_now=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        verbose_name = "analyse du DCE"

    @staticmethod
    def _json(texte, vide):
        import json
        try:
            return json.loads(texte) if texte else vide
        except ValueError:
            return vide

    @property
    def fiche_data(self) -> dict:
        return self._json(self.fiche, {})

    @property
    def exigences_data(self) -> list:
        return self._json(self.exigences, [])

    @property
    def avis_data(self) -> dict:
        return self._json(self.avis, {})

    @property
    def finie(self) -> bool:
        return self.statut in (self.TERMINEE, self.ERREUR)

    @property
    def bloquee(self) -> bool:
        """Lecture interrompue (redémarrage du serveur) : plus de nouvelles depuis 15 minutes."""
        from django.utils import timezone
        return not self.finie and self.maj_le and (timezone.now() - self.maj_le).total_seconds() > 900


class Redaction(models.Model):
    """Travail de rédaction d'un dossier : grille de notation du RC, mail au client, rapports DC1 / DC2."""

    LIBRE, EN_COURS, ERREUR = "", "En cours", "Erreur"

    dossier = models.OneToOneField(Dossier, on_delete=models.CASCADE, related_name="redaction")
    grille = TexteChiffre(blank=True, help_text="Critères et sous-critères notés du RC, en JSON.")
    plan_statut = models.CharField(max_length=20, blank=True)
    plan_message = models.CharField(max_length=300, blank=True)
    mail_objet = TexteChiffre(blank=True)
    mail_corps = TexteChiffre(blank=True)
    mail_statut = models.CharField(max_length=20, blank=True)
    mail_message = models.CharField(max_length=300, blank=True)
    rapport_dc = TexteChiffre(blank=True, help_text="Ce qui a été rempli dans les DC1 / DC2, en JSON.")
    maj_le = models.DateTimeField(auto_now=True)

    @property
    def grille_data(self) -> dict:
        return AnalyseDCE._json(self.grille, {})

    @property
    def rapport_dc_data(self) -> dict:
        return AnalyseDCE._json(self.rapport_dc, {})


class PartieMemoire(models.Model):
    """Une partie du mémoire technique : un sous-critère noté du RC."""

    A_REDIGER, EN_COURS, A_RELIRE, VALIDEE, ERREUR = "À rédiger", "En rédaction", "À relire", "Validée", "Erreur"

    dossier = models.ForeignKey(Dossier, on_delete=models.CASCADE, related_name="memoire")
    ordre = models.PositiveSmallIntegerField(default=0)
    titre = models.CharField(max_length=300)
    critere = models.CharField("critère noté", max_length=300, blank=True)
    points = models.CharField(max_length=20, blank=True)
    attendus = models.TextField("ce que l'acheteur apprécie", blank=True)
    consigne = models.TextField("ta consigne pour l'IA", blank=True)
    texte = TexteChiffre(blank=True)
    sources = models.CharField(max_length=500, blank=True)
    alertes = models.TextField(blank=True, help_text="Chiffres du texte introuvables dans les documents, un par ligne.")
    statut = models.CharField(max_length=20, default=A_REDIGER)
    message = models.CharField(max_length=300, blank=True)
    maj_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["ordre", "pk"]

    def liste_alertes(self) -> list[str]:
        return [a for a in self.alertes.splitlines() if a.strip()]

    def nb_a_completer(self) -> int:
        import re
        return len(re.findall(r"\[À (?:COMPLÉTER|VALIDER)", self.texte or ""))
