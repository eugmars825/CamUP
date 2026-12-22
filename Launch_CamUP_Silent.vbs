Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = appDir
exePath = appDir & "\dist\CamUP\CamUP.exe"
If fso.FileExists(exePath) Then
    shell.Run """" & exePath & """ --mode app --silent", 0, False
Else
    shell.Run "pythonw.exe -m backend.main --mode app --silent", 0, False
End If
