
from django.urls import path
from . import views
from rest_framework_simplejwt.views import TokenRefreshView

urlpatterns = [
    # Auth endpoints
    path('auth/login/', views.LoginView.as_view()),
    path('auth/me/', views.MeView.as_view()),
    path('health/', views.HealthView.as_view()),
    path('auth/send-otp/', views.SendOTPView.as_view()),
    path('auth/verify-otp/', views.VerifyOTPView.as_view()),
    path('auth/forgot-password/', views.ForgotPasswordView.as_view()),
    path('auth/reset-password/', views.ResetPasswordView.as_view()),
    path('auth/change-password/', views.ChangePasswordView.as_view()),
    path('auth/refresh/', TokenRefreshView.as_view()),
    path('auth/logout/', views.LogoutView.as_view()),

    # User endpoints
    path('users/', views.UserListCreateView.as_view()),
    path('users/<int:pk>/', views.UserDetailView.as_view()),
    path('users/<int:pk>/set-password/', views.UserSetPasswordView.as_view()),
    path('users/<int:pk>/work/', views.UserWorkView.as_view()),

    # Profile endpoints
    path('profiles/', views.ProfileListCreateView.as_view()),
    path('profiles/<int:pk>/', views.ProfileDetailView.as_view()),

    # All Permissions API
    path('all-permissions/', views.AllPermissionsView.as_view(), name='all-permissions'),

    # Lookup endpoints
    path('lookups/', views.LookupListCreateView.as_view()),
    path('lookups/<int:pk>/', views.LookupDetailView.as_view()),

    # Metadata API
    path('metadata/', views.MetaDataAPI.as_view(), name='metadata'),

    # Client endpoints
    path('clients/', views.ClientListCreateView.as_view()),
    path('clients/<int:pk>/', views.ClientDetailView.as_view()),

    # Project endpoints
    path('projects/', views.ProjectListCreateView.as_view()),
    path('projects/<int:pk>/', views.ProjectDetailView.as_view()),
    path('projects/<int:pk>/developers/', views.ProjectDeveloperView.as_view()),
    path('projects/team-overview/', views.ProjectTeamOverviewView.as_view()),
    path('projects/<int:pk>/team/', views.ProjectTeamView.as_view()),
    path('projects/<int:pk>/team-leaders/', views.ProjectTeamLeaderListView.as_view()),
    path('projects/<int:pk>/team-leaders/<int:user_id>/', views.ProjectTeamLeaderRemoveView.as_view()),
    path('projects/<int:pk>/activity/', views.ProjectActivityView.as_view()),
    path('dashboard/projects-overview/', views.ProjectOverviewView.as_view()),

    # Task endpoints
    path('tasks/', views.TaskListView.as_view()),
    path('projects/<int:project_id>/tasks/', views.ProjectTaskListCreateView.as_view()),
    path('tasks/<int:pk>/', views.ProjectTaskDetailView.as_view()),
    path('projects/<int:project_id>/tasks/<int:pk>/', views.ProjectTaskDetailView.as_view()),
    path('tasks/<int:task_id>/comments/', views.TaskCommentListCreateView.as_view()),
    path('comments/<int:pk>/', views.TaskCommentDetailView.as_view()),
    path('tasks/<int:pk>/developers/', views.TaskDeveloperListView.as_view(), name='task-developers'),
    path('tasks/<int:pk>/developers/<int:user_id>/', views.TaskDeveloperRemoveView.as_view(), name='task-developer-remove'),
    path('tasks/<int:pk>/activity/', views.TaskActivityView.as_view()),
    path('tasks/<int:task_id>/attachments/', views.TaskAttachmentListCreateView.as_view()),
    path('attachments/<int:pk>/', views.TaskAttachmentDetailView.as_view()),
    path('tasks/<int:task_id>/subtasks/', views.SubTaskListCreateView.as_view()),
    path('subtasks/', views.SubTaskListView.as_view()),
    path('subtasks/<int:pk>/', views.SubTaskDetailView.as_view()),
    path('tasks/<int:task_id>/subtasks/<int:pk>/', views.SubTaskDetailView.as_view()),

    # Work and dashboard
    path('me/work/', views.MyWorkView.as_view()),
    path('dashboard/', views.DashboardView.as_view()),

    # Bulk operations
    path('bulk/update/', views.BulkUpdateView.as_view()),
    path('bulk/delete/', views.BulkDeleteView.as_view()),
    path(
    'priorities/',
    views.PriorityListCreateView.as_view()
),

path(
    'priorities/<int:pk>/',
    views.PriorityDetailView.as_view()
),

path(
    'issues/',
    views.IssueListCreateView.as_view()
),

path(
    'issues/<int:pk>/',
    views.IssueDetailView.as_view()
),
]

