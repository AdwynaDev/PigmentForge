from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0018_security_event_integrity"),
    ]

    operations = [
        migrations.AddField(
            model_name="usersession",
            name="login_event",
            field=models.OneToOneField(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="accounts.securityevent",
            ),
        ),
    ]
