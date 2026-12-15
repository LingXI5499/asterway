<#
.SYNOPSIS
    Asterway 本地停止脚本：结束本项目启动的 Java、Python Agent 与前端进程。

.DESCRIPTION
    优先按 start-all.ps1 记录的进程号精确结束；若记录缺失，再按端口与命令行兜底清理。
    默认保留 PostgreSQL 与 Redis，避免影响其他项目；需要一起停止时加 -IncludeInfra。

.PARAMETER IncludeInfra
    同时停止本机 PostgreSQL 与 Redis。

.EXAMPLE
    .\stop-all.ps1

.EXAMPLE
    .\stop-all.ps1 -IncludeInfra
#>
[CmdletBinding()]
param(
    [switch]$IncludeInfra
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtimeDir = Join-Path $root '.asterway-private\local-runtime'
$pidsFile = Join-Path $runtimeDir 'pids.json'

function Say {
    param([string]$Text, [string]$Color = 'Gray')
    Write-Host $Text -ForegroundColor $Color
}

function Stop-ProcessTree {
    param([int]$Id)
    & taskkill.exe /PID $Id /T /F 2>&1 | Out-Null
}

$stopped = 0

# ---------- 1. 按启动记录精确停止 ----------
if (Test-Path $pidsFile) {
    $records = Get-Content -LiteralPath $pidsFile -Raw | ConvertFrom-Json
    foreach ($record in @($records)) {
        $proc = Get-Process -Id $record.pid -ErrorAction SilentlyContinue
        if (-not $proc) { continue }
        $ticks = [string]$proc.StartTime.ToUniversalTime().Ticks
        if ($ticks -ne [string]$record.startedTicks) { continue }
        Stop-ProcessTree -Id $record.pid
        Say "[停止] $($record.name)（PID $($record.pid)）" 'Green'
        $stopped++
    }
    Remove-Item -LiteralPath $pidsFile -Force
}

# ---------- 2. 按端口兜底清理 ----------
function Get-ProcessInfo {
    param([int]$Id)
    Get-CimInstance Win32_Process -Filter "ProcessId=$Id" -ErrorAction SilentlyContinue
}

function Find-ProjectOwner {
    param([int]$StartId)
    $current = Get-ProcessInfo -Id $StartId
    $depth = 0
    while ($current -and $depth -lt 6) {
        if ($current.CommandLine -like "*$root*" -or $current.ExecutablePath -like "*$root*") { return $current }
        if (-not $current.ParentProcessId) { break }
        $current = Get-ProcessInfo -Id $current.ParentProcessId
        $depth++
    }
    return $null
}

function Test-AgentSignature {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8001/health' -TimeoutSec 2
        return ($health.service -eq 'asterway-agent')
    }
    catch { return $false }
}

foreach ($port in @(8089, 8001, 5175)) {
    $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($connection in @($connections)) {
        $owner = Find-ProjectOwner -StartId $connection.OwningProcess
        if (-not $owner -and $port -eq 8001 -and (Test-AgentSignature)) {
            $owner = Get-ProcessInfo -Id $connection.OwningProcess
        }
        if (-not $owner) { continue }
        Stop-ProcessTree -Id $owner.ProcessId
        Say "[停止] 端口 $port 上本项目的进程（PID $($owner.ProcessId)）" 'Green'
        $stopped++
    }
}

if ($stopped -eq 0) {
    Say '没有发现本项目正在运行的 Java / Agent / 前端进程。'
}
else {
    Say "已停止 $stopped 个进程。" 'Green'
}

# ---------- 3. 可选：停止基础设施 ----------
if ($IncludeInfra) {
    $redis = Get-Process redis-server -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like '*Redis*' }
    foreach ($proc in @($redis)) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        Say "[停止] Redis（PID $($proc.Id)）" 'Green'
    }

    $service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
    if ($service -and $service.Status -eq 'Running') {
        try {
            Stop-Service -Name $service.Name -Force -ErrorAction Stop
            Say '[停止] PostgreSQL 服务。' 'Green'
        }
        catch {
            $pgCtl = 'D:\Develop\postgresql17\bin\pg_ctl.exe'
            $pgData = 'D:\Develop\postgresql17\data'
            if ((Test-Path $pgCtl) -and (Test-Path $pgData)) {
                & $pgCtl stop -D $pgData -m fast | Out-Null
                Say '[停止] PostgreSQL（pg_ctl）。' 'Green'
            }
        }
    }
}

Say '完成。'