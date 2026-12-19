' SteamLite launcher — starts the local server (if needed), then opens the app window.
' Safe to run multiple times: /ping check avoids duplicate servers.

Option Explicit
Dim sh, fso, dir, i

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)

Function ServerAlive()
    Dim x
    ServerAlive = False
    On Error Resume Next
    Set x = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    x.SetTimeouts 1500, 1500, 1500, 1500
    x.Open "GET", "http://127.0.0.1:8377/ping", False
    x.Send
    ServerAlive = (Err.Number = 0 And x.Status = 200)
    On Error GoTo 0
End Function

If Not ServerAlive() Then
    sh.Run """C:\Python312\pythonw.exe"" """ & dir & "\steamlite_server.py""", 0, False
    For i = 1 To 20
        WScript.Sleep 500
        If ServerAlive() Then Exit For
    Next
End If

' Open as a chromeless app window in Edge (uses your normal Edge profile)
sh.Run """C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"" --app=http://127.0.0.1:8377/", 1, False
