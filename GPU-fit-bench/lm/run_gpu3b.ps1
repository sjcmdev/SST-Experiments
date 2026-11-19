param([string]$Variants = '0,1,2,4,8,16,64', [string]$Case = 'HZB_T247_7p', [int]$Samples = 0, [switch]$SkipCpu, [switch]$InsideLock)
$ErrorActionPreference = 'Stop'
$lmRoot = $PSScriptRoot.Replace('\', '/')
$lock = 'D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh'
if (-not $InsideLock) {
    $extra = @(); if ($SkipCpu) { $extra += '-SkipCpu' }
    & bash $lock powershell -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath -Variants $Variants -Case $Case -Samples $Samples -InsideLock @extra
    exit $LASTEXITCODE
}
foreach ($variant in $Variants.Split(',')) {
    $output = "$lmRoot/build/gpu3b/v$variant"
    New-Item -ItemType Directory -Force -Path $output | Out-Null
    $cpuMode = if ($SkipCpu) { 'no-cpu' } else { 'cpu' }
    & "$lmRoot/build/lm_bench.exe" --gpu3b "$lmRoot/../cases" $output $variant $Samples $Case $cpuMode > "$output/run.log" 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Variant $variant failed; see $output/run.log" }
    Get-Content "$output/run.log"
}
