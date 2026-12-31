# Manual equivalent of ci.sh for a Windows PowerShell or pwsh terminal.
$ErrorActionPreference = "Stop"
# An expected native exit 2 is handled explicitly below, including in PowerShell 7.
$PSNativeCommandUseErrorActionPreference = $false
Set-StrictMode -Version Latest
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with code $LASTEXITCODE" }
}
Push-Location (Join-Path $PSScriptRoot "..")
$scratch = $null
$conformanceIncomplete = $false
$offlineAdaptersIncomplete = $false
try {
    $workflows = ".github/workflows"
    if ((Test-Path $workflows) -and (Get-ChildItem $workflows -File -Recurse |
        Where-Object { $_.Extension -in ".yml", ".yaml" } | Select-Object -First 1)) {
        throw "Active hosted workflows are not enabled for this release."
    }
    $pythonArgs = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $python = "py"
        $pythonArgs = @("-3")
    } else {
        $python = "python"
    }
    Invoke-Checked "cargo" @("fmt", "--all", "--", "--check")
    Invoke-Checked "cargo" @("clippy", "--workspace", "--locked", "--all-targets", "--", "-D", "warnings")
    Invoke-Checked "cargo" @("test", "--workspace", "--locked", "--all-targets")
    Invoke-Checked "cargo" @("test", "--workspace", "--locked", "--doc")
    Invoke-Checked $python ($pythonArgs + @("-B", "scripts/check_development_catalog.py"))
    $adapterArgs = $pythonArgs + @("-B", "scripts/check_offline_adapters.py")
    & $python @adapterArgs
    if ($LASTEXITCODE -eq 2) {
        $offlineAdaptersIncomplete = $true
        Write-Warning "Offline adapter verification is incomplete due to missing or skipped checks."
    } elseif ($LASTEXITCODE -ne 0) {
        throw "Offline adapter checks exited with code $LASTEXITCODE"
    }
    Invoke-Checked $python ($pythonArgs + @("-B", "-I", "scripts/ci_tests.py"))
    Invoke-Checked $python ($pythonArgs + @("-B", "scripts/bench_compare_tests.py"))
    Invoke-Checked $python ($pythonArgs + @("-B", "-m", "unittest", "discover", "-s", "lab", "-p", "test_wqlab.py", "-v"))
    Invoke-Checked $python ($pythonArgs + @("-B", "lab/wqlab.py", "check"))
    Invoke-Checked $python ($pythonArgs + @("-B", "lab/wqlab.py", "audit", "lab/evidence/starter-v1.json"))
    if ($env:WQ_BROWSER_TEST -eq "1") {
        Invoke-Checked "node" @("--test", "dashboard/tests/browser.test.cjs")
        Invoke-Checked "node" @("--test", "dashboard/checks/tests/browser.test.cjs")
    } else {
        Write-Host "Browser gate not requested (use WQ_BROWSER_TEST=1 with local Playwright and Chromium)."
    }
    Invoke-Checked "cargo" @("build", "--locked", "--release", "--bin", "wakequeue")
    $json = & cargo metadata --locked --no-deps --format-version 1
    if ($LASTEXITCODE -ne 0) { throw "cargo metadata failed" }
    $target = ($json | ConvertFrom-Json).target_directory
    $ext = if ([Environment]::OSVersion.Platform -eq "Win32NT") { ".exe" } else { "" }
    $bin = Join-Path $target ("release/wakequeue" + $ext)
    Invoke-Checked $bin @("--help")
    Invoke-Checked $python ($pythonArgs + @("-B", "-I", "scripts/check_result_projection.py", "--binary", $bin))
    # A platform-specific unsupported path probe is not a product failure, but
    # also is not a fully passed gate. Run remaining checks and return 2.
    $conformanceArgs = $pythonArgs + @("-B", "tests/check-conformance/check_conformance.py", "--binary", $bin)
    & $python @conformanceArgs
    if ($LASTEXITCODE -eq 2) {
        $conformanceIncomplete = $true
        Write-Warning "Conformance has platform-specific skipped probes; full gate is incomplete."
    } elseif ($LASTEXITCODE -ne 0) {
        throw "Check conformance exited with code $LASTEXITCODE"
    }
    $oldWqCliPath = $env:WQ_CLI_PATH
    try {
        $env:WQ_CLI_PATH = $bin
        Invoke-Checked "node" @("--test", "dashboard/checks/tests/summary.test.cjs", "dashboard/checks/tests/controller.test.cjs", "dashboard/checks/tests/cli-compat.test.cjs")
    } finally {
        $env:WQ_CLI_PATH = $oldWqCliPath
    }
    $scratch = [IO.Path]::Combine([IO.Path]::GetTempPath(), "wakequeue-" + [Guid]::NewGuid())
    [void][IO.Directory]::CreateDirectory($scratch)
    $report = Join-Path $scratch "report.json"
    Invoke-Checked $bin @("--queue", "examples/demo/queue.json", "report",
        "--model", "demo-model-v2", "--date", "2026-12-31", "--out", $report)
    $value = Get-Content -Raw -Encoding UTF8 $report | ConvertFrom-Json
    if ($null -eq $value) { throw "Missing JSON report" }
    Invoke-Checked "cargo" @("package", "--locked", "--list", "--allow-dirty")
    if ($conformanceIncomplete -or $offlineAdaptersIncomplete) {
        Write-Warning "No unexpected failures; full gate is incomplete due to missing, skipped, empty or expected-failure checks."
    } else {
        Write-Host "Local quality gate passed. No hosted workflow or release was started."
    }
} finally {
    if ($scratch -and (Test-Path $scratch)) {
        Remove-Item -LiteralPath (Join-Path $scratch "report.json") -ErrorAction SilentlyContinue
        [IO.Directory]::Delete($scratch)
    }
    Pop-Location
}

if ($conformanceIncomplete -or $offlineAdaptersIncomplete) { exit 2 }
