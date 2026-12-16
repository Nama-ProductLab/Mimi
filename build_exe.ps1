# build_exe.ps1 -- Build standalone windowed Mimi.exe + Desktop shortcut (local install in D:\Mimi)
# The exe is a tiny launcher: at runtime it starts app\desktop.pyw from this same
# folder with the local venv, so fixes to app\*.py apply immediately without a rebuild.
param([string]$Root = 'D:\Mimi')
$ErrorActionPreference = 'Stop'
Set-Location $Root
if (Test-Path (Join-Path $Root 'env.ps1')) { . (Join-Path $Root 'env.ps1') }

$py = Join-Path $Root 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "venv python not found at $py (run the setup script first)" }

Write-Host '[1/4] Generating floating orb icon'
& $py (Join-Path $Root 'app\build_icon.py')
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

Write-Host '[2/4] Building Mimi.exe (PyInstaller --onefile --windowed, local packages only)'
& $py -m PyInstaller --noconfirm --clean `
    --onefile --windowed `
    --name 'Mimi' `
    --icon (Join-Path $Root 'assets\mimi.ico') `
    (Join-Path $Root 'app\launcher.pyw')
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$exe = Join-Path $Root 'dist\Mimi.exe'
Write-Host "Built: $exe ($([math]::Round((Get-Item $exe).Length/1MB, 1)) MB)"

Write-Host '[3/4] Creating Desktop shortcut Mimi.lnk'
& $py -c "import os, win32com.client; ws=win32com.client.Dispatch('WScript.Shell'); exe=os.path.abspath(r'$exe'); lnk=os.path.join(ws.SpecialFolders('Desktop'),'Mimi.lnk'); s=ws.CreateShortcut(lnk); s.TargetPath=exe; s.WorkingDirectory=r'$Root'; s.IconLocation=r'$Root\assets\mimi.ico'+',0'; s.Description='Mimi - Local Personal Companion & Active Overlay'; s.Save(); print('Shortcut:', lnk)"

Write-Host '[4/4] Creating Start Menu shortcut Mimi.lnk'
$programs = [Environment]::GetFolderPath('Programs')
& $py -c "import win32com.client; ws=win32com.client.Dispatch('WScript.Shell'); exe=r'$exe'; lnk=r'$programs\Mimi.lnk'; s=ws.CreateShortcut(lnk); s.TargetPath=exe; s.WorkingDirectory=r'$Root'; s.IconLocation=r'$Root\assets\mimi.ico'+',0'; s.Description='Mimi - Local Personal Companion & Active Overlay'; s.Save(); print('Shortcut:', lnk)"
Write-Host 'Done. Launch Mimi from the Desktop shortcut, the Start Menu, or dist\Mimi.exe.'
