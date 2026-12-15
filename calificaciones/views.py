from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponseBadRequest, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.jwt_auth import jwt_or_session_required
from .calculos import CSV_FACTOR_NUMBERS, FACTOR_LABELS, calculate_factors
from .forms import AmountCalculationForm, QualificationEntryForm
from .models import Calificacion, CargaArchivo, LogAuditoria, Mercado, Usuario
from .services import (
    obtener_o_crear_corredor_usuario,
    procesar_carga_csv,
    registrar_auditoria_calificacion,
    resolver_instrumento,
)


MANUAL_FACTOR_LABELS = {
    34: 'Crédito por impuesto tasa adicional, Ex. Art. 21 LIR.',
    35: 'Tasa Efectiva del credito del FUT (TEF)',
    36: 'TASA EFECTIVA DEL CRÉDITO DEL FUNT (TEX)',
    37: 'DEVOLUCION DE CAPITAL ART.17 N° 7 LIR.',
    '19B': 'Ingreso no Constitutivo de Renta',
}
COMMERCIAL_YEARS = range(2020, 2031)
MARKET_CODES = {'ACN', 'CFI', 'FM'}


def _form_errors(form):
    return [
        str(error)
        for field_errors in form.errors.values()
        for error in field_errors
    ]


def _decimal_text(value):
    return format(value, 'f') if value is not None else ''


def _snapshot_calificacion(calificacion):
    return {
        'mercado': calificacion.mercado.codigo,
        'instrumento': calificacion.instrumento.codigo,
        'ejercicio': calificacion.ejercicio,
        'fecha_pago': calificacion.fecha_pago.isoformat(),
        'secuencia_evento': calificacion.secuencia_evento,
        'numero_dividendo': calificacion.numero_dividendo,
        'tipo_sociedad': calificacion.tipo_sociedad,
        'descripcion': calificacion.descripcion or '',
        'acogido_isfut': calificacion.acogido_isfut,
        'valor_historico': _decimal_text(calificacion.valor_historico),
        'factor_actualizacion': _decimal_text(calificacion.factor_actualizacion),
        'origen': calificacion.origen,
        'estado': calificacion.estado,
        'factores': {
            str(n): _decimal_text(getattr(calificacion, f'factor_{n}'))
            for n in range(8, 38)
        },
        'factores_extra': calificacion.factores_extra or {},
    }


def _calificacion_row(calificacion):
    return {
        'qualification': {
            'pk': calificacion.pk,
            'exercise': calificacion.ejercicio,
            'instrument': calificacion.instrumento.codigo,
            'payment_date': calificacion.fecha_pago,
            'description': calificacion.descripcion,
            'event_sequence': calificacion.secuencia_evento,
            'get_origin_display': calificacion.get_origen_display(),
        },
        'is_local': calificacion.corredor_id is not None,
        'estado': calificacion.get_estado_display(),
        'update_factor': _decimal_text(calificacion.factor_actualizacion),
        'factor_values': [
            _decimal_text(getattr(calificacion, f'factor_{number}'))
            for number in CSV_FACTOR_NUMBERS
        ],
        'isfut_isift': 'Sí' if calificacion.acogido_isfut else 'No',
    }


@login_required
def mantenedor(request):
    selected_market = request.GET.get('market', '')
    selected_origin = request.GET.get('origin', '')
    selected_year = request.GET.get('year', '')
    pending_only = request.GET.get('pending') == 'on'
    selected_year_value = ''

    if selected_market and selected_market not in MARKET_CODES:
        return HttpResponseBadRequest('El mercado seleccionado no es válido.')

    calificaciones = (
        Calificacion.objects.visible_to(request.user)
        .select_related('mercado', 'instrumento', 'corredor')
    )
    if selected_market:
        calificaciones = calificaciones.filter(mercado__codigo=selected_market)
    if selected_origin:
        if selected_origin == 'system':
            calificaciones = calificaciones.filter(
                origen__in=[Calificacion.Origen.BOLSA, Calificacion.Origen.SISTEMA]
            )
        elif selected_origin == 'broker':
            calificaciones = calificaciones.filter(
                origen__in=[Calificacion.Origen.CORREDOR, Calificacion.Origen.MANUAL]
            )
        else:
            return HttpResponseBadRequest('El origen seleccionado no es válido.')
    if selected_year:
        try:
            exercise = int(selected_year)
        except ValueError:
            return HttpResponseBadRequest('El período comercial no es válido.')
        if not 1 <= exercise <= 32767:
            return HttpResponseBadRequest('El período comercial no es válido.')
        calificaciones = calificaciones.filter(ejercicio=exercise)
        selected_year_value = exercise
    if pending_only:
        calificaciones = calificaciones.filter(
            estado__in=[
                Calificacion.Estado.BORRADOR,
                Calificacion.Estado.EN_PROCESO,
                Calificacion.Estado.INCOMPLETA,
            ]
        )

    grid_factor_fields = [
        (
            number,
            FACTOR_LABELS[number]
            if number in FACTOR_LABELS
            else MANUAL_FACTOR_LABELS[number],
        )
        for number in CSV_FACTOR_NUMBERS
    ]
    qualification_rows = [_calificacion_row(c) for c in calificaciones]
    return render(
        request,
        'calificaciones/mantenedor.html',
        {
            'factor_fields': FACTOR_LABELS.items(),
            'manual_factor_fields': MANUAL_FACTOR_LABELS.items(),
            'grid_factor_fields': grid_factor_fields,
            'amount_fields': range(8, 34),
            'amount_denominator_fields': range(8, 20),
            'amount_other_fields': range(20, 34),
            'commercial_years': COMMERCIAL_YEARS,
            'selected_market': selected_market,
            'selected_origin': selected_origin,
            'selected_year': selected_year_value,
            'pending_only': pending_only,
            'qualification_rows': qualification_rows,
            'result_count': len(qualification_rows),
            'display_name': request.user.get_full_name() or request.user.get_username(),
        },
    )


