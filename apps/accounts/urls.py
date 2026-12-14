from django.urls import path

from . import views
from .account_views import account_overview
from .activation_views import activate
from .activation_resend_views import (
    resend_activation,
    resend_activation_complete,
)
from .login_views import (
    dashboard,
    sign_in,
    sign_out,
)
from .password_change_views import (
    change_password,
    password_change_complete,
)
from .password_reset_views import (
    password_reset_request,
    password_reset_sent,
    password_reset_confirm,
    password_reset_complete,
)
from .security_views import security_settings
from .session_views import (
    connected_devices,
    disconnect_device,
    disconnect_other_devices,
)


from .username_change_views import change_username

from .email_change_views import (
    change_email,
    email_change_sent,
    email_change_confirm,
    email_change_complete,
)

app_name = "accounts"


urlpatterns = [
    path(
        "profile/email/",
        change_email,
        name="change_email",
    ),
    path(
        "profile/email/sent/",
        email_change_sent,
        name="email_change_sent",
    ),
    path(
        "profile/email/complete/",
        email_change_complete,
        name="email_change_complete",
    ),
    path(
        "profile/email/confirm/<str:token>/",
        email_change_confirm,
        name="email_change_confirm",
    ),
    path(
        "profile/username/",
        change_username,
        name="change_username",
    ),
    path(
        "register/",
        views.register,
        name="register",
    ),
    path(
        "register/complete/",
        views.registration_complete,
        name="registration_complete",
    ),
    path(
        "activate/resend/",
        resend_activation,
        name="resend_activation",
    ),
    path(
        "activate/resend/complete/",
        resend_activation_complete,
        name="resend_activation_complete",
    ),
    path(
        "activate/<str:token>/",
        activate,
        name="activate",
    ),
    path(
        "login/",
        sign_in,
        name="login",
    ),
    path(
        "logout/",
        sign_out,
        name="logout",
    ),
    path(
        "dashboard/",
        dashboard,
        name="dashboard",
    ),
    path(
        "profile/",
        account_overview,
        name="account_overview",
    ),
    path(
        "security/",
        security_settings,
        name="security_settings",
    ),
    path(
        "security/password/",
        change_password,
        name="change_password",
    ),
    path(
        "security/password/complete/",
        password_change_complete,
        name="password_change_complete",
    ),
    path(
        "password/reset/",
        password_reset_request,
        name="password_reset",
    ),
    path(
        "password/reset/sent/",
        password_reset_sent,
        name="password_reset_sent",
    ),
    path(
        "password/reset/complete/",
        password_reset_complete,
        name="password_reset_complete",
    ),
    path(
        "password/reset/<str:uidb64>/<str:token>/",
        password_reset_confirm,
        name="password_reset_confirm",
    ),
    path(
        "security/devices/",
        connected_devices,
        name="connected_devices",
    ),
    path(
        "security/devices/disconnect-others/",
        disconnect_other_devices,
        name="disconnect_other_devices",
    ),
    path(
        "security/devices/<int:session_id>/disconnect/",
        disconnect_device,
        name="disconnect_device",
    ),
]
