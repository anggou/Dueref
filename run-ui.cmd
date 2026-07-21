@echo off
REM duoref 웹 UI를 Claude 세션과 독립적으로 실행한다.
REM 이 창을 닫기 전까지 서버가 계속 살아 있으므로, Claude 세션이 만료돼도 앱은 유지된다.
REM 사용법: 이 파일을 더블클릭하거나 터미널에서 실행.

cd /d "%~dp0"
echo ============================================
echo  duoref UI  ->  http://127.0.0.1:8765
echo  (이 창을 닫으면 서버가 종료됩니다)
echo ============================================

REM 3초 뒤 기본 브라우저로 대시보드 열기 (서버 기동 대기)
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8765/"

".venv\Scripts\duoref.exe" ui --port 8765
pause
