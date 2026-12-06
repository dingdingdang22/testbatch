<#
.SYNOPSIS
    K12 题库语文多学段批次定时调度入口（语文9 -> 语文8 -> 语文7 -> 语文高一 -> 语文高二 -> 语文高三）
    v2.0.0 (2026-12-03): 统一接入全学段自动生成引擎（兼容 -Grades 参数）。
#>
[CmdletBinding()]
param(
    [string[]]$Grades = @("语文9", "语文8", "语文7", "语文高一", "语文高二", "语文高三"),
    [switch]$Force,
    [switch]$DryRun,
    [ValidateSet("Prepare", "Finalize")]
    [string]$Phase = "Prepare",
    [string]$Papers = ""
)
$ErrorActionPreference = "Stop"
$Dispatcher = Join-Path $PSScriptRoot "invoke_daily_subject_batch.ps1"
& $Dispatcher -Subject "语文" -Stages $Grades -LockName ".chn_batch.lock" -LogPrefix "cron_chn_all" -Phase $Phase -Force:$Force -DryRun:$DryRun -Papers $Papers
exit $LASTEXITCODE