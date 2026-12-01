@echo off
rem Inscrit la mise a jour quotidienne dans le Planificateur de taches Windows (une fois suffit).
rem Heure par defaut 07:00 ; autre heure : planifier_mise_a_jour.bat 06:30
setlocal
cd /d "%~dp0"
set HEURE=%~1
if "%HEURE%"=="" set HEURE=07:00
set TACHE=Immo Collector - mise a jour quotidienne

schtasks /Create /F /SC DAILY /ST %HEURE% /TN "%TACHE%" /TR "\"%~dp0mise_a_jour_quotidienne.bat\""
if errorlevel 1 goto failed

echo.
echo  C'est fait : la mise a jour des biens tournera chaque jour a %HEURE%
echo  (si le PC est allume et la session ouverte).
echo  Journal : dossier data\logs ; resultat aussi visible dans la page Collectes.
echo.
echo  Pour la lancer tout de suite : double-cliquez sur mise_a_jour_quotidienne.bat
echo  Pour la supprimer : schtasks /Delete /TN "%TACHE%" /F
echo.
pause
exit /b 0

:failed
echo.
echo  ERREUR : la tache n'a pas pu etre creee. Essayez avec un clic droit sur ce
echo  fichier, puis "Executer en tant qu'administrateur".
pause
exit /b 1
