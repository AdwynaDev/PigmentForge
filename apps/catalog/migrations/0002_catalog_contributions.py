import apps.catalog.validators
import django.core.validators
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0026_marketingchoice'),
        ('catalog', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='PrivatePaint',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=150)),
                ('brand', models.CharField(max_length=150)),
                ('category', models.CharField(max_length=150)),
                ('paint_range', models.CharField(blank=True, max_length=150)),
                ('reference', models.CharField(blank=True, max_length=80)),
                ('barcode', models.CharField(blank=True, max_length=13, validators=[apps.catalog.validators.validate_barcode])),
                ('volume_ml', models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True)),
                ('hex_colour', models.CharField(blank=True, max_length=7, validators=[django.core.validators.RegexValidator('\\A#[0-9A-Fa-f]{6}\\Z', 'Use the format #RRGGBB.')])),
                ('source', models.CharField(max_length=255)),
                ('notes', models.TextField(blank=True, max_length=3000)),
                ('status', models.CharField(choices=[('private', 'Private'), ('pending', 'Awaiting review'), ('changes', 'More information requested'), ('rejected', 'Declined'), ('linked', 'Linked to the catalogue')], default='private', max_length=12)),
                ('revision', models.PositiveBigIntegerField(default=1, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('last_notice', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounts.notification')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='private_paints', to=settings.AUTH_USER_MODEL)),
                ('shared_paint', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='catalog.paint')),
            ],
            options={
                'permissions': (('moderate_contributions', 'Can moderate catalogue contributions'),),
            },
        ),
        migrations.CreateModel(
            name='ContributionEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveBigIntegerField()),
                ('kind', models.CharField(choices=[('submitted', 'Submitted for review'), ('changes', 'More information requested'), ('rejected', 'Declined'), ('approved', 'Approved and published'), ('linked', 'Matched to an existing paint')], max_length=12)),
                ('message', models.TextField(blank=True, max_length=1000)),
                ('snapshot', models.JSONField(default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('private_paint', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='events', to='catalog.privatepaint')),
            ],
            options={
                'ordering': ('-revision',),
            },
        ),
        migrations.AddIndex(
            model_name='privatepaint',
            index=models.Index(fields=['owner', '-updated_at', 'id'], name='catalog_private_owner'),
        ),
        migrations.AddIndex(
            model_name='privatepaint',
            index=models.Index(models.F('status'), models.F('updated_at'), models.F('id'), name='catalog_private_queue'),
        ),
        migrations.AddConstraint(
            model_name='privatepaint',
            constraint=models.CheckConstraint(condition=models.Q(('brand__regex', '\\S'), ('category__regex', '\\S'), ('name__regex', '\\S'), ('revision__gte', 1), ('source__regex', '\\S')), name='catalog_private_required'),
        ),
        migrations.AddConstraint(
            model_name='privatepaint',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('shared_paint__isnull', False), ('status', 'linked')), models.Q(('shared_paint__isnull', True), ('status__in', ['private', 'pending', 'changes', 'rejected'])), _connector='OR'), name='catalog_private_link'),
        ),
        migrations.AddConstraint(
            model_name='privatepaint',
            constraint=models.CheckConstraint(condition=models.Q(('volume_ml__isnull', True), ('volume_ml__gt', 0), _connector='OR'), name='catalog_private_volume'),
        ),
        migrations.AddConstraint(
            model_name='privatepaint',
            constraint=models.CheckConstraint(condition=models.Q(('hex_colour', ''), ('hex_colour__regex', '^#[0-9A-Fa-f]{6}$'), _connector='OR'), name='catalog_private_hex'),
        ),
        migrations.AddConstraint(
            model_name='contributionevent',
            constraint=models.UniqueConstraint(fields=('private_paint', 'revision'), name='catalog_event_once'),
        ),
        migrations.AddConstraint(
            model_name='contributionevent',
            constraint=models.CheckConstraint(condition=models.Q(('kind__in', ['submitted', 'approved', 'linked']), models.Q(('kind__in', ['changes', 'rejected']), ('message__regex', '\\S')), _connector='OR'), name='catalog_event_decision'),
        ),
    ]
