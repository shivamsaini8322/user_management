from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from django.conf import settings
from django.contrib.auth.models import Permission




# ==========================================
# BASE CLASS (abstract = no table of its own)
# ==========================================

class AuditModel(models.Model):
    """
    Common tracking fields for models that support soft delete:
    who created, who modified, who deleted, and when.
    Restore fields are NOT here. A model that supports restore defines them itself.
    Hard delete is NOT inherited. Models that need it define it in their own class.
    """
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='%(class)s_created')

    modified_at = models.DateTimeField(auto_now=True, null=True, blank=True)
    modified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name='%(class)s_modified')

    is_active = models.BooleanField(default=True)   # False = soft deleted
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='%(class)s_deleted')

    class Meta:
        abstract = True


# ==========================================
# MODELS
# ==========================================

class Profile(models.Model):
    """Hard delete only, so it does not inherit AuditModel."""

    name = models.CharField(max_length=50, unique=True, null=True, blank=True)
    is_default = models.BooleanField(default=False)

    permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name='profiles'
    )

    permissions_configured = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='profile_created'
    )
    modified_at = models.DateTimeField(auto_now=True, null=True, blank=True)
    modified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='profile_modified'
    )

    def __str__(self):
        return self.name or ""



class LookupValue(models.Model):

    CATEGORY_CHOICES = [
        ('project_type', 'Project Type'),
        ('project_status', 'Project Status'),
        ('task_status', 'Task Status'),
    ]

    category = models.CharField(
        max_length=30,
        choices=CATEGORY_CHOICES
    )

    name = models.CharField(max_length=100)

    is_default = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lookupvalue_created'
    )

    modified_at = models.DateTimeField(
        auto_now=True,
        null=True,
        blank=True
    )

    modified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lookupvalue_modified'
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower('name'),
                'category',
                name='unique_lookup_name_per_category'
            )
        ]

    def __str__(self):
        return self.name


# class MetaDataAPI(APIView):
#     permission_classes = [IsAuthenticated]

#     def get(self, request):
#         name = request.query_params.get('name')

#         sections = {
#             'user': Profile.objects.all(),
#             'project_type': LookupValue.objects.filter(
#                 category='project_type'
#             ),
#             'project': LookupValue.objects.filter(
#                 category='project_status'
#             ),
#             'task': LookupValue.objects.filter(
#                 category='task_status'
#             ),
#         }

#         if not name:
#             names = list(sections.keys())
#         else:
#             names = [
#                 item.strip().lower()
#                 for item in name.split(',')
#             ]

#         invalid = [
#             item for item in names
#             if item not in sections
#         ]

#         if invalid:
#             return Response({
#                 'success': False,
#                 'message': 'Invalid metadata name.',
#                 'invalid_names': invalid,
#                 'available_names': list(sections.keys())
#             }, status=status.HTTP_400_BAD_REQUEST)

#         data = {}

#         for item in names:
#             if item == 'user':
#                 data[item] = list(
#                     sections[item].values(
#                         'id', 'name', 'is_default'
#                     )
#                 )
#             else:
#                 data[item] = list(
#                     sections[item].values(
#                         'id', 'category', 'name', 'is_default'
#                     )
#                 )

#         return Response({
#             'success': True,
#             'data': data
#         }, status=status.HTTP_200_OK)


