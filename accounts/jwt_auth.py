from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from .models import JWTSession


def _validated_access_session(raw_token):
    try:
        token = AccessToken(raw_token)
    except TokenError as exc:
        raise AuthenticationFailed('El access token es inválido o expiró.') from exc

    session = (
        JWTSession.objects.select_related('user')
        .filter(
            id=token.get('sid'),
            user_id=token.get('user_id'),
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if session is None or not session.user.is_active:
        raise AuthenticationFailed('La sesión JWT fue revocada o expiró.')
    return session, token


class SessionJWTAuthentication(BaseAuthentication):
    def authenticate_header(self, request):
        return 'Bearer'

    def authenticate(self, request):
        authorization = get_authorization_header(request).split()
        if authorization:
            if (
                len(authorization) != 2
                or authorization[0].lower() != b'bearer'
            ):
                raise AuthenticationFailed(
                    'Usa el esquema Authorization: Bearer <access-token>.'
                )
            raw_token = authorization[1]
        else:
            raw_token = request.COOKIES.get(settings.JWT_ACCESS_COOKIE_NAME)

        if not raw_token:
            return None

        session, token = _validated_access_session(raw_token)
        request.jwt_session = session
        return session.user, token


def jwt_or_session_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        authorization = get_authorization_header(request)
        has_access_cookie = settings.JWT_ACCESS_COOKIE_NAME in request.COOKIES
        if authorization or has_access_cookie:
            try:
                authenticated = SessionJWTAuthentication().authenticate(request)
            except AuthenticationFailed as exc:
                return JsonResponse({'detail': str(exc.detail)}, status=401)

            if authenticated is None:
                return JsonResponse(
                    {'detail': 'Se requiere un access token válido.'},
                    status=401,
                )
            request.user, request.auth = authenticated
        elif not request.user.is_authenticated:
            return JsonResponse(
                {'detail': 'Autenticación requerida.'},
                status=401,
            )

        return view(request, *args, **kwargs)

    return wrapped
