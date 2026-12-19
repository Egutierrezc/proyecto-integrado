from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase

from calificaciones.models import Calificacion, Corredor, Instrumento, Mercado, Usuario


class HomeTests(TestCase):
    def setUp(self):
        self.mercado, _ = Mercado.objects.get_or_create(
            codigo='ACN',
            defaults={'nombre': 'Acciones'},
        )
        self.copec, _ = Instrumento.objects.get_or_create(
            mercado=self.mercado,
            codigo='COPEC',
            corredor=None,
            defaults={'nombre': 'COPEC', 'es_no_inscrito': False, 'activo': True},
        )
        self.enel, _ = Instrumento.objects.get_or_create(
            mercado=self.mercado,
            codigo='ENEL',
            corredor=None,
            defaults={'nombre': 'ENEL', 'es_no_inscrito': False, 'activo': True},
        )

    def test_home_requires_login(self):
        response = self.client.get('/home/')

        self.assertRedirects(response, '/?next=/home/')

    def test_home_shows_the_authenticated_user_and_no_example_tax_data(self):
        first_user = User.objects.create_user(username='ana')
        second_user = User.objects.create_user(username='otra-persona')
        self.client.force_login(first_user)

        response = self.client.get('/home/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'accounts/logout.js')
        self.assertContains(response, 'Hola, ana')
        self.assertContains(response, 'Calificaciones visibles')
        self.assertContains(response, 'Calificaciones recientes')
        self.assertContains(response, 'aria-label="Resumen de calificaciones"')
        self.assertContains(response, 'ana')
        self.assertNotContains(response, 'María González')
        self.assertNotContains(response, 'Bimestre 3')
        self.assertContains(response, 'Aún no hay calificaciones para mostrar.')
        self.assertContains(response, 'Ingresa la primera calificación')
        self.assertNotContains(response, 'Tus obligaciones')
        self.assertEqual(response.context['qualification_count'], 0)
        content = response.content.decode()
        self.assertNotIn('class="search-box"', content)

        self.client.force_login(second_user)
        response = self.client.get('/home/')

        self.assertContains(response, 'Hola, otra-persona')
        self.assertNotContains(response, 'Hola, ana')

    def test_home_shows_only_visible_qualifications_and_counts(self):
        user = User.objects.create_user(username='corredor')
        other_user = User.objects.create_user(username='otro-corredor')
        perfil_bolsa = Usuario.desde_auth_user(
            User.objects.create_user(username='bolsa_sys', is_superuser=True)
        )
        perfil_user = Usuario.desde_auth_user(user)
        perfil_other = Usuario.desde_auth_user(other_user)

        corredor_user = Corredor.objects.create(nombre='Corredor A', identificador='RUT-A')
        corredor_other = Corredor.objects.create(nombre='Corredor B', identificador='RUT-B')
        perfil_user.corredor = corredor_user
        perfil_user.save(update_fields=['corredor'])
        perfil_other.corredor = corredor_other
        perfil_other.save(update_fields=['corredor'])

        shared_key = {
            'mercado': self.mercado,
            'ejercicio': 2025,
            'fecha_pago': date(2025, 4, 1),
            'numero_dividendo': 0,
            'tipo_sociedad': Calificacion.TipoSociedad.ABIERTA,
        }

        system_override = Calificacion.objects.create(
            **shared_key,
            instrumento=self.copec,
            secuencia_evento=10001,
            corredor=None,
            creado_por=perfil_bolsa,
            origen=Calificacion.Origen.BOLSA,
        )
        broker_override = Calificacion.objects.create(
            **shared_key,
            instrumento=self.copec,
            secuencia_evento=10001,
            corredor=corredor_user,
            creado_por=perfil_user,
            origen=Calificacion.Origen.MANUAL,
            descripcion='Registro local',
        )
        system_record = Calificacion.objects.create(
            **shared_key,
            instrumento=self.enel,
            secuencia_evento=10002,
            corredor=None,
            creado_por=perfil_bolsa,
            origen=Calificacion.Origen.BOLSA,
        )
        falabella, _ = Instrumento.objects.get_or_create(
            mercado=self.mercado,
            codigo='FALABELLA',
            corredor=corredor_other,
            defaults={'nombre': 'FALABELLA', 'es_no_inscrito': True, 'activo': True},
        )
        Calificacion.objects.create(
            **shared_key,
            instrumento=falabella,
            secuencia_evento=10003,
            corredor=corredor_other,
            creado_por=perfil_other,
            origen=Calificacion.Origen.MANUAL,
        )

        self.client.force_login(user)
        response = self.client.get('/home/')

        self.assertEqual(response.context['qualification_count'], 2)
        self.assertEqual(response.context['broker_qualification_count'], 1)
        self.assertEqual(response.context['system_qualification_count'], 1)
        shown_ids = {item['instrument'] for item in response.context['recent_qualifications']}
        self.assertEqual(shown_ids, {'COPEC', 'ENEL'})
        self.assertNotIn(system_override.pk, [broker_override.pk, system_record.pk])
        self.assertContains(response, 'Registro local')
        self.assertNotContains(response, 'FALABELLA')