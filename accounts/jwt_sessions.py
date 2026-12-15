import uuid
from datetime import datetime, timezone as datetime_timezone

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import JWTSession


def _token_expiry(token):
    return datetime.fromtimestamp(token['exp'], tz=datetime_timezone.utc)


def create_jwt_session(user, request):
    refresh = RefreshToken.for_user(user)
    session_id = uuid.uuid4()
    refresh['sid'] = str(session_id)
    access = refresh.access_token
    meta = request.META
    with transaction.atomic():
        session = JWTSession.objects.create(
            id=session_id,
            user=user,
            refresh_jti=refresh['jti'],
            django_session_key=request.session.session_key or '',
            user_agent=meta.get('HTTP_USER_AGENT', '')[:500],
            ip_address=meta.get('REMOTE_ADDR') or None,
            expires_at=_token_expiry(refresh),
        )
    return session, access, refresh


def rotate_refresh_token(raw_refresh):
    refresh = RefreshToken(raw_refresh)
    session_id = refresh.get('sid')
    if not session_id:
        raise TokenError('El refresh token no tiene una sesión asociada.')

    with transaction.atomic():
        session = (
            JWTSession.objects.select_for_update()
            .filter(
                id=session_id,
                user_id=refresh.get(api_settings.USER_ID_CLAIM),
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            )
            .first()
        )
        if session is None or session.refresh_jti != refresh['jti']:
            raise TokenError('El refresh token ya no está vigente.')

        refresh.blacklist()
        new_refresh = RefreshToken.for_user(session.user)
        new_refresh['sid'] = str(session.pk)
        session.refresh_jti = new_refresh['jti']
        session.expires_at = _token_expiry(new_refresh)
        session.save(
            update_fields=('refresh_jti', 'expires_at', 'last_refreshed_at')
        )

    return session, new_refresh.access_token, new_refresh


def revoke_jwt_session(raw_token):
    if not raw_token:
        return False
    try:
        try:
            token = RefreshToken(raw_token)
        except TokenError:
            token = AccessToken(raw_token)
    except TokenError:
        return False

    session_id = token.get('sid')
    if not session_id:
        return False

    with transaction.atomic():
        session = (
            JWTSession.objects.select_for_update()
            .filter(id=session_id, revoked_at__isnull=True)
            .first()
        )
        if session is None:
            return False
        session.revoked_at = timezone.now()
        session.save(update_fields=('revoked_at',))
        if isinstance(token, RefreshToken):
            token.blacklist()
    return True


def set_jwt_cookies(response, access, refresh):
    cookie_secure = getattr(
        settings,
        'JWT_COOKIE_SECURE',
        not settings.DEBUG,
    )
    access_lifetime = api_settings.ACCESS_TOKEN_LIFETIME
    refresh_lifetime = api_settings.REFRESH_TOKEN_LIFETIME
    common = {
        'httponly': True,
        'secure': cookie_secure,
        'samesite': 'Lax',
    }
    response.set_cookie(
        settings.JWT_ACCESS_COOKIE_NAME,
        str(access),
        max_age=int(access_lifetime.total_seconds()),
        path='/',
        **common,
    )
    response.set_cookie(
        settings.JWT_REFRESH_COOKIE_NAME,
        str(refresh),
        max_age=int(refresh_lifetime.total_seconds()),
        path='/',
        **common,
    )
    return response


def clear_jwt_cookies(response):
    response.delete_cookie(
        settings.JWT_ACCESS_COOKIE_NAME,
        path='/',
        samesite='Lax',
    )
    response.delete_cookie(
        settings.JWT_REFRESH_COOKIE_NAME,
        path='/',
        samesite='Lax',
    )
    return response
