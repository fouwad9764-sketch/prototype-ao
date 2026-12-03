from django.urls import path

from . import views

app_name = "marches"
urlpatterns = [
    path("", views.veille, name="veille"),
    path("veille/", views.veille, name="veille_liste"),
    path("veille/ajouter/", views.avis_nouveau, name="avis_nouveau"),
    path("veille/actualiser/", views.veille_actualiser, name="veille_actualiser"),
    path("veille/journal/", views.journal_envoyer, name="journal_envoyer"),
    path("veille/journal/<int:pk>/", views.journal_etat, name="journal_etat"),
    path("veille/journal/<int:pk>/relancer/", views.journal_relancer, name="journal_relancer"),
    path("avis/<int:pk>/retenir/", views.avis_retenir, name="avis_retenir"),
    path("avis/<int:pk>/ecarter/", views.avis_ecarter, name="avis_ecarter"),
    path("dossiers/", views.dossiers, name="dossiers"),
    path("dossiers/nouveau/", views.dossier_nouveau, name="dossier_nouveau"),
    path("dossiers/<int:pk>/", views.dossier, name="dossier"),
    path("dossiers/<int:pk>/modifier/", views.dossier_modifier, name="dossier_modifier"),
    path("dossiers/<int:pk>/statut/", views.dossier_statut, name="dossier_statut"),
    path("dossiers/<int:pk>/etape/<str:code>/", views.dossier_etape, name="dossier_etape"),
    path("dossiers/<int:pk>/piece/", views.dossier_piece, name="dossier_piece"),
    path("dossiers/<int:pk>/analyse/lancer/", views.analyse_lancer, name="analyse_lancer"),
    path("dossiers/<int:pk>/analyse/", views.analyse_etat, name="analyse_etat"),
    path("dossiers/<int:pk>/analyse/check-list/", views.analyse_checklist, name="analyse_checklist"),
    path("piece/<int:pk>/", views.piece_telecharger, name="piece"),
    path("exigence/<int:pk>/", views.exigence_basculer, name="exigence"),
    path("suivi/", views.suivi, name="suivi"),
    path("suivi/importer/", views.suivi_import, name="suivi_import"),
    path("suivi/compte-rendu/", views.compte_rendu, name="compte_rendu"),
    path("suivi/<int:pk>/", views.suivi_dossier, name="suivi_dossier"),
]
