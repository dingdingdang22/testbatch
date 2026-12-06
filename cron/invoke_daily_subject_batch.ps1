<#
.SYNOPSIS
    K12 题库全学科多学段统一调度核心引擎 (v2.0.0)
.DESCRIPTION
    由 run_daily_{phys,chem,math,chn}_batch.ps1 调用：
    1. 统一单科进程锁与 .venv 解释器验证；
    2. 严格按学科配置的年级顺序逐段串行 Prepare / Finalize（零跨段写冲突）；
    3. 空学段（暂无源卷 -> SKIPPED_EMPTY）优雅跳过，实卷断链/阻断绝不假绿；
    4. Prepare 若有任一学段产出待审包（exit 10）汇总返回 10；Finalize 验收每段 8 项门禁与外置 HTML 预览。
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("物理", "化学", "数学", "语文")]
    [string]$Subject,

    [Parameter(Mandatory = $true)]
    [string[]]$Stages,

    [string]$LockName = "",
    [string]$LogPrefix = "cron_batch",
    [switch]$Force,
    [switch]$DryRun,
    [ValidateSet("Prepare", "Finalize")]
    [string]$Phase = "Prepare",
    [string]$Papers = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$TestRoot   = "D:\zy\project\testbatch"
$OutputRoot = "D:\zy\project\scheduled-outputs\question-bank"
$LogDir     = Join-Path $OutputRoot "logs"

if (-not (Test-Path $OutputRoot)) { New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null }
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }

$Now = Get-Date
$Today = $Now.ToString("yyyyMMdd")
$PreviewBatch = if ($Now.Hour -ge 20) { $Now.AddDays(1).ToString("yyyyMMdd") } else { $Today }
$LogFile = Join-Path $LogDir "${LogPrefix}_${Today}.log"
$LockKey = if ($LockName) { $LockName } else { ".${LogPrefix}.lock" }
$LockFile = Join-Path $OutputRoot $LockKey

function Write-BatchLog {
    param([string]$Message, [string]$Level = "INFO")
    $Line = "[$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))][$Level] $Message"
    Write-Host $Line
    Add-Content -Path $LogFile -Value $Line -Encoding UTF8
}

Write-BatchLog "========== 启动 ${Subject} 多学段流水线 (阶段=${Phase}, 批次=${PreviewBatch}, 顺序: $($Stages -join ' -> ')) ==========" "INFO"

# 1. 单科进程锁（防重入）
if (Test-Path $LockFile) {
    try {
        $LockInfo = Get-Content -Path $LockFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $OldPid   = [int]$LockInfo.pid
        $Alive    = Get-Process -Id $OldPid -ErrorAction SilentlyContinue
        if ($Alive) {
            Write-BatchLog "前序 ${Subject} 批次实例仍在运行 (PID=$OldPid)，跳过本次重复触发。" "WARN"
            exit 0
        } else {
            Write-BatchLog "清理遗留陈旧锁 (Stale PID=$OldPid)" "WARN"
            Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
        }
    } catch {
        Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    }
}

$LockPayload = @{ pid = $PID; subject = $Subject; started_at = (Get-Date).ToString("o") } | ConvertTo-Json
Set-Content -Path $LockFile -Value $LockPayload -Encoding UTF8

