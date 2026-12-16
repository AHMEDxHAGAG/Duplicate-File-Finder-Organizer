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
$java = Join-Path (Split-Path $javac) 'java.exe'
Set-Content -LiteralPath 'build/java-path.txt' -Value $java
Write-Host 'Built C and Java. Run .\run.ps1 c or .\run.ps1 java'
