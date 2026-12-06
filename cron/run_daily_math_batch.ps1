<#
.SYNOPSIS
    K12 题库数学多学段批次定时调度入口（9年级 -> 8年级 -> 7年级 -> 高一 -> 高二 -> 高三）
    v2.0.0 (2026-12-03): 自动覆盖七八九与高一~高三全部目录，空学段安全跳过。
#>
[CmdletBinding()]
param(
    [string[]]$Stages = @("数学", "数学8", "数学7", "数学高一", "数学高二", "数学高三"),
    [switch]$Force,
    [switch]$DryRun,
    [ValidateSet("Prepare", "Finalize")]
    [string]$Phase = "Prepare",
    [string]$Papers = ""
)
$ErrorActionPreference = "Stop"
$Dispatcher = Join-Path $PSScriptRoot "invoke_daily_subject_batch.ps1"
& $Dispatcher -Subject "数学" -Stages $Stages -LockName ".math_batch.lock" -LogPrefix "cron_math" -Phase $Phase -Force:$Force -DryRun:$DryRun -Papers $Papers
exit $LASTEXITCODE