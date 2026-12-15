# CODE V console launcher (ASCII only)
# Run main.py through PowerShell on purpose:
# DSE only lets the CODE V batch engine run when the process chain
# contains powershell.exe. Launching python directly from wscript makes
# codev.exe exit without writing its output file.
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $base
$py = "C:\Users\wells\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\python.exe"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONDONTWRITEBYTECODE = "1"
& $py -u (Join-Path $base "main.py")
