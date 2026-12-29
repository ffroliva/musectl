# Installs or repairs musectl on Windows: uv, musectl and its Chromium.
#   irm https://ffroliva.github.io/musectl/install.ps1 | iex
# $env:MUSECTL_INSTALL_SPEC installs something other than the newest release, such
# as musectl==0.5.0, musectl[timings] or a wheel file.
# Keep this file ASCII: Windows PowerShell 5.1 misreads anything else without a BOM.

# The script block keeps the variables out of the caller's session. Failures throw:
# under iex, exit would close the window.
& {
    # With 'Stop', PowerShell 5.1 turns uv's progress on stderr into errors.
    $ErrorActionPreference = 'Continue'
    # No try/finally for the PATH: inside try, a missing program skips Assert-Step.
    function Stop-Install($why) {
        $env:Path = $callerPath
        throw "musectl install failed: $why"
    }
    function Assert-Step($what) {
        if ($LASTEXITCODE -ne 0) { Stop-Install $what }
    }

    # A program that cannot start leaves the exit code of the one before it.
    function Reset-ExitCode { $global:LASTEXITCODE = 1 }

    $callerPath = $env:Path
    # A window opened before uv was installed does not have its folder on PATH.
    $env:Path = (Join-Path $HOME '.local\bin') + ';' + $env:Path
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'Installing uv from astral.sh'
        # A child process, because the uv installer may call exit.
        Reset-ExitCode
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        Assert-Step 'could not install uv'
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Stop-Install 'uv is installed but not on PATH; open a new terminal and run this again'
        }
    }

    # uv repeats UV_TOOL_DIR as it was typed; a process path has backslashes only.
    $tool = [IO.Path]::GetFullPath("$(uv tool dir)\musectl")
    # Windows locks a running file: uv would stop at it with the copy half removed.
    # By name first: reading the path of every process takes seconds.
    $names = 'musectl', 'mctl', 'python', 'node'
    if (Get-Process $names -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$tool\*" }) {
        Stop-Install 'musectl is running; close it, MCP servers included, and run this again'
    }
    # uv records what it installed; a bare name would drop the extra from a repaired copy.
    $receipt = Get-Content "$tool\uv-receipt.toml" -ErrorAction SilentlyContinue
    $spec = if ($env:MUSECTL_INSTALL_SPEC) { $env:MUSECTL_INSTALL_SPEC }
    elseif ($receipt -match '"timings"') { 'musectl[timings]' }
    else { 'musectl' }
    Reset-ExitCode
    uv tool install --upgrade --reinstall $spec
    Assert-Step 'uv could not install musectl; if it says that an executable already exists, remove the other copy first, for example with: pipx uninstall musectl'

    # The installed copy downloads the Chromium build that matches its own Playwright.
    $python = Join-Path (uv tool dir) 'musectl\Scripts\python.exe'
    Reset-ExitCode
    & $python -m playwright install chromium
    Assert-Step 'could not download Chromium'

    $bin = uv tool dir --bin
    Reset-ExitCode
    & (Join-Path $bin 'musectl.exe') --version
    Assert-Step 'musectl does not start'
    Write-Host 'Installed. musectl is not affiliated with Meta; read this first:'
    Write-Host '  https://github.com/ffroliva/musectl/blob/main/DISCLAIMER.md'
    Write-Host 'Open a new terminal, then sign in with: musectl auth login'
    $env:Path = $callerPath
    if (($callerPath -split ';') -notcontains $bin) {
        Write-Host 'If the new terminal does not find musectl, run: uv tool update-shell'
    }
}
