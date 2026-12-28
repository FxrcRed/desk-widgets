Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
appPath = fso.BuildPath(scriptDir, "desk_widgets.py")

pyw = ""
venvPyw = fso.BuildPath(scriptDir, ".venv\Scripts\pythonw.exe")
If fso.FileExists(venvPyw) Then
  pyw = venvPyw
End If

If pyw = "" Then
  pathEnv = shell.ExpandEnvironmentStrings("%PATH%")
  For Each dir In Split(pathEnv, ";")
    dir = Trim(dir)
    If Len(dir) > 0 Then
      cand = fso.BuildPath(dir, "pythonw.exe")
      If fso.FileExists(cand) Then
        pyw = cand
        Exit For
      End If
    End If
  Next
End If

If pyw = "" Then
  versions = Array("Python314", "Python313", "Python312", "Python311")
  For Each ver In versions
    fallback = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\" & ver & "\pythonw.exe")
    If fso.FileExists(fallback) Then
      pyw = fallback
      Exit For
    End If
  Next
End If

If pyw = "" Then
  pyw = "pythonw.exe"
End If

Function LaunchDetached(exePath, scriptPath, workDir)
  On Error Resume Next
  Dim svc, folder, td, act, task, taskName, runErr
  LaunchDetached = False
  Set svc = CreateObject("Schedule.Service")
  If Err.Number <> 0 Then Exit Function
  svc.Connect
  If Err.Number <> 0 Then Exit Function
  Set folder = svc.GetFolder("\")
  Set td = svc.NewTask(0)
  td.Principal.LogonType = 3
  td.Settings.Enabled = True
  td.Settings.AllowDemandStart = True
  td.Settings.ExecutionTimeLimit = "PT0S"
  td.Settings.DisallowStartIfOnBatteries = False
  td.Settings.StopIfGoingOnBatteries = False
  td.Settings.StartWhenAvailable = False
  td.Settings.MultipleInstances = 0
  td.Settings.Priority = 4
  Set act = td.Actions.Create(0)
  act.Path = exePath
  act.Arguments = """" & scriptPath & """"
  act.WorkingDirectory = workDir
  Randomize
  taskName = "DeskWidgets_Launch_" & CLng(Timer * 100) & "_" & Int(Rnd * 100000)
  Set task = folder.RegisterTaskDefinition(taskName, td, 6, "", "", 3)
  If Err.Number <> 0 Then Exit Function
  task.Run ""
  runErr = Err.Number
  Err.Clear
  folder.DeleteTask taskName, 0
  LaunchDetached = (runErr = 0)
End Function

If Not LaunchDetached(pyw, appPath, scriptDir) Then
  shell.Run """" & pyw & """ """ & appPath & """", 0, False
End If
