@echo off
cd /d "%~dp0"
echo Ruta: %CD%

if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
        if not "%%A"=="" set "%%A=%%B"
    )
)

if "%DB_PASSWORD%"=="" (
    set /p "DB_PASSWORD=Clave MySQL para test: "
)

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYTHON_EXE=venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

if "%~1"=="" (
    "%PYTHON_EXE%" manage.py test -v 2
) else (
    "%PYTHON_EXE%" manage.py test %*
)

set "EXIT_CODE=%ERRORLEVEL%"
echo CODIGO: %EXIT_CODE%
pause
exit /b %EXIT_CODE%