# AbstractUser must come first so that its own is_active field is used
class User(AbstractUser, AuditModel):
    # email: "required" and "unique" are enforced in the serializer, not in the model
    profiles = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='users')
    email = models.EmailField(unique=True, blank=True)

    STATUS_CHOICES = [('Active', 'Active'), ('Inactive', 'Inactive')]
    GENDER_CHOICES = [('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')]
    BLOOD_CHOICES = [(b, b) for b in ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']]

    # first_name, last_name, username are already available in AbstractUser
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, blank=True, null=True)
    nationality = models.CharField(max_length=50, blank=True, null=True)
    image = models.ImageField(upload_to='users/', null=True, blank=True)
    blood_group = models.CharField(max_length=3, choices=BLOOD_CHOICES, blank=True, null=True)
    phone = models.CharField(max_length=15, blank=True, null=True)
    permanent_address = models.CharField(max_length=200, blank=True, null=True)
    permanent_address_2 = models.CharField(max_length=200, blank=True, null=True)
    permanent_city = models.CharField(max_length=100, blank=True, null=True)
    permanent_state = models.CharField(max_length=100, blank=True, null=True)
    permanent_country = models.CharField(max_length=100, blank=True, null=True)
    permanent_zip_code = models.CharField(max_length=20, blank=True, null=True)

    current_address = models.CharField(max_length=200, blank=True, null=True)
    current_address_2 = models.CharField(max_length=200, blank=True, null=True)
    current_city = models.CharField(max_length=100, blank=True, null=True)
    current_state = models.CharField(max_length=100, blank=True, null=True)
    current_country = models.CharField(max_length=100, blank=True, null=True)
    current_zip_code = models.CharField(max_length=20, blank=True, null=True)
    emergency_contact_name = models.CharField(max_length=100, blank=True, null=True)
    emergency_contact_number = models.CharField(max_length=15, blank=True, null=True)
    emergency_contact_relationship = models.CharField(max_length=50, blank=True, null=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='Active')
    company_name = models.CharField(max_length=150, blank=True, null=True)   # required only for the Client profile

    # Restore tracking (defined here because User supports restore)
    restored_at = models.DateTimeField(null=True, blank=True)
    restored_by = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='restored_users')

    def __str__(self):
        return self.email


class Client(AuditModel):
    first_name = models.CharField(max_length=100, null=True, blank=True)
    last_name = models.CharField(max_length=100, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    countries = models.CharField(max_length=100, null=True, blank=True)
    contact_no = models.CharField(max_length=20, null=True, blank=True)
    email_id = models.EmailField(unique=True, null=True, blank=True)

    restored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='client_restored'
    )

    restored_at = models.DateTimeField(
        null=True,
        blank=True
    )

    def __str__(self):
        return self.first_name or "Client"



class Project(AuditModel):

    title = models.CharField(
        max_length=200,
        null=True,
        blank=True
    )

    type = models.ForeignKey(
        LookupValue,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='projects_by_type',
        limit_choices_to={'category': 'project_type'}
    )

    date_of_completion = models.DateField(
        null=True,
        blank=True
    )

    status = models.ForeignKey(
        LookupValue,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='projects_by_status',
        limit_choices_to={'category': 'project_status'}
    )

    description = models.TextField(
        null=True,
        blank=True
    )

    client = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='client_projects',
        limit_choices_to={'profiles__name': 'Client'}
    )

    assigned_manager = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='managed_projects'
    )

    restored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='%(class)s_restored'
    )

    restored_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        ordering = ['-id']

    def __str__(self):
        client_name = (
            self.client.first_name if self.client else "No Client"
        )
        return f"{self.title} ({client_name})"



class ProjectAttachment(models.Model):
    """Part of a project, uploaded together with it. Hard delete only, so it does not inherit AuditModel."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to='project_attachments/')
    file_name = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.file_name} ({self.project.title})"

class ProjectTeamLeaderAssignment(AuditModel):
    """Project aur Team Leader ke beech ka mapping. Har assignment apna
    alag row hai — agar TL hataya jata hai (soft-delete) aur baad me
    dobara assign hota hai, naya row banta hai, purana row history ke
    liye waise hi pada rehta hai."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='team_leader_assignments')
    team_leader = models.ForeignKey(User, on_delete=models.CASCADE,
                                     limit_choices_to={'profiles__name': 'Team Leader'},
                                     related_name='project_assignments')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['project', 'team_leader'],
                                     condition=models.Q(is_active=True),
                                     name='unique_active_project_team_leader')
        ]

