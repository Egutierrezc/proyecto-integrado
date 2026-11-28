import operator
from decimal import Decimal
from functools import reduce
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Exists, F, OuterRef, Q, Value
from django.db.models.functions import Coalesce


class Corredor(models.Model):
    id_corredor = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=150)
    identificador = models.CharField(
        max_length=100,
        unique=True,
        help_text="RUT o ID tributario SII oficial de la corredora",
    )
    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "corredor"
        verbose_name = "Corredor"
        verbose_name_plural = "Corredores"

    def __str__(self) -> str:
        return f"{self.nombre} ({self.identificador})"


class Usuario(models.Model):
    id_usuario = models.AutoField(primary_key=True)
    auth_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="perfil_tribu",
        help_text="Vínculo con django.contrib.auth.models.User para sesiones y tokens",
    )
    corredor = models.ForeignKey(
        Corredor,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        db_column="id_corredor",
        related_name="usuarios",
        help_text="NULL = Administrador global / Operador Bolsa",
    )
    usuario = models.CharField(max_length=100, unique=True)
    correo = models.EmailField(max_length=150, unique=True)
    password_hash = models.CharField(max_length=255)
    rol = models.CharField(max_length=50, default="OPERADOR")
    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "usuario"
        indexes = [
            models.Index(fields=["corredor", "activo"], name="idx_usuario_corredor"),
        ]

    def __str__(self) -> str:
        return self.usuario

    @classmethod
    def desde_auth_user(cls, auth_user) -> "Usuario":
        """Obtiene o crea automáticamente el perfil Usuario v5.5 desde request.user."""
        perfil = cls.objects.filter(auth_user=auth_user).select_related("corredor").first()
        if perfil:
            return perfil
        perfil, _ = cls.objects.get_or_create(
            usuario=auth_user.get_username(),
            defaults={
                "auth_user": auth_user,
                "correo": auth_user.email or f"{auth_user.get_username()}@tribu.local",
                "password_hash": auth_user.password,
                "rol": "ADMIN" if auth_user.is_superuser else "OPERADOR",
                "activo": auth_user.is_active,
            },
        )
        if perfil.auth_user_id is None:
            perfil.auth_user = auth_user
            perfil.save(update_fields=["auth_user", "fecha_actualizacion"])
        return perfil


class Mercado(models.Model):
    id_mercado = models.AutoField(primary_key=True)
    codigo = models.CharField(max_length=10, unique=True, help_text="ACN, CFI, FM")
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(default="")
    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mercado"

    def __str__(self) -> str:
        return f"{self.codigo} - {self.nombre}"


class Instrumento(models.Model):
    id_instrumento = models.AutoField(primary_key=True)
    mercado = models.ForeignKey(
        Mercado,
        on_delete=models.RESTRICT,
        db_column="id_mercado",
        related_name="instrumentos",
    )
    corredor = models.ForeignKey(
        Corredor,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        db_column="id_corredor",
        related_name="instrumentos_no_inscritos",
        help_text="NULL = Inscrito en Bolsa; NOT NULL = No inscrito local del corredor",
    )
    codigo = models.CharField(max_length=50)
    nombre = models.CharField(max_length=150)
    es_no_inscrito = models.BooleanField(default=False)
    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    ambito_corredor = models.GeneratedField(
        expression=Coalesce(F("corredor"), Value(0)),
        output_field=models.IntegerField(),
        db_persist=True,
    )

    class Meta:
        db_table = "instrumento"
        constraints = [
            models.UniqueConstraint(
                fields=["mercado", "codigo", "ambito_corredor"],
                name="uq_instrumento_ambito",
            ),
            models.CheckConstraint(
                condition=(
                    Q(es_no_inscrito=False, corredor__isnull=True)
                    | Q(es_no_inscrito=True, corredor__isnull=False)
                ),
                name="ck_inst_no_inscrito",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.mercado.codigo}] {self.codigo}"


