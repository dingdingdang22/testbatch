<#
.SYNOPSIS
    K12 题库化学多学段批次定时调度入口（9年级 -> 高一 -> 高二 -> 高三）
    v2.0.0 (2026-12-03): 自动覆盖初中与高中全部学段，空学段安全跳过，单段异常不阻塞后续学段。
#>
[CmdletBinding()]
param(
    [string[]]$Stages = @("化学", "化学高一", "化学高二", "化学高三"),
    [switch]$Force,
    [switch]$DryRun,
    [ValidateSet("Prepare", "Finalize")]
    [string]$Phase = "Prepare",
    [string]$Papers = ""
)
$ErrorActionPreference = "Stop"
$Dispatcher = Join-Path $PSScriptRoot "invoke_daily_subject_batch.ps1"
& $Dispatcher -Subject "化学" -Stages $Stages -LockName ".chem_batch.lock" -LogPrefix "cron_chem" -Phase $Phase -Force:$Force -DryRun:$DryRun -Papers $Papers
exit $LASTEXITCODE