@jwt_or_session_required
@require_GET
def detalle_calificacion(request, pk):
    calificacion = get_object_or_404(
        Calificacion.objects.visible_to(request.user).select_related(
            'mercado', 'instrumento', 'corredor'
        ),
        pk=pk,
    )
    montos = {
        str(n): _decimal_text(getattr(calificacion, f'monto_{n}'))
        for n in range(8, 34)
    }
    tiene_montos = any(val != '' for val in montos.values())
    factores = {
        str(n): _decimal_text(getattr(calificacion, f'factor_{n}'))
        for n in range(8, 38)
    }
    extra = calificacion.factores_extra or {}
    if '19B' in extra:
        factores['19B'] = str(extra['19B'])

    return JsonResponse(
        {
            'id': calificacion.pk,
            'is_local': calificacion.corredor_id is not None,
            'origin_display': calificacion.get_origen_display(),
            'market': calificacion.mercado.codigo,
            'instrument': calificacion.instrumento.codigo,
            'description': calificacion.descripcion or '',
            'payment_date': calificacion.fecha_pago.isoformat(),
            'event_sequence': calificacion.secuencia_evento,
            'dividend_number': calificacion.numero_dividendo,
            'tipo_sociedad': calificacion.tipo_sociedad,
            'historical_value': _decimal_text(calificacion.valor_historico),
            'exercise': calificacion.ejercicio,
            'update_factor': _decimal_text(calificacion.factor_actualizacion),
            'isfut_isift': calificacion.acogido_isfut,
            'entry_mode': 'amounts' if tiene_montos else 'factors',
            'amounts': montos,
            'factors': factores,
        }
    )


@jwt_or_session_required
@require_POST
def calcular_factores(request):
    form = AmountCalculationForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'errors': _form_errors(form)}, status=400)

    calculation = calculate_factors(form.cleaned_data['amount_values'])
    if not calculation.is_valid:
        return JsonResponse({'errors': list(calculation.errors)}, status=422)

    return JsonResponse(
        {
            'denominator': _decimal_text(calculation.denominator),
            'factors': {
                str(number): _decimal_text(value)
                for number, value in calculation.factors.items()
            },
        }
    )


def _extraer_campos_formulario(values, perfil, corredor):
    mode = values['entry_mode']
    mercado, _ = Mercado.objects.get_or_create(
        codigo=values['market'],
        defaults={'nombre': values['market']},
    )
    instrumento = resolver_instrumento(mercado, values['instrument'], corredor=corredor)

    campos_montos = {
        f'monto_{n}': (values['amount_values'].get(n) if mode == 'amounts' else None)
        for n in range(8, 34)
    }
    campos_factores = {
        f'factor_{n}': values['factor_values'].get(n) for n in range(8, 38)
    }
    factor_19b = values['factor_values'].get('19B')
    factores_extra = {'19B': _decimal_text(factor_19b)} if factor_19b else None

    return {
        'mercado': mercado,
        'instrumento': instrumento,
        'ejercicio': values['exercise'],
        'fecha_pago': values['payment_date'],
        'secuencia_evento': values['event_sequence'],
        'numero_dividendo': values['dividend_number'] or 0,
        'tipo_sociedad': values['tipo_sociedad'],
        'descripcion': values['description'],
        'acogido_isfut': values['isfut_isift'],
        'valor_historico': values['historical_value'],
        'factor_actualizacion': values['update_factor'] or Decimal('0'),
        'factores_extra': factores_extra,
        **campos_montos,
        **campos_factores,
    }


