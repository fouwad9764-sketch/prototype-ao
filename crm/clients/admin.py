from django.contrib import admin

from .models import Client, DocumentCoffre

admin.site.register([Client, DocumentCoffre])
