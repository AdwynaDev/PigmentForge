from django.contrib.auth.tokens import PasswordResetTokenGenerator


class PigmentForgePasswordResetTokenGenerator(
    PasswordResetTokenGenerator
):
    key_salt = (
        "pigmentforge.accounts.password_reset_tokens"
    )

    def _make_hash_value(self, user, timestamp):
        base_value = super()._make_hash_value(
            user,
            timestamp,
        )

        return (
            f"{base_value}:"
            f"{user.password_reset_version}:"
            f"{int(user.is_active)}:"
            f"{user.email_verified_at}"
        )


password_reset_token_generator = (
    PigmentForgePasswordResetTokenGenerator()
)
