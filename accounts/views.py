import logging

from collections.abc import Mapping
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError

from .forms import SignUpForm
from .jwt_auth import SessionJWTAuthentication
from .jwt_sessions import (
    clear_jwt_cookies,
    create_jwt_session,
    revoke_jwt_session,
    rotate_refresh_token,
    set_jwt_cookies,
)


logger = logging.getLogger(__name__)
JWT_SESSION_LIFETIME = timedelta(days=7)


def _authenticate_credentials(request, username, password):
    identifier = username.strip()
    user = authenticate(
        request=request,
        username=identifier,
        password=password,
    )
    if user is None and '@' in identifier:
        account = (
            User.objects.filter(email__iexact=identifier)
            .only('username')
            .first()
        )
        if account is not None:
            user = authenticate(
                request=request,
                username=account.get_username(),
                password=password,
            )
    return user


def _issue_web_tokens(request, response):
    request.session.set_expiry(int(JWT_SESSION_LIFETIME.total_seconds()))
    _, access, refresh = create_jwt_session(request.user, request)
    return set_jwt_cookies(response, access, refresh)


@login_required
def dashboard(request):
    return redirect('home')


def register(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
        
    if request.method == 'POST':
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            response = redirect('home')
            return _issue_web_tokens(request, response)
    else:
        form = SignUpForm()
        
    return render(request, 'accounts/register.html', {'form': form})


class WebLogoutView(LogoutView):
    def post(self, request, *args, **kwargs):
        revoke_jwt_session(
            request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
            or request.COOKIES.get(settings.JWT_ACCESS_COOKIE_NAME)
        )
        if request.user.is_authenticated:
            Token.objects.filter(user=request.user).delete()
        response = super().post(request, *args, **kwargs)
        return clear_jwt_cookies(response)


class WebLoginView(LoginView):
    def form_valid(self, form):
        response = super().form_valid(form)
        return _issue_web_tokens(self.request, response)

    def form_invalid(self, form):
        response = super().form_invalid(form)
        if form.non_field_errors():
            logger.warning('Inicio de sesión rechazado: credenciales inválidas.')
            response.status_code = 401
        return response


class TokenLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response(
                {'detail': 'Envía un objeto con usuario y contraseña.'},
                status=400,
            )

        username = request.data.get('username')
        password = request.data.get('password')
        if (
            not isinstance(username, str)
            or not username.strip()
            or not isinstance(password, str)
            or not password
        ):
            return Response(
                {'detail': 'El usuario y la contraseña son obligatorios.'},
                status=400,
            )

        user = _authenticate_credentials(request, username, password)
        if user is None:
            return Response(
                {'detail': 'Usuario o contraseña inválidos.'},
                status=401,
            )

        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'user': {
                'id': user.pk,
                'username': user.get_username(),
            },
        })


class TokenLogoutView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        request.auth.delete()
        return Response({'detail': 'Sesión cerrada.'})


class TokenIdentityView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            'id': request.user.pk,
            'username': request.user.get_username(),
        })


class JWTLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if not isinstance(request.data, Mapping):
            return Response(
                {'detail': 'Envía un objeto con usuario y contraseña.'},
                status=400,
            )
        username = request.data.get('username')
        password = request.data.get('password')
        if (
            not isinstance(username, str)
            or not username.strip()
            or not isinstance(password, str)
            or not password
        ):
            return Response(
                {'detail': 'El usuario y la contraseña son obligatorios.'},
                status=400,
            )

        user = _authenticate_credentials(request, username, password)
        if user is None:
            return Response(
                {'detail': 'Usuario o contraseña inválidos.'},
                status=401,
            )

        session, access, refresh = create_jwt_session(user, request)
        response = Response(
            {
                'access': str(access),
                'token_type': 'Bearer',
                'expires_in': int(
                    settings.SIMPLE_JWT['ACCESS_TOKEN_LIFETIME'].total_seconds()
                ),
                'user': {
                    'id': user.pk,
                    'username': user.get_username(),
                },
                'session_id': str(session.pk),
            }
        )
        return set_jwt_cookies(response, access, refresh)


@method_decorator(csrf_protect, name='dispatch')
class JWTRefreshView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        body_refresh = (
            request.data.get('refresh')
            if isinstance(request.data, Mapping)
            else None
        )
        raw_refresh = (
            request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
            or body_refresh
        )
        try:
            session, access, refresh = rotate_refresh_token(raw_refresh)
        except TokenError:
            response = Response(
                {'detail': 'El refresh token falta, expiró o no es válido.'},
                status=401,
            )
            return clear_jwt_cookies(response)

        response = Response(
            {
                'access': str(access),
                'token_type': 'Bearer',
                'expires_in': int(
                    settings.SIMPLE_JWT['ACCESS_TOKEN_LIFETIME'].total_seconds()
                ),
            }
        )
        return set_jwt_cookies(response, access, refresh)


@method_decorator(csrf_protect, name='dispatch')
class JWTLogoutView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        body_refresh = (
            request.data.get('refresh')
            if isinstance(request.data, Mapping)
            else None
        )
        raw_token = (
            request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
            or request.COOKIES.get(settings.JWT_ACCESS_COOKIE_NAME)
            or body_refresh
            or request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
        )
        if not revoke_jwt_session(raw_token):
            response = Response(
                {'detail': 'No existe una sesión JWT válida para cerrar.'},
                status=401,
            )
            return clear_jwt_cookies(response)
        return clear_jwt_cookies(Response({'detail': 'Sesión JWT cerrada.'}))


class JWTIdentityView(APIView):
    authentication_classes = [SessionJWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(
            {
                'id': request.user.pk,
                'username': request.user.get_username(),
                'session_id': str(request.jwt_session.pk),
            }
        )