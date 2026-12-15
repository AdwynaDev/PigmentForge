import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0025_account_access_permissions'),
    ]

    operations = [
        migrations.CreateModel(
            name='MarketingChoice',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveBigIntegerField(editable=False)),
                ('opted_in', models.BooleanField()),
                ('language', models.CharField(choices=[('fr', 'Français'), ('en', 'English')], max_length=2)),
                ('notice_version', models.PositiveSmallIntegerField(default=1, editable=False)),
                ('recorded_at', models.DateTimeField(auto_now_add=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='marketing_choices', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-revision'],
                'default_permissions': (),
                'constraints': [models.UniqueConstraint(fields=('user', 'revision'), name='accounts_marketing_revision'), models.CheckConstraint(condition=models.Q(('language__in', ['en', 'fr']), ('notice_version__gt', 0), ('revision__gt', 0)), name='accounts_marketing_valid')],
            },
        ),
    ]
