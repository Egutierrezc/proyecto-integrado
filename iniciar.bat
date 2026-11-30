@echo off
title Servidor Django - Tribu
cd /d %~dp0

echo [1/3] Verificando entorno virtual...
if exist .venv\Scripts\activate.bat (
    call .venv\Scripts\activate.bat
    echo Entorno virtual '.venv' activado.
) else if exist venv\Scripts\activate.bat (
    call venv\Scripts\activate.bat
    echo Entorno virtual 'venv' activado.
) else (
    echo No se encontró un entorno virtual predeterminado, usando Python global...
)

if "%DB_PASSWORD%"=="" set DB_PASSWORD=root

echo [2/3] Verificando migraciones en MySQL...
python manage.py migrate

echo [3/3] Iniciando servidor en http://127.0.0.1:8000/ ...
python manage.py runserver

pause