try {
    # 2. 验证独立 Python 解释器
    $PyCandidates = @(
        (Join-Path $TestRoot ".venv\Scripts\python.exe"),
        "C:\Users\zy\AppData\Local\Python\pythoncore-3.14-64\python.exe"
    )
    $PythonExe = $null
    $PyVer = ""
    foreach ($cand in $PyCandidates) {
        if (-not (Test-Path $cand)) { continue }
        $ver = (& $cand -B -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null)
        & $cand -B -c "import lxml, PIL, boto3, dotenv" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-BatchLog "候选解释器缺少 lxml/PIL/boto3/dotenv 依赖，跳过: $cand" "WARN"
            continue
        }
        $PythonExe = $cand
        $PyVer = $ver
        break
    }

    if (-not $PythonExe) {
        Write-BatchLog "CRITICAL: 未找到可用 Python 解释器（需 lxml/PIL/boto3/dotenv），阻止执行。" "ERROR"
        exit 2
    }
    Write-BatchLog "Python 解释器已就绪 (v$PyVer): $PythonExe" "INFO"

    # 3. 注入铁律环境变量（禁止调用外部 LLM API）
    $env:AI_QC_PROVIDER = "agent_session"
    $env:PYTHONIOENCODING = "utf-8"
    $env:QUESTION_BANK_PREVIEW_ROOT = $OutputRoot
    if ($Subject -eq "语文") {
        $env:CHN_FORCE_REBUILD_STREAM = "1"
    }

    $OrchScript = Join-Path $TestRoot "scripts\daily_batch_orchestrator.py"
    $StateFile  = Join-Path $TestRoot "state\daily_batch_${PreviewBatch}.json"

    function Get-StageState {
        param([string]$StageName)
        if (-not (Test-Path $StateFile)) { return $null }
        try {
            $st = Get-Content -Path $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($st -and $st.stages -and ($st.stages.PSObject.Properties.Name -contains $StageName)) {
                return $st.stages.$StageName
            }
        } catch {}
        return $null
    }

    if ($DryRun) {
        Write-BatchLog "[DRY-RUN] 计划按序检查/执行学段: $($Stages -join ' -> ') (Phase=$Phase, Batch=$PreviewBatch)" "INFO"
        foreach ($stage in $Stages) {
            $cur = Get-StageState -StageName $stage
            $stLabel = if ($cur) { $cur.status } else { "NOT_STARTED" }
            Write-BatchLog "[DRY-RUN] 学段 $stage 当前状态=$stLabel" "INFO"
        }
        exit 0
    }

    $ExitCode = 0
    Push-Location $TestRoot
    try {
        if ($Phase -eq "Prepare") {
            $PendingStages = @()
            $DoneStages    = @()
            $SkippedStages = @()
            $FailedStages  = @()

            foreach ($stage in $Stages) {
                $cur = Get-StageState -StageName $stage
                if ($cur -and $cur.status -eq "AWAITING_AGENT_QC" -and -not $Force) {
                    $PendingFile = Join-Path $OutputRoot "qc_session\${PreviewBatch}_${stage}\pending.json"
                    if (Test-Path $PendingFile) {
                        Write-BatchLog "[$stage] 已有待审包就绪 (AWAITING_AGENT_QC)，跳过重复切题 -> $PendingFile" "INFO"
                        $PendingStages += $stage
                        continue
                    }
                }
                if ($cur -and $cur.status -eq "DONE" -and -not $Force) {
                    Write-BatchLog "[$stage] 本批已 DONE，跳过。" "INFO"
                    $DoneStages += $stage
                    continue
                }

                $ArgList = @($OrchScript, "--run", $stage, "--phase", "prepare", "--date", $PreviewBatch)
                if ($Force) { $ArgList += "--force" }
                if ($Papers) { $ArgList += @("--papers", $Papers) }

                Write-BatchLog "[$stage] 启动 Prepare..." "INFO"
                & $PythonExe @ArgList 2>&1 | ForEach-Object {
                    $s = "$_"
                    Write-Host $s
                    Add-Content -Path $LogFile -Value $s -Encoding UTF8
                }
                $rc = $LASTEXITCODE
                $after = Get-StageState -StageName $stage
                $afterStatus = if ($after) { $after.status } else { "UNKNOWN" }

                if ($rc -eq 10) {
                    $PendingFile = Join-Path $OutputRoot "qc_session\${PreviewBatch}_${stage}\pending.json"
                    Write-BatchLog "[$stage] 待审包已导出 (exit 10) -> $PendingFile" "INFO"
                    $PendingStages += $stage
                } elseif ($rc -eq 0) {
                    if ($afterStatus -eq "SKIPPED_EMPTY") {
                        Write-BatchLog "[$stage] 暂无该学段待处理源卷，已安全跳过 (SKIPPED_EMPTY)。" "INFO"
                        $SkippedStages += $stage
                    } else {
                        Write-BatchLog "[$stage] Prepare 完成 (rc=0, status=$afterStatus)。" "INFO"
                        $DoneStages += $stage
                    }
                } else {
                    Write-BatchLog "[$stage] Prepare 异常 (rc=$rc, status=$afterStatus)，继续执行下一学段。" "WARN"
                    $FailedStages += "${stage}(rc=$rc)"
                }
            }

            Write-BatchLog "Prepare 汇总 | 待评审=$($PendingStages -join ', ') | 已完成=$($DoneStages -join ', ') | 空学段跳过=$($SkippedStages -join ', ') | 异常=$($FailedStages -join ', ')" "INFO"
            if ($PendingStages.Count -gt 0) {
                Write-BatchLog "WAIT_AGENT_QC: 请当前会话逐一评审以下待审包并写入 verdicts.json 后再运行 -Phase Finalize：" "INFO"
                foreach ($ps in $PendingStages) {
                    Write-BatchLog "  -> $(Join-Path $OutputRoot "qc_session\${PreviewBatch}_${ps}\pending.json")" "INFO"
                }
                $ExitCode = 10
            } elseif ($FailedStages.Count -gt 0) {
                $ExitCode = 3
            } else {
                $ExitCode = 0
            }
        } else {
            # Finalize 阶段：逐段串行消费 verdicts.json -> 安全修复 -> 检疫 -> collect -> R2+Turso -> 8项门禁 -> HTML预览
            $DoneStages    = @()
            $SkippedStages = @()
            $FailedStages  = @()

            foreach ($stage in $Stages) {
                $cur = Get-StageState -StageName $stage
                $curStatus = if ($cur) { $cur.status } else { "NOT_STARTED" }

                if ($curStatus -eq "DONE" -and -not $Force) {
                    Write-BatchLog "[$stage] 本批已 DONE，跳过重复 Finalize。" "INFO"
                    $DoneStages += $stage
                    continue
                }
                if ($curStatus -eq "SKIPPED_EMPTY" -and -not $Force) {
                    Write-BatchLog "[$stage] 空学段已跳过 (SKIPPED_EMPTY)。" "INFO"
                    $SkippedStages += $stage
                    continue
                }

                $NeedFinalize = ($curStatus -eq "AWAITING_AGENT_QC") -or ($Force -and $cur -and $cur.pids -and $cur.pids.Count -gt 0)
                if (-not $NeedFinalize) {
                    if ($curStatus -eq "NOT_STARTED") {
                        Write-BatchLog "[$stage] 本批未运行 Prepare，跳过 Finalize。" "INFO"
                        $SkippedStages += $stage
                    } else {
                        Write-BatchLog "[$stage] 状态为 $curStatus（非待审态），未通过，记入异常列表。" "ERROR"
                        $FailedStages += "${stage}($curStatus)"
                    }
                    continue
                }

                $ArgList = @($OrchScript, "--run", $stage, "--phase", "finalize", "--date", $PreviewBatch)
                if ($Force) { $ArgList += "--force" }
                if ($Papers) { $ArgList += @("--papers", $Papers) }

                Write-BatchLog "[$stage] 启动 Finalize 闭环入库..." "INFO"
                & $PythonExe @ArgList 2>&1 | ForEach-Object {
                    $s = "$_"
                    Write-Host $s
                    Add-Content -Path $LogFile -Value $s -Encoding UTF8
                }
                $rc = $LASTEXITCODE
                if ($rc -ne 0) {
                    Write-BatchLog "[$stage] Finalize 首次返回 rc=$rc，60s 后自动补偿重试一次..." "WARN"
                    Start-Sleep -Seconds 60
                    $RetryArgs = @($OrchScript, "--run", $stage, "--phase", "finalize", "--date", $PreviewBatch, "--force")
                    if ($Papers) { $RetryArgs += @("--papers", $Papers) }
                    & $PythonExe @RetryArgs 2>&1 | ForEach-Object {
                        $s = "$_"
                        Write-Host $s
                        Add-Content -Path $LogFile -Value $s -Encoding UTF8
                    }
                    $rc = $LASTEXITCODE
                }

                $PreviewFile = Join-Path $OutputRoot "${PreviewBatch}_${stage}_preview.html"
                if ($rc -eq 0 -and (Test-Path $PreviewFile) -and (Get-Item $PreviewFile).Length -gt 0) {
                    $len = (Get-Item $PreviewFile).Length
                    Write-BatchLog "[$stage] PASS | 预览已验证 ($len bytes) -> $PreviewFile" "INFO"
                    $DoneStages += $stage
                } else {
                    Write-BatchLog "[$stage] Finalize 失败或预览缺失 (rc=$rc, preview=$PreviewFile)" "ERROR"
                    $FailedStages += "${stage}(rc=$rc)"
                }
            }

            Write-BatchLog "Finalize 汇总 | 通过=$($DoneStages -join ', ') | 跳过=$($SkippedStages -join ', ') | 失败=$($FailedStages -join ', ')" "INFO"
            if ($FailedStages.Count -gt 0) {
                $ExitCode = 6
            } else {
                $ExitCode = 0
            }
        }
    } finally {
        Pop-Location
    }

    Write-BatchLog "========== ${Subject} 批次流程结束 (ExitCode=$ExitCode) ==========" "INFO"
    exit $ExitCode
} finally {
    if (Test-Path $LockFile) {
        Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    }
}