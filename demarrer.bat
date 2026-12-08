@echo off
setlocal
cd /d "%~dp0"
title Immo Collector - demarrage
set COMPOSE=docker compose -f docker-compose.app.yml

echo.
echo  === Immo Collector ===
echo.

rem --- WSL 2 (prerequis de Docker Desktop) -----------------------------------
rem Docker deja fonctionnel : WSL est forcement en place, rien a verifier.
docker info >nul 2>&1
if not errorlevel 1 goto wsl_ok
echo Verification de WSL 2 (sous-systeme Windows pour Linux)...
wsl --status >nul 2>&1
if not errorlevel 1 goto wsl_ok
rem WSL installe depuis le Microsoft Store (sans distribution) : --version repond.
wsl --version >nul 2>&1
if not errorlevel 1 goto wsl_ok
echo.
echo  WSL 2 n'est pas installe : installation automatique.
echo  Windows va demander une autorisation (fenetre d'administration) : cliquez sur "Oui".
echo  Patientez jusqu'a la fin de l'installation (quelques minutes).
echo.
rem -Wait : on attend la fin de l'installation ; refus de l'autorisation = code 1223.
rem --no-distribution : Docker n'a pas besoin d'Ubuntu (repli sur --install si option inconnue).
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $p = Start-Process -FilePath cmd.exe -ArgumentList '/c wsl --install --no-distribution || wsl --install' -Verb RunAs -Wait -PassThru; exit $p.ExitCode } catch { exit 1223 }"
if errorlevel 1223 if not errorlevel 1224 goto wsl_refused
if errorlevel 1 goto wsl_failed
echo.
echo  =====================================================================
echo  IMPORTANT : WSL 2 a ete installe.
echo  Vous DEVEZ REDEMARRER votre ordinateur pour que cela prenne effet.
echo  Apres le redemarrage, double-cliquez a nouveau sur demarrer.bat.
echo  =====================================================================
echo.
pause
exit /b 0

:wsl_ok

where docker >nul 2>&1
if errorlevel 1 goto install_docker

:check_engine
docker info >nul 2>&1
if not errorlevel 1 goto docker_ok
call :start_docker_desktop
set /a dtries=0
:wait_engine
docker info >nul 2>&1
if not errorlevel 1 goto docker_ok
set /a dtries+=1
if %dtries% GEQ 60 goto docker_off
echo       Attente du demarrage de Docker Desktop... (%dtries%/60)
timeout /t 5 /nobreak >nul
goto wait_engine

:docker_ok

echo [1/3] Docker est pret.

rem Mot de passe de la base, lu par docker-compose.app.yml dans .env (jamais ecrit en dur).
rem Base deja creee par une ancienne version : elle garde son mot de passe d'origine (immo).
findstr /b /r /c:"POSTGRES_PASSWORD=." .env >nul 2>&1
if not errorlevel 1 goto env_ok
set "DBPASS=immo"
docker volume inspect immo-collector_pgdata >nul 2>&1
if errorlevel 1 for /f %%p in ('powershell -NoProfile -Command "[guid]::NewGuid().ToString('N')"') do set "DBPASS=%%p"
>>.env echo.
>>.env echo POSTGRES_PASSWORD=%DBPASS%
echo       Mot de passe de la base enregistre dans .env.
:env_ok
echo [2/3] Demarrage de l'application. La premiere fois, cela peut prendre 5 a 10 minutes
echo       (telechargement et construction), les fois suivantes quelques secondes.
echo.
%COMPOSE% up -d --build
if errorlevel 1 goto compose_failed

echo.
echo [3/3] Attente du demarrage de l'interface...
set /a tries=0
:wait
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri http://localhost:8000/health -TimeoutSec 3; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 goto ready
set /a tries+=1
if %tries% GEQ 60 goto timeout
timeout /t 2 /nobreak >nul
goto wait

:ready
echo.
echo  L'application est prete : http://localhost:8000
echo  Ouverture du navigateur...
start "" http://localhost:8000
echo.
echo  Pour arreter l'application : double-cliquez sur arreter.bat
echo.
pause
exit /b 0

:install_docker
echo  Docker Desktop n'est pas installe : installation automatique via winget.
echo  Windows va demander une autorisation (fenetre bleue/jaune) : acceptez.
echo.
where winget >nul 2>&1
if errorlevel 1 goto no_winget
winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto install_failed
set "PATH=%PATH%;%ProgramFiles%\Docker\Docker\resources\bin"
where docker >nul 2>&1
if errorlevel 1 goto reboot_needed
echo.
echo  Docker Desktop est installe. Si une fenetre Docker demande d'accepter les
echo  conditions d'utilisation, acceptez-les (Docker ne demarre pas avant).
echo.
goto check_engine

:reboot_needed
echo.
echo  Docker Desktop est installe, mais Windows doit redemarrer pour finir.
echo  1. Redemarrez le PC.
echo  2. Double-cliquez a nouveau sur demarrer.bat : tout continuera tout seul.
pause
exit /b 0

:no_winget
echo  ERREUR : l'outil d'installation automatique (winget) est absent de ce Windows.
echo  Installez Docker Desktop a la main : https://www.docker.com/products/docker-desktop/
echo  puis relancez ce fichier.
start "" https://www.docker.com/products/docker-desktop/
pause
exit /b 1

:install_failed
echo.
echo  ERREUR : l'installation de Docker Desktop a echoue (ou a ete refusee).
echo  Installez-le a la main : https://www.docker.com/products/docker-desktop/
echo  puis relancez ce fichier.
start "" https://www.docker.com/products/docker-desktop/
pause
exit /b 1

:start_docker_desktop
echo  Docker Desktop n'est pas lance : demarrage automatique...
if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
  start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
)
exit /b 0

:docker_off
echo  ERREUR : Docker Desktop n'a pas demarre a temps.
echo.
echo  1. Ouvrez Docker Desktop depuis le menu Demarrer (acceptez ses conditions si demande).
echo  2. Attendez que l'icone de la baleine en bas a droite ne bouge plus
echo     et que Docker affiche "Engine running".
echo  3. Relancez ce fichier.
pause
exit /b 1

:compose_failed
echo.
echo  ERREUR : l'application n'a pas pu demarrer. Lisez les messages ci-dessus.
echo  Causes frequentes : pas de connexion internet au premier lancement,
echo  ou le port 8000 est deja utilise par un autre programme.
pause
exit /b 1

:timeout
echo.
echo  L'application met trop de temps a demarrer.
echo  Pour voir ce qui se passe, ouvrez une invite de commandes dans ce dossier et tapez :
echo      docker compose -f docker-compose.app.yml logs app
pause
exit /b 1

:wsl_refused
echo.
echo  L'autorisation d'administration a ete refusee : WSL 2 n'a pas ete installe.
echo  Relancez demarrer.bat et cliquez sur "Oui" dans la fenetre de Windows.
pause
exit /b 1

:wsl_failed
echo.
echo  ERREUR : l'installation automatique de WSL 2 a echoue.
echo  Installez-le a la main : clic droit sur le menu Demarrer, "Terminal (administrateur)",
echo  tapez   wsl --install   puis Entree, redemarrez le PC et relancez ce fichier.
pause
exit /b 1
