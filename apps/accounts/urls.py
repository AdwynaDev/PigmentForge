from django.urls import path

from . import activation_resend_views, activation_views, views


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
        activation_resend_views.resend_activation,
        name="resend_activation",
    ),
    path(
        "activate/resend/complete/",
        activation_resend_views.resend_activation_complete,
        name="resend_activation_complete",
    ),
    path(
        "activate/<str:token>/",
        activation_views.activate,
        name="activate",
    ),
]
