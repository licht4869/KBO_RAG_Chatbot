# Repair the bundled Python reference after moving/renaming the project.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$configPath = Join-Path $projectRoot '.venv\pyvenv.cfg'

try {
    if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $configPath)) {
        throw 'Project Python environment is missing. Follow the setup in README.md.'
    }
    $config = [System.IO.File]::ReadAllText($configPath)
    $version = [regex]::Match($config, '(?m)^version_info\s*=\s*(\d+\.\d+\.\d+)\s*$')
    if ($version.Success) {
        $bundledHome = Join-Path $projectRoot ('.tools\python\cpython-' + $version.Groups[1].Value + '-windows-x86_64-none')
        $configuredHome = [regex]::Match($config, '(?m)^home\s*=\s*([^\r\n]+)')
        if ((Test-Path -LiteralPath (Join-Path $bundledHome 'python.exe')) -and $configuredHome.Success -and
            $configuredHome.Groups[1].Value.Trim() -ne $bundledHome) {
            # Match the existing environment's exact version; keep installed packages.
            $config = $config.Remove($configuredHome.Index, $configuredHome.Length).Insert($configuredHome.Index, 'home = ' + $bundledHome)
            [System.IO.File]::WriteAllText($configPath, $config, (New-Object System.Text.UTF8Encoding($false)))
            Write-Host '[INFO] Updated the moved project Python path.'
        }
    }
    & $python -c "import sys; import streamlit; print('Python ' + sys.version.split()[0] + ' / Streamlit ' + streamlit.__version__)"
    if ($LASTEXITCODE -ne 0) {
        throw 'Python or Streamlit could not start. Follow the setup in README.md.'
    }
    exit 0
} catch {
    Write-Host ('[ERROR] ' + $_.Exception.Message)
    exit 1
}
