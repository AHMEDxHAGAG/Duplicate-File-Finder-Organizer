$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force -Path 'build', 'build/java' | Out-Null
$compiler = Get-Command gcc -ErrorAction SilentlyContinue
$gcc = if (Test-Path 'C:\Program Files\CodeBlocks\MinGW\bin\gcc.exe') {
    'C:\Program Files\CodeBlocks\MinGW\bin\gcc.exe'
} elseif ($compiler) { $compiler.Source } else { throw 'Install GCC with POSIX Pthreads support.' }
$javaCompiler = Get-Command javac -ErrorAction SilentlyContinue
$javac = if ($env:JAVA_HOME -and (Test-Path "$env:JAVA_HOME/bin/javac.exe")) {
    "$env:JAVA_HOME/bin/javac.exe"
} elseif ($javaCompiler) { $javaCompiler.Source } else {
    $jdk = Get-ChildItem "$env:USERPROFILE/.jdks" -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path "$($_.FullName)/bin/javac.exe" } | Sort-Object Name -Descending | Select-Object -First 1
    if (!$jdk) { throw 'Install a JDK (Java 8 or newer), and set JAVA_HOME.' }
    "$($jdk.FullName)/bin/javac.exe"
}
& $gcc -std=c11 -O2 -Wall -Wextra -Wpedantic -pthread -static 'c/file_organizer.c' -o 'build/file_organizer.exe'
if ($LASTEXITCODE -ne 0) { throw 'C compilation failed.' }
& $javac -source 8 -target 8 -Xlint:-options -d 'build/java' 'java/FileOrganizer.java'
if ($LASTEXITCODE -ne 0) { throw 'Java compilation failed.' }
$goCompiler = Get-Command go -ErrorAction SilentlyContinue
if ($goCompiler) {
    Push-Location 'go'
    try { & $goCompiler.Source build -o '../build/file_organizer_go.exe' . }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Go compilation failed.' }
    $env:CGO_ENABLED = '1'
    Push-Location 'cgo'
    try { & $goCompiler.Source build -o '../build/file_organizer_cgo.exe' . }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'CGO compilation failed.' }
} else {
    Write-Host 'Go toolchain not found; skipping the Go and CGO builds (C and Java still built).'
}
$cargo = Get-Command cargo -ErrorAction SilentlyContinue
if ($cargo) {
    Push-Location 'rust'
    try { & $cargo.Source build --release }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Rust compilation failed.' }
    Copy-Item -LiteralPath 'rust/target/release/file_organizer_rust.exe' -Destination 'build/file_organizer_rust.exe' -Force
} else {
    Write-Host 'Cargo not found; skipping the Rust build.'
}
$java = Join-Path (Split-Path $javac) 'java.exe'
Set-Content -LiteralPath 'build/java-path.txt' -Value $java
Write-Host 'Built C and Java (and Go/CGO/Rust when their toolchains are available). Run .\run.ps1 c, java, go, rust or cgo'
