Set WshShell = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = dir

pyw = "D:\Python311\pythonw.exe"
If Not CreateObject("Scripting.FileSystemObject").FileExists(pyw) Then
    pyw = "pythonw.exe"
End If

WshShell.Run """" & pyw & """ """ & dir & "\controller.py""", 0, False
