from django.urls import path

from . import views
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
from .session_views import (
    connected_devices,
    disconnect_device,
    disconnect_other_devices,
)


app_name = "accounts"


urlpatterns = [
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
