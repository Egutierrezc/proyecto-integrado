# Tribu

Aplicación de gestión tributaria desarrollada con Django 5.2, MySQL 8.4 y Python 3.12.

## Requisitos previos (Base de datos)

1. Tener MySQL 8.4 en ejecución y crear la base de datos `tribu_db` con codificación `utf8mb4`:

```sql
CREATE DATABASE IF NOT EXISTS tribu_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

2. Definir la contraseña de conexión mediante la variable de entorno `DB_PASSWORD` (por defecto `root` en desarrollo).

## Ejecutar en Windows

Puedes iniciar directamente con `iniciar.bat` o ejecutar manualmente desde la carpeta del proyecto:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:DB_PASSWORD="root"
python manage.py migrate
python manage.py shell -c "from calificaciones.models import Mercado; [Mercado.objects.get_or_create(codigo=c, defaults={'nombre': n}) for c, n in [('ACN','Acciones'),('CFI','CFI'),('FM','Fondos Mutuos')]]"
python manage.py runserver
```

Abre http://127.0.0.1:8000/.

## Funciones

- Registro e inicio de sesión.
- Panel inicial (`home/`).
- Recuperación de contraseña por correo (SMTP).
- Mantenedor CRUD completo de calificaciones tributarias con auditoría (`LogAuditoria`).
- Carga masiva de calificaciones mediante archivos CSV (`CSV_MONTOS` y `CSV_FACTORES`).
- API de autenticación con JWT y endpoints JSON para operaciones del mantenedor.

## Calificaciones tributarias

El cálculo automático aplica a los factores 8–33 a partir de montos homologados; el denominador suma los montos 8–19. Se redondean a 8 decimales, no pueden superar 1 y la suma de los factores 8–19 no puede superar 1. Si el denominador es cero, se informa el error (HTTP 422) y no se generan factores. La plantilla de carga contempla los factores 8–37 (30 columnas); 34–37 son valores manuales sin fórmula homologada. El factor 19B se ingresa manualmente en pantalla y queda fuera del CSV.

El mantenedor permite:

- **Ingresar (`POST`):** crear calificaciones locales del corredor calculando factores desde montos (Certificado 70 / 1948) o ingresando factores directamente.
- **Consultar y filtrar (`GET`):** buscar por mercado (`ACN`, `CFI`, `FM`), origen (`Sistema / Bolsa` o `Corredor`), período comercial y estado pendiente, además de cargar el detalle completo de un registro.
- **Modificar (`PUT`):** actualizar calificaciones propias del corredor o generar una copia local (*override*) cuando se edita un registro global de Bolsa/Sistema sin alterar el original.
- **Copiar (`POST`):** duplicar una calificación existente sugiriendo automáticamente la siguiente secuencia de evento.
- **Eliminar (`DELETE`):** realizar borrado lógico (`eliminado = True`) sobre registros locales del corredor, conservando la trazabilidad en `LogAuditoria`.
- **Carga masiva CSV (`POST`):** importar archivos UTF-8 separados por punto y coma (`;`) o coma (`,`) en modalidad **Carga x monto** (`CSV_MONTOS`) y **Carga x factor** (`CSV_FACTORES`), validando fila por fila y registrando el resultado en `CargaArchivo` y `CargaDetalle`.

### Decisión de formulario para el cálculo de montos

El cálculo automático se limita al **Certificado 70 / 1948**, usando la homologación de la hoja `3.2 Homologacion columnas`: factores 8–33 y montos 8–19 como denominador. La sección de **Certificado 44 / 1922** es una homologación distinta y no se procesa con esa fórmula. La referencia a **DJ1949** en `3.TIpos de datos` no queda vinculada de forma inequívoca a estas columnas; por tanto, no se calcula automáticamente hasta confirmar su correspondencia. Los montos sin homologación aplicable deben mantenerse en ingreso manual.

El Excel exige una llave para identificar y actualizar calificaciones, pero no especifica sus componentes. La implementación actual usa provisionalmente corredor, mercado, ejercicio, instrumento, fecha de pago, secuencia del evento, número de dividendo y tipo de sociedad como llave técnica; esta composición no está confirmada por la fuente. Las calificaciones del corredor son locales y prevalecen sobre las de Bolsa sin modificar el registro global. La auditoría conserva la identidad registrada, el actor, el origen, el método de ingreso y los valores anteriores y nuevos.

