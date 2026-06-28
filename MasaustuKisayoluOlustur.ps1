$hedef = Join-Path $PSScriptRoot "baslat.bat"
$masaustu = [Environment]::GetFolderPath("Desktop")
$kisayol = Join-Path $masaustu "Akilli Ogrenme Asistani.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($kisayol)
$shortcut.TargetPath = $hedef
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,44"
$shortcut.Save()

Write-Host "Masaustu kisayolu olusturuldu: $kisayol"
