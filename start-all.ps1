<#
.SYNOPSIS
    Asterway 本地一键启动脚本：PostgreSQL / Redis -> Java 后端 -> Python Agent -> 前端。

.DESCRIPTION
    按 README 的启动顺序依次检查并启动四个部分。已在运行的服务会跳过，不会重复启动。
    需要重新打包 Java 时自动检测源码是否比 jar 新；也可用 -Rebuild 强制打包。

.PARAMETER Rebuild
    强制重新执行 Maven 打包，即使 jar 已是最新。

.PARAMETER Open
    全部就绪后自动用默认浏览器打开前端页面。

.EXAMPLE
    .\start-all.ps1

.EXAMPLE
    .\start-all.ps1 -Rebuild -Open
#>
[CmdletBinding()]
param(
    [switch]$Rebuild,
    [switch]$Open
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtimeDir = Join-Path $root '.asterway-private\local-runtime'
$configFile = Join-Path $runtimeDir 'config\application.yml'
$pidsFile = Join-Path $runtimeDir 'pids.json'
$logDir = $runtimeDir

function Say {
    param([string]$Text, [string]$Color = 'Gray')
    Write-Host $Text -ForegroundColor $Color
}

function Test-Port {
    param([int]$Port, [string]$TargetHost = '127.0.0.1', [int]$TimeoutMs = 700)
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $task = $client.ConnectAsync($TargetHost, $Port)
        if (-not $task.Wait($TimeoutMs)) { return $false }
        return $client.Connected
    }
    catch { return $false }
    finally { $client.Dispose() }
}

function Wait-Port {
    param([int]$Port, [int]$Seconds = 60, [scriptblock]$AbortCheck)
    for ($i = 0; $i -lt $Seconds; $i++) {
        if (Test-Port -Port $Port) { return $true }
        if ($AbortCheck -and (& $AbortCheck)) { return $false }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Get-PostgresInfo {
    $service = Get-CimInstance Win32_Service -Filter "Name='postgresql-x64-17'" -ErrorAction SilentlyContinue
    if (-not $service) {
        $service = Get-CimInstance Win32_Service -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like 'postgresql*' } | Select-Object -First 1
    }

    $bin = $null
    $data = $null
    if ($service) {
        $exeMatch = [regex]::Match($service.PathName, '^"([^"]+)"')
        if ($exeMatch.Success) { $bin = Split-Path $exeMatch.Groups[1].Value -Parent }
        $dataMatch = [regex]::Match($service.PathName, '-D\s+"([^"]+)"')
        if ($dataMatch.Success) { $data = $dataMatch.Groups[1].Value }
    }

    if (-not $bin -or -not (Test-Path (Join-Path $bin 'pg_ctl.exe'))) {
        $cmd = Get-Command pg_ctl.exe -ErrorAction SilentlyContinue
        if ($cmd) { $bin = Split-Path $cmd.Source -Parent }
    }
    if (-not $bin -and (Test-Path 'D:\Develop\postgresql17\bin\pg_ctl.exe')) {
        $bin = 'D:\Develop\postgresql17\bin'
    }
    if (-not $data -and $bin) {
        $candidate = Join-Path (Split-Path $bin -Parent) 'data'
        if (Test-Path $candidate) { $data = $candidate }
    }

    [pscustomobject]@{ Service = $service; Bin = $bin; Data = $data }
}

function Get-RedisInfo {
    $exe = $null
    $cmd = Get-Command redis-server.exe -ErrorAction SilentlyContinue
    if ($cmd) { $exe = $cmd.Source }
    if (-not $exe -and (Test-Path 'D:\Develop\Redis\redis-server.exe')) {
        $exe = 'D:\Develop\Redis\redis-server.exe'
    }
    $conf = $null
    if ($exe) {
        $candidate = Join-Path (Split-Path $exe -Parent) 'redis.windows.conf'
        if (Test-Path $candidate) { $conf = $candidate }
    }
    [pscustomobject]@{ Exe = $exe; Conf = $conf }
}

function Test-AgentHealth {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8001/health' -TimeoutSec 3
        return ($health.success -eq $true)
    }
    catch { return $false }
}

