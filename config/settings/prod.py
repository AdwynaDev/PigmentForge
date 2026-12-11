from django.core.exceptions import ImproperlyConfigured

from .base import *

# Production-specific settings
DEBUG = False
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True


# Production host safety
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        "Production requires explicit allowed hosts."
    )

# Production database safety
if DATABASES["default"]["NAME"] != "pigmentforge_prod":
    raise ImproperlyConfigured(
        "The production database must be pigmentforge_prod."
    )

if DATABASES["default"]["USER"] != "pigmentforge_prod":
    raise ImproperlyConfigured(
        "The production database user must be pigmentforge_prod."
    )

if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured(
        "The production database engine must be PostgreSQL."
    )

# Production secret key safety
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured(
        "The production secret key must contain at least 50 characters."
    )

# Production email configuration
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

EMAIL_HOST = get_required_env("EMAIL_HOST")
EMAIL_HOST_USER = get_required_env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = get_required_env("EMAIL_HOST_PASSWORD")
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_USE_SSL = False
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = get_required_env("DEFAULT_FROM_EMAIL")
SERVER_EMAIL = get_required_env("SERVER_EMAIL")
