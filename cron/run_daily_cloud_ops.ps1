<#
.SYNOPSIS
    云端数据运维（主观题批改TTL + 背诵双队列）· 每日 04:00 定时调度脚本 (PowerShell)
.DESCRIPTION
    1. 校验并持有防并发重入文件锁（含 PID 存活检测与陈旧锁自动清理）；
    2. 设置标准外置产物环境变量 DOFEE_OUTPUT_ROOT 与工作目录 DOFEE_REPO_ROOT；
    3. 串行执行两步隔离运维任务：
       - 步骤一：AI 主观题自动批改与答卷 360 天 TTL 巡检 (node scripts/run-ai-subjective-grading.mjs)
       - 步骤二：语文背诵双队列 1+1 步进与 55 本教材全量覆盖巡检 (python scripts/sync_recitations_task.py --queue both)
    4. 执行两步失败隔离（互不阻塞），记录执行日志并输出轻量级 Markdown 运维摘要。
#>

[CmdletBinding()]
param(
    [switch]$DryRun
)

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$SkillRoot   = "D:\zy\project\skill"
$DofeeRoot   = if ($env:DOFEE_REPO_ROOT) { $env:DOFEE_REPO_ROOT } else { "D:\zy\project\dofee2" }
$OutputRoot  = if ($env:DOFEE_OUTPUT_ROOT) { $env:DOFEE_OUTPUT_ROOT } else { "D:\zy\project\scheduled-outputs\cloud-ops" }
$env:DOFEE_OUTPUT_ROOT = $OutputRoot
$env:DOFEE_REPO_ROOT   = $DofeeRoot

if (-not (Test-Path $OutputRoot)) {
    New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null
}

$LockFile = Join-Path $OutputRoot ".cloud_ops.lock"
$LogFile  = Join-Path $OutputRoot "cloud_ops_execution.log"
$DateStr  = (Get-Date).ToString("yyyyMMdd")
$SummaryFile = Join-Path $OutputRoot "cloud_ops_run_$DateStr.md"
$Stamp    = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

function Write-CronLog {
    param([string]$Message, [string]$Level = "INFO")
    $Line = "[$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))][$Level] $Message"
    Write-Host $Line
    Add-Content -Path $LogFile -Value $Line -Encoding UTF8
}

# 1. 文件锁校验（带 PID 存活检测）
if (Test-Path $LockFile) {
    try {
        $LockInfo = Get-Content -Path $LockFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $OldPid = [int]$LockInfo.pid
        $Alive = Get-Process -Id $OldPid -ErrorAction SilentlyContinue
        if ($Alive) {
            Write-CronLog "检测到前序运维实例仍在运行 (PID=$OldPid, started=$($LockInfo.started_at))，本次跳过以防并发冲突" "WARN"
            exit 0
        } else {
            Write-CronLog "清理已退出进程遗留的陈旧文件锁 (stale PID=$OldPid)" "WARN"
            Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
        }
    } catch {
        Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    }
}

$LockPayload = @{
    pid = $PID
    started_at = $Stamp
    task = "cloud-ops-daily-batch"
} | ConvertTo-Json -Compress
Set-Content -Path $LockFile -Value $LockPayload -Encoding UTF8

$Step1Status = "PENDING"
$Step1Duration = 0
$Step2Status = "PENDING"
$Step2Duration = 0

