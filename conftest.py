from unittest.mock import patch

import pytest
from django.conf import settings


def pytest_configure(config):
    if settings.SETTINGS_MODULE != "config.settings.test":
        raise pytest.UsageError(
            "PigmentForge tests must use config.settings.test."
        )

    database = settings.DATABASES["default"]

    if (
        database["NAME"] != "pigmentforge_test"
        or database["USER"] != "pigmentforge_test"
        or database["HOST"] != "127.0.0.1"
        or database["ENGINE"] != "django.db.backends.postgresql"
        or database.get("TEST", {}).get("NAME") != "pigmentforge_test"
    ):
        raise pytest.UsageError(
            "PigmentForge tests require the isolated test database."
        )


@pytest.fixture(autouse=True)
def block_password_security_network():
    with patch(
        "apps.accounts.password_security.urlopen",
        side_effect=AssertionError(
            "Unexpected password security network request."
        ),
    ):
        yield
