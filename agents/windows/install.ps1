# JARVIS Windows Agent installer
$ErrorActionPreference = "Stop"

Write-Host "JARVIS Windows Agent setup" -ForegroundColor Cyan
Write-Host "Use a dedicated DEVELOPMENT HTTPS backend only. Do not use the live Render URL." -ForegroundColor Yellow

$python = Get-Command py -ErrorAction SilentlyContinue
if (-not $python) {
    throw "Python launcher not found. Install Python 3.11+ from https://www.python.org/downloads/windows/ and enable the Python Launcher."
}

$versionText = & py -3 -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0) { throw "Could not run Python 3." }
$parts = $versionText.Trim().Split('.')
if ([int]$parts[0] -lt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -lt 11)) {
    throw "Python 3.11 or newer is required. Detected $versionText."
}

$baseUrl = (Read-Host "Enter the JARVIS DEVELOPMENT server URL (https://...)").Trim().TrimEnd('/')
try { $uri = [Uri]$baseUrl } catch { throw "Invalid server URL." }
$isLocalHttp = ($uri.Scheme -eq "http" -and $uri.Host -in @("localhost", "127.0.0.1"))
if (($uri.Scheme -ne "https" -and -not $isLocalHttp) -or $uri.UserInfo -or $uri.Query -or $uri.Fragment) {
    throw "Server URL must be HTTPS (HTTP is allowed only for localhost development)."
}

Write-Host "Installing Python dependencies..." -ForegroundColor Cyan
& py -3 -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }
& py -3 -m pip install -r (Join-Path $PSScriptRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Agent dependency installation failed." }

[Environment]::SetEnvironmentVariable("JARVIS_BASE_URL", $baseUrl, "User")
$env:JARVIS_BASE_URL = $baseUrl
Write-Host "Development server URL saved for your Windows user." -ForegroundColor Green

$pairNow = Read-Host "Pair this PC now using the one-time 8-digit code? (Y/N)"
if ($pairNow -match "^(Y|YES)$") {
    & py -3 (Join-Path $PSScriptRoot "jarvis_agent.py") --pair
    if ($LASTEXITCODE -ne 0) { throw "Pairing failed. Check the server URL and one-time code." }
    Write-Host "Pairing completed. The device token is held in Windows Credential Manager." -ForegroundColor Green
    $startNow = Read-Host "Start the agent now? (Y/N)"
    if ($startNow -match "^(Y|YES)$") {
        & py -3 (Join-Path $PSScriptRoot "jarvis_agent.py")
    }
} else {
    Write-Host "Setup complete. Pair later with: py -3 jarvis_agent.py --pair" -ForegroundColor Yellow
}
