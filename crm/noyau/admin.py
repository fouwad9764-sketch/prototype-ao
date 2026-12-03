from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Pole, Utilisateur


@admin.register(Utilisateur)
class UtilisateurAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Pôles", {"fields": ("poles",)}),)


admin.site.register(Pole)
