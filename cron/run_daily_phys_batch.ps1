<#
.SYNOPSIS
    K12 题库物理多学段批次定时调度入口（9年级 -> 8年级 -> 高一 -> 高二 -> 高三）
    v2.0.0 (2026-12-03): 自动覆盖全部年级目录，空学段安全跳过，有新卷即按序生成入库。
#>
[CmdletBinding()]
param(
    [string[]]$Stages = @("物理", "物理8", "物理高一", "物理高二", "物理高三"),
    [switch]$Force,
    [switch]$DryRun,
    [ValidateSet("Prepare", "Finalize")]
    [string]$Phase = "Prepare",
    [string]$Papers = ""
)
$ErrorActionPreference = "Stop"
$Dispatcher = Join-Path $PSScriptRoot "invoke_daily_subject_batch.ps1"
& $Dispatcher -Subject "物理" -Stages $Stages -LockName ".phys_batch.lock" -LogPrefix "cron_phys" -Phase $Phase -Force:$Force -DryRun:$DryRun -Papers $Papers
exit $LASTEXITCODE