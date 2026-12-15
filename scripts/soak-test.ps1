# Asterway 稳定性冒烟：轮询健康端点与关键端口，输出 CSV 与汇总。
# 用法：pwsh -File scripts/soak-test.ps1 -Minutes 5 -IntervalSeconds 5
param(
    [int]$Minutes = 5,
    [int]$IntervalSeconds = 5
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root '.asterway-private\local-runtime'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$csv = Join-Path $logDir "soak-$stamp.csv"

$httpTargets = @(
    @{ Name = 'agent-health'; Url = 'http://127.0.0.1:8001/health' },
    @{ Name = 'frontend'; Url = 'http://127.0.0.1:5175/' }
)
$tcpPorts = 5432, 6379, 8089, 8001, 5175

'ts,target,ok,status,latency_ms,note' | Set-Content -LiteralPath $csv -Encoding utf8
$deadline = (Get-Date).AddMinutes($Minutes)
$total = 0
$failures = 0
$agentLatencies = [System.Collections.Generic.List[double]]::new()

while ((Get-Date) -lt $deadline) {
    $ts = (Get-Date).ToString('o')
    foreach ($target in $httpTargets) {
        $total++
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $ok = $false; $status = 0; $note = ''
        try {
            $response = Invoke-WebRequest -Uri $target.Url -UseBasicParsing -TimeoutSec 5
            $status = [int]$response.StatusCode
            $ok = $status -ge 200 -and $status -lt 400
            if (-not $ok) { $note = 'unexpected-status' }
        }
        catch {
            $note = $_.Exception.Message -replace ',', ';'
        }
        $sw.Stop()
        if (-not $ok) { $failures++ }
        if ($target.Name -eq 'agent-health' -and $ok) { $agentLatencies.Add($sw.Elapsed.TotalMilliseconds) }
        "$ts,$($target.Name),$ok,$status,$([math]::Round($sw.Elapsed.TotalMilliseconds,1)),$note" | Add-Content -LiteralPath $csv -Encoding utf8
    }
    foreach ($port in $tcpPorts) {
        $total++
        $ok = Test-NetConnection 127.0.0.1 -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue
        if (-not $ok) { $failures++ }
        "$ts,port-$port,$ok,0,0,tcp" | Add-Content -LiteralPath $csv -Encoding utf8
    }
    Start-Sleep -Seconds $IntervalSeconds
}

$p95 = 'n/a'
if ($agentLatencies.Count -gt 0) {
    $sorted = $agentLatencies | Sort-Object
    $index = [math]::Min($sorted.Count - 1, [math]::Ceiling($sorted.Count * 0.95) - 1)
    $p95 = [math]::Round($sorted[$index], 1)
}
"checks=$total failures=$failures agentHealthP95ms=$p95 csv=$csv"
if ($failures -gt 0) { exit 1 }