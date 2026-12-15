"""
PigmentForge - Shared Django settings.

Django 5.2 LTS.

Documentation:
https://docs.djangoproject.com/en/5.2/topics/settings/
https://docs.djangoproject.com/en/5.2/ref/settings/
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


# Project paths

BASE_DIR = Path(__file__).resolve().parent.parent.parent


# Security configuration

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")

if not SECRET_KEY:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set.")

DEBUG = False

ALLOWED_HOSTS = []

for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(","):
    host = host.strip()

    if host:
        ALLOWED_HOSTS.append(host)


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # PigmentForge applications
    'apps.accounts.apps.AccountsConfig',
    'apps.core.apps.CoreConfig',
    'apps.catalog.apps.CatalogConfig',
    'apps.inventory.apps.InventoryConfig',
    'apps.recipes.apps.RecipesConfig',
    'apps.palettes.apps.PalettesConfig',
    'apps.collaboration.apps.CollaborationConfig',
    'apps.shopping.apps.ShoppingConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.accounts.session_middleware.SessionSecurityMiddleware',
    'apps.accounts.privileged_middleware.PrivilegedTwoFactorMiddleware',
    'apps.accounts.preference_middleware.PreferenceMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.accounts.context_processors.notification_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Environment variable validation

def get_required_env(name):
    value = os.getenv(name)

    if value is None or not value.strip():
        raise ImproperlyConfigured(
            f"{name} must be set and must not be empty."
        )

    return value


def get_database_port():
    value = get_required_env("DB_PORT")

    try:
        port = int(value)
    except ValueError:
        raise ImproperlyConfigured(
            "DB_PORT must be an integer."
        ) from None

    if not 1 <= port <= 65535:
        raise ImproperlyConfigured(
            "DB_PORT must be between 1 and 65535."
        )

    return port


# Database configuration

DATABASES = {
    "default": {
        "ENGINE": get_required_env("DB_ENGINE"),
        "NAME": get_required_env("DB_NAME"),
        "USER": get_required_env("DB_USER"),
        "PASSWORD": get_required_env("DB_PASSWORD"),
        "HOST": get_required_env("DB_HOST"),
        "PORT": get_database_port(),
    }
}


# Cache configuration

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "pigmentforge-local-cache",
        "TIMEOUT": 300,
        "OPTIONS": {
            "MAX_ENTRIES": 128,
            "CULL_FREQUENCY": 3,
        },
    }
}


# Password hashing

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]


# Password policy

PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 128

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
        "OPTIONS": {
            "min_length": PASSWORD_MIN_LENGTH,
        },
    },
    {
        "NAME": (
            "apps.accounts.validators."
            "MaximumLengthValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "apps.accounts.validators."
            "CompromisedPasswordValidator"
        ),
    },
]


# Internationalization

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files

STATIC_URL = 'static/'

STATICFILES_DIRS = [
    BASE_DIR / 'static',
]


# Default primary key field type

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# Custom user model

AUTH_USER_MODEL = 'accounts.User'

# Authentication backend
AUTHENTICATION_BACKENDS = [
    "apps.accounts.backends.CaseInsensitiveModelBackend",
]

# Development-only authentication exception
ALLOW_UNVERIFIED_DEV_SUPERUSER = False

# Password reset security
PASSWORD_RESET_TIMEOUT = 30 * 60
