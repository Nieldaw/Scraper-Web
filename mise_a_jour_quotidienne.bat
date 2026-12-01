@echo off
rem Rafraichissement quotidien de tous les biens (scripts/daily_update.py), sans fenetre a fermer.
rem Lancement MANUEL : la mise a jour automatique est faite par l'application elle-meme,
rem chaque jour a l'heure choisie dans Mon compte (collecte puis rafraichissement).
rem Options transmises au script, ex. : mise_a_jour_quotidienne.bat --limit 100
rem Journal : data\logs\daily_update_AAAAMMJJ.log
setlocal
cd /d "%~dp0"
set COMPOSE=docker compose -f docker-compose.app.yml
if not exist data\logs mkdir data\logs
set TASKLOG=data\logs\mise_a_jour_tache.log

docker info >nul 2>&1
if not errorlevel 1 goto docker_ok
if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
  start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
)
set /a dtries=0
:wait_engine
docker info >nul 2>&1
if not errorlevel 1 goto docker_ok
set /a dtries+=1
if %dtries% GEQ 36 goto docker_off
timeout /t 5 /nobreak >nul
goto wait_engine

:docker_ok
rem Demarre l'application si elle est arretee (sans reconstruire l'image).
%COMPOSE% up -d >>"%TASKLOG%" 2>&1
if errorlevel 1 goto compose_failed
%COMPOSE% exec -T app python scripts/daily_update.py %* >>"%TASKLOG%" 2>&1
set CODE=%errorlevel%
echo %date% %time% fin, code %CODE% >>"%TASKLOG%"
exit /b %CODE%

:docker_off
echo %date% %time% ERREUR : Docker Desktop n'a pas demarre, mise a jour non faite. >>"%TASKLOG%"
exit /b 3

:compose_failed
echo %date% %time% ERREUR : l'application n'a pas pu demarrer (voir ci-dessus). >>"%TASKLOG%"
exit /b 3
