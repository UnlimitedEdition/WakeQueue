# Manual equivalent of ci.sh for a Windows PowerShell or pwsh terminal.
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with code $LASTEXITCODE" }
}
Push-Location (Join-Path $PSScriptRoot "..")
$scratch = $null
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
    Invoke-Checked $python ($pythonArgs + @("-B", "-I", "scripts/ci_tests.py"))
    Invoke-Checked $python ($pythonArgs + @("-B", "-m", "unittest", "discover", "-s", "lab", "-p", "test_wqlab.py", "-v"))
    Invoke-Checked $python ($pythonArgs + @("-B", "lab/wqlab.py", "check"))
    Invoke-Checked $python ($pythonArgs + @("-B", "lab/wqlab.py", "audit", "lab/evidence/starter-v1.json"))
    if ($env:WQ_BROWSER_TEST -eq "1") {
        Invoke-Checked "node" @("--test", "dashboard/tests/browser.test.cjs")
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
    $scratch = [IO.Path]::Combine([IO.Path]::GetTempPath(), "wakequeue-" + [Guid]::NewGuid())
    [void][IO.Directory]::CreateDirectory($scratch)
    $report = Join-Path $scratch "report.json"
    Invoke-Checked $bin @("--queue", "examples/demo/queue.json", "report",
        "--model", "demo-model-v2", "--date", "2026-12-31", "--out", $report)
    $value = Get-Content -Raw -Encoding UTF8 $report | ConvertFrom-Json
    if ($null -eq $value) { throw "Missing JSON report" }
    Invoke-Checked "cargo" @("package", "--locked", "--list", "--allow-dirty")
    Write-Host "Local quality gate passed. No hosted workflow or release was started."
} finally {
    if ($scratch -and (Test-Path $scratch)) {
        Remove-Item -LiteralPath (Join-Path $scratch "report.json") -ErrorAction SilentlyContinue
        [IO.Directory]::Delete($scratch)
    }
    Pop-Location
}
