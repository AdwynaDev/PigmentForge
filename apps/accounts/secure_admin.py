from django.contrib.admin import AdminSite
from django.shortcuts import redirect
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from .reauthentication import has_valid_registered_session
from .two_factor_session import has_verified_two_factor_session


class PigmentForgeAdminSite(AdminSite):
    site_header = "PigmentForge Administration"
    site_title = "PigmentForge Admin"
    index_title = "Administration"

    def has_permission(self, request):
        return (
            super().has_permission(request)
            and request.user.email_verified_at is not None
            and has_valid_registered_session(request)
            and has_verified_two_factor_session(request)
        )

    @method_decorator(never_cache)
    def login(self, request, extra_context=None):
        if self.has_permission(request):
            return redirect("admin:index")

        if request.user.is_authenticated:
            return redirect("accounts:two_factor_settings")

        return redirect("accounts:login")

    @method_decorator(never_cache)
    def password_change(self, request, extra_context=None):
        return redirect("accounts:change_password")


secure_admin_site = PigmentForgeAdminSite(name="admin")
