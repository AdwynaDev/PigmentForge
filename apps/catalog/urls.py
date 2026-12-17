from django.urls import path

from . import contribution_views as contributions
from . import duplicate_views as duplicates
from . import management_views as management
from . import views

app_name = "catalog"
urlpatterns = [
    path("", views.index, name="index"),
    path("duplicates/", duplicates.duplicates, name="duplicates"),
    path("duplicates/history/", duplicates.history, name="duplicate_history"),
    path(
        "duplicates/<uuid:keep_id>/<uuid:other_id>/",
        duplicates.preview,
        name="duplicate_preview",
    ),
    path("manage/", management.manage, name="manage"),
    path("manage/history/", management.history, name="manage_history"),
    path("manage/<str:kind>/new/", management.edit, name="manage_new"),
    path("manage/<str:kind>/<int:pk>/edit/", management.edit, name="manage_edit"),
    path("manage/<str:kind>/<int:pk>/<str:action>/", management.change_state, name="manage_state"),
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
