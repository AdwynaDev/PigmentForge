from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True, slots=True)
class SessionPolicy:
    idle_timeout: timedelta
    absolute_timeout: timedelta
    remember_me: bool


STANDARD_SESSION_POLICY = SessionPolicy(
    idle_timeout=timedelta(hours=24),
    absolute_timeout=timedelta(days=7),
    remember_me=False,
)


REMEMBERED_SESSION_POLICY = SessionPolicy(
    idle_timeout=timedelta(days=7),
    absolute_timeout=timedelta(days=30),
    remember_me=True,
)


PRIVILEGED_SESSION_POLICY = SessionPolicy(
    idle_timeout=timedelta(minutes=30),
    absolute_timeout=timedelta(hours=12),
    remember_me=False,
)


def is_privileged_user(user):
    return (
        user.is_superuser
        or user.is_staff
        or user.groups.filter(
            name__in=[
                "Administrators",
                "Moderators",
            ]
        ).exists()
    )


def get_session_policy(user, remember_me=False):
    if is_privileged_user(user):
        return PRIVILEGED_SESSION_POLICY

    if remember_me is True:
        return REMEMBERED_SESSION_POLICY

    return STANDARD_SESSION_POLICY
