import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0020_userprofile"),
    ]

    operations = [
        migrations.CreateModel(
            name="ProfileAvatar",
            fields=[
                (
                    "profile",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="avatar",
                        serialize=False,
                        to="accounts.userprofile",
                    ),
                ),
                ("png", models.BinaryField()),
                ("is_visible", models.BooleanField(default=False)),
            ],
            options={"default_permissions": ()},
        ),
    ]
