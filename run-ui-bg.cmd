@echo off
REM duoref 웹 UI 백그라운드 실행 래퍼 (자동 부활용).
REM 이미 8765 리스닝 중이면 아무것도 하지 않고 종료 -> 중복 기동/로그 스팸 방지.
netstat -ano | findstr LISTENING | findstr :8765 >nul && exit /b 0
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
".venv\Scripts\duoref.exe" ui --port 8765 >> ui.log 2>&1
