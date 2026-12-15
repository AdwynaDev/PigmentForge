import pytest
from django.contrib.auth import authenticate, get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone


pytestmark = pytest.mark.django_db

User = get_user_model()

PASSWORD = "the forge awakens beneath distant stars"


@pytest.fixture
def user():
    return User.objects.create_user(
        username="LoginCustodes",
        email="login@example.com",
        password=PASSWORD,
        is_active=True,
        email_verified_at=timezone.now(),
        age_confirmed_at=timezone.now(),
    )


@pytest.fixture
def login_url():
    return reverse("accounts:login")


@pytest.fixture
def logout_url():
    return reverse("accounts:logout")


@pytest.fixture
def dashboard_url():
    return reverse("accounts:dashboard")


# TEST-340
def test_authentication_valid_credentials(user):
    result = authenticate(
        username=user.username,
        password=PASSWORD,
    )

    assert result == user


# TEST-341
@pytest.mark.parametrize(
    "username",
    [
        "logincustodes",
        "LOGINCUSTODES",
        "LoGiNcUsToDeS",
    ],
)
def test_authentication_case_insensitive(user, username):
    result = authenticate(
        username=username,
        password=PASSWORD,
    )

    assert result == user


# TEST-342
def test_authentication_wrong_password(user):
    result = authenticate(
        username=user.username,
        password="incorrect password",
    )

    assert result is None


# TEST-343
def test_authentication_unknown_user():
    result = authenticate(
        username="UnknownCustodes",
        password=PASSWORD,
    )

    assert result is None


# TEST-344
def test_authentication_inactive_user(user):
    user.is_active = False
    user.save(update_fields=["is_active"])

    result = authenticate(
        username=user.username,
        password=PASSWORD,
    )

    assert result is None


# TEST-345
def test_authentication_does_not_accept_email(user):
    result = authenticate(
        username=user.email,
        password=PASSWORD,
    )

    assert result is None


# TEST-346
def test_login_page_available(client, login_url):
    response = client.get(login_url)

    assert response.status_code == 200
    assert b"Sign in" in response.content


# TEST-347
def test_login_success(
    client,
    user,
    login_url,
    dashboard_url,
):
    response = client.post(
        login_url,
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 302
    assert response.url == dashboard_url

    assert client.session["_auth_user_id"] == str(user.pk)


# TEST-348
def test_login_creates_authenticated_session(
    client,
    user,
    login_url,
    dashboard_url,
):
    client.post(
        login_url,
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    response = client.get(dashboard_url)

    assert response.status_code == 200
    assert response.wsgi_request.user.is_authenticated
    assert response.wsgi_request.user == user


# TEST-349
def test_login_rotates_session_key(
    client,
    user,
    login_url,
):
    session = client.session
    session["temporary_value"] = "test"
    session.save()

    previous_key = session.session_key

    client.post(
        login_url,
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert client.session.session_key != previous_key


# TEST-350
def test_login_wrong_password(
    client,
    user,
    login_url,
):
    response = client.post(
        login_url,
        {
            "username": user.username,
            "password": "incorrect password",
        },
    )

    assert response.status_code == 200
    assert b"Invalid username or password." in response.content
    assert "_auth_user_id" not in client.session


# TEST-351
def test_login_errors_are_generic(
    client,
    user,
    login_url,
):
    wrong_password = client.post(
        login_url,
        {
            "username": user.username,
            "password": "incorrect password",
        },
    )

    unknown_user = client.post(
        login_url,
        {
            "username": "UnknownCustodes",
            "password": PASSWORD,
        },
    )

    user.is_active = False
    user.save(update_fields=["is_active"])

    inactive_user = client.post(
        login_url,
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert (
        wrong_password.context["form"].non_field_errors()
        == unknown_user.context["form"].non_field_errors()
        == inactive_user.context["form"].non_field_errors()
    )


# TEST-352
def test_dashboard_requires_authentication(
    client,
    login_url,
    dashboard_url,
):
    response = client.get(dashboard_url)

    assert response.status_code == 302
    assert response.url == login_url


# TEST-353
def test_dashboard_displays_username(
    client,
    user,
    dashboard_url,
):
    client.force_login(user)

    response = client.get(dashboard_url)

    assert response.status_code == 200
    assert user.username.encode() in response.content


# TEST-354
def test_authenticated_user_redirected_from_login(
    client,
    user,
    login_url,
    dashboard_url,
):
    client.force_login(user)

    response = client.get(login_url)

    assert response.status_code == 302
    assert response.url == dashboard_url


# TEST-355
def test_logout_destroys_session(
    client,
    user,
    logout_url,
    login_url,
):
    client.force_login(user)

    response = client.post(logout_url)

    assert response.status_code == 302
    assert response.url == login_url
    assert "_auth_user_id" not in client.session


# TEST-356
def test_logout_blocks_dashboard_access(
    client,
    user,
    logout_url,
    dashboard_url,
    login_url,
):
    client.force_login(user)
    client.post(logout_url)

    response = client.get(dashboard_url)

    assert response.status_code == 302
    assert response.url == login_url


# TEST-357
def test_logout_rejects_get(
    client,
    user,
    logout_url,
):
    client.force_login(user)

    response = client.get(logout_url)

    assert response.status_code == 405
    assert "_auth_user_id" in client.session


# TEST-358
def test_login_requires_csrf(user, login_url):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    response = protected_client.post(
        login_url,
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 403
    assert "_auth_user_id" not in protected_client.session


# TEST-359
def test_logout_requires_csrf(user, logout_url):
    protected_client = Client(
        enforce_csrf_checks=True
    )

    protected_client.force_login(user)

    response = protected_client.post(logout_url)

    assert response.status_code == 403
    assert "_auth_user_id" in protected_client.session


# TEST-360
def test_login_ignores_external_redirect(
    client,
    user,
    login_url,
    dashboard_url,
):
    response = client.post(
        login_url + "?next=https://untrusted.example",
        {
            "username": user.username,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 302
    assert response.url == dashboard_url


# TEST-361
def test_login_does_not_echo_password(
    client,
    user,
    login_url,
):
    password = "secret incorrect password"

    response = client.post(
        login_url,
        {
            "username": user.username,
            "password": password,
        },
    )

    assert password.encode() not in response.content


# TEST-362
def test_login_response_is_not_cached(
    client,
    login_url,
):
    response = client.get(login_url)

    assert "no-store" in response["Cache-Control"]


# TEST-363
def test_dashboard_response_is_not_cached(
    client,
    user,
    dashboard_url,
):
    client.force_login(user)

    response = client.get(dashboard_url)

    assert "no-store" in response["Cache-Control"]
