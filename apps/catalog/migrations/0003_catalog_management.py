import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0002_catalog_contributions'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CatalogChange',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('kind', models.CharField(choices=[('brand', 'Brand'), ('range', 'Range'), ('category', 'Category')], max_length=8)),
                ('object_id', models.PositiveBigIntegerField()),
                ('action', models.CharField(choices=[('create', 'Created'), ('update', 'Updated'), ('archive', 'Archived'), ('restore', 'Restored'), ('delete', 'Deleted')], max_length=8)),
                ('before', models.JSONField(blank=True, default=dict)),
                ('after', models.JSONField(blank=True, default=dict)),
                ('replacement_name', models.CharField(blank=True, max_length=150)),
                ('paints_moved', models.PositiveIntegerField(default=0)),
                ('children_moved', models.PositiveIntegerField(default=0)),
                ('reassignment', models.JSONField(blank=True, default=dict)),
                ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-pk',),
                'permissions': (('manage_catalog', 'Can manage shared brands, ranges and categories'),),
                'default_permissions': (),
                'indexes': [models.Index(fields=['kind', 'object_id', '-id'], name='catalog_change_target')],
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('action__in', ['create', 'update', 'delete']), ('kind', 'category')), models.Q(('action__in', ['create', 'update', 'archive', 'restore']), ('kind__in', ['brand', 'range'])), _connector='OR'), name='catalog_change_action')],
            },
        ),
    ]
