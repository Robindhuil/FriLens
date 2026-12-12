# Pripraví notebook na mapovanie: živý monitor (Rerun) a výpočet mapy (PyTorch s CUDA,
# COLMAP, hloc), k tomu ffmpeg a scrcpy.
#
#   powershell -ExecutionPolicy Bypass -File tools\mapping\setup.ps1
#   powershell -ExecutionPolicy Bypass -File tools\mapping\setup.ps1 -MonitorOnly
#
# Dá sa spúšťať opakovane: čo už je nainštalované, preskočí. Na konci vypíše kontrolu.
# Prostredie Pythonu aj hloc idú mimo repa (do profilu používateľa), lebo majú spolu
# okolo 6 GB a v gite nemajú čo robiť.

param(
    [string]$Venv = (Join-Path $env:USERPROFILE 'frilens-venv'),
    [string]$Hloc = (Join-Path $env:USERPROFILE 'hloc'),
    # Len monitor: bez PyTorchu a hloc. Rýchle, stačí na prehrávanie logov v Rerune.
    [switch]$MonitorOnly,
    # Napríklad cu128. Bez neho sa skúšajú postupne cu128, cu126, cu130.
    [string]$Cuda = ''
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $Venv 'Scripts\python.exe'

function Update-SessionPath {
    # winget mení PATH v registri, nie v bežiacom okne. Bez tohto by práve nainštalovaný
    # program nebolo vidieť až do nového PowerShellu.
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Invoke-Quiet([scriptblock]$Block) {
    # Natívny príkaz, ktorý píše na stderr, by vo Windows PowerShelli 5.1 pri presmerovaní
    # a ErrorActionPreference = Stop zhodil skript. Tu je chyba očakávaná odpoveď.
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Block 2>&1 | Out-Null
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $old
    }
}

function Install-WithWinget([string]$Command, [string]$Id, [string]$Label) {
    if (Get-Command $Command -ErrorAction SilentlyContinue) {
        Write-Host "ok          $Label"
        return
    }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Chýba winget. Nainštaluj z Microsoft Store aplikáciu 'App Installer' a spusti skript znova."
    }
    Write-Host "inštalujem  $Label ($Id)"
    winget install --exact --id $Id --silent --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { throw "winget nenainštaloval $Id (kód $LASTEXITCODE)." }
    Update-SessionPath
}

function Test-Python312 {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) { return $false }
    return (Invoke-Quiet { py -3.12 -c "import sys" }) -eq 0
}

function Invoke-Pip([string[]]$Arguments) {
    & $python -m pip @Arguments
    if ($LASTEXITCODE -ne 0) { throw "pip $($Arguments -join ' ') skončil s kódom $LASTEXITCODE." }
}

Write-Host '== Programy'

# Python 3.12 zámerne, nie najnovší: knižnice na výpočet mapy majú pre neho hotové balíky.
if (Test-Python312) {
    Write-Host 'ok          Python 3.12'
} else {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Chýba winget. Nainštaluj z Microsoft Store aplikáciu 'App Installer' a spusti skript znova."
    }
    Write-Host 'inštalujem  Python 3.12 (Python.Python.3.12)'
    winget install --exact --id Python.Python.3.12 --silent --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { throw "winget nenainštaloval Python 3.12 (kód $LASTEXITCODE)." }
    Update-SessionPath
    if (-not (Test-Python312)) { throw 'Python 3.12 sa nainštaloval, ale py -3.12 ho nevidí. Otvor nový PowerShell a spusti skript znova.' }
}

Install-WithWinget 'git' 'Git.Git' 'Git'
Install-WithWinget 'ffmpeg' 'Gyan.FFmpeg' 'ffmpeg'
Install-WithWinget 'scrcpy' 'Genymobile.scrcpy' 'scrcpy'

Write-Host ''
Write-Host "== Prostredie Pythonu: $Venv"

if (-not (Test-Path $python)) {
    py -3.12 -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "Nepodarilo sa vytvoriť prostredie v $Venv." }
}
Invoke-Pip @('install', '--upgrade', 'pip')
Invoke-Pip @('install', '-r', (Join-Path $PSScriptRoot 'requirements.txt'))

