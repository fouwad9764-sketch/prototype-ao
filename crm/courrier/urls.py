from django.urls import path

from . import views

app_name = "courrier"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("relever/", views.relever_maintenant, name="relever"),
    path("<int:pk>/traiter/", views.traiter, name="traiter"),
    path("piece-jointe/<int:pk>/", views.piece_jointe, name="piece_jointe"),
]
