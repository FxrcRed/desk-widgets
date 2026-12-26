@echo off
setlocal
set "PYW="
if exist "%~dp0.venv\Scripts\pythonw.exe" (
  set "PYW=%~dp0.venv\Scripts\pythonw.exe"
  goto :launch
)
for /f "delims=" %%i in ('where pythonw.exe 2^>nul') do (
  set "PYW=%%i"
  goto :launch
)
for %%v in (Python314 Python313 Python312 Python311) do (
  if exist "%LOCALAPPDATA%\Programs\Python\%%v\pythonw.exe" (
    set "PYW=%LOCALAPPDATA%\Programs\Python\%%v\pythonw.exe"
    goto :launch
  )
)
set "PYW=pythonw"
:launch
start "" "%PYW%" "%~dp0desk_widgets.py"
