import csv
import io
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction

from .calculos import (
    CALCULATED_FACTOR_NUMBERS,
    CSV_FACTOR_NUMBERS,
    calculate_factors,
    validate_factor_values,
)
from .models import (
    Calificacion,
    CargaArchivo,
    CargaDetalle,
    Corredor,
    Instrumento,
    LogAuditoria,
    Mercado,
    Usuario,
)

MERCADOS_VALIDOS = {"ACN", "CFI", "FM"}


def obtener_o_crear_corredor_usuario(perfil: Usuario) -> Corredor:
    """Garantiza que el usuario tenga un Corredor asignado para registros locales."""
    if perfil.corredor_id is not None:
        return perfil.corredor
    corredor, _ = Corredor.objects.get_or_create(
        identificador=f"LOCAL-{perfil.usuario.upper()}",
        defaults={
            "nombre": f"Corredora {perfil.usuario}",
            "activo": True,
        },
    )
    perfil.corredor = corredor
    perfil.save(update_fields=["corredor", "fecha_actualizacion"])
    return corredor


def resolver_instrumento(
    mercado: Mercado, codigo: str, corredor: Corredor | None = None
) -> Instrumento:
    """Busca un instrumento inscrito en Bolsa o crea/obtiene uno local no inscrito."""
    codigo_norm = codigo.strip().upper()
    inscrito = Instrumento.objects.filter(
        mercado=mercado,
        codigo=codigo_norm,
        corredor__isnull=True,
        activo=True,
    ).first()
    if inscrito:
        return inscrito

    if corredor is None:
        inst, _ = Instrumento.objects.get_or_create(
            mercado=mercado,
            codigo=codigo_norm,
            corredor=None,
            defaults={"nombre": codigo_norm, "es_no_inscrito": False, "activo": True},
        )
        return inst

    inst, _ = Instrumento.objects.get_or_create(
        mercado=mercado,
        codigo=codigo_norm,
        corredor=corredor,
        defaults={"nombre": codigo_norm, "es_no_inscrito": True, "activo": True},
    )
    return inst


def registrar_auditoria_calificacion(
    *,
    calificacion: Calificacion,
    usuario: Usuario,
    accion: str,
    valores_anteriores: Mapping[str, Any] | None = None,
    valores_nuevos: Mapping[str, Any] | None = None,
    origen_cambio: str = LogAuditoria.OrigenCambio.MANUAL,
    carga=None,
) -> LogAuditoria:
    return LogAuditoria.objects.create(
        usuario=usuario,
        carga=carga,
        entidad=LogAuditoria.Entidad.CALIFICACION,
        registro_id=str(calificacion.pk),
        accion=accion,
        valores_anteriores=dict(valores_anteriores) if valores_anteriores is not None else None,
        valores_nuevos=dict(valores_nuevos) if valores_nuevos is not None else None,
        origen_cambio=origen_cambio,
    )


def _parse_decimal(valor: str | None, campo: str) -> Decimal | None:
    if valor is None or str(valor).strip() == "":
        return None
    limpio = str(valor).strip().replace(",", ".")
    try:
        return Decimal(limpio)
    except InvalidOperation as exc:
        raise ValueError(f"Valor numérico inválido en '{campo}': {valor}") from exc