class ProjectDeveloperAssignment(AuditModel):
    """Project aur Developer ka mapping. created_by = kisne jodha (Manager/Admin/TL)."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='developer_assignments')
    developer = models.ForeignKey(User, on_delete=models.CASCADE,
                                  limit_choices_to={'profiles__name': 'Developer'},
                                  related_name='project_developer_assignments')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['project', 'developer'],
                                    condition=models.Q(is_active=True),
                                    name='unique_active_project_developer')
        ]


class TaskDeveloperAssignment(AuditModel):
    """Task aur Developer ke beech ka mapping. Same wajah se restore nahi chahiye."""
    task = models.ForeignKey('ProjectTask', on_delete=models.CASCADE, related_name='developer_assignments')
    developer = models.ForeignKey(User, on_delete=models.CASCADE,
                                   limit_choices_to={'profiles__name': 'Developer'},
                                   related_name='task_assignments')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['task', 'developer'],
                                     condition=models.Q(is_active=True),
                                     name='unique_active_task_developer')
        ]

class SubTask(AuditModel):
    """
    Task ka chhota, atomic hissa — jaise Task 'Login Page' ho to SubTasks:
    'UI design', 'API hookup', 'Testing'. Task ke ulat, SubTask sirf EK
    Developer ko milta hai — chhota kaam = ek hi banda jawabdeh (Jira jaisa).
    """
    task = models.ForeignKey('ProjectTask', on_delete=models.CASCADE, related_name='subtasks')
    title = models.CharField(max_length=200, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    status = models.ForeignKey(LookupValue, on_delete=models.PROTECT, null=True, blank=True,
                               related_name='subtasks_by_status', limit_choices_to={'category': 'task_status'})
    assigned_developer = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                           limit_choices_to={'profiles__name': 'Developer'},
                                           related_name='assigned_subtasks')
    deadline_date = models.DateField(null=True, blank=True)
    completion_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['-id']

    def __str__(self):
        return f"{self.title} ({self.task.title})"

class ProjectTask(AuditModel):
    # No restore fields for now (not required yet). Add them here if restore is needed later.
    PRIORITY_CHOICES = [('Low', 'Low'), ('Medium', 'Medium'), ('High', 'High')]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=200, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    status = models.ForeignKey(LookupValue, on_delete=models.PROTECT, null=True, blank=True,
                               related_name='tasks_by_status', limit_choices_to={'category': 'task_status'})
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='Medium')

    start_date = models.DateField(null=True, blank=True)
    deadline_date = models.DateField(null=True, blank=True)
    completion_date = models.DateField(null=True, blank=True)   # actual completion date
    estimated_hours = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    team_leader = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='led_tasks')
    owner_manager = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='owned_tasks')

    class Meta:
        ordering = ['-id']

    def __str__(self):
        return f"{self.title} ({self.project.title})"


class TaskComment(AuditModel):
    # No restore fields for now (not required yet).
    task = models.ForeignKey(ProjectTask, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='task_comments')
    comment = models.TextField(null=True, blank=True)
    hours_spent = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Comment on {self.task.title}"

class TaskAttachment(models.Model):
    """A file attached to a task. Hard delete only, like ProjectAttachment."""
    task = models.ForeignKey(ProjectTask, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to='task_attachments/')
    file_name = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='task_attachments')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.file_name} ({self.task.title})"


class ActivityLog(models.Model):
    """Who did what and when. Rows are only added, never edited or deleted through the API."""
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name='activities')
    task = models.ForeignKey(ProjectTask, on_delete=models.SET_NULL, null=True, blank=True, related_name='activities')
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='activities')
    action = models.CharField(max_length=20)            # created, updated, deleted, restored, assigned, commented, attached
    description = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return self.description

def release_team_leader(user, by_user, project=None):
    """TL hatao: tasks safe rahenge, sirf team_leader null hoga."""
    tasks = ProjectTask.objects.filter(team_leader=user)
    links = ProjectTeamLeaderAssignment.objects.filter(team_leader=user, is_active=True)
    if project:
        tasks = tasks.filter(project=project)
        links = links.filter(project=project)
    now = timezone.now()
    tasks.update(team_leader=None, modified_by=by_user, modified_at=now)
    links.update(is_active=False, deleted_by=by_user, deleted_at=now,
                 modified_by=by_user, modified_at=now)


@receiver(post_save, sender=User)
def release_on_user_delete(sender, instance, **kwargs):
    """User kisi bhi tarike se soft delete ho (PATCH, DELETE, bulk), ye chalega."""
    if instance.is_active and instance.status == 'Active':
        return
    now = timezone.now()
    release_team_leader(instance, instance.deleted_by)
    TaskDeveloperAssignment.objects.filter(developer=instance, is_active=True).update(
        is_active=False, deleted_by=instance.deleted_by, deleted_at=now)
    SubTask.objects.filter(assigned_developer=instance).update(assigned_developer=None)
    Project.objects.filter(assigned_manager=instance).update(
        assigned_manager=None, modified_by=instance.deleted_by, modified_at=now)
    ProjectDeveloperAssignment.objects.filter(developer=instance, is_active=True).update(
        is_active=False, deleted_by=instance.deleted_by, deleted_at=now)



class UserCommunication(AuditModel):
    """
    User ke multiple email aur phone records.
    Ek user ka maximum ek primary email aur ek primary phone ho sakta hai.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='communications'
    )

    email = models.EmailField(
        null=True,
        blank=True
    )

    phone = models.CharField(
        max_length=15,
        null=True,
        blank=True
    )

    label = models.CharField(
        max_length=30,
        null=True,
        blank=True
    )

    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = 'user_communication'
        ordering = ['-is_primary', '-created_at']

        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(
                    is_primary=True,
                    email__isnull=False,
                    is_active=True
                ),
                name='unique_primary_user_email'
            ),
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(
                    is_primary=True,
                    phone__isnull=False,
                    is_active=True
                ),
                name='unique_primary_user_phone'
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        email__isnull=False,
                        phone__isnull=True
                    ) |
                    models.Q(
                        email__isnull=True,
                        phone__isnull=False
                    )
                ),
                name='user_contact_email_or_phone'
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.email or self.phone}"


