' run-hidden.vbs -- shared hidden launcher for Task Scheduler actions.
'
' Usage (set by setup/modules/_task-run-hidden.bat, never typed by hand):
'   wscript.exe //B //NoLogo run-hidden.vbs "<target>" [args...]
'
' Generalizes run-external-watchdog.vbs (SW_HIDE=0, Wait=True, exit code passthrough)
' so every scheduled task shares one launcher instead of one .vbs per task.
'   .bat/.cmd  -> cmd.exe /d /c ""<target>" args"   (children inherit the hidden console)
'   .ps1       -> powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<target>" args
'   other      -> "<target>" args                    (python.exe, any exe)
' Exit code of the target is returned to the scheduler (Last Run Result).
' Missing target or launch failure -> exit 9009 / error number and one line in
' <project>\.claude\logs\run-hidden.log (UTF-8). Only scheduled runs use this file;
' terminals a user opens by hand are not touched.
' ASCII only on purpose (wscript reads .vbs in the ANSI code page).

Option Explicit

Dim fso, shell, scriptDir, logPath, target, ext, cmd, i, a, rc

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
logPath = fso.GetParentFolderName(scriptDir) & "\logs\run-hidden.log"

Function Q(s)
  Q = """" & s & """"
End Function

Sub LogLine(msg)
  On Error Resume Next
  Dim st, d
  d = fso.GetParentFolderName(logPath)
  If Not fso.FolderExists(d) Then fso.CreateFolder d
  Set st = CreateObject("ADODB.Stream")
  st.Type = 2
  st.Charset = "utf-8"
  st.Open
  If fso.FileExists(logPath) Then
    st.LoadFromFile logPath
    st.Position = st.Size
  End If
  st.WriteText Year(Now) & "-" & Right("0" & Month(Now), 2) & "-" & Right("0" & Day(Now), 2) & " " & _
    FormatDateTime(Now, 4) & ":" & Right("0" & Second(Now), 2) & " " & msg & vbLf
  st.SaveToFile logPath, 2
  st.Close
  On Error GoTo 0
End Sub

If WScript.Arguments.Count < 1 Then
  LogLine "rc=2 no target"
  WScript.Quit 2
End If

target = WScript.Arguments(0)
If InStr(target, "\") > 0 Or InStr(target, "/") > 0 Then
  If Not fso.FileExists(target) Then
    LogLine "rc=9009 target missing: " & target
    WScript.Quit 9009
  End If
End If

ext = LCase(fso.GetExtensionName(target))
If ext = "bat" Or ext = "cmd" Then
  cmd = Q(target)
ElseIf ext = "ps1" Then
  cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File " & Q(target)
Else
  cmd = Q(target)
End If

For i = 1 To WScript.Arguments.Count - 1
  a = WScript.Arguments(i)
  If a = "" Or InStr(a, " ") > 0 Or InStr(a, vbTab) > 0 Then
    cmd = cmd & " " & Q(a)
  Else
    cmd = cmd & " " & a
  End If
Next

If ext = "bat" Or ext = "cmd" Then
  ' cmd /c strips the outer quote pair, so wrap the whole line once more
  cmd = "cmd.exe /d /c " & Q(cmd)
End If

On Error Resume Next
rc = shell.Run(cmd, 0, True)
If Err.Number <> 0 Then
  rc = Err.Number
  LogLine "rc=" & rc & " launch failed: " & Err.Description & " | " & cmd
  On Error GoTo 0
  WScript.Quit rc
End If
On Error GoTo 0

If rc <> 0 Then LogLine "rc=" & rc & " " & target
WScript.Quit rc
