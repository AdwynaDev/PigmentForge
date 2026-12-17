import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('catalog', '0004_paint_merge'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Inventory',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=120)),
                ('description', models.TextField(blank=True, max_length=1000)),
                ('threshold', models.PositiveIntegerField(default=1)),
                ('is_active', models.BooleanField(default=False)),
                ('is_archived', models.BooleanField(default=False)),
                ('revision', models.PositiveBigIntegerField(default=1, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='StockLine',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('mode', models.CharField(default='quantity', editable=False, max_length=16)),
                ('quantity', models.PositiveIntegerField(default=1)),
                ('threshold', models.PositiveIntegerField(blank=True, null=True)),
                ('location', models.CharField(blank=True, max_length=160)),
                ('notes', models.TextField(blank=True, max_length=3000)),
                ('is_removed', models.BooleanField(default=False)),
                ('revision', models.PositiveBigIntegerField(default=1, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('inventory', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='lines', to='inventory.inventory')),
                ('paint', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='catalog.paint')),
                ('private_paint', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='catalog.privatepaint')),
            ],
            options={
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='StockEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('action', models.CharField(choices=[('create', 'Inventory created'), ('edit', 'Inventory updated'), ('activate', 'Inventory selected'), ('archive', 'Inventory archived'), ('restore', 'Inventory restored'), ('add', 'Paint added'), ('update', 'Stock updated'), ('remove', 'Paint removed')], max_length=12)),
                ('name', models.CharField(max_length=150)),
                ('before_quantity', models.PositiveIntegerField(null=True)),
                ('after_quantity', models.PositiveIntegerField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('inventory', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='inventory.inventory')),
                ('line', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='inventory.stockline')),
            ],
            options={
                'ordering': ('-pk',),
                'default_permissions': (),
            },
        ),
        migrations.AddIndex(
            model_name='inventory',
            index=models.Index(fields=['owner', 'is_archived', 'name'], name='inv_owner_name'),
        ),
        migrations.AddConstraint(
            model_name='inventory',
            constraint=models.UniqueConstraint(condition=models.Q(('is_active', True)), fields=('owner',), name='inv_one_active'),
        ),
        migrations.AddConstraint(
            model_name='inventory',
            constraint=models.CheckConstraint(condition=models.Q(('is_active', True), ('is_archived', True), _negated=True), name='inv_active_not_archived'),
        ),
        migrations.AddConstraint(
            model_name='inventory',
            constraint=models.CheckConstraint(condition=models.Q(('name__regex', '\\S'), ('revision__gte', 1)), name='inv_required'),
        ),
        migrations.AddIndex(
            model_name='stockline',
            index=models.Index(fields=['inventory', 'is_removed', '-updated_at', 'id'], name='inv_line_updated'),
        ),
        migrations.AddConstraint(
            model_name='stockline',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('paint__isnull', False), ('private_paint__isnull', True)), models.Q(('paint__isnull', True), ('private_paint__isnull', False)), _connector='OR'), name='inv_exactly_one_source'),
        ),
        migrations.AddConstraint(
            model_name='stockline',
            constraint=models.CheckConstraint(condition=models.Q(('mode', 'quantity'), ('revision__gte', 1)), name='inv_line_valid'),
        ),
        migrations.AddConstraint(
            model_name='stockline',
            constraint=models.UniqueConstraint(condition=models.Q(('is_removed', False)), fields=('inventory', 'paint'), name='inv_current_paint'),
        ),
        migrations.AddConstraint(
            model_name='stockline',
            constraint=models.UniqueConstraint(condition=models.Q(('is_removed', False)), fields=('inventory', 'private_paint'), name='inv_current_private'),
        ),
        migrations.AddIndex(
            model_name='stockevent',
            index=models.Index(fields=['inventory', '-id'], name='inv_history'),
        ),
        migrations.AddConstraint(
            model_name='stockevent',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('action__in', ['create', 'edit', 'activate', 'archive', 'restore']), ('after_quantity__isnull', True), ('before_quantity__isnull', True), ('line__isnull', True)), models.Q(('action', 'add'), ('after_quantity__isnull', False), ('before_quantity__isnull', True), ('line__isnull', False)), models.Q(('action', 'update'), ('after_quantity__isnull', False), ('before_quantity__isnull', False), ('line__isnull', False)), models.Q(('action', 'remove'), ('after_quantity__isnull', True), ('before_quantity__isnull', False), ('line__isnull', False)), _connector='OR'), name='inv_event_quantities'),
        ),
    ]
