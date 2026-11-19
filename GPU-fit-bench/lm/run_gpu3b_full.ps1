param([int]$Best = 425, [switch]$InsideLock)
$ErrorActionPreference = 'Stop'
if (-not $InsideLock) {
    & bash D:/SJCM/01_SemiconductorStudio/tools/agents/build-lock.sh powershell -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath -Best $Best -InsideLock
    exit $LASTEXITCODE
}
# All children are GPU benchmarks under the inherited global lock.
& "$PSScriptRoot/run_gpu3b.ps1" -Variants 0 -Case '_' -InsideLock
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& "$PSScriptRoot/run_gpu3b.ps1" -Variants '1,2,4,8,16,64,9,73,105,128,129,137,169' -SkipCpu -InsideLock
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& "$PSScriptRoot/run_gpu3b.ps1" -Variants "393,$Best" -Case '_' -InsideLock
exit $LASTEXITCODE