function Test-Frontend {
    try {
        $response = Invoke-WebRequest -Uri 'http://127.0.0.1:5175' -TimeoutSec 3 -UseBasicParsing
        return ($response.StatusCode -eq 200)
    }
    catch { return $false }
}

function Add-ProcessRecord {
    param([string]$Name, [System.Diagnostics.Process]$Process)
    if ($script:records.pid -contains $Process.Id) { return }
    $script:records += [pscustomobject]@{
        name         = $Name
        pid          = $Process.Id
        startedTicks = [string]$Process.StartTime.ToUniversalTime().Ticks
        startedAt    = (Get-Date).ToString('s')
    }
}

function Add-PortOwnerRecord {
    param([string]$Name, [int]$Port)
    $connection = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $connection) { return }
    $process = Get-Process -Id $connection.OwningProcess -ErrorAction SilentlyContinue
    if ($process) { Add-ProcessRecord -Name "$Name（监听进程）" -Process $process }
}

$records = @()

# ---------- 0. 目录与配置文件 ----------
foreach ($dir in @($runtimeDir, (Join-Path $runtimeDir 'config'), $logDir)) {
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
}
if (-not (Test-Path $configFile)) {
    Copy-Item (Join-Path $root 'config\application.example.yml') $configFile
    Say "已从模板生成 $configFile，请填写数据库、Redis、JWT 与内部密钥后再启动。" 'Yellow'
    throw '缺少 Java 运行配置，请先填写 .asterway-private/local-runtime/config/application.yml。'
}
$agentEnv = Join-Path $root 'agent\.env'
if (-not (Test-Path $agentEnv)) {
    Copy-Item (Join-Path $root 'agent\.env.example') $agentEnv
    Say "已从模板生成 $agentEnv，请填写模型、向量与数据库配置后再启动。" 'Yellow'
    throw '缺少 Agent 配置，请先填写 agent/.env。'
}

Say '=== 1/4 基础设施：PostgreSQL 与 Redis ===' 'Cyan'

# ---------- 1. PostgreSQL ----------
if (Test-Port -Port 5432) {
    Say '[PostgreSQL] 已在运行（127.0.0.1:5432），跳过。' 'Green'
}
else {
    $pg = Get-PostgresInfo
    if (-not $pg.Bin -or -not $pg.Data) {
        throw '未找到 PostgreSQL 的 pg_ctl 或数据目录，请确认安装后重试。'
    }
    $started = $false
    if ($pg.Service) {
        try {
            Start-Service -Name $pg.Service.Name -ErrorAction Stop
            $started = $true
            Say "[PostgreSQL] 已通过 Windows 服务 $($pg.Service.Name) 启动。" 'Green'
        }
        catch {
            Say "[PostgreSQL] 服务启动不可用（$($_.Exception.Message)），改用 pg_ctl 直接启动。" 'Yellow'
        }
    }
    if (-not $started) {
        $pgLog = Join-Path $pg.Data 'log\startup-by-script.log'
        $pgCtl = Join-Path $pg.Bin 'pg_ctl.exe'
        $proc = Start-Process -FilePath $pgCtl -ArgumentList @('start', '-D', $pg.Data, '-l', $pgLog, '-w') -WindowStyle Hidden -PassThru
        $proc.WaitForExit(30000) | Out-Null
        Say "[PostgreSQL] 已通过 pg_ctl 启动，日志：$pgLog" 'Green'
    }
    if (-not (Wait-Port -Port 5432 -Seconds 30)) {
        throw 'PostgreSQL 启动失败，请查看数据目录 log 下的日志。'
    }
}

