import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0022_accountpreferences'),
    ]

    operations = [
        migrations.CreateModel(
            name='AccountHold',
            fields=[
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='account_hold', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('kind', models.CharField(choices=[('deactivated', 'Deactivated'), ('deletion_requested', 'Deletion Requested')], max_length=20)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ('delete_after', models.DateTimeField(db_index=True, null=True)),
                ('binding_hash', models.CharField(editable=False, max_length=64)),
                ('nonce', models.UUIDField(default=uuid.uuid4, editable=False)),
                ('code_hash', models.CharField(editable=False, max_length=64)),
                ('code_sent_at', models.DateTimeField()),
                ('code_expires_at', models.DateTimeField()),
                ('failed_attempts', models.PositiveSmallIntegerField(default=0)),
            ],
            options={
                'default_permissions': (),
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('delete_after__isnull', True), ('kind', 'deactivated')), models.Q(('delete_after__gt', models.F('created_at')), ('delete_after__isnull', False), ('kind', 'deletion_requested')), _connector='OR'), name='accounts_hold_kind_dates'), models.CheckConstraint(condition=models.Q(('code_expires_at__gt', models.F('code_sent_at')), ('code_sent_at__gte', models.F('created_at')), ('failed_attempts__lte', 5), models.Q(('delete_after__isnull', True), ('code_expires_at__lte', models.F('delete_after')), _connector='OR')), name='accounts_hold_code_valid'), models.CheckConstraint(condition=models.Q(('binding_hash__regex', '^[0-9a-f]{64}$'), ('code_hash__regex', '^[0-9a-f]{64}$')), name='accounts_hold_digests_valid')],
            },
        ),
    ]
