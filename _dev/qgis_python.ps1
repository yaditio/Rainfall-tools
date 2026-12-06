# Helper: run a Python script inside the QGIS 4.2.3 Python environment.
# Usage: .\_dev\qgis_python.ps1 -Script "path\to\script.py"
param(
    [Parameter(Mandatory = $true)]
    [string]$Script
)

$qgisRoot = "D:\Program Files\QGIS"
$envFile = Join-Path $qgisRoot "bin\qgis-bin.env"

# Load environment variables from qgis-bin.env
Get-Content $envFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#")) {
        $idx = $line.IndexOf("=")
        if ($idx -gt 0) {
            $key = $line.Substring(0, $idx)
            $value = $line.Substring($idx + 1)
            Set-Item -Path "Env:$key" -Value $value
        }
    }
}

# Remove empty PATH entries (breaks os.add_dll_directory on Windows)
$env:PATH = ($env:PATH -split ";" | Where-Object { $_ -and (Test-Path $_) }) -join ";"

# Ensure QGIS python bindings are importable
$qgisPython = Join-Path $qgisRoot "apps\qgis\python"
$env:PYTHONPATH = "$qgisPython;$env:PYTHONPATH"

$python = Join-Path $qgisRoot "apps\Python312\python.exe"
& $python $Script
exit $LASTEXITCODE
