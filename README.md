# Tribu

Aplicación de gestión tributaria con Django 5.2, MySQL 8.4 y Python 3.12.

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
- Panel inicial.
- Recuperación de contraseña por correo.
- Mantenedor CRUD completo de calificaciones tributarias con auditoría (`LogAuditoria`).
- API de autenticación con token y endpoints JSON para operaciones del mantenedor.

## Calificaciones tributarias

El cálculo automático aplica a los factores 8–33 a partir de montos homologados;
el denominador suma los montos 8–19. Se redondean a 8 decimales, no pueden
superar 1 y su suma de 8–19 no puede superar 1. Si el denominador es cero, se
informa el error y no se generan factores. La plantilla de carga contempla los
factores 8–37 (30 columnas); 34–37 son valores manuales sin fórmula homologada.
El factor 19B se ingresa manualmente en pantalla y queda fuera del CSV.

El mantenedor permite:

- **Ingresar (`POST`):** crear calificaciones locales del corredor calculando factores desde montos (Certificado 70 / 1948) o ingresando factores directamente.
- **Consultar y filtrar (`GET`):** buscar por mercado (`ACN`, `CFI`, `FM`), origen (`Sistema / Bolsa` o `Corredor`), período comercial y estado pendiente, además de cargar el detalle completo de un registro.
- **Modificar (`PUT`):** actualizar calificaciones propias del corredor o generar una copia local (*override*) cuando se edita un registro global de Bolsa/Sistema sin alterar el original.
- **Copiar (`POST`):** duplicar una calificación existente sugiriendo automáticamente la siguiente secuencia de evento.
- **Eliminar (`DELETE`):** realizar borrado lógico (`eliminado = True`) sobre registros locales del corredor, conservando la trazabilidad en `LogAuditoria`.

Las cargas masivas CSV (`Carga x factor` y `Carga x monto`) quedan pendientes para la siguiente iteración.

### Decisión de formulario para el cálculo de montos

El cálculo automático se limita al **Certificado 70 / 1948**, usando la
homologación de la hoja `3.2 Homologacion columnas`: factores 8–33 y montos
8–19 como denominador. La sección de **Certificado 44 / 1922** es una
homologación distinta y no se procesa con esa fórmula. La referencia a **DJ1949**
en `3.TIpos de datos` no queda vinculada de forma inequívoca a estas columnas;
por tanto, no se calcula automáticamente hasta confirmar su correspondencia.
Los montos sin homologación aplicable deben mantenerse en ingreso manual.

La llave de unicidad técnica en base de datos está compuesta por corredor, mercado,
ejercicio, instrumento, fecha de pago, secuencia del evento, número de dividendo
y tipo de sociedad. Los datos del corredor son locales y prevalecen visualmente
sobre los de Bolsa cuando coinciden, sin modificar el registro global. Los
modelos de auditoría conservan la identidad registrada, el actor, el origen, el
método de ingreso y los valores anteriores y nuevos.

## Endpoints del mantenedor

| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `POST` | `/calificaciones/calcular/` | Calcula factores 8–33 a partir de los montos 8–33 |
| `POST` | `/calificaciones/ingresar/` | Crea una nueva calificación local y audita `CREAR` |
| `GET` | `/calificaciones/<id>/detalle/` | Devuelve datos básicos, montos y factores en JSON |
| `PUT` | `/calificaciones/<id>/modificar/` | Actualiza un registro local o crea copia local sobre Bolsa |
| `DELETE` | `/calificaciones/<id>/eliminar/` | Marca como eliminada (`eliminado = True`) una calificación local |

## API de token

- `POST /api/token/login/`: recibe `username` (nombre de usuario o correo) y `password`; devuelve un token.
- `GET /api/token/me/`: muestra el usuario autenticado.
- `POST /api/token/logout/`: invalida el token.

Envía el token en el encabezado `Authorization: Token <token>`. El login web también lo guarda en `localStorage` y `sessionStorage` como `authToken`; al cerrar sesión se elimina de ambos y de la base de datos. Django guarda las contraseñas con hash. Usa HTTPS en producción.

## Correo y producción

Para enviar correos con Gmail, configura `GMAIL_EMAIL` y `GMAIL_APP_PASSWORD` como variables de entorno. Usa una contraseña de aplicación, no la contraseña normal de Gmail.

En producción configura `DJANGO_SETTINGS_MODULE=config.settings.production`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `GMAIL_EMAIL` y `GMAIL_APP_PASSWORD`. Usa una clave secreta nueva, HTTPS y ejecuta `python manage.py collectstatic` durante el despliegue.