from django.urls import path

from . import views

app_name = "bibliotheque"

urlpatterns = [
    path("", views.liste, name="liste"),
    path("<str:sorte>/nouvelle/", views.nouvelle, name="nouvelle"),
    path("<str:sorte>/<int:pk>/", views.fiche, name="fiche"),
    path("<str:sorte>/<int:pk>/modifier/", views.modifier, name="modifier"),
    path("<str:sorte>/<int:pk>/supprimer/", views.supprimer, name="supprimer"),
    path("reponse/<int:pk>/copiee/", views.copiee, name="copiee"),
    path("suggestions/dossier/<int:pk>/", views.suggestions_dossier, name="suggestions_dossier"),
    path("suggestions/avis/<int:pk>/", views.suggestions_avis, name="suggestions_avis"),
]
