
from django.db import migrations, models
from django.db.models import Q


def migrate_contacts_forward(apps, schema_editor):
    UserCommunication = apps.get_model('users', 'UserCommunication')

    for contact in UserCommunication.objects.all().iterator():
        contact_type = (contact.contact_type or '').lower()

        if contact_type == 'email':
            contact.email = contact.value
            contact.phone = None

        elif contact_type == 'phone':
            contact.email = None
            contact.phone = contact.value

        else:
            raise ValueError(
                f"Unknown contact type for ID {contact.pk}: "
                f"{contact.contact_type}"
            )

        contact.save(update_fields=['email', 'phone'])


def migrate_contacts_backward(apps, schema_editor):
    UserCommunication = apps.get_model('users', 'UserCommunication')

    for contact in UserCommunication.objects.all().iterator():
        if contact.email:
            contact.contact_type = 'email'
            contact.value = contact.email
        else:
            contact.contact_type = 'phone'
            contact.value = contact.phone

        contact.save(update_fields=['contact_type', 'value'])


class Migration(migrations.Migration):

    dependencies = [
        (
            'users',
            '0042_remove_client_restored_at_remove_client_restored_by_and_more'
        ),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='usercommunication',
            name='unique_primary_contact_per_type',
        ),

        migrations.RemoveConstraint(
            model_name='usercommunication',
            name='unique_active_contact_value',
        ),

        migrations.AddField(
            model_name='usercommunication',
            name='email',
            field=models.EmailField(
                max_length=254,
                null=True,
                blank=True,
            ),
        ),

        migrations.AddField(
            model_name='usercommunication',
            name='phone',
            field=models.CharField(
                max_length=15,
                null=True,
                blank=True,
            ),
        ),

        migrations.RunPython(
            migrate_contacts_forward,
            migrate_contacts_backward,
        ),

        migrations.RemoveField(
            model_name='usercommunication',
            name='contact_type',
        ),

        migrations.RemoveField(
            model_name='usercommunication',
            name='value',
        ),

        migrations.RenameField(
            model_name='useraddress',
            old_name='address_line1',
            new_name='address_line_1',
        ),

        migrations.RenameField(
            model_name='useraddress',
            old_name='address_line2',
            new_name='address_line_2',
        ),

        migrations.RenameField(
            model_name='useraddress',
            old_name='zip_code',
            new_name='postal_code',
        ),

        migrations.AlterField(
            model_name='useraddress',
            name='address_line_1',
            field=models.CharField(max_length=255),
        ),

        migrations.AlterField(
            model_name='useraddress',
            name='address_line_2',
            field=models.CharField(
                max_length=255,
                null=True,
                blank=True,
            ),
        ),

        migrations.AddField(
            model_name='useraddress',
            name='nationality',
            field=models.CharField(
                max_length=100,
                null=True,
                blank=True,
            ),
        ),

        migrations.AlterModelTable(
            name='usercommunication',
            table='user_communication',
        ),

        migrations.AlterModelTable(
            name='useraddress',
            table='user_address',
        ),

        migrations.AddConstraint(
            model_name='usercommunication',
            constraint=models.UniqueConstraint(
                fields=('user',),
                condition=Q(
                    is_primary=True,
                    email__isnull=False,
                    is_active=True,
                ),
                name='unique_primary_user_email',
            ),
        ),

        migrations.AddConstraint(
            model_name='usercommunication',
            constraint=models.UniqueConstraint(
                fields=('user',),
                condition=Q(
                    is_primary=True,
                    phone__isnull=False,
                    is_active=True,
                ),
                name='unique_primary_user_phone',
            ),
        ),

        migrations.AddConstraint(
            model_name='usercommunication',
            constraint=models.CheckConstraint(
                condition=(
                    Q(email__isnull=False, phone__isnull=True)
                    | Q(email__isnull=True, phone__isnull=False)
                ),
                name='user_contact_email_or_phone',
            ),
        ),
    ]
