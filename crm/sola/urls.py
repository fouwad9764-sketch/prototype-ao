from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from noyau import views as noyau

urlpatterns = [
    path("", noyau.tableau_de_bord, name="tableau_de_bord"),
    path("sante/", noyau.sante, name="sante"),
    path("connexion/", auth_views.LoginView.as_view(template_name="noyau/connexion.html",
                                                   redirect_authenticated_user=True), name="connexion"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="deconnexion"),
    path("fichiers/<path:nom>", noyau.fichier, name="fichier"),
    path("reprise/", noyau.reprise, name="reprise"),
    path("reprise/lancer/", noyau.reprise_lancer, name="reprise_lancer"),
    path("clients/", include("clients.urls")),
    path("marches-publics/", include("marches.urls")),
    path("administration/", admin.site.urls),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