# ---------- 2. Redis ----------
if (Test-Port -Port 6379) {
    Say '[Redis] 已在运行（127.0.0.1:6379），跳过。' 'Green'
}
else {
    $redis = Get-RedisInfo
    if (-not $redis.Exe) { throw '未找到 redis-server.exe，请确认 Redis 安装位置。' }
    $args = @()
    if ($redis.Conf) { $args += $redis.Conf }
    Start-Process -FilePath $redis.Exe -ArgumentList $args -WorkingDirectory (Split-Path $redis.Exe -Parent) -WindowStyle Hidden | Out-Null
    if (-not (Wait-Port -Port 6379 -Seconds 15)) {
        throw 'Redis 启动失败，请检查 redis.windows.conf 与端口占用情况。'
    }
    Say '[Redis] 已启动（127.0.0.1:6379）。' 'Green'
}

Say ''
Say '=== 2/4 Java 后端（8089） ===' 'Cyan'

$jar = Join-Path $root 'backend\app\target\app-0.1.0-SNAPSHOT.jar'
$needBuild = $Rebuild -or (-not (Test-Path $jar))
if (-not $needBuild) {
    $jarTime = (Get-Item $jar).LastWriteTime
    $newer = Get-ChildItem -LiteralPath (Join-Path $root 'backend') -Recurse -File -Include *.java, *.xml, *.yml |
        Where-Object { $_.FullName -notmatch '\\target\\' -and $_.FullName -notmatch '\\\.idea\\' -and $_.LastWriteTime -gt $jarTime } |
        Select-Object -First 1
    if ($newer) {
        Say "[Java] 检测到源码更新（$($newer.Name)），需要重新打包。" 'Yellow'
        $needBuild = $true
    }
}

if ($needBuild) {
    $mvnCmd = Get-Command mvn.cmd -ErrorAction SilentlyContinue
    if (-not $mvnCmd) { $mvnCmd = Get-Command mvn -ErrorAction SilentlyContinue }
    if (-not $mvnCmd) { throw '未找到 Maven（mvn），无法打包 Java 后端。' }
    Say '[Java] 正在执行 Maven 打包，请稍候……'
    & $mvnCmd.Source --no-transfer-progress -f (Join-Path $root 'backend\pom.xml') -DskipTests package
    if ($LASTEXITCODE -ne 0) { throw 'Maven 打包失败，请查看上方输出。' }
}

if (Test-Port -Port 8089) {
    Say '[Java] 8089 端口已被占用，跳过启动（若为本项目旧进程可先运行 .\stop-all.ps1）。' 'Yellow'
}
else {
    $javaExe = $null
    if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME 'bin\java.exe'))) {
        $javaExe = Join-Path $env:JAVA_HOME 'bin\java.exe'
    }
    elseif (Test-Path 'D:\Develop\Java\jdk17\bin\java.exe') {
        $javaExe = 'D:\Develop\Java\jdk17\bin\java.exe'
    }
    else {
        $javaExe = (Get-Command java.exe).Source
    }

    $configUri = ([System.Uri](Resolve-Path $configFile).Path).AbsoluteUri
    $javaLog = Join-Path $logDir 'java.log'
    $javaErr = Join-Path $logDir 'java.err'
    $javaProc = Start-Process -FilePath $javaExe -ArgumentList @('-jar', $jar, "--spring.config.additional-location=$configUri") `
        -WorkingDirectory $root -RedirectStandardOutput $javaLog -RedirectStandardError $javaErr -WindowStyle Hidden -PassThru
    Add-ProcessRecord -Name 'java' -Process $javaProc

    $ready = $false
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 1
        if (Select-String -LiteralPath $javaLog -Pattern 'Started AsterwayApplication' -Quiet -ErrorAction SilentlyContinue) { $ready = $true; break }
        if ($javaProc.HasExited) { break }
    }
    if (-not $ready) {
        Say '[Java] 启动失败，日志末尾：' 'Red'
        Get-Content -LiteralPath $javaLog -Tail 20 -ErrorAction SilentlyContinue
        Get-Content -LiteralPath $javaErr -Tail 20 -ErrorAction SilentlyContinue
        throw 'Java 后端未能正常启动。'
    }
    Say "[Java] 已启动，PID $($javaProc.Id)，日志：$javaLog" 'Green'
    Add-PortOwnerRecord -Name 'java' -Port 8089
}

Say ''
Say '=== 3/4 Python Agent（8001） ===' 'Cyan'

if (Test-AgentHealth) {
    Say '[Agent] 健康检查通过，已在运行，跳过。' 'Green'
}
elseif (Test-Port -Port 8001) {
    throw '8001 端口被其他程序占用，请先释放端口。'
}
else {
    $agentDir = Join-Path $root 'agent'
    $python = Join-Path $agentDir '.venv\Scripts\python.exe'
    if (-not (Test-Path $python)) { throw '未找到 agent/.venv，请先按 README 创建虚拟环境并安装依赖。' }

    $agentLog = Join-Path $logDir 'agent.log'
    $agentErr = Join-Path $logDir 'agent.err'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $agentProc = Start-Process -FilePath $python -ArgumentList @('run.py') -WorkingDirectory $agentDir `
        -RedirectStandardOutput $agentLog -RedirectStandardError $agentErr -WindowStyle Hidden -PassThru
    Add-ProcessRecord -Name 'agent' -Process $agentProc

    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        if (Test-AgentHealth) { $ready = $true; break }
        if ($agentProc.HasExited) { break }
    }
    if (-not $ready) {
        Say '[Agent] 启动失败，日志末尾：' 'Red'
        Get-Content -LiteralPath $agentLog -Tail 20 -ErrorAction SilentlyContinue
        Get-Content -LiteralPath $agentErr -Tail 20 -ErrorAction SilentlyContinue
        throw 'Python Agent 未能正常启动。'
    }
    Say "[Agent] 已启动，PID $($agentProc.Id)，日志：$agentLog" 'Green'
    Add-PortOwnerRecord -Name 'agent' -Port 8001
}

