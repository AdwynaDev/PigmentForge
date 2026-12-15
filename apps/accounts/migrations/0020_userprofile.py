import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0019_usersession_login_event"),
    ]

    operations = [
        migrations.CreateModel(
            name="UserProfile",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("bio", models.CharField(blank=True, default="", max_length=500)),
                ("country", models.CharField(blank=True, default="", max_length=80)),
                ("website", models.URLField(blank=True, default="", max_length=320)),
                ("show_initials", models.BooleanField(default=False)),
                ("show_bio", models.BooleanField(default=False)),
                ("show_country", models.BooleanField(default=False)),
                ("show_website", models.BooleanField(default=False)),
                (
                    "public_id",
                    models.UUIDField(blank=True, editable=False, null=True, unique=True),
                ),
                ("revision", models.PositiveBigIntegerField(default=0, editable=False)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="painting_profile",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"default_permissions": ()},
        ),
    ]
