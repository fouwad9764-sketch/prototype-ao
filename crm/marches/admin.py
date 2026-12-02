from django.contrib import admin

from .models import Avis, Dossier, Evenement, Exigence, Piece

admin.site.register([Avis, Dossier, Evenement, Exigence, Piece])
