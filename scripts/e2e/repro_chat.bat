@echo off
setlocal
set DEEPTUTOR_HOME=D:\Project\DeepTutor-Product\.tmp-e2e-homes\run-20261109T211901Z-1953\homes\chat-practice
echo DEEPTUTOR_HOME=%DEEPTUTOR_HOME%
echo ===== SEED =====
D:\Project\DeepTutor-Product\.venv\Scripts\python.exe -m tests.e2e_fixtures.chat_practice_fixture seed
echo SEED_EXIT=%ERRORLEVEL%
echo ===== SNAPSHOT e2e_multi_a =====
D:\Project\DeepTutor-Product\.venv\Scripts\python.exe -m tests.e2e_fixtures.chat_practice_fixture snapshot --username e2e_multi_a
echo SNAP_EXIT=%ERRORLEVEL%
