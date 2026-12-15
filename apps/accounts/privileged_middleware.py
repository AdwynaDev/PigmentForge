from django.shortcuts import redirect
from django.urls import Resolver404, resolve

from .session_policy import is_privileged_user
from .two_factor_session import (
    get_enabled_configuration,
    has_verified_two_factor_session,
)


ENROLLMENT_ROUTES = frozenset({
    "accounts:two_factor_settings",
    "accounts:two_factor_manage_verify",
    "accounts:two_factor_manage_cancel",
    "accounts:logout",
})


class PrivilegedTwoFactorMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user

        if not user.is_authenticated:
            return self.get_response(request)

        if not is_privileged_user(user):
            return self.get_response(request)

        if (
            user.email_verified_at is not None
            and get_enabled_configuration(user) is not None
            and has_verified_two_factor_session(request)
        ):
            return self.get_response(request)

        try:
            route = resolve(request.path_info).view_name

        except Resolver404:
            route = None

        if route in ENROLLMENT_ROUTES:
            return self.get_response(request)

        return redirect("accounts:two_factor_settings")
