param([ValidateSet('c', 'java')][string]$Language = 'c')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path 'build/file_organizer.exe') -or !(Test-Path 'build/java/FileOrganizer.class')) { & "$PSScriptRoot/build.ps1" }
if ($Language -eq 'c') { & './build/file_organizer.exe' @args }
else {
    $java = (Get-Content -LiteralPath 'build/java-path.txt' -Raw).Trim()
    & $java -cp 'build/java' FileOrganizer @args
}
exit $LASTEXITCODE
