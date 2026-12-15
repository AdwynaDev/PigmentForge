import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0023_accounthold'),
    ]

    operations = [
        migrations.AddField(
            model_name='accountpreferences',
            name='inactivity_reminder',
            field=models.BooleanField(default=False, verbose_name='Email me after 12 months without activity'),
        ),
        migrations.CreateModel(
            name='InactivityState',
            fields=[
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='inactivity_state', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('confirmed_at', models.DateTimeField(null=True)),
                ('activity_at', models.DateTimeField(null=True)),
                ('months', models.PositiveSmallIntegerField(default=0)),
                ('sent_at', models.DateTimeField(null=True)),
                ('review_after', models.DateTimeField(db_index=True, null=True)),
                ('claim_id', models.UUIDField(null=True)),
                ('claimed_at', models.DateTimeField(null=True)),
            ],
            options={
                'default_permissions': (),
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('activity_at__isnull', True), ('months', 0), ('sent_at__isnull', True)), models.Q(('activity_at__isnull', False), ('months__in', [12, 24, 36]), ('sent_at__gte', models.F('activity_at')), ('sent_at__isnull', False)), _connector='OR'), name='accounts_inactivity_stage'), models.CheckConstraint(condition=models.Q(models.Q(('months', 36), ('review_after__gt', models.F('sent_at')), ('review_after__isnull', False)), models.Q(models.Q(('months', 36), _negated=True), ('review_after__isnull', True)), _connector='OR'), name='accounts_inactivity_review'), models.CheckConstraint(condition=models.Q(models.Q(('claim_id__isnull', True), ('claimed_at__isnull', True)), models.Q(('claim_id__isnull', False), ('claimed_at__isnull', False)), _connector='OR'), name='accounts_inactivity_claim')],
            },
        ),
    ]
