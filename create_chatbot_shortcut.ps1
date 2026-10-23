# Recreate the shortcut after moving the project folder.
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $projectRoot 'KBO Chatbot.lnk'))
$shortcut.TargetPath = Join-Path $projectRoot 'start_chatbot.bat'
$shortcut.Arguments = ''
$shortcut.WorkingDirectory = $projectRoot
$shortcut.IconLocation = (Join-Path $projectRoot 'assets\baseball.ico') + ',0'
$shortcut.Description = 'KBO AI Chatbot'
$shortcut.Save()
Write-Host 'Created: KBO Chatbot.lnk'
