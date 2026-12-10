"""Réglages du CRM SOLA.

Tous les secrets viennent des variables d'environnement (jamais du code) :
- SECRET_KEY        : clé interne de Django (sessions, formulaires).
- CLE_CHIFFREMENT   : clé Fernet qui chiffre les champs sensibles en base.
- DATABASE_URL      : base PostgreSQL (Scalingo la fournit). Sans elle : fichier SQLite local (essais).
- S3_BUCKET, S3_ENDPOINT_URL, S3_REGION, S3_ACCESS_KEY, S3_SECRET_KEY :
                      stockage des fichiers (hébergé en France). Sans eux : dossier local `media/`.
- DEBUG=1           : mode développement (jamais en production).
"""

import hashlib
import os
import sys
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.getenv("DEBUG", "") == "1"
CLE_CHIFFREMENT = os.getenv("CLE_CHIFFREMENT", "")
ESSAIS = DEBUG or (len(sys.argv) > 1 and sys.argv[1] == "test")
if not CLE_CHIFFREMENT and ESSAIS:
    # Clé publique de développement et de tests : elle ne protège rien. En production, la vraie
    # clé vient de la variable CLE_CHIFFREMENT, sinon l'appli refuse d'écrire des données sensibles.
    CLE_CHIFFREMENT = "ZGV2LXNldWxlbWVudC1wYXMtZW4tcHJvZHVjdGlvbiE="

# SECRET_KEY : si elle n'est pas définie, on la dérive de CLE_CHIFFREMENT (une variable de moins à gérer).
SECRET_KEY = os.getenv("SECRET_KEY") or (
    hashlib.sha256(f"sola-crm|secret-key|{CLE_CHIFFREMENT}".encode()).hexdigest() if CLE_CHIFFREMENT else "")
if not SECRET_KEY:
    raise RuntimeError("La variable CLE_CHIFFREMENT (ou SECRET_KEY) doit être définie (voir LISEZMOI_CRM.md).")

ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,.osc-fr1.scalingo.io").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [f"https://{h.lstrip('.')}" if not h.startswith(".") else f"https://*{h}"
                        for h in ALLOWED_HOSTS if h not in ("localhost", "127.0.0.1")]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django_htmx",
    "noyau",
    "clients",
    "marches",
    "courrier",
    "rh",
    "facturation",
    "bibliotheque",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "noyau.middleware.ConnexionObligatoire",
    "noyau.middleware.DroitsParPole",
]

ROOT_URLCONF = "sola.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "noyau.contexte.espaces",
            ],
        },
    },
]

WSGI_APPLICATION = "sola.wsgi.application"

DATABASES = {
    "default": dj_database_url.config(
        env="DATABASE_URL",
        default=f"sqlite:///{BASE_DIR / 'crm_local.sqlite3'}",
        conn_max_age=600,
    )
}
if os.getenv("SCALINGO_POSTGRESQL_URL") and "DATABASE_URL" not in os.environ:
    DATABASES["default"] = dj_database_url.parse(os.environ["SCALINGO_POSTGRESQL_URL"], conn_max_age=600)

AUTH_USER_MODEL = "noyau.Utilisateur"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "connexion"
LOGIN_REDIRECT_URL = "tableau_de_bord"
LOGOUT_REDIRECT_URL = "connexion"

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Indian/Mayotte"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Taille maximale d'un fichier envoyé.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
TAILLE_MAX_FICHIER = 25 * 1024 * 1024

if os.getenv("S3_BUCKET"):
    STOCKAGE_FICHIERS = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": os.environ["S3_BUCKET"],
            "endpoint_url": os.getenv("S3_ENDPOINT_URL"),
            "region_name": os.getenv("S3_REGION", "fr-par"),
            "access_key": os.getenv("S3_ACCESS_KEY"),
            "secret_key": os.getenv("S3_SECRET_KEY"),
            "default_acl": "private",
            "querystring_auth": True,
            "querystring_expire": 300,
            "file_overwrite": False,
        },
    }
else:
    # Par défaut : fichiers dans la base PostgreSQL, chiffrés (gratuit, en France, sauvegardé avec la base).
    STOCKAGE_FICHIERS = {"BACKEND": "noyau.stockage.StockageBase"}

STORAGES = {
    "default": STOCKAGE_FICHIERS,
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
                    if not DEBUG else "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = os.getenv("SANS_HTTPS", "") != "1"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600
    SECURE_CONTENT_TYPE_NOSNIFF = True

CSRF_FAILURE_VIEW = "noyau.views.page_expiree"  # page en français au lieu de « CSRF échoué »
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 h : on reste connecté la journée.

DELAI_MIN_JOURS = 10
OBJECTIF_DOSSIERS_MOIS = 4