if (-not $MonitorOnly) {
    Write-Host ''
    Write-Host '== PyTorch s CUDA'

    $hasCuda = (Invoke-Quiet { & $python -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" }) -eq 0
    if ($hasCuda) {
        Write-Host 'ok          PyTorch vidí grafickú kartu'
    } else {
        # Verzia bez CUDA z PyPI by sa tvárila ako splnená požiadavka a zostala by.
        if ((Invoke-Quiet { & $python -c "import torch" }) -eq 0) {
            Invoke-Pip @('uninstall', '-y', 'torch', 'torchvision')
        }
        $variants = if ($Cuda) { @($Cuda) } else { @('cu128', 'cu126', 'cu130') }
        $installed = $false
        foreach ($variant in $variants) {
            Write-Host "skúšam      PyTorch $variant"
            & $python -m pip install torch torchvision --index-url "https://download.pytorch.org/whl/$variant"
            if ($LASTEXITCODE -eq 0) { $installed = $true; break }
        }
        if (-not $installed) { throw "PyTorch s CUDA sa nenainštaloval ani z jedného z: $($variants -join ', ')." }
    }

    Write-Host ''
    Write-Host "== hloc: $Hloc"

    if (-not (Test-Path (Join-Path $Hloc 'setup.py'))) {
        git clone --recursive https://github.com/cvg/Hierarchical-Localization $Hloc
        if ($LASTEXITCODE -ne 0) { throw 'git clone hloc zlyhal.' }
    }
    # Až po PyTorchi: hloc chce torch>=1.1, a ten s CUDA tú požiadavku splní, takže ho pip nechá.
    Invoke-Pip @('install', '-e', $Hloc)
}

Write-Host ''
Write-Host '== Kontrola'

$ok = $true
function Report([bool]$Pass, [string]$Label, [string]$Hint) {
    if ($Pass) {
        Write-Host "ok          $Label"
    } else {
        Write-Host "CHÝBA       $Label - $Hint"
        $script:ok = $false
    }
}

Report (Test-Path $python) 'prostredie Pythonu' 'spusti skript znova'
Report (Test-Path (Join-Path $Venv 'Scripts\rerun.exe')) 'Rerun' 'pip install -r tools\mapping\requirements.txt'
Report ([bool](Get-Command ffmpeg -ErrorAction SilentlyContinue)) 'ffmpeg' 'otvor nový PowerShell; ak stále chýba, winget install Gyan.FFmpeg'
Report ([bool](Get-Command scrcpy -ErrorAction SilentlyContinue)) 'scrcpy' 'otvor nový PowerShell; ak stále chýba, winget install Genymobile.scrcpy'

# Ten istý adb ako v pull-logs.ps1: ten, čo prišiel s Unity.
$adb = Get-ChildItem 'C:\Program Files\Unity\Hub\Editor\*\Editor\Data\PlaybackEngines\AndroidPlayer\SDK\platform-tools\adb.exe' -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
Report ([bool]($adb -or (Get-Command adb -ErrorAction SilentlyContinue))) 'adb' 'nainštaluj v Unity Hube modul Android Build Support'

if (-not $MonitorOnly) {
    $cudaOk = (Invoke-Quiet { & $python -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" }) -eq 0
    Report $cudaOk 'PyTorch vidí grafickú kartu' 'aktualizuj ovládač NVIDIA (aplikácia NVIDIA alebo nvidia.com) a spusti skript znova'
    if ($cudaOk) {
        & $python -c "import torch; print('            ' + torch.__version__ + ', ' + torch.cuda.get_device_name(0))"
    }
    $hlocOk = (Invoke-Quiet { & $python -c "import hloc, pycolmap, lightglue" }) -eq 0
    Report $hlocOk 'hloc, pycolmap, LightGlue' 'pozri chyby vyššie pri inštalácii hloc'
}

Write-Host ''
if ($ok) {
    Write-Host 'Všetko je pripravené. Rerun sa otvorí príkazom:'
    Write-Host "  & `"$Venv\Scripts\rerun.exe`""
} else {
    Write-Host 'Niečo chýba, pozri riadky CHÝBA vyššie. Skript sa dá spustiť znova.'
    exit 1
}
