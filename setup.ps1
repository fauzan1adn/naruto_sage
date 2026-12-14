$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$runtimeDir = Join-Path $PSScriptRoot '.runtime'
$runtimePython = Join-Path $runtimeDir 'Scripts\python.exe'

function Test-Python([string] $candidate) {
    if (-not $candidate -or -not (Test-Path $candidate)) { return $false }
    try {
        & $candidate -c "import sys,struct,tkinter,venv,ensurepip; assert (3,10) <= sys.version_info[:2] <= (3,13); assert struct.calcsize('P') == 8" 2>$null
        return $LASTEXITCODE -eq 0
    }
    catch { return $false }
}

try {
    if (Test-Path $runtimePython) {
        try {
            & $runtimePython -c "import tkinter,curl_cffi,pyamf,Crypto; from importlib.metadata import version; assert version('Py3AMF') == '0.9.1'; assert version('curl_cffi').split('.')[:2] == ['0','17']" 2>$null
            if ($LASTEXITCODE -eq 0) {
                Write-Host 'Semua kebutuhan sudah siap. Buka 02-Start.bat.' -ForegroundColor Green
                exit 0
            }
        }
        catch { Write-Host 'Requirement perlu diperbaiki/dipasang.' }
    }

    $candidates = @()
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($version in @('-3.11', '-3.12', '-3.13', '-3.10')) {
            try {
                $candidate = & $launcher.Source $version -c 'import sys; print(sys.executable)' 2>$null
                if ($LASTEXITCODE -eq 0) { $candidates += $candidate }
            }
            catch { continue }
        }
    }
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand -and $pythonCommand.Source -notmatch 'WindowsApps') { $candidates += $pythonCommand.Source }
    foreach ($base in @($env:LOCALAPPDATA, $env:ProgramFiles)) {
        foreach ($suffix in @('Programs\Python\Python311\python.exe', 'Python311\python.exe', 'Python312\python.exe', 'Python313\python.exe')) {
            $candidates += Join-Path $base $suffix
        }
    }
    $selectedPython = $null
    foreach ($candidate in $candidates) {
        if (Test-Python $candidate) { $selectedPython = $candidate; break }
    }

    if (-not $selectedPython) {
        if (-not [Environment]::Is64BitOperatingSystem) { throw 'Aplikasi memerlukan Windows 64-bit.' }
        Write-Host 'Python yang sesuai belum tersedia. Mengunduh Python 3.11 dari python.org...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $downloadDir = Join-Path ([IO.Path]::GetTempPath()) ('ns-python-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $downloadDir | Out-Null
        $installerPath = Join-Path $downloadDir 'python-installer.exe'
        try {
            Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' -OutFile $installerPath
            $signature = Get-AuthenticodeSignature -FilePath $installerPath
            if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
                throw 'Tanda tangan installer Python tidak valid; instalasi dibatalkan.'
            }
            $installDir = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311'
            $arguments = @('/quiet', 'InstallAllUsers=0', 'Include_pip=1', 'Include_tcltk=1', 'Include_test=0',
                           'Include_launcher=0', 'PrependPath=0', 'Shortcuts=0', ('TargetDir="' + $installDir + '"'))
            Write-Host 'Memasang Python untuk user Windows saat ini...'
            $process = Start-Process -FilePath $installerPath -ArgumentList $arguments -Wait -PassThru
            if ($process.ExitCode -notin @(0, 3010)) { throw ('Installer Python gagal: ' + $process.ExitCode) }
            $selectedPython = Join-Path $installDir 'python.exe'
            if (-not (Test-Python $selectedPython)) { throw 'Python/Tkinter belum dapat dijalankan setelah instalasi.' }
        }
        finally {
            Remove-Item -LiteralPath $downloadDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    if (-not (Test-Path $runtimePython)) {
        Write-Host 'Membuat lingkungan aplikasi lokal...'
        & $selectedPython -m venv $runtimeDir
        if ($LASTEXITCODE -ne 0) { throw 'Gagal membuat lingkungan Python aplikasi.' }
    }
    Write-Host 'Memeriksa dan memasang requirement aplikasi...'
    & $runtimePython -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Instalasi requirement gagal. Periksa koneksi internet lalu jalankan kembali.' }
    & $runtimePython -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Ada dependensi yang tidak cocok.' }
    & $runtimePython -c 'import tkinter,curl_cffi,pyamf,Crypto'
    if ($LASTEXITCODE -ne 0) { throw 'Pemeriksaan akhir Python/Tkinter/dependensi gagal.' }
    Write-Host 'Siap. Buka 02-Start.bat untuk menjalankan aplikasi.' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host ('Setup gagal: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
