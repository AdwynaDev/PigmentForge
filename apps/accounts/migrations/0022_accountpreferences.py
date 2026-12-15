import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0021_profileavatar'),
    ]

    operations = [
        migrations.CreateModel(
            name='AccountPreferences',
            fields=[
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='account_preferences', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('revision', models.PositiveBigIntegerField(default=0, editable=False)),
                ('language', models.CharField(choices=[('auto', 'Browser preference'), ('fr', 'Français'), ('en', 'English')], default='auto', max_length=4, verbose_name='Language')),
                ('time_zone', models.CharField(blank=True, default='', max_length=100, verbose_name='Time zone')),
                ('currency', models.CharField(choices=[('EUR', 'EUR'), ('USD', 'USD'), ('GBP', 'GBP'), ('CHF', 'CHF'), ('CAD', 'CAD'), ('AUD', 'AUD'), ('JPY', 'JPY'), ('NZD', 'NZD'), ('PLN', 'PLN'), ('SEK', 'SEK'), ('NOK', 'NOK'), ('DKK', 'DKK')], default='EUR', help_text='Used for future budget entries. No amounts are converted.', max_length=3, verbose_name='Preferred currency')),
                ('date_format', models.CharField(choices=[('locale', 'Language default'), ('dmy', '31/12/2026'), ('mdy', '12/31/2026'), ('iso', '2026-12-31')], default='locale', max_length=6, verbose_name='Date format')),
                ('start_page', models.CharField(choices=[('dashboard', 'Dashboard'), ('account_overview', 'My account'), ('profile_edit', 'My profile'), ('notifications', 'Notifications'), ('preferences', 'Settings')], default='dashboard', max_length=20, verbose_name='Page after sign-in')),
                ('page_size', models.PositiveSmallIntegerField(choices=[(10, '10'), (25, '25'), (50, '50'), (100, '100')], default=25, help_text='Applies to notifications and security history.', verbose_name='Items per page')),
                ('theme', models.CharField(choices=[('dark', 'Dark'), ('light', 'Light'), ('system', 'System default')], default='dark', max_length=6, verbose_name='Theme')),
                ('accent', models.CharField(choices=[('copper', 'Copper'), ('jade', 'Jade'), ('violet', 'Violet'), ('blue', 'Blue')], default='copper', max_length=10, verbose_name='Accent colour')),
                ('text_size', models.CharField(choices=[('normal', 'Standard'), ('large', 'Large'), ('xl', 'Extra large')], default='normal', max_length=8, verbose_name='Text size')),
                ('density', models.CharField(choices=[('comfortable', 'Comfortable'), ('compact', 'Compact')], default='comfortable', max_length=12, verbose_name='Display density')),
                ('reduce_motion', models.BooleanField(default=False, verbose_name='Reduce animations')),
                ('notification_filter', models.CharField(choices=[('all', 'All'), ('unread', 'Unread'), ('read', 'Read')], default='all', max_length=6, verbose_name='Default notification filter')),
                ('stock_email', models.BooleanField(default=False, verbose_name='Stock alerts by email')),
                ('collaboration_email', models.BooleanField(default=False, verbose_name='Collaboration updates by email')),
                ('digest', models.CharField(choices=[('off', 'Off'), ('daily', 'Daily'), ('weekly', 'Weekly')], default='off', max_length=6, verbose_name='Email summary')),
            ],
            options={
                'default_permissions': (),
            },
        ),
    ]