@jwt_or_session_required
@require_POST
def ingresar_calificacion(request):
    form = QualificationEntryForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'errors': _form_errors(form)}, status=400)

    values = form.cleaned_data
    perfil = Usuario.desde_auth_user(request.user)
    corredor = obtener_o_crear_corredor_usuario(perfil)
    campos = _extraer_campos_formulario(values, perfil, corredor)

    try:
        with transaction.atomic():
            calificacion = Calificacion.objects.create(
                corredor=corredor,
                creado_por=perfil,
                origen=Calificacion.Origen.MANUAL,
                estado=Calificacion.Estado.CONFIRMADA,
                tipo_ingreso=Calificacion.TipoIngreso.MANUAL,
                **campos,
            )
            registrar_auditoria_calificacion(
                calificacion=calificacion,
                usuario=perfil,
                accion=LogAuditoria.Accion.CREAR,
                valores_nuevos=_snapshot_calificacion(calificacion),
            )
    except IntegrityError:
        return JsonResponse(
            {
                'errors': [
                    'Ya existe una calificación local con esa identidad para este corredor.'
                ]
            },
            status=409,
        )

    return JsonResponse(
        {
            'id': calificacion.pk,
            'message': 'La calificación se guardó correctamente.',
        },
        status=201,
    )


@jwt_or_session_required
@require_http_methods(['PUT'])
def modificar_calificacion(request, pk):
    calificacion = get_object_or_404(
        Calificacion.objects.visible_to(request.user).select_related(
            'mercado', 'instrumento', 'corredor'
        ),
        pk=pk,
    )
    put_data = QueryDict(request.body)
    form = QualificationEntryForm(put_data)
    if not form.is_valid():
        return JsonResponse({'errors': _form_errors(form)}, status=400)

    values = form.cleaned_data
    perfil = Usuario.desde_auth_user(request.user)
    corredor = obtener_o_crear_corredor_usuario(perfil)
    campos = _extraer_campos_formulario(values, perfil, corredor)

    try:
        with transaction.atomic():
            if calificacion.corredor_id == corredor.id_corredor:
                antes = _snapshot_calificacion(calificacion)
                for attr, val in campos.items():
                    setattr(calificacion, attr, val)
                calificacion.modificado_por = perfil
                calificacion.estado = Calificacion.Estado.CONFIRMADA
                calificacion.save()
                registrar_auditoria_calificacion(
                    calificacion=calificacion,
                    usuario=perfil,
                    accion=LogAuditoria.Accion.MODIFICAR,
                    valores_anteriores=antes,
                    valores_nuevos=_snapshot_calificacion(calificacion),
                )
                mensaje = 'La calificación se actualizó correctamente.'
            else:
                calificacion = Calificacion.objects.create(
                    corredor=corredor,
                    creado_por=perfil,
                    origen=Calificacion.Origen.MANUAL,
                    estado=Calificacion.Estado.CONFIRMADA,
                    tipo_ingreso=Calificacion.TipoIngreso.MANUAL,
                    **campos,
                )
                registrar_auditoria_calificacion(
                    calificacion=calificacion,
                    usuario=perfil,
                    accion=LogAuditoria.Accion.CREAR,
                    valores_nuevos=_snapshot_calificacion(calificacion),
                )
                mensaje = 'Se creó una versión local del corredor sobre el registro de Bolsa.'
    except IntegrityError:
        return JsonResponse(
            {
                'errors': [
                    'Ya existe otra calificación local con esa identidad para este corredor.'
                ]
            },
            status=409,
        )

    return JsonResponse({'id': calificacion.pk, 'message': mensaje}, status=200)


@jwt_or_session_required
@require_http_methods(['DELETE'])
def eliminar_calificacion(request, pk):
    calificacion = get_object_or_404(
        Calificacion.objects.visible_to(request.user).select_related(
            'mercado', 'instrumento', 'corredor'
        ),
        pk=pk,
    )
    perfil = Usuario.desde_auth_user(request.user)
    corredor = obtener_o_crear_corredor_usuario(perfil)

    if calificacion.corredor_id != corredor.id_corredor:
        return JsonResponse(
            {
                'errors': [
                    'Los registros globales de Bolsa o Sistema no se pueden eliminar.'
                ]
            },
            status=403,
        )

    with transaction.atomic():
        antes = _snapshot_calificacion(calificacion)
        calificacion.eliminado = True
        calificacion.modificado_por = perfil
        calificacion.save(update_fields=['eliminado', 'modificado_por', 'fecha_actualizacion'])
        registrar_auditoria_calificacion(
            calificacion=calificacion,
            usuario=perfil,
            accion=LogAuditoria.Accion.ELIMINAR,
            valores_anteriores=antes,
            valores_nuevos={'eliminado': True},
        )

    return JsonResponse({'message': 'La calificación fue eliminada correctamente.'})


@jwt_or_session_required
@require_POST
def cargar_csv(request):
    archivo = request.FILES.get('archivo_csv')
    tipo_carga = request.POST.get('tipo_carga', CargaArchivo.TipoCarga.CSV_MONTOS)

    if not archivo:
        messages.error(request, 'Debes seleccionar un archivo .csv antes de procesar.')
        return redirect('calificaciones')

    try:
        carga = procesar_carga_csv(archivo, request.user, tipo_carga=tipo_carga)
        messages.success(
            request,
            f'Carga #{carga.id_carga} completada: {carga.registros_insertados} insertados, '
            f'{carga.registros_actualizados} actualizados, {carga.fallidos} con error.',
        )
    except ValidationError as exc:
        messages.error(request, '; '.join(exc.messages))

    return redirect('calificaciones')