from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from noyau import views as noyau

urlpatterns = [
    path("", noyau.tableau_de_bord, name="tableau_de_bord"),
    path("sante/", noyau.sante, name="sante"),
    path("page-expiree/", noyau.page_expiree, name="page_expiree"),
    path("connexion/", auth_views.LoginView.as_view(template_name="noyau/connexion.html",
                                                   redirect_authenticated_user=True), name="connexion"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="deconnexion"),
    path("fichiers/<path:nom>", noyau.fichier, name="fichier"),
    path("reglages/", noyau.reglages, name="reglages"),
    path("reglages/comptes/nouveau/", noyau.compte_nouveau, name="compte_nouveau"),
    path("reglages/comptes/<int:pk>/mot-de-passe/", noyau.compte_mot_de_passe, name="compte_mot_de_passe"),
    path("reglages/comptes/<int:pk>/activer/", noyau.compte_activer, name="compte_activer"),
    path("reglages/comptes/<int:pk>/droits/", noyau.compte_droits, name="compte_droits"),
    path("mot-de-passe-provisoire/", noyau.mdp_provisoire, name="mdp_provisoire"),
    path("idees-et-soucis/", noyau.retours, name="retours"),
    path("idees-et-soucis/nouveau/", noyau.retour_nouveau, name="retour_nouveau"),
    path("idees-et-soucis/<int:pk>/traite/", noyau.retour_traite, name="retour_traite"),
    path("reprise/", noyau.reprise, name="reprise"),
    path("reprise/lancer/", noyau.reprise_lancer, name="reprise_lancer"),
    path("clients/", include("clients.urls")),
    path("marches-publics/", include("marches.urls")),
    path("courrier/", include("courrier.urls")),
    path("rh/", include("rh.urls")),
    path("facturation/", include("facturation.urls")),
    path("bibliotheque/", include("bibliotheque.urls")),
    path("administration/", admin.site.urls),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
