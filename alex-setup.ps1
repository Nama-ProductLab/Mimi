# alex-setup.ps1
# Builds the "Alex" local-first advisor environment on D: (reusing a local shared
# models folder when you pass -SharedRoot, otherwise downloading the voice files).
# Uses local Ollama and Kokoro fp32 (fast on non-VNNI CPUs).
#
# Run from PowerShell:
#   powershell -ExecutionPolicy Bypass -File "D:\Alex\alex-setup.ps1"
# Optional switches:
#   -WithWhisper   adds faster-whisper package & 5s live mic test
#   -WithE5        also tests multilingual-e5-large (Swahili-capable, 2.2 GB download)

param(
    [string]$Root = 'D:\Alex',
    [string]$SharedRoot = '',
    [switch]$WithWhisper,
    [switch]$WithE5
)
if (-not $SharedRoot) { $SharedRoot = Join-Path $Root 'shared' }

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Step($n, $t) { Write-Host ''; Write-Host "[$n] $t" -ForegroundColor Cyan }
function Fail($t)     { Write-Host "STOP: $t" -ForegroundColor Red; exit 1 }

# ---------------------------------------------------------------- 0. Preflight
Step 0 'Preflight checks'
foreach ($c in 'uv', 'git', 'ollama') {
    if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { Write-Host "  WARNING: $c not found on PATH." -ForegroundColor Yellow }
}
$driveLetter = (Split-Path $Root -Qualifier).TrimEnd(':')
$freeGB = (Get-PSDrive $driveLetter).Free / 1GB
Write-Host ("  Target drive {0}: has {1:N0} GB free" -f $driveLetter, $freeGB)
if ($freeGB -lt 8) { Fail 'Need at least 8 GB free on the target drive (12 GB if you use -WithE5).' }
$freeRam = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
Write-Host ("  Free RAM right now: {0:N1} GB" -f $freeRam)
if ($freeRam -lt 2.5) { Write-Host '  WARNING: low free RAM. Close browsers and heavy apps before the smoke test.' -ForegroundColor Yellow }

# ---------------------------------------------------------------- 1. Folders
Step 1 'Creating folders and env.ps1'
foreach ($d in 'app', 'config', 'data\sources', 'data\index', 'data\shots', 'logs', 'models\kokoro', 'models\fastembed', 'models\whisper') {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root $d) | Out-Null
}
. (Join-Path $Root 'env.ps1')
Write-Host "  Caches redirected to $Root; shared assets read from $SharedRoot."

# ---------------------------------------------------------------- 2. Python environment
Step 2 'Python environment (isolated venv)'
uv venv (Join-Path $Root 'venv') --python 3.12 --allow-existing
if ($LASTEXITCODE -ne 0) { Fail 'Could not create the virtual environment.' }
$py = Join-Path $Root 'venv\Scripts\python.exe'
$pkgs = @('kokoro-onnx', 'soundfile', 'sounddevice', 'numpy', 'psutil', 'fastembed', 'lancedb', 'pypdf',
          'mss', 'pillow', 'openai', 'httpx', 'fastapi', 'uvicorn', 'python-dotenv')
if ($WithWhisper) { $pkgs += 'faster-whisper' }
uv pip install --python $py @pkgs
if ($LASTEXITCODE -ne 0) { Fail 'Package install failed.' }

# ---------------------------------------------------------------- 3. Kokoro voice files (reuse shared folder first when present)
Step 3 'Kokoro voice model (reusing the shared folder if available)'
function Copy-Or-Download($localSrc, $url, $dest, $minBytes) {
    $name = Split-Path $dest -Leaf
    if ((Test-Path $dest) -and ((Get-Item $dest).Length -ge $minBytes)) { Write-Host "  already have $name"; return }
    if ($localSrc -and (Test-Path $localSrc) -and ((Get-Item $localSrc).Length -ge $minBytes)) {
        Write-Host "  reusing local $localSrc -> $dest"
        Copy-Item -Force $localSrc $dest
        return
    }
    for ($i = 1; $i -le 3; $i++) {
        try {
            Write-Host "  downloading $name (attempt $i)"
            Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
            if ((Get-Item $dest).Length -ge $minBytes) { return }
        } catch { Start-Sleep -Seconds 3 }
    }
    Fail "Could not obtain $name"
}
$base = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
$kokoroShared = Join-Path $SharedRoot 'models\kokoro-onnx'
Copy-Or-Download (Join-Path $kokoroShared 'kokoro-v1.0.onnx')      "$base/kokoro-v1.0.onnx"      (Join-Path $Root 'models\kokoro\kokoro-v1.0.onnx')      300000000
Copy-Or-Download (Join-Path $kokoroShared 'kokoro-v1.0.int8.onnx') "$base/kokoro-v1.0.int8.onnx" (Join-Path $Root 'models\kokoro\kokoro-v1.0.int8.onnx') 90000000
Copy-Or-Download (Join-Path $kokoroShared 'voices-v1.0.bin')       "$base/voices-v1.0.bin"       (Join-Path $Root 'models\kokoro\voices-v1.0.bin')       27000000

# ---------------------------------------------------------------- 4. Ensure local Ollama is running
Step 4 'Checking local Ollama brain (zero cloud spend)'
$ollamaAlive = $false
try {
    $null = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3
    $ollamaAlive = $true
} catch {}
if (-not $ollamaAlive -and (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host '  Starting ollama serve in background...'
    Start-Process -FilePath (Get-Command ollama).Source -ArgumentList 'serve' -WindowStyle Hidden
    Start-Sleep -Seconds 3
}

# ---------------------------------------------------------------- 5. Smoke test
Step 5 'Running Alex smoke test'
$smoke = Join-Path $Root 'app\smoke_test.py'
$testArgs = @($smoke, '--root', $Root)
if ($WithE5)      { $testArgs += '--e5' }
if ($WithWhisper) { $testArgs += '--whisper' }
& $py @testArgs

Write-Host ''
Write-Host "Done! Alex report saved at $Root\logs\smoke-test.txt" -ForegroundColor Green
