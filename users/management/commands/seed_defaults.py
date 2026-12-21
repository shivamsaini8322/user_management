from django.core.management.base import BaseCommand
from users.models import Profile, LookupValue


PROFILES = ['Super Admin', 'Admin', 'Manager', 'Team Leader', 'Developer', 'Client', 'Human Resource']


LOOKUPS = {
    'project_status': ['Pending', 'In Progress', 'Completed'],
    'task_status': ['Pending', 'In Progress', 'Completed'],
    'project_type': ['Web Development', 'Mobile Development'],
}




class Command(BaseCommand):
    help = 'Create default profiles and lookup values'


    def handle(self, *args, **kwargs):
        for name in PROFILES:
            Profile.objects.get_or_create(name=name, defaults={'is_default': True})
        for category, names in LOOKUPS.items():
            for name in names:
                LookupValue.objects.get_or_create(
                    category=category, name=name, defaults={'is_default': True})
        self.stdout.write('Defaults created.')