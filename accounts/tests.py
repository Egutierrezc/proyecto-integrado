from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .forms import SignUpForm
from .models import JWTSession

class AuthenticationFlowTests(TestCase):
    def test_login_page_has_branded_form(self):
        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Inicia sesión en tu cuenta')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, '<a class="button button-secondary" href="/registro/">Crear una cuenta</a>', html=True)

    def test_dashboard_requires_login_and_login_succeeds(self):
        User.objects.create_user(
            username='persona',
            email='persona@empresa.com',
            password='UnaClaveLarga!2026',
        )

        self.assertRedirects(self.client.get('/panel/'), '/?next=/panel/')

        response = self.client.post(
            '/',
            {'username': 'PERSONA@empresa.com', 'password': 'UnaClaveLarga!2026'},
        )
        self.assertRedirects(response, '/home/')
        self.assertContains(self.client.get('/home/'), 'Hola, persona')

    def test_web_login_returns_unauthorized_and_logs_invalid_credentials(self):
        User.objects.create_user(
            username='persona',
            email='persona@empresa.com',
            password='UnaClaveLarga!2026',
        )

        with self.assertLogs('accounts.views', level='WARNING') as logs:
            response = self.client.post(
                '/',
                {'username': 'persona@empresa.com', 'password': 'incorrecta'},
            )

        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertContains(response, 'contraseña', status_code=401)
        self.assertEqual(
            logs.output,
            ['WARNING:accounts.views:Inicio de sesión rechazado: credenciales inválidas.'],
        )

    def test_registration_signs_user_in_and_redirects_to_home(self):
        response = self.client.post(
            '/registro/',
            {
                'username': 'nuevapersona',
                'email': 'nueva@empresa.com',
                'password1': 'UnaClaveLarga!2026',
                'password2': 'UnaClaveLarga!2026',
            },
        )

        self.assertRedirects(response, '/home/')
        self.assertContains(self.client.get('/home/'), 'Hola, nuevapersona')
        self.assertTrue(
            JWTSession.objects.filter(user__username='nuevapersona').exists()
        )

    def test_registration_rejects_username_over_twenty_characters(self):
        response = self.client.post(
            '/registro/',
            {
                'username': 'abcdefghijklmnopqrstu',
                'email': 'nueva@empresa.com',
                'password1': 'UnaClaveLarga!2026',
                'password2': 'UnaClaveLarga!2026',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('username', response.context['form'].errors)
        self.assertFalse(User.objects.filter(email='nueva@empresa.com').exists())

    def test_registration_accepts_username_of_twenty_characters(self):
        form = SignUpForm(
            data={
                'username': 'usuarioejemploabcdef',
                'email': 'veinte@empresa.com',
                'password1': 'UnaClaveLarga!2026',
                'password2': 'UnaClaveLarga!2026',
            }
        )

        self.assertEqual(len(form.data['username']), 20)
        self.assertTrue(form.is_valid(), form.errors)

    def test_registration_rejects_numbers_spaces_and_symbols_in_username(self):
        for username in ('usuario123', 'usuario_nombre', 'usuario-nombre', 'usuario nombre'):
            with self.subTest(username=username):
                form = SignUpForm(
                    data={
                        'username': username,
                        'email': 'nuevo@empresa.com',
                        'password1': 'UnaClaveLarga!2026',
                        'password2': 'UnaClaveLarga!2026',
                    }
                )

                self.assertFalse(form.is_valid())
                self.assertIn('username', form.errors)

    def test_registration_rejects_duplicate_email_ignoring_case(self):
        User.objects.create_user(
            username='usuarioexistente',
            email='registrado@empresa.com',
            password='UnaClaveLarga!2026',
        )
        form = SignUpForm(
            data={
                'username': 'usuarionuevo',
                'email': 'REGISTRADO@EMPRESA.COM',
                'password1': 'UnaClaveLarga!2026',
                'password2': 'UnaClaveLarga!2026',
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)

    def test_web_login_sets_persistent_jwt_cookies_and_logout_revokes_session(self):
        user = User.objects.create_user(
            username='token-persona',
            email='token-persona@empresa.com',
            password='UnaClaveLarga!2026',
        )

        login_response = self.client.post(
            '/',
            {'username': 'TOKEN-PERSONA@EMPRESA.COM', 'password': 'UnaClaveLarga!2026'},
        )
        response = self.client.get('/home/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'accounts/logout.js')
        session = JWTSession.objects.get(user=user)
        self.assertGreater(session.expires_at, timezone.now())
        self.assertTrue(session.django_session_key)
        self.assertEqual(
            login_response.cookies['tribu_refresh']['max-age'],
            7 * 24 * 60 * 60,
        )
        self.assertEqual(
            login_response.cookies['sessionid']['max-age'],
            7 * 24 * 60 * 60,
        )
        self.assertTrue(login_response.cookies['tribu_refresh']['httponly'])
        self.assertTrue(login_response.cookies['tribu_access']['httponly'])

        response = self.client.post('/cerrar-sesion/')

        self.assertRedirects(response, '/')
        self.assertFalse(Token.objects.filter(user=user).exists())
        session.refresh_from_db()
        self.assertIsNotNone(session.revoked_at)
        self.assertEqual(response.cookies['tribu_refresh']['max-age'], 0)

    def test_login_rejects_email_over_fifty_and_password_over_twenty_characters(self):
        response = self.client.post(
            '/',
            {
                'username': f"persona@{'a' * 45}.com",
                'password': 'UnaClaveDeMasDe20Caracteres',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('username', response.context['form'].errors)
        self.assertIn('password', response.context['form'].errors)
        self.assertContains(response, 'maxlength="50"', count=1)
        self.assertContains(response, 'maxlength="20"', count=1)

    def test_password_reset_page_renders(self):
        response = self.client.get('/recuperar-contrasena/')

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/password_reset.html')
        self.assertContains(response, '¿Olvidaste tu contraseña?')
        self.assertContains(response, 'Volver a estar al día')
        self.assertContains(response, 'Volver al inicio')
        self.assertContains(response, 'No te preocupes. Ingresa tu correo y te enviaremos las instrucciones.')

    def test_password_reset_status_pages_share_one_template(self):
        responses = (
            self.client.get('/recuperar-contrasena/enviado/'),
            self.client.get('/restablecer/invalid/invalid-token/'),
            self.client.get('/restablecer/listo/'),
        )

        for response in responses:
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(response, 'accounts/password_reset.html')

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_password_reset_sends_recovery_link(self):
        User.objects.create_user(
            username='persona',
            email='persona@empresa.com',
            password='UnaClaveLarga!2026',
        )

        response = self.client.post(
            '/recuperar-contrasena/',
            {'email': 'persona@empresa.com'},
        )

        self.assertRedirects(response, '/recuperar-contrasena/enviado/')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('/restablecer/', mail.outbox[0].body)


class TokenAuthenticationApiTests(APITestCase):
    def setUp(self):
        self.username = 'api-persona'
        self.password = 'UnaClaveLarga!2026'
        self.user = User.objects.create_user(
            username=self.username,
            email='api-persona@empresa.com',
            password=self.password,
        )

    def test_login_returns_persisted_token_and_password_is_hashed(self):
        response = self.client.post(
            '/api/token/login/',
            {'username': self.username, 'password': self.password},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        token = Token.objects.get(user=self.user)
        self.assertEqual(response.data['token'], token.key)
        self.assertNotEqual(self.user.password, self.password)
        self.assertTrue(self.user.check_password(self.password))

    def test_login_accepts_email_and_rejects_invalid_password(self):
        response = self.client.post(
            '/api/token/login/',
            {'username': 'API-PERSONA@EMPRESA.COM', 'password': self.password},
            format='json',
        )
        self.assertEqual(response.status_code, 200)

        Token.objects.filter(user=self.user).delete()
        response = self.client.post(
            '/api/token/login/',
            {'username': self.username, 'password': 'incorrecta'},
            format='json',
        )

        self.assertEqual(response.status_code, 401)
        self.assertFalse(Token.objects.filter(user=self.user).exists())

    def test_login_reuses_existing_token(self):
        old_token = Token.objects.create(user=self.user)

        response = self.client.post(
            '/api/token/login/',
            {'username': self.username, 'password': self.password},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['token'], old_token.key)
        self.assertEqual(Token.objects.filter(user=self.user).count(), 1)

    def test_logout_deletes_token_and_invalidates_authenticated_requests(self):
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

        self.assertEqual(self.client.get('/api/token/me/').status_code, 200)
        response = self.client.post('/api/token/logout/', format='json')

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Token.objects.filter(user=self.user).exists())
        self.assertEqual(self.client.get('/api/token/me/').status_code, 401)

    def test_protected_endpoint_requires_a_valid_token(self):
        response = self.client.get('/api/token/me/')

        self.assertEqual(response.status_code, 401)


class JWTAuthenticationApiTests(APITestCase):
    def setUp(self):
        self.username = 'jwt-persona'
        self.password = 'UnaClaveLarga!2026'
        self.user = User.objects.create_user(
            username=self.username,
            email='jwt-persona@empresa.com',
            password=self.password,
        )

    def login(self):
        return self.client.post(
            '/api/jwt/login/',
            {'username': self.username, 'password': self.password},
            format='json',
        )

    def test_login_returns_access_and_sets_persistent_refresh_cookie(self):
        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)
        self.assertEqual(response.data['token_type'], 'Bearer')
        self.assertEqual(response.data['expires_in'], 15 * 60)
        self.assertTrue(response.cookies['tribu_refresh']['httponly'])
        self.assertEqual(
            response.cookies['tribu_refresh']['max-age'],
            7 * 24 * 60 * 60,
        )
        session = JWTSession.objects.get(user=self.user)
        self.assertEqual(response.data['session_id'], str(session.pk))

    def test_identity_requires_valid_unexpired_access_token_and_session(self):
        missing = self.client.get('/api/jwt/me/')
        self.assertEqual(missing.status_code, 401)

        login_response = self.login()
        access = login_response.data['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual(self.client.get('/api/jwt/me/').status_code, 200)

        expired = RefreshToken.for_user(self.user).access_token
        expired['sid'] = str(JWTSession.objects.get(user=self.user).pk)
        expired.set_exp(from_time=timezone.now() - timedelta(minutes=16))
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {expired}')
        self.assertEqual(self.client.get('/api/jwt/me/').status_code, 401)

    def test_refresh_rotates_refresh_token_and_revoked_token_cannot_authenticate(self):
        login_response = self.login()
        original_refresh = login_response.cookies['tribu_refresh'].value
        session = JWTSession.objects.get(user=self.user)

        refresh_response = self.client.post('/api/jwt/refresh/', format='json')

        self.assertEqual(refresh_response.status_code, 200)
        self.assertIn('access', refresh_response.data)
        rotated_refresh = refresh_response.cookies['tribu_refresh'].value
        self.assertNotEqual(rotated_refresh, original_refresh)
        session.refresh_from_db()
        self.assertNotEqual(
            session.refresh_jti,
            RefreshToken(original_refresh, verify=False)['jti'],
        )

        with self.assertRaises(TokenError):
            RefreshToken(original_refresh)

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {refresh_response.data['access']}"
        )
        self.assertEqual(self.client.get('/api/jwt/me/').status_code, 200)

    def test_cookie_refresh_requires_csrf_protection(self):
        client = APITestCase.client_class(enforce_csrf_checks=True)
        client.get('/')
        login_response = client.post(
            '/api/jwt/login/',
            {'username': self.username, 'password': self.password},
            format='json',
        )
        self.assertEqual(login_response.status_code, 200)

        rejected = client.post('/api/jwt/refresh/', format='json')
        self.assertEqual(rejected.status_code, 403)

        csrf_token = client.cookies['csrftoken'].value
        accepted = client.post(
            '/api/jwt/refresh/',
            format='json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(accepted.status_code, 200)

    def test_logout_revokes_session_and_invalidates_access_token(self):
        login_response = self.login()
        access = login_response.data['access']
        session = JWTSession.objects.get(user=self.user)
        self.client.cookies.clear()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')

        response = self.client.post('/api/jwt/logout/', format='json')

        self.assertEqual(response.status_code, 200)
        session.refresh_from_db()
        self.assertIsNotNone(session.revoked_at)
        self.assertEqual(self.client.get('/api/jwt/me/').status_code, 401)

    def test_invalid_credentials_and_invalid_refresh_return_unauthorized(self):
        response = self.client.post(
            '/api/jwt/login/',
            {'username': self.username, 'password': 'incorrecta'},
            format='json',
        )
        self.assertEqual(response.status_code, 401)

        response = self.client.post('/api/jwt/refresh/', format='json')
        self.assertEqual(response.status_code, 401)

        login_response = self.login()
        expired_refresh = RefreshToken(
            login_response.cookies['tribu_refresh'].value,
            verify=False,
        )
        expired_refresh.set_exp(
            from_time=timezone.now() - timedelta(days=8)
        )
        self.client.cookies['tribu_refresh'] = str(expired_refresh)
        response = self.client.post('/api/jwt/refresh/', format='json')
        self.assertEqual(response.status_code, 401)

        response = self.client.post(
            '/api/jwt/refresh/',
            {'refresh': 'invalid-token'},
            format='json',
        )
        self.assertEqual(response.status_code, 401)

    def test_jwt_access_token_authorizes_protected_calculation_endpoint(self):
        amounts = {
            f'amount_{number}': '0'
            for number in range(8, 34)
        }
        amounts['amount_8'] = '1'
        unauthenticated = self.client.post(
            '/calificaciones/calcular/',
            amounts,
        )
        self.assertEqual(unauthenticated.status_code, 401)

        login_response = self.login()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login_response.data['access']}"
        )
        response = self.client.post('/calificaciones/calcular/', amounts)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['factors']['8'], '1.00000000')
