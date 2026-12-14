from django.urls import path

from . import activation_views, views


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
        "activate/<str:token>/",
        activation_views.activate,
        name="activate",
    ),
]
