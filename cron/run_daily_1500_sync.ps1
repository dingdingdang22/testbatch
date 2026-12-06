<#
.SYNOPSIS
    Plugin 新增教材自动匹配与线上即时生效 · 每日 15:00 定时调度脚本 (PowerShell)
.DESCRIPTION
    1. 校验并持有防并发重入文件锁（含 PID 存活检测与陈旧锁自动清理）；
    2. 设置标准外置产物环境变量 DOFEE_OUTPUT_ROOT；
    3. 串行执行：纯函数自检 -> 主同步 (--apply) -> 全量注册表门禁 -> 双向映射门禁；
    4. 记录完整退出码与结构化运行日志，任何门禁失败立即返回非零退出码。
#>

[CmdletBinding()]
param(
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$SkillRoot   = "D:\zy\project\skill"
$DofeeRoot   = if ($env:DOFEE_REPO_ROOT) { $env:DOFEE_REPO_ROOT } else { "D:\zy\project\dofee2" }
$OutputRoot  = if ($env:DOFEE_OUTPUT_ROOT) { $env:DOFEE_OUTPUT_ROOT } else { "D:\zy\project\scheduled-outputs\textbook-chain" }
$env:DOFEE_OUTPUT_ROOT = $OutputRoot
$env:DOFEE_REPO_ROOT   = $DofeeRoot

if (-not (Test-Path $OutputRoot)) {
    New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null
}

$LockFile = Join-Path $OutputRoot ".auto_sync.lock"
$LogFile  = Join-Path $OutputRoot "cron_1500_execution.log"
$Stamp    = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

function Write-CronLog {
    param([string]$Message, [string]$Level = "INFO")
    $Line = "[$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))][$Level] $Message"
    Write-Host $Line
    Add-Content -Path $LogFile -Value $Line -Encoding UTF8
}

# 1. 文件锁（带 PID 存活检查，清理陈旧僵尸锁）
if (Test-Path $LockFile) {
    try {
        $LockInfo = Get-Content -Path $LockFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $OldPid = [int]$LockInfo.pid
        $Alive = Get-Process -Id $OldPid -ErrorAction SilentlyContinue
        if ($Alive) {
            Write-CronLog "检测到前序同步实例仍在运行 (PID=$OldPid, started=$($LockInfo.started_at))，本次安全退出跳过并发" "WARN"
            exit 0
        } else {
            Write-CronLog "清理已退出进程遗留的陈旧文件锁 (stale PID=$OldPid)" "WARN"
            Remove-Item -Path $LockFile -Force
        }
    } catch {
        Write-CronLog "锁文件格式异常，清理后重建: $_" "WARN"
        Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    }
}

$LockPayload = @{
    pid        = $PID
    started_at = $Stamp
    mode       = if ($DryRun) { "dry_run" } else { "apply" }
} | ConvertTo-Json -Compress
Set-Content -Path $LockFile -Value $LockPayload -Encoding UTF8

try {
    $ModeArg = if ($DryRun) { "--dry-run" } else { "--apply" }
    Write-CronLog "=== 启动 15:00 Plugin 新增教材自动同步调度 ($ModeArg) ==="

    # Step 1: 纯函数自检门禁
    Write-CronLog "[1/4] 执行纯函数自检 (--self-test)..."
    & python "$SkillRoot/scripts/plugin_textbook_auto_sync.py" --self-test
    if ($LASTEXITCODE -ne 0) {
        throw "纯函数自检失败 (exit=$LASTEXITCODE)"
    }

    # Step 2: 主同步引擎
    Write-CronLog "[2/4] 执行主同步流水线 ($ModeArg)..."
    & python "$SkillRoot/scripts/plugin_textbook_auto_sync.py" $ModeArg --out-dir $OutputRoot
    if ($LASTEXITCODE -ne 0) {
        throw "主同步流水线异常中止 (exit=$LASTEXITCODE)"
    }

    # Step 3: 全量注册表一一对应专项回归测试
    Write-CronLog "[3/4] 执行全量注册表门禁测试..."
    Push-Location $DofeeRoot
    try {
        & node "$DofeeRoot/scripts/test-textbook-full-registry-one-to-one.mjs"
        if ($LASTEXITCODE -ne 0) {
            throw "全量注册表门禁失败 (exit=$LASTEXITCODE)"
        }
    } finally {
        Pop-Location
    }

    # Step 4: 双向严格一一映射专项回归测试
    if (-not $DryRun) {
        Write-CronLog "[4/4] 执行双向严格一一映射门禁测试..."
        Push-Location (Join-Path $OutputRoot "verify")
        try {
            & node (Join-Path $OutputRoot "verify\test-textbook-video-link-map.mjs")
            if ($LASTEXITCODE -ne 0) {
                throw "双向映射门禁失败 (exit=$LASTEXITCODE)"
            }
        } finally {
            Pop-Location
        }
    } else {
        Write-CronLog "[4/4] Dry-Run 模式跳过双向映射云端上传流水门禁" "INFO"
    }

    Write-CronLog "=== 15:00 定时任务全链路执行成功 (EXIT=0) ==="
    exit 0
}
catch {
    Write-CronLog "调度执行失败: $_" "ERROR"
    exit 2
}
finally {
    if (Test-Path $LockFile) {
        Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    }
}
