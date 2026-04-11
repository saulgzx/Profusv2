@echo off
echo Copiando ControlCenter nuevo...
copy /Y "dist_new\ControlCenter.exe" "dist\ControlCenter.exe"
copy /Y "dist_new\ControlCenter.pdb" "dist\ControlCenter.pdb"
if %ERRORLEVEL%==0 (
    echo OK - Eliminando dist_new...
    rmdir /S /Q dist_new
    echo Listo. Usa dist\ControlCenter.exe
) else (
    echo ERROR: Cierra el ControlCenter primero y vuelve a ejecutar este script
)
pause
