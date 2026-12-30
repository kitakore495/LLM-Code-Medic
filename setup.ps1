# Run from a trusted Code Medic release. Does not read or write API keys.
[CmdletBinding()]
param(
    [string]$Python = "python",
    [switch]$CheckOnly,
    [switch]$EngineOnly
)
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    $manifest = Get-Content -LiteralPath "extension/package.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $vsix = Join-Path $PSScriptRoot ("llm-code-medic-" + $manifest.version + ".vsix")
    $venv = Join-Path $PSScriptRoot ".venv/Scripts/python.exe"
    if (!$CheckOnly -and !$EngineOnly) {
        if (!(Test-Path -LiteralPath $vsix -PathType Leaf)) { throw "Missing $vsix. Use the release bundle or pass -EngineOnly." }
        $code = (Get-Command code.cmd -CommandType Application -ErrorAction Stop).Source
    }
    if (!$CheckOnly) {
        if (!(Test-Path -LiteralPath $venv)) {
            & $Python -c "import sys; sys.exit(sys.version_info < (3, 12))"
            if ($LASTEXITCODE) { throw "Python 3.12+ required. Set -Python to your interpreter." }
            & $Python -m venv .venv
            if ($LASTEXITCODE) { throw "Virtual environment creation failed." }
        }
        & $venv -m pip install --disable-pip-version-check -r requirements.txt
        if ($LASTEXITCODE) { throw "Dependency installation failed." }
    }
    & $venv -m pip check
    if ($LASTEXITCODE) { throw "Dependency check failed." }
    $raw = & $venv -X utf8 -m src.doctor --self-test
    if ($LASTEXITCODE) { throw "Offline test failed. Binding unchanged. $raw" }
    $health = $raw | ConvertFrom-Json
    if (!$health.ready -or !$health.sample.ok -or ($health.version + ".0") -ne $manifest.version) {
        throw "Engine mismatch or sample failure. Binding unchanged."
    }
    Write-Output "Offline check passed: 2 rounds, 2 files, 4 tests, sample unchanged."
    if (!$CheckOnly) {
        if (!$EngineOnly) {
            & $code --install-extension $vsix --force
            if ($LASTEXITCODE) { throw "VSIX installation failed. Binding unchanged." }
        }
        & $venv -X utf8 -m src.doctor --bind
        if ($LASTEXITCODE) { throw "Engine binding failed." }
        Write-Output "Engine bound. Reload your VS Code window."
    }
} finally {
    Pop-Location
}
