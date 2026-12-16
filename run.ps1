param([ValidateSet('c', 'java', 'go', 'rust', 'cgo')][string]$Language = 'c')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path 'build/file_organizer.exe') -or !(Test-Path 'build/java/FileOrganizer.class')) { & "$PSScriptRoot/build.ps1" }
if ($Language -eq 'c') { & './build/file_organizer.exe' @args }
elseif ($Language -eq 'go') {
    if (!(Test-Path 'build/file_organizer_go.exe')) { throw 'Go build missing; install Go and re-run .\build.ps1.' }
    & './build/file_organizer_go.exe' @args
}
elseif ($Language -eq 'rust') {
    if (!(Test-Path 'build/file_organizer_rust.exe')) { throw 'Rust build missing; install Rust (cargo) and re-run .\build.ps1.' }
    & './build/file_organizer_rust.exe' @args
}
elseif ($Language -eq 'cgo') {
    if (!(Test-Path 'build/file_organizer_cgo.exe')) { throw 'CGO build missing; install Go and a C compiler, then re-run .\build.ps1.' }
    & './build/file_organizer_cgo.exe' @args
}
else {
    $java = (Get-Content -LiteralPath 'build/java-path.txt' -Raw).Trim()
    & $java -cp 'build/java' FileOrganizer @args
}
exit $LASTEXITCODE
