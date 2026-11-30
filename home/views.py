from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import render
from rest_framework.authtoken.models import Token

from calificaciones.models import Calificacion


@login_required
def index(request):
    token, _ = Token.objects.get_or_create(user=request.user)
    display_name = request.user.get_full_name() or request.user.get_username()
    visible = Calificacion.objects.visible_to(request.user).select_related('instrumento')
    counts = visible.aggregate(
        total=Count('pk'),
        broker=Count(
            'pk',
            filter=Q(origen__in=[Calificacion.Origen.CORREDOR, Calificacion.Origen.MANUAL]),
        ),
        system=Count(
            'pk',
            filter=Q(origen__in=[Calificacion.Origen.BOLSA, Calificacion.Origen.SISTEMA]),
        ),
    )
    recent_qualifications = [
        {
            'instrument': c.instrumento.codigo,
            'exercise': c.ejercicio,
            'payment_date': c.fecha_pago,
            'description': c.descripcion,
            'origin': (
                'broker'
                if c.origen in (Calificacion.Origen.CORREDOR, Calificacion.Origen.MANUAL)
                else 'system'
            ),
            'get_origin_display': c.get_origen_display(),
        }
        for c in visible.order_by('-fecha_creacion', '-pk')[:5]
    ]
    return render(
        request,
        'home/index.html',
        {
            'api_token': token.key,
            'display_name': display_name,
            'qualification_count': counts['total'],
            'broker_qualification_count': counts['broker'],
            'system_qualification_count': counts['system'],
            'recent_qualifications': recent_qualifications,
        },
    )