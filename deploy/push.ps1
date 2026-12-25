# Sends the app to the server and restarts it.
#   .\deploy\push.ps1 -Server 1.2.3.4 -Site example.com            update the code, keep the live settings
#   .\deploy\push.ps1 -Server 1.2.3.4 -Site example.com -Settings  also send the Gemini key and live settings
# -Site is the server's own address. -Link is the address people see, used in emails: https://getarka.vercel.app
param([Parameter(Mandatory)][string]$Server, [Parameter(Mandatory)][string]$Site, [string]$Link = "https://$Site", [switch]$Settings)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$ssh = @("-i", "$root\keys\vendor-onboarding", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15")
$to = "ubuntu@$Server"
$pack = Join-Path $env:TEMP "vendor-onboarding.tgz"

# Only what the app needs. Never the local database, uploads, .env or keys.
tar -czf $pack -C $root --exclude=__pycache__ --exclude=results backend/app backend/data backend/samples backend/requirements.lock.txt frontend/index.html frontend/assets
if ($LASTEXITCODE) { throw "Couldn't pack the app" }
scp -q @ssh $pack "${to}:/tmp/vendor-onboarding.tgz"
if ($LASTEXITCODE) { throw "Couldn't reach the server" }
scp -q @ssh "$PSScriptRoot\server-setup.sh" "${to}:/tmp/server-setup.sh"
Remove-Item $pack

if ($Settings) {  # through the encrypted connection, and never shown
    $key = (Get-Content "$root\backend\.env" | Where-Object { $_ -match '^GEMINI_API_KEY=' }) -replace '^GEMINI_API_KEY=', ''
    if (-not $key) { throw "No GEMINI_API_KEY in backend\.env" }
    "GEMINI_API_KEY=$key`nSECURE_COOKIE=true`nDEMO=true`nAPP_URL=$Link" |
        ssh @ssh $to 'umask 077; cat > /tmp/vendor-onboarding.env'
    if ($LASTEXITCODE) { throw "Couldn't send the settings" }
}
ssh @ssh $to "tr -d '\r' < /tmp/server-setup.sh > /tmp/setup.sh; sudo bash /tmp/setup.sh $Site; code=`$?; rm -f /tmp/setup.sh /tmp/server-setup.sh; exit `$code"
if ($LASTEXITCODE) { throw "The setup didn't finish" }
"Done: https://$Site"
