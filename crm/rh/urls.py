from django.urls import path

from . import views

app_name = "rh"
urlpatterns = [
    path("", views.paie, name="paie"),
    path("mois/<int:pk>/cocher/<str:etape>/", views.cocher, name="cocher"),
    path("mois/<int:pk>/relance/", views.relance, name="relance"),
    path("mois/<int:pk>/relance/notee/", views.relance_notee, name="relance_notee"),
    path("clients/", views.clients, name="clients"),
    path("clients/nouveau/", views.client_nouveau, name="client_nouveau"),
    path("clients/<int:pk>/", views.fiche, name="fiche"),
    path("clients/<int:pk>/prestation/", views.prestation_ajouter, name="prestation_ajouter"),
    path("clients/<int:pk>/urssaf/", views.urssaf_ajouter, name="urssaf_ajouter"),
    path("clients/<int:pk>/urssaf/lire/", views.urssaf_lire, name="urssaf_lire"),
    path("clients/<int:client_pk>/salaries/nouveau/", views.salarie, name="salarie_ajouter"),
    path("salaries/<int:pk>/", views.salarie, name="salarie_modifier"),
    path("prestations/<int:pk>/", views.prestation_modifier, name="prestation_modifier"),
    path("prestations/<int:pk>/observations/", views.observations, name="observations"),
    path("urssaf/<int:pk>/", views.urssaf_modifier, name="urssaf_modifier"),
    path("urssaf/<int:pk>/fichier/", views.urssaf_fichier, name="urssaf_fichier"),
    path("dates-limites/", views.calendrier, name="calendrier"),
    path("importer/", views.importer, name="importer"),
]