Say ''
Say '=== 4/4 前端（5175） ===' 'Cyan'

if (Test-Frontend) {
    Say '[前端] 已在运行，跳过。' 'Green'
}
elseif (Test-Port -Port 5175) {
    throw '5175 端口被其他程序占用，请先释放端口。'
}
else {
    $feDir = Join-Path $root 'frontend'
    if (-not (Test-Path (Join-Path $feDir 'node_modules'))) { throw '未找到 frontend/node_modules，请先在 frontend 目录执行 npm ci。' }

    $npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npmCmd) {
        $npmCmd = Get-Command npm -ErrorAction SilentlyContinue
    }
    if (-not $npmCmd) { throw '未找到 npm，请确认 Node.js 已安装并加入 PATH。' }

    $feLog = Join-Path $logDir 'frontend.log'
    $feErr = Join-Path $logDir 'frontend.err'
    $feProc = Start-Process -FilePath $npmCmd.Source -ArgumentList @('run', 'dev', '--', '--host', '127.0.0.1') `
        -WorkingDirectory $feDir -RedirectStandardOutput $feLog -RedirectStandardError $feErr -WindowStyle Hidden -PassThru
    Add-ProcessRecord -Name 'frontend' -Process $feProc

    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Frontend) { $ready = $true; break }
        if ($feProc.HasExited) { break }
    }
    if (-not $ready) {
        Say '[前端] 启动失败，日志末尾：' 'Red'
        Get-Content -LiteralPath $feLog -Tail 20 -ErrorAction SilentlyContinue
        Get-Content -LiteralPath $feErr -Tail 20 -ErrorAction SilentlyContinue
        throw '前端开发服务器未能正常启动。'
    }
    Say "[前端] 已启动，PID $($feProc.Id)，日志：$feLog" 'Green'
    Add-PortOwnerRecord -Name 'frontend' -Port 5175
}

if ($records.Count -gt 0) {
    $records | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $pidsFile -Encoding utf8
}

Say ''
Say '================ Asterway 启动完成 ================' 'Green'
Say "前端页面   http://127.0.0.1:5175"
Say "Java API   http://127.0.0.1:8089/swagger-ui/index.html"
Say "Agent 健康 http://127.0.0.1:8001/health"
Say "运行日志   $logDir"
Say '停止服务   .\stop-all.ps1'
Say '=================================================' 'Green'

if ($Open) { Start-Process 'http://127.0.0.1:5175' }