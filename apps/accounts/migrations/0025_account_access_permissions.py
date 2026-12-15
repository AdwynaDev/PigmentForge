from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0024_account_inactivity'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='user',
            options={'permissions': [('view_account_metrics', 'Can view aggregate account and verification counts'), ('view_lifecycle_metrics', 'Can view aggregate account hold counts')], 'verbose_name': 'user', 'verbose_name_plural': 'users'},
        ),
    ]
