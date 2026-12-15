import pytest
from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone


User = get_user_model()


# TEST-025
@pytest.mark.django_db
def test_database_isolation():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user, current_database();")
        result = cursor.fetchone()

    assert result == ("pigmentforge_test", "pigmentforge_test")


# TEST-047
@pytest.mark.django_db
def test_create_user():
    user = User.objects.create_user(
        username="AdwynaDev",
        email="adwyna@example.com",
        password="Test-password-2026!",
    )

    assert user.pk is not None
    assert user.username == "AdwynaDev"
    assert user.email == "adwyna@example.com"


# TEST-048
@pytest.mark.django_db
def test_user_inactive_by_default():
    user = User.objects.create_user(
        username="Custodes",
        email="custodes@example.com",
        password="Test-password-2026!",
    )

    assert user.is_active is False


# TEST-049
@pytest.mark.django_db
def test_email_normalization():
    user = User.objects.create_user(
        username="DjangoFett",
        email="  DjangoFett@EXAMPLE.COM  ",
        password="Test-password-2026!",
    )

    assert user.email == "djangofett@example.com"


# TEST-050
@pytest.mark.django_db
def test_password_is_hashed():
    password = "Test-password-2026!"

    user = User.objects.create_user(
        username="ForgeUser",
        email="forge@example.com",
        password=password,
    )

    assert user.password != password
    assert user.check_password(password)


# TEST-051
@pytest.mark.django_db
def test_incorrect_password():
    user = User.objects.create_user(
        username="Guardian",
        email="guardian@example.com",
        password="Test-password-2026!",
    )

    assert not user.check_password("incorrect-password")


# TEST-052
@pytest.mark.django_db
def test_create_superuser():
    user = User.objects.create_superuser(
        username="ForgeAdmin",
        email="admin@example.com",
        password="Test-password-2026!",
    )

    assert user.is_active is True
    assert user.is_staff is True
    assert user.is_superuser is True
    assert user.email_verified_at is None


# TEST-053
@pytest.mark.django_db
def test_reject_inactive_superuser():
    with pytest.raises(ValueError):
        User.objects.create_superuser(
            username="InactiveAdmin",
            email="inactive@example.com",
            password="Test-password-2026!",
            is_active=False,
        )


# TEST-054
@pytest.mark.django_db
def test_missing_email():
    with pytest.raises(ValueError):
        User.objects.create_user(
            username="MissingEmail",
            email="",
            password="Test-password-2026!",
        )


# TEST-055
@pytest.mark.django_db
def test_invalid_email():
    with pytest.raises(ValidationError):
        User.objects.create_user(
            username="InvalidEmail",
            email="invalid-email",
            password="Test-password-2026!",
        )


# TEST-056
@pytest.mark.django_db
def test_username_too_short():
    with pytest.raises(ValidationError):
        User.objects.create_user(
            username="AB",
            email="short@example.com",
            password="Test-password-2026!",
        )


# TEST-057
@pytest.mark.django_db
def test_username_invalid_characters():
    with pytest.raises(ValidationError):
        User.objects.create_user(
            username="Django Fett",
            email="invalid@example.com",
            password="Test-password-2026!",
        )


# TEST-058
@pytest.mark.django_db
def test_username_case_insensitive_uniqueness():
    User.objects.create_user(
        username="AdwynaDev",
        email="first@example.com",
        password="Test-password-2026!",
    )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(
                username="ADWYNADEV",
                email="second@example.com",
            )


# TEST-059
@pytest.mark.django_db
def test_email_uniqueness():
    User.objects.create_user(
        username="FirstUser",
        email="duplicate@example.com",
        password="Test-password-2026!",
    )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(
                username="SecondUser",
                email="duplicate@example.com",
            )


# TEST-060
@pytest.mark.django_db
def test_database_rejects_uppercase_email():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(
                username="UppercaseEmail",
                email="UPPERCASE@example.com",
            )


# TEST-061
@pytest.mark.django_db
def test_initial_tracking_dates():
    user = User.objects.create_user(
        username="NewCustodes",
        email="new@example.com",
        password="Test-password-2026!",
    )

    assert user.email_verified_at is None
    assert user.username_changed_at is None


# TEST-062
@pytest.mark.django_db
def test_username_minimum_length():
    user = User.objects.create_user(
        username="ABC",
        email="minimum@example.com",
        password="Test-password-2026!",
    )

    assert len(user.username) == 3


# TEST-063
@pytest.mark.django_db
def test_username_maximum_length():
    user = User.objects.create_user(
        username="A" * 30,
        email="maximum@example.com",
        password="Test-password-2026!",
    )

    assert len(user.username) == 30


# TEST-064
@pytest.mark.django_db
def test_username_exceeds_maximum_length():
    with pytest.raises(ValidationError):
        User.objects.create_user(
            username="A" * 31,
            email="toolong@example.com",
            password="Test-password-2026!",
        )


# TEST-065
@pytest.mark.django_db
def test_username_allowed_special_characters():
    user = User.objects.create_user(
        username="Custodes_40K-Forge",
        email="special@example.com",
        password="Test-password-2026!",
    )

    assert user.username == "Custodes_40K-Forge"


# TEST-066
@pytest.mark.django_db
def test_missing_username():
    with pytest.raises(ValueError):
        User.objects.create_user(
            username="",
            email="missing@example.com",
            password="Test-password-2026!",
        )


# TEST-067
@pytest.mark.django_db
def test_whitespace_only_email():
    with pytest.raises(ValueError):
        User.objects.create_user(
            username="WhitespaceEmail",
            email="   ",
            password="Test-password-2026!",
        )


# TEST-068
@pytest.mark.django_db
def test_database_rejects_empty_email():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(
                username="EmptyEmail",
                email="",
            )


# TEST-069
@pytest.mark.django_db
def test_database_rejects_invalid_username():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(
                username="Invalid Username",
                email="invalidsql@example.com",
            )


# TEST-070
@pytest.mark.django_db
def test_database_rejects_short_username():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(
                username="AB",
                email="shortsql@example.com",
            )


# TEST-071
@pytest.mark.django_db
def test_manager_rejects_duplicate_email_case():
    User.objects.create_user(
        username="FirstCustodes",
        email="duplicate@example.com",
        password="Test-password-2026!",
    )

    with pytest.raises(ValidationError):
        User.objects.create_user(
            username="SecondCustodes",
            email="DUPLICATE@EXAMPLE.COM",
            password="Test-password-2026!",
        )


# TEST-072
@pytest.mark.django_db
def test_inactive_user_cannot_authenticate():
    User.objects.create_user(
        username="InactiveCustodes",
        email="inactive@example.com",
        password="Test-password-2026!",
    )

    user = authenticate(
        username="InactiveCustodes",
        password="Test-password-2026!",
    )

    assert user is None


# TEST-073
@pytest.mark.django_db
def test_verified_active_superuser_can_authenticate():
    admin = User.objects.create_superuser(
        username="ActiveAdmin",
        email="activeadmin@example.com",
        password="Test-password-2026!",
        email_verified_at=timezone.now(),
    )

    user = authenticate(
        username="ActiveAdmin",
        password="Test-password-2026!",
    )

    assert user is not None
    assert user.pk == admin.pk
