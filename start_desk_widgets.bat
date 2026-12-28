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
set "DW_PYW=%PYW%"
set "DW_APP=%~dp0desk_widgets.py"
set "DW_DIR=%~dp0"
if not "%DW_DIR:~-2%"==":\" if "%DW_DIR:~-1%"=="\" set "DW_DIR=%DW_DIR:~0,-1%"
powershell -NoProfile -NonInteractive -WindowStyle Hidden -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$s=New-Object -ComObject Schedule.Service;$s.Connect();" ^
  "$f=$s.GetFolder('\');$td=$s.NewTask(0);" ^
  "$td.Principal.LogonType=3;$td.Settings.Enabled=$true;$td.Settings.AllowDemandStart=$true;" ^
  "$td.Settings.ExecutionTimeLimit='PT0S';$td.Settings.DisallowStartIfOnBatteries=$false;" ^
  "$td.Settings.StopIfGoingOnBatteries=$false;$td.Settings.StartWhenAvailable=$false;" ^
  "$td.Settings.MultipleInstances=0;$td.Settings.Priority=4;" ^
  "$a=$td.Actions.Create(0);$a.Path=$env:DW_PYW;$a.Arguments=[char]34+$env:DW_APP+[char]34;$a.WorkingDirectory=$env:DW_DIR;" ^
  "$n='DeskWidgets_Launch_'+[Guid]::NewGuid().ToString('N').Substring(0,8);" ^
  "$t=$f.RegisterTaskDefinition($n,$td,6,'','',3);" ^
  "try{$null=$t.Run('')}finally{try{$f.DeleteTask($n,0)}catch{}}" >nul 2>&1
if errorlevel 1 start "" "%PYW%" "%~dp0desk_widgets.py"
