from django.urls import path

from . import views
from .administration import administration
from .legal_views import legal_center, legal_documents, marketing_choice, review_document
from .preference_views import (
    guest_language,
    preference_section,
    preferences,
    preferences_reset,
)
from .account_views import account_overview, keep_account
from .lifecycle_views import account_hold, restore_confirm, restore_request
from .avatar_views import (
    avatar_image,
    avatar_preset,
    avatar_settings,
    shared_avatar_image,
)
from .profile_views import profile_edit, profile_sharing, shared_profile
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
from .security_history_views import security_history
from .notification_views import (
    notification_center,
    notification_read,
    notification_unread,
    notifications_read_all,
)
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

from .two_factor_login_views import (
    two_factor_login,
    cancel_two_factor_login,
)
from .two_factor_management_views import (
    two_factor_settings,
    two_factor_manage_verify,
    cancel_two_factor_management,
)

from .two_factor_resend_views import resend_two_factor_login

from .two_factor_reauthentication_views import (
    request_step_up,
    verify_step_up,
)

app_name = "accounts"


urlpatterns = [
    path("legal/", legal_documents, name="legal_documents"),
    path("profile/legal/", legal_center, name="legal_center"),
    path("profile/legal/review/", review_document, name="review_document"),
    path("profile/legal/marketing/", marketing_choice, name="marketing_choice"),
    path("administration/", administration, name="administration"),
    path("profile/keep/", keep_account, name="keep_account"),
    path("restore/", restore_request, name="restore_request"),
    path("restore/confirm/", restore_confirm, name="restore_confirm"),
    path("profile/deactivate/", account_hold, {"action": "deactivate_account"}, name="deactivate_account"),
    path("profile/delete/", account_hold, {"action": "delete_account"}, name="delete_account"),
    path("language/", guest_language, name="guest_language"),
    path("settings/", preferences, name="preferences"),
    path("settings/reset/", preferences_reset, name="preferences_reset"),
    path("settings/<slug:section>/", preference_section, name="preference_section"),
    path(
        "notifications/",
        notification_center,
        name="notifications",
    ),
    path(
        "notifications/read-all/",
        notifications_read_all,
        name="notifications_read_all",
    ),
    path(
        "notifications/<int:notification_id>/read/",
        notification_read,
        name="notification_read",
    ),
    path(
        "notifications/<int:notification_id>/unread/",
        notification_unread,
        name="notification_unread",
    ),
    path(
        "security/history/",
        security_history,
        name="security_history",
    ),
    path(
        "security/verification/confirm/",
        verify_step_up,
        name="step_up_verify",
    ),
    path(
        "security/verification/<str:action>/",
        request_step_up,
        name="step_up_request",
    ),
    path(
        "login/verification/resend/",
        resend_two_factor_login,
        name="two_factor_login_resend",
    ),
    path(
        "login/verification/",
        two_factor_login,
        name="two_factor_login",
    ),
    path(
        "login/verification/cancel/",
        cancel_two_factor_login,
        name="two_factor_login_cancel",
    ),
    path(
        "security/two-factor/",
        two_factor_settings,
        name="two_factor_settings",
    ),
    path(
        "security/two-factor/verify/",
        two_factor_manage_verify,
        name="two_factor_manage_verify",
    ),
    path(
        "security/two-factor/cancel/",
        cancel_two_factor_management,
        name="two_factor_manage_cancel",
    ),
    path("profile/avatar/", avatar_settings, name="avatar_settings"),
    path("profile/avatar/image.png", avatar_image, name="avatar_image"),
    path(
        "profile/avatar/gallery/<slug:key>.png",
        avatar_preset,
        name="avatar_preset",
    ),
    path(
        "profile/shared/<uuid:public_id>/avatar.png",
        shared_avatar_image,
        name="shared_avatar_image",
    ),
    path(
        "profile/edit/",
        profile_edit,
        name="profile_edit",
    ),
    path(
        "profile/sharing/",
        profile_sharing,
        name="profile_sharing",
    ),
    path(
        "profile/shared/<uuid:public_id>/",
        shared_profile,
        name="shared_profile",
    ),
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
