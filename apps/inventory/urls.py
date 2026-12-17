from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.index, name="index"),
    path("all/", views.inventory_list, name="list"),
    path("history/", views.history, name="history"),
    path("new/", views.inventory_form, name="create"),
    path("<uuid:pk>/edit/", views.inventory_form, name="edit"),
    path("<uuid:pk>/activate/", views.activate, name="activate"),
    path("<uuid:pk>/archive/", views.inventory_state, {"action": "archive"}, name="archive"),
    path("<uuid:pk>/restore/", views.inventory_state, {"action": "restore"}, name="restore"),
    path("add/<str:kind>/<uuid:pk>/", views.stock_form, name="add"),
    path("lines/<uuid:pk>/edit/", views.stock_form, name="line_edit"),
    path("lines/<uuid:pk>/adjust/", views.adjust, name="adjust"),
    path("lines/<uuid:pk>/remove/", views.remove, name="remove"),
]
