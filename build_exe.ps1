# build_exe.ps1 -- Build instant-launch (<1s) standalone windowed Alex.exe + Desktop shortcut
$ErrorActionPreference = 'Stop'
$Root = 'D:\Alex'
Set-Location $Root
. (Join-Path $Root 'env.ps1')

$py = Join-Path $Root 'venv\Scripts\python.exe'

Write-Host '==> Generating floating orb icon'
& $py (Join-Path $Root 'app\build_icon.py')

Write-Host '==> Building fast-launch Alex.exe (PyInstaller --onefile --windowed)'
& $py -m PyInstaller --noconfirm --clean `
    --onefile --windowed `
    --name 'Alex' `
    --icon (Join-Path $Root 'assets\alex.ico') `
    (Join-Path $Root 'app\launcher.pyw')

if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$exe = Join-Path $Root 'dist\Alex.exe'
Write-Host "Built: $exe ($([math]::Round((Get-Item $exe).Length/1MB, 1)) MB)"

Write-Host '==> Creating Desktop shortcut'
& $py -c "import os, win32com.client; ws=win32com.client.Dispatch('WScript.Shell'); exe=os.path.abspath(r'$exe'); lnk=os.path.join(ws.SpecialFolders('Desktop'),'Alex.lnk'); s=ws.CreateShortcut(lnk); s.TargetPath=exe; s.WorkingDirectory=r'$Root'; s.IconLocation=exe+',0'; s.Description='Alex - Local Advisor & Floating Orb HUD'; s.Save(); print('Shortcut:', lnk)"
