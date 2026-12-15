import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import dotenv_values

BASE_DIR = Path(__file__).resolve().parent.parent.parent

ENV_FILE = BASE_DIR / ".env.test"

if not ENV_FILE.is_file():
    raise ImproperlyConfigured(
        "The test environment file is missing."
    )

env_values = dotenv_values(ENV_FILE, interpolate=False)

REQUIRED_ENV_VARS = (
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DB_ENGINE",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "DB_HOST",
    "DB_PORT",
)

for name in REQUIRED_ENV_VARS:
    value = env_values.get(name)

    if value is None or not value.strip():
        raise ImproperlyConfigured(
            f"{name} must be set in the test environment file."
        )

for name in REQUIRED_ENV_VARS:
    os.environ[name] = env_values[name]

from .base import *

# Test-specific settings
DEBUG = False

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Test database safety
if DATABASES["default"]["NAME"] != "pigmentforge_test":
    raise ImproperlyConfigured(
        "The test database must be pigmentforge_test."
    )

if DATABASES["default"]["USER"] != "pigmentforge_test":
    raise ImproperlyConfigured(
        "The test database user must be pigmentforge_test."
    )

if DATABASES["default"]["HOST"] != "127.0.0.1":
    raise ImproperlyConfigured(
        "The test database must use the local PostgreSQL server."
    )

if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured(
        "The test database engine must be PostgreSQL."
    )

# Explicit test database configuration
DATABASES["default"]["TEST"] = {
    "NAME": "pigmentforge_test",
}

# Public application URL
PUBLIC_BASE_URL = "https://pigmentforge.example"
