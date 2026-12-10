import re
import zipfile
from datetime import date

from django.contrib import messages
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from bibliotheque.declencheurs import suite_apres_statut
from clients.models import Client

from datetime import timedelta

from django.utils import timezone

from . import dce, depot_dossier, redaction, regles, services, veille_import
from .forms import AvisForm, DossierForm, EvenementForm, ImportForm, JournalForm, PieceForm, StatutForm
from .models import Avis, Dossier, Exigence, LectureJournal, PartieMemoire, Piece, Redaction
from .veille import annoter


# ---------- Veille ----------
def a_traiter(avis):
    """Nouveaux et retenus, sans les nouveaux dont la date limite est déjà passée."""
    from django.db.models import Q
    return avis.filter(Q(statut=Avis.RETENU) | Q(statut=Avis.NOUVEAU) & (Q(date_limite__isnull=True) |
                                                                       Q(date_limite__gte=date.today())))


def veille(request):
    from .veille import DELAIS, appliquer, filtres_actifs, lire_filtres

    onglet = request.GET.get("filtre", "a_traiter")
    filtres = lire_filtres(request)
    tous = Avis.objects.all()
    onglets = {
        "a_traiter": a_traiter(tous),
        "jour": tous.filter(repere_le__date=date.today()),
        "retenus": tous.filter(statut=Avis.DOSSIER_CREE),
        "ecartes": tous.filter(statut=Avis.ECARTE),
    }
    if onglet not in onglets:
        onglet = "a_traiter"
    resultats = {k: appliquer(qs, filtres) for k, qs in onglets.items()}
    annotes = resultats[onglet]
    return render(request, "marches/veille.html", {
        "annotes": annotes, "filtre": onglet, "compteurs": {k: len(v) for k, v in resultats.items()},
        "masques": onglets[onglet].count() - len(annotes), "filtres": filtres, "filtres_actifs": filtres_actifs(filtres),
        "delais": DELAIS, "types": regles.TYPES_MARCHE, "sources": Avis.SOURCES,
        "secteurs": sorted(set(Client.objects.exclude(secteur="").values_list("secteur", flat=True)), key=str.lower),
        "journal_form": JournalForm(),
        "lectures": LectureJournal.objects.filter(cree_le__gte=timezone.now() - timedelta(days=3))[:5],
        "clients": Client.objects.all(), "vue": "veille"})


@require_POST
def veille_actualiser(request):
    bilan, erreurs = veille_import.actualiser_en_ligne()
    messages.success(request, f"BOAMP et TED consultés : {bilan}.")
    for e in erreurs:
        messages.error(request, e)
    return redirect("marches:veille")


@require_POST
def journal_envoyer(request):
    form = JournalForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        return redirect("marches:veille")
    f = form.cleaned_data["fichier"]
    lecture = LectureJournal(nom=f.name, par=request.user)
    lecture.fichier.save(f.name, f, save=False)
    lecture.save()
    veille_import.lancer_lecture(lecture)
    messages.success(request, "Journal reçu. La lecture se fait en arrière-plan : tu peux continuer à travailler.")
    return redirect("marches:veille")


def journal_etat(request, pk):
    lecture = get_object_or_404(LectureJournal, pk=pk)
    return render(request, "marches/_lecture.html", {"l": lecture})


@require_POST
def journal_relancer(request, pk):
    lecture = get_object_or_404(LectureJournal, pk=pk)
    lecture.statut, lecture.message, lecture.avancement = LectureJournal.EN_ATTENTE, "", ""
    lecture.save()
    veille_import.lancer_lecture(lecture)
    return redirect("marches:veille")


def avis_nouveau(request):
    form = AvisForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        avis = form.save()
        avis.rapprocher()
        messages.success(request, f"Avis ajouté. {avis.clients_rapproches.count()} client(s) rapproché(s).")
        return redirect("marches:veille")
    return render(request, "marches/formulaire.html", {
        "form": form, "titre": "Ajouter un avis à la main", "vue": "veille",
        "fil": [("Marchés publics", None), ("Veille", "marches:veille")]})


@require_POST
def avis_retenir(request, pk):
    avis = get_object_or_404(Avis, pk=pk)
    client = Client.objects.filter(pk=request.POST.get("client") or None).first()
    dossier = services.retenir_avis(avis, client=client, par=request.user)
    messages.success(request, "Dossier créé à partir de l'avis.")
    return redirect(dossier)


