# Builds dist\SysSentinel.exe (one file, no Python needed to run it).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (-not (Test-Path venv)) { python -m venv venv }
$py = '.\venv\Scripts\python.exe'
& $py -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt
if ($LASTEXITCODE) { throw 'Installing the requirements failed' }

# Parts of Qt and Python this app never uses. Leaving them out halves the size and speeds up the start.
$skip = 'PySide6.QtNetwork', 'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtOpenGL', 'PySide6.QtOpenGLWidgets',
        'PySide6.QtTest', 'PySide6.QtSql', 'PySide6.QtXml', 'PySide6.QtDBus', 'PySide6.QtPrintSupport',
        'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtUiTools', 'tkinter', 'unittest', 'pydoc', 'setuptools', 'pip'
$options = @('--noconfirm', '--clean', '--onefile', '--windowed', '--name', 'SysSentinel', '--icon', 'assets\icon.ico', '--version-file', 'build\version.txt',
             '--add-data', 'assets;assets', '--add-data', 'LICENSE;.', '--add-data', 'THIRD-PARTY.md;.', '--log-level', 'WARN')
foreach ($s in $skip) { $options += '--exclude-module'; $options += $s }
# The program of the last build is kept under another name. That also works while it is running.
$exe = 'dist\SysSentinel.exe'
$n = 1
while (Test-Path "dist\SysSentinel.old$n.exe") { $n++ }
if (Test-Path $exe) { Move-Item $exe "dist\SysSentinel.old$n.exe" }
& $py tools\version_file.py build\version.txt        # what Windows shows under Properties > Details
& $py -m PyInstaller @options app.py
if ($LASTEXITCODE) { throw 'The build failed' }
Remove-Item SysSentinel.spec -ErrorAction SilentlyContinue
'{0}  {1:N1} MB' -f (Resolve-Path dist\SysSentinel.exe), ((Get-Item dist\SysSentinel.exe).Length / 1MB)
