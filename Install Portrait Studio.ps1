# Install for the current Windows user. No administrator access is required.
$ErrorActionPreference = 'Stop'
$payload = Join-Path $PSScriptRoot 'NextDraw Portrait Studio'
$sourceExe = Join-Path $payload 'PortraitStudio.exe'
if (-not (Test-Path -LiteralPath $sourceExe)) {
    throw 'Keep this installer beside the complete NextDraw Portrait Studio folder.'
}
$installRoot = Join-Path $env:LOCALAPPDATA 'Programs\NextDraw Portrait Studio'
$installedExe = Join-Path $installRoot 'PortraitStudio.exe'
$active = Get-Process -Name PortraitStudio -ErrorAction SilentlyContinue
if ($active) {
    throw 'Close Portrait Studio before updating it. Finish the current drawing first.'
}
New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
Copy-Item -Path (Join-Path $payload '*') -Destination $installRoot -Recurse -Force
$shell = New-Object -ComObject WScript.Shell
$desktopLink = Join-Path ([Environment]::GetFolderPath('Desktop')) 'NextDraw Portrait Studio.lnk'
$menuFolder = Join-Path ([Environment]::GetFolderPath('Programs')) 'NextDraw Portrait Studio'
New-Item -ItemType Directory -Path $menuFolder -Force | Out-Null
foreach ($linkPath in @($desktopLink, (Join-Path $menuFolder 'NextDraw Portrait Studio.lnk'))) {
    $shortcut = $shell.CreateShortcut($linkPath)
    $shortcut.TargetPath = $installedExe
    $shortcut.WorkingDirectory = $installRoot
    $shortcut.Description = 'Webcam to continuous-line portrait to NextDraw'
    $shortcut.IconLocation = "$installedExe,0"
    $shortcut.Save()
}
Write-Host "Installed: $installedExe"
Write-Host 'Use the NextDraw Portrait Studio desktop shortcut to open the app.'
