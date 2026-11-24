@echo off
setlocal
cd /d "%~dp0\.."
set PYTHONPATH=%CD%\backend;%CD%
set MOCK_MODE=true
set DEFAULT_AI_PROVIDER=mock

echo =======================================================
echo Running HA Voice Call End-to-End Test Suite (pytest)
echo =======================================================
pytest e2e_tests/ -v --tb=short
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] E2E Tests Failed! Exit code: %ERRORLEVEL%
    exit /b %ERRORLEVEL%
)
echo [SUCCESS] All E2E Tests Passed!
exit /b 0
