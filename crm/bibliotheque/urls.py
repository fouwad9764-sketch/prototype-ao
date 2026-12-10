from django.urls import path

from . import views

app_name = "bibliotheque"

# Les adresses précises d'abord : sinon « <sorte>/<pk>/ » les capterait (ex. « garder/3/ »).
urlpatterns = [
    path("", views.liste, name="liste"),
    path("reponse/<int:pk>/copiee/", views.copiee, name="copiee"),
    path("garder/<int:pk>/", views.garder, name="garder"),
    path("suggestions/dossier/<int:pk>/", views.suggestions_dossier, name="suggestions_dossier"),
    path("suggestions/avis/<int:pk>/", views.suggestions_avis, name="suggestions_avis"),
    path("<str:sorte>/nouvelle/", views.nouvelle, name="nouvelle"),
    path("<str:sorte>/<int:pk>/", views.fiche, name="fiche"),
    path("<str:sorte>/<int:pk>/modifier/", views.modifier, name="modifier"),
    path("<str:sorte>/<int:pk>/supprimer/", views.supprimer, name="supprimer"),
]