## Endpoints del mantenedor

| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `POST` | `/calificaciones/calcular/` | Calcula factores 8–33 a partir de los montos 8–33 |
| `POST` | `/calificaciones/ingresar/` | Crea una nueva calificación local y audita `CREAR` |
| `POST` | `/calificaciones/cargar-csv/` | Procesa carga masiva CSV (`CSV_MONTOS` o `CSV_FACTORES`) |
| `GET` | `/calificaciones/<id>/detalle/` | Devuelve datos básicos, montos y factores en JSON |
| `PUT` | `/calificaciones/<id>/modificar/` | Actualiza un registro local o crea copia local sobre Bolsa |
| `DELETE` | `/calificaciones/<id>/eliminar/` | Marca como eliminada (`eliminado = True`) una calificación local |

## Pruebas automatizadas y Postman

### Suite Django (`correr_tests.bat`)

Para ejecutar la suite completa de 48 pruebas automatizadas contra MySQL local (`accounts`: 25, `calificaciones`: 20, `home`: 3), ejecuta `correr_tests.bat` o:

```powershell
python manage.py test -v 2
```

### Colección Postman y archivos CSV

En la carpeta `postman/` se incluyen:

- `Tribu_Calificaciones.postman_collection.json`: colección oficial con autenticación Bearer JWT automática (`0.1 Login JWT` → `7. Eliminar Calificación`).
- `prueba_carga_montos.csv`: lote de prueba por montos (`CSV_MONTOS`, 2 filas válidas y 1 fila de error controlado por denominador cero).
- `prueba_carga_factores.csv`: lote de prueba por factores (`CSV_FACTORES`, 2 filas válidas y 1 fila de error controlado por suma 8–19 > 1).

## Autenticación JWT y sesiones

- `POST /api/jwt/login/`: recibe `username` (nombre de usuario o correo) y `password`; devuelve un access token y crea un refresh token en cookie HttpOnly.
- `POST /api/jwt/refresh/`: rota el refresh token y devuelve un nuevo access token.
- `GET /api/jwt/me/`: devuelve el usuario y la sesión autenticados.
- `POST /api/jwt/logout/`: revoca la sesión y elimina sus cookies.

El access token dura **15 minutos** y se envía como `Authorization: Bearer <access-token>` para clientes API. El navegador lo conserva en una cookie HttpOnly y el cliente de calificaciones renueva el token al recibir un 401. El refresh token se guarda en una cookie persistente HttpOnly por **7 días**, se rota al renovar y el token anterior queda en la lista de bloqueo. Las cookies usan `SameSite=Lax` y `Secure` en producción.

Cada par de tokens se asocia a una fila `JWTSession`, con usuario, identificador de sesión, JTI del refresh token, vencimiento, fecha de revocación y datos básicos de la conexión. Los endpoints CRUD aceptan JWT Bearer o la sesión Django del navegador. La sesión web también persiste por 7 días; cerrar sesión revoca la sesión JWT correspondiente.

Para consumir la API: autentícate con `POST /api/jwt/login/`, toma `access` de la respuesta y envíalo como `Authorization: Bearer <access>` a `/api/jwt/me/` o a los endpoints CRUD. El navegador conserva el refresh token en cookie HttpOnly y lo presenta en `POST /api/jwt/refresh/`; las solicitudes mutables desde navegador deben incluir el encabezado `X-CSRFToken`.

Los endpoints anteriores `/api/token/*` permanecen disponibles por compatibilidad con clientes existentes; para nuevas integraciones usa `/api/jwt/*`. Django guarda las contraseñas con hash. Usa HTTPS en producción.

## Correo y producción

Para enviar correos con Gmail, configura `GMAIL_EMAIL` y `GMAIL_APP_PASSWORD` como variables de entorno. Usa una contraseña de aplicación, no la contraseña normal de Gmail.

En producción configura `DJANGO_SETTINGS_MODULE=config.settings.production`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `GMAIL_EMAIL` y `GMAIL_APP_PASSWORD`. Usa una clave secreta nueva, HTTPS y ejecuta `python manage.py collectstatic` durante el despliegue.