def procesar_carga_csv(
    archivo,
    auth_user,
    tipo_carga: str = CargaArchivo.TipoCarga.CSV_MONTOS,
) -> CargaArchivo:
    """Procesa un CSV de montos (DJ 1948) o factores con validación y auditoría."""
    if not archivo.name.lower().endswith(".csv"):
        raise ValidationError("El archivo debe tener extensión .csv.")

    try:
        contenido = archivo.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("El archivo debe estar codificado en UTF-8.") from exc

    primera_linea = contenido.splitlines()[0] if contenido.splitlines() else ""
    delimitador = ";" if ";" in primera_linea else ","
    reader = csv.DictReader(io.StringIO(contenido), delimiter=delimitador)

    columnas_base = {
        "mercado",
        "instrumento",
        "ejercicio",
        "fecha_pago",
        "secuencia_evento",
        "numero_dividendo",
        "tipo_sociedad",
    }
    cabeceras = {c.strip() for c in (reader.fieldnames or []) if c}
    if not columnas_base.issubset(cabeceras):
        faltantes = sorted(columnas_base - cabeceras)
        raise ValidationError(
            f"Faltan columnas obligatorias en el CSV: {', '.join(faltantes)}."
        )

    filas = list(reader)
    if not filas:
        raise ValidationError("El archivo CSV no contiene filas de datos.")

    perfil = Usuario.desde_auth_user(auth_user)
    corredor = obtener_o_crear_corredor_usuario(perfil)

    carga = CargaArchivo.objects.create(
        usuario=perfil,
        corredor=corredor,
        nombre_archivo=archivo.name[:255],
        tipo_carga=tipo_carga,
        estado=CargaArchivo.Estado.PENDIENTE,
        total_registros=len(filas),
    )
    carga.cambiar_estado(CargaArchivo.Estado.EN_PROCESO, perfil)

    insertados = 0
    actualizados = 0
    fallidos = 0

    for idx, fila_raw in enumerate(filas, start=2):
        fila = {
            k.strip(): (v.strip() if v is not None else "")
            for k, v in fila_raw.items()
            if k
        }
        try:
            with transaction.atomic():
                cod_mercado = fila["mercado"].upper()
                if cod_mercado not in MERCADOS_VALIDOS:
                    raise ValueError(
                        f"Mercado '{cod_mercado}' inválido (use ACN, CFI o FM)."
                    )
                mercado, _ = Mercado.objects.get_or_create(
                    codigo=cod_mercado,
                    defaults={"nombre": cod_mercado},
                )
                if not mercado.activo:
                    raise ValueError(f"El mercado '{cod_mercado}' está inactivo.")

                cod_inst = fila["instrumento"].upper()
                if not cod_inst:
                    raise ValueError("El campo 'instrumento' es obligatorio.")
                instrumento = resolver_instrumento(mercado, cod_inst, corredor=corredor)

                ejercicio = int(fila["ejercicio"])
                fecha_pago = date.fromisoformat(fila["fecha_pago"])
                secuencia_evento = int(fila["secuencia_evento"])
                if secuencia_evento <= 10000:
                    raise ValueError("secuencia_evento debe ser mayor a 10000.")

                numero_dividendo = int(fila.get("numero_dividendo") or 0)
                tipo_sociedad = fila["tipo_sociedad"].upper()
                if tipo_sociedad not in ("A", "C"):
                    raise ValueError("tipo_sociedad debe ser 'A' o 'C'.")

                defaults: dict[str, Any] = {
                    "creado_por": perfil,
                    "modificado_por": perfil,
                    "descripcion": fila.get("descripcion") or f"Carga masiva {archivo.name}",
                    "acogido_isfut": fila.get("acogido_isfut", "").lower()
                    in ("1", "true", "si", "sí"),
                    "valor_historico": _parse_decimal(
                        fila.get("valor_historico"), "valor_historico"
                    ),
                    "factor_actualizacion": _parse_decimal(
                        fila.get("factor_actualizacion"), "factor_actualizacion"
                    )
                    or Decimal("0.00000000"),
                    "estado": Calificacion.Estado.CONFIRMADA,
                    "certificado": fila.get("certificado") or None,
                    "tipo_ingreso": tipo_carga,
                    "eliminado": False,
                }

                if tipo_carga == CargaArchivo.TipoCarga.CSV_MONTOS:
                    montos_calc = {}
                    for n in CALCULATED_FACTOR_NUMBERS:
                        val_m = _parse_decimal(
                            fila.get(f"monto_{n}"), f"monto_{n}"
                        ) or Decimal("0")
                        defaults[f"monto_{n}"] = val_m
                        montos_calc[n] = val_m

                    resultado = calculate_factors(montos_calc)
                    if not resultado.is_valid:
                        raise ValueError(" | ".join(resultado.errors))

                    for n, val_f in resultado.factors.items():
                        defaults[f"factor_{n}"] = val_f
                else:
                    factores_csv = {}
                    for n in CSV_FACTOR_NUMBERS:
                        val_f = _parse_decimal(fila.get(f"factor_{n}"), f"factor_{n}")
                        defaults[f"factor_{n}"] = val_f
                        factores_csv[n] = val_f

                    errores_f = validate_factor_values(factores_csv)
                    if errores_f:
                        raise ValueError(" | ".join(errores_f))

                clave_identidad = {
                    "mercado": mercado,
                    "instrumento": instrumento,
                    "origen": Calificacion.Origen.CORREDOR,
                    "corredor": corredor,
                    "ejercicio": ejercicio,
                    "fecha_pago": fecha_pago,
                    "secuencia_evento": secuencia_evento,
                    "numero_dividendo": numero_dividendo,
                    "tipo_sociedad": tipo_sociedad,
                }

                existente = Calificacion.objects.filter(**clave_identidad).first()
                if existente:
                    for campo, valor in defaults.items():
                        if campo != "creado_por":
                            setattr(existente, campo, valor)
                    existente.full_clean()
                    existente.save()
                    calificacion = existente
                    accion_log = LogAuditoria.Accion.MODIFICAR
                    actualizados += 1
                else:
                    calificacion = Calificacion(**clave_identidad, **defaults)
                    calificacion.full_clean()
                    calificacion.save()
                    accion_log = LogAuditoria.Accion.CREAR
                    insertados += 1

                CargaDetalle.objects.create(
                    carga=carga,
                    calificacion=calificacion,
                    numero_fila=idx,
                    datos_raw=fila,
                    estado_fila=CargaDetalle.EstadoFila.PROCESADA,
                )

                registrar_auditoria_calificacion(
                    calificacion=calificacion,
                    usuario=perfil,
                    accion=accion_log,
                    valores_nuevos={
                        "instrumento": cod_inst,
                        "ejercicio": ejercicio,
                        "secuencia_evento": secuencia_evento,
                        "origen_carga": archivo.name,
                    },
                    origen_cambio=LogAuditoria.OrigenCambio.CARGA_MASIVA,
                    carga=carga,
                )

        except Exception as exc:
            fallidos += 1
            CargaDetalle.objects.create(
                carga=carga,
                calificacion=None,
                numero_fila=idx,
                datos_raw=fila,
                estado_fila=CargaDetalle.EstadoFila.ERROR,
                mensaje_error=str(exc),
            )

    carga.registros_insertados = insertados
    carga.registros_actualizados = actualizados
    carga.fallidos = fallidos
    carga.save(
        update_fields=[
            "registros_insertados",
            "registros_actualizados",
            "fallidos",
            "fecha_actualizacion",
        ]
    )
    carga.cambiar_estado(CargaArchivo.Estado.COMPLETADA, perfil)
    return carga