@require_POST
def avis_ecarter(request, pk):
    avis = get_object_or_404(Avis, pk=pk)
    avis.statut = Avis.NOUVEAU if avis.statut == Avis.ECARTE else Avis.ECARTE
    avis.save(update_fields=["statut"])
    if request.htmx:
        return render(request, "marches/_avis_ecarte.html", {"avis": avis})
    return redirect("marches:veille")


# ---------- Dossiers ----------
def dossiers(request):
    q = request.GET.get("q", "").strip()
    liste = Dossier.objects.filter(statut__in=regles.A_TRAVAILLER).select_related("client") \
        .prefetch_related("etapes", "pieces")
    if q:
        liste = liste.filter(Q(nom__icontains=q) | Q(client__nom__icontains=q) | Q(acheteur__icontains=q))
    return render(request, "marches/dossiers.html", {"dossiers": liste, "q": q, "vue": "dossiers"})


def dossier_nouveau(request):
    form = DossierForm(request.POST or None, initial={"client": request.GET.get("client")})
    if request.method == "POST" and form.is_valid():
        dossier = form.save(commit=False)
        dossier.cree_par = request.user
        dossier.save()
        return redirect(dossier)
    return render(request, "marches/formulaire.html", {
        "form": form, "titre": "Nouveau dossier", "vue": "dossiers",
        "fil": [("Marchés publics", None), ("Dossiers", "marches:dossiers")]})


