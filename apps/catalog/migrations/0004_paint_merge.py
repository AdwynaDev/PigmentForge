import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0003_catalog_management'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='PaintMerge',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('keep_before', models.JSONField()),
                ('other_before', models.JSONField()),
                ('exact', models.BooleanField()),
                ('moved_links', models.PositiveIntegerField()),
                ('added_families', models.PositiveIntegerField()),
                ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('keep', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='catalog.paint')),
                ('other', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='retirement', to='catalog.paint')),
                ('target', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='catalog.paint')),
            ],
            options={
                'ordering': ('-pk',),
                'permissions': (('merge_paints', 'Can merge duplicate catalogue paints'),),
                'default_permissions': (),
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('keep', models.F('other')), _negated=True), models.Q(('target', models.F('other')), _negated=True)), name='catalog_merge_distinct')],
            },
        ),
    ]
