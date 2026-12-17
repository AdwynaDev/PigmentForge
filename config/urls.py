from django.urls import include, path

from apps.accounts.secure_admin import secure_admin_site


urlpatterns = [
    path("admin/", secure_admin_site.urls),
    path("inventory/", include("apps.inventory.urls")),
    path("catalog/", include("apps.catalog.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("", include("apps.core.urls")),
]