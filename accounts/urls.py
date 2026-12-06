from django.contrib.auth import views as auth_views
from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('connexion/', views.PlatformLoginView.as_view(
        template_name='registration/login.html',
        redirect_authenticated_user=True,
    ), name='login'),
    path('deconnexion/', auth_views.LogoutView.as_view(next_page='home'), name='logout'),
    path('inscription/', views.SignUpView.as_view(), name='register'),
    path('inscription/', views.SignUpView.as_view(), name='signup'),
    path('espace/', views.dashboard, name='dashboard'),
    path('gestion-roles/', views.role_management, name='role-management'),
    path(
        'gestion-roles/<int:user_id>/',
        views.review_role_request,
        name='review-role-request',
    ),
    path('profil/', views.profile, name='profile'),
    path('profil/modifier/', views.profile_edit, name='profile-edit'),
    path('profil/modifier/', views.profile_edit, name='profile-update'),
    path('profil/supprimer/', views.delete_account, name='delete-account'),
    path('profil/supprimer/', views.delete_account, name='delete-user'),
    path('profil/<str:username>/', views.profile, name='profile-detail'),
]