class CalificacionQuerySet(models.QuerySet):
    def activas(self):
        return self.filter(eliminado=False)

    def visible_to(self, auth_user):
        if not auth_user or not auth_user.is_authenticated:
            return self.none()

        perfil = Usuario.desde_auth_user(auth_user)
        qs = self.activas()

        if perfil.corredor_id is None:
            return qs

        override_local = self.model.objects.filter(
            eliminado=False,
            corredor_id=perfil.corredor_id,
            mercado_id=OuterRef("mercado_id"),
            instrumento_id=OuterRef("instrumento_id"),
            ejercicio=OuterRef("ejercicio"),
            fecha_pago=OuterRef("fecha_pago"),
            secuencia_evento=OuterRef("secuencia_evento"),
            numero_dividendo=OuterRef("numero_dividendo"),
            tipo_sociedad=OuterRef("tipo_sociedad"),
        )
        return (
            qs.filter(Q(corredor__isnull=True) | Q(corredor_id=perfil.corredor_id))
            .annotate(tiene_override_local=Exists(override_local))
            .exclude(Q(corredor__isnull=True) & Q(tiene_override_local=True))
        )


class Calificacion(models.Model):
    class TipoSociedad(models.TextChoices):
        ABIERTA = "A", "Abierta"
        CERRADA = "C", "Cerrada"

    class Origen(models.TextChoices):
        BOLSA = "BOLSA", "Bolsa (Sistema)"
        SISTEMA = "SISTEMA", "Sistema Automático"
        CORREDOR = "CORREDOR", "Corredora (Carga)"
        MANUAL = "MANUAL", "Corredora (Manual)"

    class Estado(models.TextChoices):
        BORRADOR = "BORRADOR", "Borrador"
        EN_PROCESO = "EN_PROCESO", "En Proceso"
        INCOMPLETA = "INCOMPLETA", "Incompleta"
        CONFIRMADA = "CONFIRMADA", "Confirmada"

    class TipoIngreso(models.TextChoices):
        MANUAL = "MANUAL", "Ingreso Manual"
        CSV_MONTOS = "CSV_MONTOS", "CSV por Montos (DJ 1948)"
        CSV_FACTORES = "CSV_FACTORES", "CSV por Factores"
        EXTERNO = "EXTERNO", "Fuente Externa (Archivo/Integración)"

    id_calificacion = models.AutoField(primary_key=True)
    mercado = models.ForeignKey(
        Mercado,
        on_delete=models.RESTRICT,
        db_column="id_mercado",
        related_name="calificaciones",
    )
    instrumento = models.ForeignKey(
        Instrumento,
        on_delete=models.RESTRICT,
        db_column="id_instrumento",
        related_name="calificaciones",
    )
    corredor = models.ForeignKey(
        Corredor,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        db_column="id_corredor",
        related_name="calificaciones",
    )
    creado_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="creado_por",
        related_name="calificaciones_creadas",
    )
    modificado_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        db_column="modificado_por",
        related_name="calificaciones_modificadas",
    )

    ejercicio = models.PositiveSmallIntegerField()
    fecha_pago = models.DateField()
    secuencia_evento = models.PositiveBigIntegerField()
    numero_dividendo = models.PositiveIntegerField(default=0)
    tipo_sociedad = models.CharField(
        max_length=1, choices=TipoSociedad.choices, default=TipoSociedad.ABIERTA
    )
    descripcion = models.TextField(null=True, blank=True)
    acogido_isfut = models.BooleanField(default=False)
    valor_historico = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    factor_actualizacion = models.DecimalField(
        max_digits=18, decimal_places=8, default=Decimal("0.00000000")
    )
    origen = models.CharField(max_length=15, choices=Origen.choices)
    estado = models.CharField(
        max_length=15, choices=Estado.choices, default=Estado.BORRADOR
    )
    certificado = models.CharField(max_length=50, null=True, blank=True)
    tipo_ingreso = models.CharField(
        max_length=20, choices=TipoIngreso.choices, default=TipoIngreso.MANUAL
    )

    # 30 columnas de Montos Base (8 a 37)
    monto_8 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_9 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_10 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_11 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_12 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_13 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_14 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_15 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_16 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_17 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_18 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_19 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_20 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_21 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_22 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_23 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_24 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_25 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_26 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_27 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_28 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_29 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_30 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_31 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_32 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_33 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_34 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_35 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_36 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    monto_37 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)

    # 30 columnas de Factores Tributarios SII (8 a 37) + Extensión JSON (ej. factor 19B)
    factor_8 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_9 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_10 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_11 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_12 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_13 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_14 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_15 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_16 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_17 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_18 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_19 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_20 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_21 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_22 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_23 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_24 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_25 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_26 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_27 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_28 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_29 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_30 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_31 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_32 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_33 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_34 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_35 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_36 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factor_37 = models.DecimalField(max_digits=9, decimal_places=8, null=True, blank=True)
    factores_extra = models.JSONField(null=True, blank=True)

    ambito_corredor = models.GeneratedField(
        expression=Coalesce(F("corredor"), Value(0)),
        output_field=models.IntegerField(),
        db_persist=True,
    )
    eliminado = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    objects = CalificacionQuerySet.as_manager()

    class Meta:
        db_table = "calificacion"
        ordering = ("ejercicio", "instrumento__codigo", "fecha_pago", "secuencia_evento")
        indexes = [
            models.Index(
                fields=["mercado", "ejercicio", "corredor", "eliminado", "instrumento"],
                name="idx_mantenedor",
            ),
            models.Index(fields=["certificado"], name="idx_cal_certificado"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "mercado",
                    "instrumento",
                    "origen",
                    "ambito_corredor",
                    "ejercicio",
                    "fecha_pago",
                    "secuencia_evento",
                    "numero_dividendo",
                    "tipo_sociedad",
                ],
                name="uq_calificacion_identidad",
            ),
            models.CheckConstraint(
                condition=Q(tipo_sociedad__in=["A", "C"]),
                name="ck_tipo_sociedad",
            ),
            models.CheckConstraint(
                condition=(
                    Q(origen__in=["BOLSA", "SISTEMA"], corredor__isnull=True)
                    | Q(origen__in=["CORREDOR", "MANUAL"], corredor__isnull=False)
                ),
                name="ck_origen_corredor",
            ),
            models.CheckConstraint(
                condition=Q(secuencia_evento__gt=10000),
                name="ck_secuencia_evento",
            ),
            models.CheckConstraint(
                condition=Q(factor_actualizacion__gte=Decimal("0.00000000")),
                name="ck_factor_actualizacion",
            ),
            models.CheckConstraint(
                condition=reduce(
                    operator.and_,
                    [
                        Q(**{f"factor_{i}__isnull": True})
                        | Q(**{f"factor_{i}__gte": Decimal("0"), f"factor_{i}__lte": Decimal("1")})
                        for i in range(8, 38)
                    ],
                ),
                name="ck_rango_factores_8_37",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(valor_historico__isnull=True) | Q(valor_historico__gte=Decimal("0")))
                    & reduce(
                        operator.and_,
                        [
                            Q(**{f"monto_{i}__isnull": True})
                            | Q(**{f"monto_{i}__gte": Decimal("0")})
                            for i in range(8, 38)
                        ],
                    )
                ),
                name="ck_montos_no_negativos",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errores = {}

        if self.factor_actualizacion is None or self.factor_actualizacion < Decimal("0"):
            errores["factor_actualizacion"] = "El factor de actualización debe ser mayor o igual a 0."

        if self.valor_historico is not None and self.valor_historico < Decimal("0"):
            errores["valor_historico"] = "El valor histórico no puede ser negativo."

        for i in range(8, 38):
            val_f = getattr(self, f"factor_{i}")
            if val_f is not None and (val_f < Decimal("0") or val_f > Decimal("1")):
                errores[f"factor_{i}"] = f"El factor_{i} debe estar entre 0 y 1."
            val_m = getattr(self, f"monto_{i}")
            if val_m is not None and val_m < Decimal("0"):
                errores[f"monto_{i}"] = f"El monto_{i} no puede ser negativo."

        if errores:
            raise ValidationError(errores)

        factores_8_16 = [getattr(self, f"factor_{i}") for i in range(8, 17)]
        factores_8_19 = [getattr(self, f"factor_{i}") for i in range(8, 20)]
        suma_8_16 = sum((f or Decimal("0")) for f in factores_8_16)
        suma_8_19 = sum((f or Decimal("0")) for f in factores_8_19)

        es_validacion_estricta = (
            self.estado == self.Estado.CONFIRMADA
            or self.tipo_ingreso == self.TipoIngreso.CSV_MONTOS
        )
        if es_validacion_estricta and any(f is not None for f in factores_8_19):
            if suma_8_16 > Decimal("1.00000000"):
                raise ValidationError(
                    f"La suma de factores 8-16 no puede superar 1 (actual: {suma_8_16})."
                )
            if abs(suma_8_19 - Decimal("1.00000000")) > Decimal("0.00000001"):
                raise ValidationError(
                    f"La suma de factores 8-19 debe ser igual a 1 (actual: {suma_8_19})."
                )


