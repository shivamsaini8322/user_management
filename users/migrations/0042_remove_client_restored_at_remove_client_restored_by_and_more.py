from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0041_projectdeveloperassignment'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='client',
            name='restored_at',
        ),
        migrations.RemoveField(
            model_name='client',
            name='restored_by',
        ),
    ]   