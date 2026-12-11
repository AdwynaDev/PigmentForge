import pytest
from django.db import connection


@pytest.mark.django_db
def test_database_isolation():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user, current_database();")
        result = cursor.fetchone()

    assert result == ("pigmentforge_test", "pigmentforge_test")
