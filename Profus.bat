@echo off
title Profus v2

:: ── Matar instancia anterior del bot Python ──────────────────────────────
taskkill /F /FI "WINDOWTITLE eq Profus Bot*" >nul 2>&1
taskkill /F /IM "py.exe" >nul 2>&1

:: ── Ir a la raíz del proyecto ─────────────────────────────────────────────
cd /D "%~dp0"

:: ── Iniciar el bot Python en segundo plano ───────────────────────────────
start "Profus Bot" /MIN py -m profus.main --log-level INFO

:: ── Esperar 2s para que el WebSocket esté listo ──────────────────────────
timeout /t 2 /nobreak >nul

:: ── Abrir el Control Center ──────────────────────────────────────────────
start "" "dist_new\ControlCenter.exe"
