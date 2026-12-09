from django.urls import path

from . import views

app_name = "facturation"
urlpatterns = [
    path("", views.a_facturer, name="a_facturer"),
    path("preparer/", views.preparer, name="preparer"),
    path("factures/nouvelle/", views.facture_nouvelle, name="facture_nouvelle"),
    path("factures/<int:pk>/", views.facture, name="facture"),
    path("factures/<int:pk>/ligne/", views.ligne_ajouter, name="ligne_ajouter"),
    path("factures/<int:pk>/note/", views.note, name="note"),
    path("factures/<int:pk>/valider/", views.valider, name="valider"),
    path("factures/<int:pk>/supprimer/", views.supprimer, name="supprimer"),
    path("factures/<int:pk>/avoir/", views.avoir, name="avoir"),
    path("factures/<int:pk>/pdf/", views.pdf, name="pdf"),
    path("factures/<int:pk>/envoyee/", views.envoyee, name="envoyee"),
    path("factures/<int:pk>/payee/", views.payee, name="payee"),
    path("factures/<int:pk>/relance/", views.relance, name="relance"),
    path("factures/<int:pk>/relance/faite/", views.relance_faite, name="relance_faite"),
    path("lignes/<int:pk>/", views.ligne_modifier, name="ligne_modifier"),
    path("paiements/", views.paiements, name="paiements"),
    path("paiements/releve/", views.releve, name="releve"),
    path("clients/<int:pk>/", views.client, name="client"),
    path("reglages/", views.reglages, name="reglages"),
    path("export/", views.export, name="export"),
]