class CargaArchivo(models.Model):
    class TipoCarga(models.TextChoices):
        CSV_MONTOS = "CSV_MONTOS", "CSV Montos (DJ 1948)"
        CSV_FACTORES = "CSV_FACTORES", "CSV Factores"
        EXTERNO = "EXTERNO", "Archivo Externo"

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        EN_PROCESO = "EN_PROCESO", "En Proceso"
        COMPLETADA = "COMPLETADA", "Completada"
        CANCELADA = "CANCELADA", "Cancelada"
        ERROR = "ERROR", "Error"

    TRANSICIONES_VALIDAS = {
        Estado.PENDIENTE: {Estado.PENDIENTE, Estado.EN_PROCESO, Estado.CANCELADA, Estado.ERROR},
        Estado.EN_PROCESO: {Estado.EN_PROCESO, Estado.COMPLETADA, Estado.CANCELADA, Estado.ERROR},
        Estado.COMPLETADA: {Estado.COMPLETADA},
        Estado.CANCELADA: {Estado.CANCELADA},
        Estado.ERROR: {Estado.ERROR},
    }

    id_carga = models.AutoField(primary_key=True)
    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="id_usuario",
        related_name="cargas",
    )
    corredor = models.ForeignKey(
        Corredor,
        on_delete=models.RESTRICT,
        db_column="id_corredor",
        related_name="cargas",
    )
    nombre_archivo = models.CharField(max_length=255)
    tipo_carga = models.CharField(max_length=20, choices=TipoCarga.choices)
    estado = models.CharField(
        max_length=15, choices=Estado.choices, default=Estado.PENDIENTE
    )
    total_registros = models.PositiveIntegerField(default=0)
    registros_insertados = models.PositiveIntegerField(default=0)
    registros_actualizados = models.PositiveIntegerField(default=0)
    fallidos = models.PositiveIntegerField(default=0)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "carga_archivo"
        indexes = [
            models.Index(fields=["corredor", "fecha_creacion"], name="idx_carga_corredor"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    total_registros__gte=F("registros_insertados")
                    + F("registros_actualizados")
                    + F("fallidos")
                ),
                name="ck_cuadratura_carga",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        procesados = self.registros_insertados + self.registros_actualizados + self.fallidos
        if self.estado == self.Estado.COMPLETADA and self.total_registros != procesados:
            raise ValidationError(
                "Al cerrar la carga como COMPLETADA, total_registros debe ser igual a insertados + actualizados + fallidos."
            )

    def cambiar_estado(self, nuevo_estado: str, usuario: "Usuario") -> "CargaArchivo":
        if not isinstance(usuario, Usuario) or not usuario.pk:
            raise ValidationError("Se requiere un usuario autenticado para cambiar el estado.")

        with transaction.atomic():
            carga = CargaArchivo.objects.select_for_update().get(pk=self.pk)
            if usuario.corredor_id is not None and usuario.corredor_id != carga.corredor_id:
                raise ValidationError("No tiene permisos para modificar cargas de otra corredora.")

            permitidos = CargaArchivo.TRANSICIONES_VALIDAS.get(carga.estado, set())
            if nuevo_estado not in permitidos:
                raise ValidationError(
                    f"Transición inválida para carga #{carga.pk}: {carga.estado} -> {nuevo_estado}"
                )

            estado_anterior = carga.estado
            carga.estado = nuevo_estado
            carga.full_clean()
            carga.save(update_fields=["estado", "fecha_actualizacion"])

            LogAuditoria.objects.create(
                usuario=usuario,
                carga=carga,
                entidad=LogAuditoria.Entidad.CARGA_ARCHIVO,
                registro_id=str(carga.pk),
                accion=LogAuditoria.Accion.CARGA,
                valores_anteriores={"estado": estado_anterior},
                valores_nuevos={
                    "estado": carga.estado,
                    "total_registros": carga.total_registros,
                    "registros_insertados": carga.registros_insertados,
                    "registros_actualizados": carga.registros_actualizados,
                    "fallidos": carga.fallidos,
                },
                origen_cambio=LogAuditoria.OrigenCambio.CARGA_MASIVA,
            )
            self.estado = carga.estado
            self.fecha_actualizacion = carga.fecha_actualizacion
            return carga


class CargaDetalle(models.Model):
    class EstadoFila(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        VALIDADA = "VALIDADA", "Validada"
        ERROR = "ERROR", "Error"
        PROCESADA = "PROCESADA", "Procesada"

    id_detalle = models.BigAutoField(primary_key=True)
    carga = models.ForeignKey(
        CargaArchivo,
        on_delete=models.CASCADE,
        db_column="id_carga",
        related_name="detalles",
    )
    calificacion = models.ForeignKey(
        Calificacion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column="id_calificacion",
        related_name="origen_cargas",
    )
    numero_fila = models.PositiveIntegerField()
    datos_raw = models.JSONField()
    estado_fila = models.CharField(
        max_length=15, choices=EstadoFila.choices, default=EstadoFila.PENDIENTE
    )
    mensaje_error = models.TextField(null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "carga_detalle"
        indexes = [
            models.Index(fields=["carga", "estado_fila"], name="idx_detalle_carga"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["carga", "numero_fila"], name="uq_carga_fila"
            ),
        ]


class LogAuditoria(models.Model):
    class Entidad(models.TextChoices):
        CALIFICACION = "CALIFICACION", "Calificación Tributaria"
        CARGA_ARCHIVO = "CARGA_ARCHIVO", "Carga Masiva de Archivo"
        INSTRUMENTO = "INSTRUMENTO", "Instrumento Financiero"
        CORREDOR = "CORREDOR", "Corredora"
        USUARIO = "USUARIO", "Usuario"
        MERCADO = "MERCADO", "Mercado"

    class Accion(models.TextChoices):
        CREAR = "CREAR", "Crear"
        MODIFICAR = "MODIFICAR", "Modificar"
        ELIMINAR = "ELIMINAR", "Eliminar"
        CONFIRMAR = "CONFIRMAR", "Confirmar"
        CARGA = "CARGA", "Carga Masiva"

    class OrigenCambio(models.TextChoices):
        MANUAL = "MANUAL", "Manual"
        CARGA_MASIVA = "CARGA_MASIVA", "Carga Masiva"
        SISTEMA = "SISTEMA", "Sistema Bolsa"
        EXTERNO = "EXTERNO", "Integración Externa"

    id_log = models.BigAutoField(primary_key=True)
    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="id_usuario",
        related_name="logs",
    )
    carga = models.ForeignKey(
        CargaArchivo,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        db_column="id_carga",
        related_name="logs",
    )
    entidad = models.CharField(max_length=50, choices=Entidad.choices)
    registro_id = models.CharField(max_length=100)
    accion = models.CharField(max_length=15, choices=Accion.choices)
    valores_anteriores = models.JSONField(null=True, blank=True)
    valores_nuevos = models.JSONField(null=True, blank=True)
    origen_cambio = models.CharField(
        max_length=20, choices=OrigenCambio.choices, null=True, blank=True
    )
    fecha_evento = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "log_auditoria"
        indexes = [
            models.Index(fields=["entidad", "registro_id"], name="idx_auditoria_polimorfico"),
            models.Index(fields=["usuario", "fecha_evento"], name="idx_auditoria_usuario_fecha"),
        ]