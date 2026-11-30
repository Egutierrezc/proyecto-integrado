from collections.abc import Mapping
from typing import Any

from .models import Calificacion, Corredor, Instrumento, LogAuditoria, Mercado, Usuario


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