try {
    Write-CronLog "========================================================================"
    Write-CronLog "🚀 启动每日云端数据运维调度 (主观题批改TTL + 语文背诵55本双队列)"
    Write-CronLog "CWD: $DofeeRoot | OUTPUT_ROOT: $OutputRoot"
    Write-CronLog "========================================================================"

    if ($DryRun) {
        Write-CronLog "[DRY-RUN] 空跑模式已启用，仅测试环境与配置" "INFO"
        exit 0
    }

    # 步骤一：AI 主观题自动批改与答卷 360 天 TTL 巡检
    Write-CronLog "▶ [步骤一] 正在执行 AI 主观题自动批改与答卷 360 天 TTL 巡检..."
    $S1Start = Get-Date
    try {
        Push-Location $DofeeRoot
        $Proc1 = Start-Process -FilePath "node" -ArgumentList "scripts/run-ai-subjective-grading.mjs" -NoNewWindow -PassThru -Wait
        $Exit1 = $Proc1.ExitCode
        $S1End = Get-Date
        $Step1Duration = [math]::Round(($S1End - $S1Start).TotalSeconds, 1)
        if ($Exit1 -eq 0) {
            $Step1Status = "SUCCESS"
            Write-CronLog "✅ [步骤一完成] 主观题自动批改与 TTL 巡检成功 (耗时: ${Step1Duration}s)" "INFO"
        } else {
            $Step1Status = "FAILED (ExitCode: $Exit1)"
            Write-CronLog "⚠️ [步骤一告警] 主观题批改脚本退出码非零: $Exit1 (耗时: ${Step1Duration}s)" "WARN"
        }
    } catch {
        $Step1Status = "ERROR ($($_.Exception.Message))"
        Write-CronLog "❌ [步骤一异常] 执行出错: $($_.Exception.Message)" "ERROR"
    } finally {
        Pop-Location
    }

    # 步骤二：语文背诵双队列 1+1 步进与 55 本教材覆盖巡检
    Write-CronLog "▶ [步骤二] 正在执行语文背诵双队列 1+1 步进与 55 本教材全量覆盖巡检..."
    $S2Start = Get-Date
    try {
        Push-Location $DofeeRoot
        $Proc2 = Start-Process -FilePath "python" -ArgumentList "scripts/sync_recitations_task.py --queue both" -NoNewWindow -PassThru -Wait
        $Exit2 = $Proc2.ExitCode
        $S2End = Get-Date
        $Step2Duration = [math]::Round(($S2End - $S2Start).TotalSeconds, 1)
        if ($Exit2 -eq 0) {
            $Step2Status = "SUCCESS"
            Write-CronLog "✅ [步骤二完成] 语文背诵双队列步进完成 (耗时: ${Step2Duration}s)" "INFO"
        } else {
            $Step2Status = "FAILED (ExitCode: $Exit2)"
            Write-CronLog "⚠️ [步骤二告警] 语文背诵双队列脚本退出码非零: $Exit2 (耗时: ${Step2Duration}s)" "WARN"
        }
    } catch {
        $Step2Status = "ERROR ($($_.Exception.Message))"
        Write-CronLog "❌ [步骤二异常] 执行出错: $($_.Exception.Message)" "ERROR"
    } finally {
        Pop-Location
    }

    # 生成轻量 Markdown 运行报告
    $TodoListFile = Join-Path $OutputRoot "recitation_sync_todolist.json"
    $TodoStats = "待统计"
    if (Test-Path $TodoListFile) {
        try {
            $Json = Get-Content -Path $TodoListFile -Raw -Encoding UTF8 | ConvertFrom-Json
            $TodoStats = "必背: $($Json.total_textbooks)本 (完成 $($Json.completed_count), 待办 $($Json.pending_count)) ｜ 朗读: $($Json.reading_total)本 (完成 $($Json.reading_completed), 待办 $($Json.reading_pending))"
        } catch {}
    }

    $b = [char]96
    $SummaryMd = @"
# 04:00 云端数据运维任务执行摘要 ($((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')))

- **执行主机**: $env:COMPUTERNAME
- **工作目录**: $b$DofeeRoot$b
- **产物目录**: $b$OutputRoot$b

## 核心任务指标
1. **步骤一 · AI主观题批改与TTL巡检**: $b$Step1Status$b (耗时: ${Step1Duration}s)
2. **步骤二 · 语文背诵双队列步进**: $b$Step2Status$b (耗时: ${Step2Duration}s)
3. **55本语文教材背诵队列状态**: $TodoStats

---
*自动生成于 Antigravity Automations 每日运维调度*
"@
    Set-Content -Path $SummaryFile -Value $SummaryMd -Encoding UTF8
    Write-CronLog "📄 运维摘要已写入: $SummaryFile"

} finally {
    Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    Write-CronLog "🏁 云端运维任务执行完毕，文件锁已释放。"
}
