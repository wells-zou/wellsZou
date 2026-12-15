' CODE V console silent launcher - double-click this file to start.
' ASCII ONLY: no Chinese anywhere in this file (wscript reads ANSI/GBK).
' IMPORTANT: python is started THROUGH powershell.exe on purpose.
' DSE only authorizes the CODE V batch engine when the process chain
' contains powershell.exe; launching python directly makes codev.exe
' exit without writing its .lis output.
' Also: never redirect output to logs here (cmd.exe is not DSE-authorized).
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
ps = "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
sh.CurrentDirectory = base
sh.Run """" & ps & """ -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & base & "\_run_gui.ps1""", 0, False
