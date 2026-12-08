from django.urls import path

from . import views

app_name = "clients"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("nouveau/", views.formulaire, name="nouveau"),
    path("<int:pk>/", views.fiche, name="fiche"),
    path("<int:pk>/modifier/", views.formulaire, name="modifier"),
    path("<int:pk>/coffre/ajouter/", views.document_ajouter, name="document_ajouter"),
    path("<int:pk>/relance/", views.relance, name="relance"),
    path("document/<int:pk>/", views.document_telecharger, name="document"),
    path("document/<int:pk>/retirer/", views.document_retirer, name="document_retirer"),
]
