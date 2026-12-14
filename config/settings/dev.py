from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent

ENV_FILE = BASE_DIR / ".env.dev"

if not ENV_FILE.is_file():
    raise ImproperlyConfigured(
        "The development environment file is missing."
    )

load_dotenv(ENV_FILE, override=True)

from .base import *

# Development-specific settings
DEBUG = True

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Development database safety
if DATABASES["default"]["NAME"] != "pigmentforge_dev":
    raise ImproperlyConfigured(
        "The development database must be pigmentforge_dev."
    )

if DATABASES["default"]["USER"] != "pigmentforge_dev":
    raise ImproperlyConfigured(
        "The development database user must be pigmentforge_dev."
    )

if DATABASES["default"]["HOST"] != "127.0.0.1":
    raise ImproperlyConfigured(
        "The development database must use the local PostgreSQL server."
    )

if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured(
        "The development database engine must be PostgreSQL."
    )

# Public application URL
PUBLIC_BASE_URL = "http://127.0.0.1:8000"

# Local development superuser exception
ALLOW_UNVERIFIED_DEV_SUPERUSER = True
