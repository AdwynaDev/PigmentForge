from django.urls import path

from . import contribution_views as contributions
from . import views

app_name = "catalog"
urlpatterns = [
    path("", views.index, name="index"),
    path("private/", contributions.private_list, name="private_list"),
    path("private/new/", contributions.private_form, name="private_new"),
    path("private/<uuid:pk>/", contributions.private_detail, name="private_detail"),
    path("private/<uuid:pk>/edit/", contributions.private_form, name="private_edit"),
    path("private/<uuid:pk>/submit/", contributions.private_submit, name="private_submit"),
    path("private/<uuid:pk>/read/", contributions.mark_read, name="mark_read"),
    path("review/", contributions.moderation_queue, name="moderation_queue"),
    path("review/<uuid:pk>/", contributions.review, name="review"),
    path("<uuid:pk>/", views.detail, name="detail"),
]
