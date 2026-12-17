import apps.catalog.validators
import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='Brand',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=150)),
                ('is_archived', models.BooleanField(default=False)),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(('name__regex', '\\S')), name='catalog_brand_has_name'), models.UniqueConstraint(django.db.models.functions.text.Lower(django.db.models.functions.text.Trim('name')), name='catalog_brand_name_ci')],
            },
        ),
        migrations.CreateModel(
            name='Category',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=150)),
                ('name_fr', models.CharField(blank=True, max_length=150)),
                ('parent', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='children', to='catalog.category')),
            ],
        ),
        migrations.CreateModel(
            name='ColourFamily',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=150)),
                ('name_fr', models.CharField(blank=True, max_length=150)),
            ],
            options={
                'ordering': ['name', 'pk'],
                'constraints': [models.CheckConstraint(condition=models.Q(('name__regex', '\\S')), name='catalog_colourfamily_has_name'), models.UniqueConstraint(django.db.models.functions.text.Lower(django.db.models.functions.text.Trim('name')), name='catalog_family_name_ci')],
            },
        ),
        migrations.CreateModel(
            name='PaintRange',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=150)),
                ('is_archived', models.BooleanField(default=False)),
                ('brand', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ranges', to='catalog.brand')),
            ],
        ),
        migrations.CreateModel(
            name='Paint',
            fields=[
                ('name', models.CharField(max_length=150)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('reference', models.CharField(blank=True, max_length=80)),
                ('barcode', models.CharField(blank=True, max_length=13, validators=[apps.catalog.validators.validate_barcode])),
                ('volume_ml', models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True)),
                ('hex_colour', models.CharField(blank=True, max_length=7, validators=[django.core.validators.RegexValidator('\\A#[0-9A-Fa-f]{6}\\Z', 'Use the format #RRGGBB.')])),
                ('description', models.TextField(blank=True, max_length=3000)),
                ('source', models.CharField(max_length=255)),
                ('source_url', models.URLField(blank=True, max_length=500, validators=[django.core.validators.URLValidator(schemes=['https'])])),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('published', 'Published'), ('archived', 'Archived')], default='draft', max_length=10)),
                ('price_eur', models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                ('price_source', models.CharField(blank=True, max_length=255)),
                ('price_date', models.DateField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('brand', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='paints', to='catalog.brand')),
                ('category', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='paints', to='catalog.category')),
                ('families', models.ManyToManyField(blank=True, related_name='paints', to='catalog.colourfamily')),
                ('paint_range', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='paints', to='catalog.paintrange')),
            ],
        ),
        migrations.AddConstraint(
            model_name='category',
            constraint=models.CheckConstraint(condition=models.Q(('name__regex', '\\S')), name='catalog_category_has_name'),
        ),
        migrations.AddConstraint(
            model_name='category',
            constraint=models.UniqueConstraint(models.F('parent'), django.db.models.functions.text.Lower(django.db.models.functions.text.Trim('name')), name='catalog_category_sibling_ci', nulls_distinct=False),
        ),
        migrations.AddConstraint(
            model_name='category',
            constraint=models.CheckConstraint(condition=models.Q(('parent', models.F('pk')), _negated=True), name='catalog_category_not_self'),
        ),
        migrations.AddConstraint(
            model_name='paintrange',
            constraint=models.CheckConstraint(condition=models.Q(('name__regex', '\\S')), name='catalog_paintrange_has_name'),
        ),
        migrations.AddConstraint(
            model_name='paintrange',
            constraint=models.UniqueConstraint(models.F('brand'), django.db.models.functions.text.Lower(django.db.models.functions.text.Trim('name')), name='catalog_range_brand_ci'),
        ),
        migrations.AddIndex(
            model_name='paint',
            index=models.Index(models.F('status'), django.db.models.functions.text.Lower('name'), models.F('id'), name='catalog_status_name_id'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.CheckConstraint(condition=models.Q(('name__regex', '\\S')), name='catalog_paint_has_name'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.UniqueConstraint(models.F('brand'), django.db.models.functions.text.Lower(django.db.models.functions.text.Trim('reference')), condition=models.Q(('reference', ''), _negated=True), name='catalog_brand_reference_ci'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.UniqueConstraint(condition=models.Q(('barcode', ''), _negated=True), fields=('barcode',), name='catalog_barcode_unique'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ['draft', 'published', 'archived'])), name='catalog_paint_status'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.CheckConstraint(condition=models.Q(('source__regex', '\\S')), name='catalog_paint_source'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.CheckConstraint(condition=models.Q(('volume_ml__isnull', True), ('volume_ml__gt', 0), _connector='OR'), name='catalog_volume_positive'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.CheckConstraint(condition=models.Q(('hex_colour', ''), ('hex_colour__regex', '^#[0-9A-Fa-f]{6}$'), _connector='OR'), name='catalog_hex_format'),
        ),
        migrations.AddConstraint(
            model_name='paint',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('price_date__isnull', True), ('price_eur__isnull', True), ('price_source', '')), models.Q(('price_date__isnull', False), ('price_eur__gte', 0), ('price_eur__isnull', False), ('price_source__regex', '\\S')), _connector='OR'), name='catalog_price_with_origin'),
        ),
    ]