def dossier(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client", "avis"), pk=pk)
    pastilles = d.pastilles()
    phase = request.GET.get("phase") or d.phase()
    if phase not in regles.PHASES:
        phase = d.phase()
    pieces = list(d.pieces.all())
    return render(request, "marches/dossier.html", {**contexte_analyse(request, d), **contexte_redaction(d),
        **(contexte_depot(d) if phase == "Déposer" else {}),
        "d": d, "pastilles": pastilles, "codes_faits": d.codes_faits(), "phase": phase, "phases": regles.PHASES,
        "phase_courante": d.phase(), "pastilles_phase": [p for p in pastilles if p.phase == phase],
        "phases_faites": {ph for ph in regles.PHASES if all(p.faite for p in pastilles if p.phase == ph)},
        "exigences": d.exigences.all(), "pieces": pieces,
        "statut_form": StatutForm(initial={"statut": d.statut, "date_depot": d.date_depot}),
        "piece_form": PieceForm(initial={"categorie": "DCE reçu" if phase == "Analyser" else "Pièces déposées"}),
        "vue": "dossiers" if d.a_travailler else "suivi"})


def contexte_analyse(request, d) -> dict:
    a = getattr(d, "analyse", None) if hasattr(d, "analyse") else None
    try:
        lots = max(1, int(request.GET.get("lots", 1)))
    except ValueError:
        lots = 1
    ctx = {"analyse": a, "nb_dce": d.pieces.filter(categorie="DCE reçu").count()}
    if a and a.statut == a.TERMINEE:
        ctx.update(fiche=a.fiche_data, avis=a.avis_data,
                   exigences_rc=dce.chez_le_client(a.exigences_data, d.client),
                   charge=dce.tableau_charge(d, a, lots))
    return ctx


@require_POST
def analyse_lancer(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    if not d.pieces.filter(categorie="DCE reçu").exists():
        messages.error(request, "Range d'abord les pièces du DCE dans le dossier.")
    else:
        dce.lancer(d, request.user)
        messages.success(request, "Lecture du DCE lancée en arrière-plan (2 à 5 minutes). Tu peux continuer à travailler.")
    return redirect(f"{d.get_absolute_url()}?phase=Analyser")


def analyse_etat(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    return render(request, "marches/_analyse.html", {"d": d, **contexte_analyse(request, d)})


@require_POST
def analyse_checklist(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    ajoutees, retirees = dce.mettre_dans_checklist(d)
    if ajoutees:
        messages.success(request, f"{ajoutees} exigence(s) du RC dans la check-list"
                                  + (f" (les {retirees} lignes générales sont remplacées)." if retirees else "."))
    else:
        messages.info(request, "La check-list contient déjà ces exigences.")
    return redirect(f"{d.get_absolute_url()}?phase=Déposer")


# ---------- Lot 3b : Rédiger ----------
def contexte_redaction(d) -> dict:
    r = getattr(d, "redaction", None) if hasattr(d, "redaction") else None
    parties = list(d.memoire.all())
    mail = None
    if r and r.mail_corps:
        dest = redaction.adresse_client(d.client)
        mail = {"objet": r.mail_objet, "corps": r.mail_corps, "destinataire": dest,
                "lien": redaction.lien_mailto(dest, r.mail_objet, r.mail_corps)}
    en_cours = bool(r and Redaction.EN_COURS in (r.plan_statut, r.mail_statut)) or any(
        p.statut == PartieMemoire.EN_COURS for p in parties)
    return {"redac": r, "parties": parties, "mail": mail, "redaction_en_cours": en_cours,
            "formulaires_dc": redaction.formulaires_du_dce(d), "rapport_dc": r.rapport_dc_data if r else {},
            "a_demander": redaction.elements_a_obtenir(d),
            "points_total": sum(float(p.points.replace(",", ".")) for p in parties
                                if p.points.replace(",", ".").replace(".", "", 1).isdigit()),
            "nb_validees": sum(1 for p in parties if p.statut == PartieMemoire.VALIDEE)}


def _vers_rediger(d, ancre=""):
    return redirect(f"{d.get_absolute_url()}?phase=Rédiger{'#' + ancre if ancre else ''}")


def redaction_etat(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    return render(request, "marches/_rediger.html", {"d": d, **contexte_redaction(d)})


@require_POST
def dc_remplir(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    pme = {"oui": True, "non": False}.get(request.POST.get("pme"))
    try:
        rapport = redaction.remplir_dc(d, lots=request.POST.get("lots", "unique"), lot_txt=request.POST.get("lot_txt", ""),
                                       pme=pme, assurance=bool(request.POST.get("assurance")), par=request.user)
        manque = sum(len(x["a_completer"]) + len(x["absent"]) for x in rapport.values())
        messages.success(request, f"{', '.join(x['nom'] for x in rapport.values())} rempli(s) et rangé(s) dans "
                                  f"« Pièces déposées »" + (f" · {manque} point(s) à compléter à la main." if manque else "."))
    except ValueError as exc:
        messages.error(request, str(exc))
    return _vers_rediger(d, "dc")


@require_POST
def mail_preparer(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    redaction.lancer_mail(d, request.user)
    return _vers_rediger(d, "mail")


@require_POST
def mail_enregistrer(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    r = redaction.redaction(d)
    r.mail_objet = request.POST.get("objet", "").strip()[:300]
    r.mail_corps = request.POST.get("corps", "").strip()
    r.save()
    messages.success(request, "Brouillon enregistré. « Ouvrir dans Mail » prend la version enregistrée.")
    return _vers_rediger(d, "mail")


@require_POST
def plan_construire(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    if not d.pieces.filter(categorie="DCE reçu").exists():
        messages.error(request, "Range d'abord le RC dans le dossier (étape Analyser).")
    else:
        redaction.lancer_plan(d)
    return _vers_rediger(d, "memoire")


@require_POST
def partie_ajouter(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    titre = request.POST.get("titre", "").strip()
    if titre:
        PartieMemoire.objects.create(dossier=d, titre=titre[:300], ordre=d.memoire.count(),
                                     points=request.POST.get("points", "").strip()[:20])
    return _vers_rediger(d, "memoire")


@require_POST
def partie_action(request, pk):
    p = get_object_or_404(PartieMemoire.objects.select_related("dossier", "dossier__client"), pk=pk)
    action = request.POST.get("action")
    if action == "rediger":
        p.consigne = request.POST.get("consigne", p.consigne).strip()
        p.save(update_fields=["consigne"])
        redaction.lancer_partie(p)
    elif action == "enregistrer":
        p.texte = request.POST.get("texte", "").strip()
        p.consigne = request.POST.get("consigne", p.consigne).strip()
        redaction.verifier_texte(p)
        p.statut = PartieMemoire.A_RELIRE if p.texte else PartieMemoire.A_REDIGER
        p.save()
        messages.success(request, f"« {p.titre} » enregistrée.")
    elif action == "valider" and p.texte:
        p.statut = PartieMemoire.A_RELIRE if p.statut == PartieMemoire.VALIDEE else PartieMemoire.VALIDEE
        p.save(update_fields=["statut", "maj_le"])
    elif action == "supprimer":
        p.delete()
    return _vers_rediger(p.dossier, f"partie-{pk}" if action != "supprimer" else "memoire")


def memoire_exporter(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    if not d.memoire.exists():
        raise Http404
    from django.http import HttpResponse
    nom = "Memoire_technique_" + re.sub(r"[^\w]+", "_", d.client.nom if d.client else d.nom).strip("_")[:40] + ".docx"
    reponse = HttpResponse(redaction.exporter_memoire(d),
                           content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    reponse["Content-Disposition"] = f'attachment; filename="{nom}"'
    return reponse


# ---------- Lot 3c : Déposer ----------
def contexte_depot(d) -> dict:
    pieces, alertes = depot_dossier.preparer(d)
    controles = depot_dossier.controles(d)
    return {"controles": controles, "pieces_depot": pieces, "alertes_depot": alertes,
            "nb_bloquants": sum(1 for c in controles if c.niveau == depot_dossier.BLOQUANT)}


@require_POST
def depot_zip(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    cles = set(request.POST.getlist("piece"))
    if not cles:
        messages.error(request, "Coche au moins une pièce à mettre dans le ZIP.")
        return redirect(f"{d.get_absolute_url()}?phase=Déposer#depot")
    pieces, _ = depot_dossier.preparer(d, cles)
    from django.http import HttpResponse
    nom = "Depot_" + re.sub(r"[^A-Za-z0-9]+", "_", dce._bas(d.client.nom if d.client else d.nom)).strip("_")[:30] + ".zip"
    reponse = HttpResponse(depot_dossier.archive(pieces), content_type="application/zip")
    reponse["Content-Disposition"] = f'attachment; filename="{nom}"'
    return reponse


def dossier_modifier(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    form = DossierForm(request.POST or None, instance=d)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dossier enregistré.")
        return redirect(d)
    return render(request, "marches/formulaire.html", {
        "form": form, "titre": f"Modifier « {d.nom} »", "vue": "dossiers",
        "fil": [("Marchés publics", None), ("Dossiers", "marches:dossiers"), (d.nom, d.get_absolute_url())]})


@require_POST
def dossier_statut(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    form = StatutForm(request.POST)
    if form.is_valid():
        ancien = d.statut
        services.changer_statut(d, form.cleaned_data["statut"], request.user,
                                date_depot=form.cleaned_data["date_depot"])
        messages.success(request, f"Statut : {d.statut}.")
        if suite := suite_apres_statut(d, ancien):  # Bibliothèque : garder le mémoire, noter la leçon
            return redirect(suite)
        if not d.a_travailler:
            return redirect("marches:suivi_dossier", pk=d.pk)
    return redirect(d)


@require_POST
def dossier_etape(request, pk, code):
    d = get_object_or_404(Dossier, pk=pk)
    ancien = d.statut
    services.basculer_etape(d, code, request.user)
    if bibliotheque_suite := suite_apres_statut(d, ancien):
        return redirect(bibliotheque_suite)
    suite = request.POST.get("suite", "")
    if suite and url_has_allowed_host_and_scheme(suite, allowed_hosts={request.get_host()}):
        return redirect(suite)
    return redirect(d)


@require_POST
def dossier_piece(request, pk):
    d = get_object_or_404(Dossier, pk=pk)
    form = PieceForm(request.POST, request.FILES)
    if form.is_valid():
        f = form.cleaned_data["fichier"]
        services.ranger_piece(d, form.cleaned_data["categorie"], f.name, f, request.user)
        messages.success(request, f"« {f.name} » rangé dans {form.cleaned_data['categorie']}.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    suite = request.POST.get("suite", "")
    if suite and url_has_allowed_host_and_scheme(suite, allowed_hosts={request.get_host()}):
        return redirect(suite)
    return redirect(d)


def piece_telecharger(request, pk):
    piece = get_object_or_404(Piece, pk=pk)
    try:
        return FileResponse(piece.fichier.open("rb"), as_attachment=False, filename=piece.nom)
    except FileNotFoundError as exc:
        raise Http404("Fichier introuvable") from exc


@require_POST
def exigence_basculer(request, pk):
    e = get_object_or_404(Exigence, pk=pk)
    e.couverte = not e.couverte
    e.save(update_fields=["couverte"])
    if request.htmx:
        return render(request, "marches/_exigence.html", {"e": e})
    return redirect(e.dossier)


# ---------- Suivi ----------
def suivi(request):
    filtre = request.GET.get("statut", "")
    liste = Dossier.objects.select_related("client").prefetch_related("etapes", "pieces")
    if filtre:
        liste = liste.filter(statut=filtre)
    # En cours d'abord (date limite la plus proche), puis déposés, puis terminés (les plus récents d'abord)
    rang = {s: i for i, s in enumerate(["En analyse", "Go", "En préparation", "Déposé", "Gagné", "Perdu",
                                        "No-go", "Abandonné"])}
    liste = sorted(liste, key=lambda d: (0 if d.a_travailler else 1 if d.statut == "Déposé" else 2,
                                         (d.date_limite or date.max).toordinal() if d.a_travailler
                                         else -(d.date_depot or date.min).toordinal(), rang.get(d.statut, 9)))
    lignes = [(d, d.etapes_suivi()) for d in liste]
    return render(request, "marches/suivi.html", {
        "lignes": lignes, "filtre": filtre, "statuts": [s for s, _ in Dossier.STATUTS], "vue": "suivi"})


def suivi_dossier(request, pk):
    d = get_object_or_404(Dossier.objects.select_related("client"), pk=pk)
    form = EvenementForm(request.POST or None, initial={"date": date.today()})
    if request.method == "POST" and form.is_valid():
        ev = form.save(commit=False)
        ev.dossier, ev.par = d, request.user
        ev.save()
        messages.success(request, "Ajouté au journal.")
        return redirect("marches:suivi_dossier", pk=d.pk)
    pieces = {c: [] for c in regles.CATEGORIES_PIECES}
    for p in d.pieces.all():
        pieces.setdefault(p.categorie, []).append(p)
    return render(request, "marches/suivi_dossier.html", {
        "d": d, "etapes": d.etapes_suivi(), "form": form, "journal": d.journal.select_related("par"),
        "pieces": pieces, "piece_form": PieceForm(),
        "statut_form": StatutForm(initial={"statut": d.statut, "date_depot": d.date_depot}), "vue": "suivi"})


def suivi_import(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        try:
            d = services.importer_dossier_depose(
                nom=c["nom"], client=c["client"], statut=c["statut"], date_depot=c["date_depot"],
                acheteur=c["acheteur"], date_limite=c["date_limite"], archive=c["archive"], par=request.user)
        except (zipfile.BadZipFile, ValueError) as exc:  # ZIP abîmé : on l'explique au lieu d'une page d'erreur
            messages.error(request, f"Import impossible : le fichier ZIP n'a pas pu être lu ({exc}).")
        else:
            messages.success(request, f"Dossier importé avec {d.pieces.count()} pièce(s).")
            return redirect("marches:suivi_dossier", pk=d.pk)
    return render(request, "marches/formulaire.html", {
        "form": form, "titre": "Importer un dossier déjà déposé", "vue": "suivi", "fichiers": True,
        "aide": "Pour un dossier préparé hors de l'appli. Range les fichiers du ZIP dans des dossiers "
                "« DCE », « Preuves de dépôt », « Courriers » : le reste va dans « Pièces déposées ». "
                "Les attestations (Kbis, URSSAF…) mettent aussi à jour le coffre du client.",
        "fil": [("Marchés publics", None), ("Suivi", "marches:suivi")]})


def compte_rendu(request):
    clients = Client.objects.filter(dossiers__isnull=False).distinct()
    client = Client.objects.filter(pk=request.GET.get("client") or None).first()
    texte = ""
    if client:
        lignes = []
        for d in client.dossiers.exclude(statut__in=["No-go", "Abandonné"]).order_by("-date_depot", "date_limite"):
            detail = d.statut
            if d.date_depot:
                detail += f", déposé le {d.date_depot:%d/%m/%Y}"
            elif d.date_limite:
                detail += f", date limite le {d.date_limite:%d/%m/%Y}"
            if d.prochaine_action:
                detail += f". Prochaine étape : {d.prochaine_action}"
            lignes.append(f"- {d.nom}{f' ({d.acheteur})' if d.acheteur else ''} : {detail}.")
        texte = (f"Bonjour,\n\nVoici le point sur vos réponses aux marchés publics :\n\n"
                 + ("\n".join(lignes) or "[À COMPLÉTER]")
                 + f"\n\n[À COMPLÉTER : commentaires]\n\nBien cordialement,\n\n{request.user}\nSOLA CONSEILS")
    return render(request, "marches/compte_rendu.html", {
        "clients": clients, "client": client, "texte": texte, "vue": "suivi"})
