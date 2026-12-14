from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


User = get_user_model()


class CaseInsensitiveModelBackend(ModelBackend):

    def user_can_authenticate(self, user):
        if not super().user_can_authenticate(user):
            return False

        if user.email_verified_at is not None:
            return True

        return (
            settings.ALLOW_UNVERIFIED_DEV_SUPERUSER
            and settings.DEBUG
            and user.is_superuser
            and user.is_staff
        )

    def authenticate(
        self,
        request,
        username=None,
        password=None,
        **kwargs,
    ):
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)

        if username is None or password is None:
            return None

        try:
            user = User._default_manager.get(
                username__iexact=username
            )

        except User.DoesNotExist:
            User().set_password(password)
            return None

        if (
            user.check_password(password)
            and self.user_can_authenticate(user)
        ):
            return user

        return None

    async def aauthenticate(
        self,
        request,
        username=None,
        password=None,
        **kwargs,
    ):
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)

        if username is None or password is None:
            return None

        try:
            user = await User._default_manager.aget(
                username__iexact=username
            )

        except User.DoesNotExist:
            await sync_to_async(
                User().set_password
            )(password)

            return None

        if (
            await user.acheck_password(password)
            and self.user_can_authenticate(user)
        ):
            return user

        return None
