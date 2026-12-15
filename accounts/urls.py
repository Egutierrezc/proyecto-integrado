from django.contrib.auth import views as auth_views
from django.urls import path

from .forms import EmailAuthenticationForm
from . import views

urlpatterns = [
    path(
        '',
        views.WebLoginView.as_view(
            template_name='accounts/login.html',
            authentication_form=EmailAuthenticationForm,
        ),
        name='login',
    ),
    path('registro/', views.register, name='register'),
    path('api/jwt/login/', views.JWTLoginView.as_view(), name='jwt-login'),
    path('api/jwt/refresh/', views.JWTRefreshView.as_view(), name='jwt-refresh'),
    path('api/jwt/logout/', views.JWTLogoutView.as_view(), name='jwt-logout'),
    path('api/jwt/me/', views.JWTIdentityView.as_view(), name='jwt-me'),
    path('api/token/login/', views.TokenLoginView.as_view(), name='api-token-login'),
    path('api/token/logout/', views.TokenLogoutView.as_view(), name='api-token-logout'),
    path('api/token/me/', views.TokenIdentityView.as_view(), name='api-token-me'),
    path('panel/', views.dashboard, name='dashboard'),
    path('cerrar-sesion/', views.WebLogoutView.as_view(), name='logout'),
    path(
        'recuperar-contrasena/',
        auth_views.PasswordResetView.as_view(
            template_name='accounts/password_reset.html',
            extra_context={'reset_page': 'form'},
            email_template_name='accounts/password_reset_email.html',
            subject_template_name='accounts/password_reset_subject.txt',
            success_url='/recuperar-contrasena/enviado/',
        ),
        name='password_reset',
    ),
    path(
        'recuperar-contrasena/enviado/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='accounts/password_reset.html',
            extra_context={'reset_page': 'sent'},
        ),
        name='password_reset_done',
    ),
    path(
        'restablecer/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='accounts/password_reset.html',
            extra_context={'reset_page': 'confirm'},
            success_url='/restablecer/listo/',
        ),
        name='password_reset_confirm',
    ),
    path(
        'restablecer/listo/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='accounts/password_reset.html',
            extra_context={'reset_page': 'complete'},
        ),
        name='password_reset_complete',
    ),
]