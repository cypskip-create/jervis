' Silent Windows Desktop Launcher for Jervis Terminal (zero console window flash)
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
rootDir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = rootDir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pyw) Then
    pyw = "pythonw.exe"
End If
Set env = shell.Environment("PROCESS")
env("PYTHONPATH") = rootDir & "\jervis_system\src"
shell.CurrentDirectory = rootDir
shell.Run """" & pyw & """ -m jervis_os --desktop --port 8790", 0, False