class UserAddress(AuditModel):
    """
    User ke multiple addresses.
    Ek user ka sirf ek active primary address ho sakta hai.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='addresses'
    )

    label = models.CharField(
        max_length=30,
        null=True,
        blank=True
    )

    address_line_1 = models.CharField(max_length=255)

    address_line_2 = models.CharField(
        max_length=255,
        null=True,
        blank=True
    )

    city = models.CharField(max_length=100)

    state = models.CharField(max_length=100)

    country = models.CharField(max_length=100)

    nationality = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    postal_code = models.CharField(max_length=20)

    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = 'user_address'
        ordering = ['-is_primary', '-created_at']

        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(
                    is_primary=True,
                    is_active=True
                ),
                name='unique_primary_address_per_user'
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.city} - {self.country}"


class Priority(models.Model):

    name = models.CharField(
        max_length=50,
        unique=True
    )

    is_default = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.name

class Issue(models.Model):

    STATUS_CHOICES = [
        ('open', 'Open'),
        ('inprogram', 'In Progress'),
        ('reserve', 'Reserve'),
    ]

    title = models.CharField(
        max_length=255,
        unique=True
    )

    description = models.TextField()

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='open'
    )

    priority = models.ForeignKey(
        Priority,
        on_delete=models.PROTECT,
        related_name='issues'
    )

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='issues'
    )

    task = models.ForeignKey(
        ProjectTask,
        on_delete=models.CASCADE,
        related_name='issues'
    )
    subtask = models.ForeignKey(
        SubTask,
        on_delete=models.CASCADE,
        related_name='issues'
    )

    reserved_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_issues'
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    def save(self, *args, **kwargs):

        if self.status == 'reserve':
            if not self.reserved_at:
                self.reserved_at = timezone.now()
        else:
            self.reserved_at = None

        super().save(*args, **kwargs)

    def __str__(self):
        return self.title