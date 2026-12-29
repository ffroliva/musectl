#!/bin/sh
# Installs or repairs musectl on macOS and Linux: uv, musectl and its Chromium.
#   curl -fsSL https://ffroliva.github.io/musectl/install.sh | sh
# MUSECTL_INSTALL_SPEC installs something other than the newest release, such as
# musectl==0.5.0, musectl[timings] or a wheel file.
set -eu

fail() {
    echo "musectl install failed: $1" >&2
    exit 1
}

# One function, called on the last line: a download cut short runs nothing.
main() {
    case "$(uname -s)" in
        MINGW* | MSYS* | CYGWIN*) fail "on Windows, run install.ps1 in PowerShell" ;;
    esac

    # A shell opened before uv was installed does not have its folder on PATH.
    caller_path=$PATH
    PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"
    export PATH
    if ! command -v uv >/dev/null 2>&1; then
        command -v curl >/dev/null 2>&1 || fail "curl is missing"
        echo "Installing uv from astral.sh"
        script=$(curl -LsSf https://astral.sh/uv/install.sh) || fail "could not download uv"
        printf '%s\n' "$script" | sh || fail "could not install uv"
        command -v uv >/dev/null 2>&1 || fail "uv is installed but not on PATH; open a new terminal and run this again"
    fi

    # uv records what it installed; a bare name would drop the extra from a repaired copy.
    spec=musectl
    if grep -qs '"timings"' "$(uv tool dir)/musectl/uv-receipt.toml"; then spec='musectl[timings]'; fi
    uv tool install --upgrade --reinstall "${MUSECTL_INSTALL_SPEC:-$spec}" ||
        fail "uv could not install musectl; if it says that an executable already exists, remove the other copy first, for example with: pipx uninstall musectl"

    # The installed copy downloads the Chromium build that matches its own Playwright.
    "$(uv tool dir)/musectl/bin/python" -m playwright install chromium || fail "could not download Chromium"

    bin=$(uv tool dir --bin)
    "$bin/musectl" --version || fail "musectl does not start"
    if [ "$(uname -s)" = Linux ]; then
        echo "If Chromium does not start, install its system libraries:"
        echo "  $(uv tool dir)/musectl/bin/python -m playwright install-deps chromium"
    fi
    echo "Installed. musectl is not affiliated with Meta; read this first:"
    echo "  https://github.com/ffroliva/musectl/blob/main/DISCLAIMER.md"
    echo "Open a new terminal, then sign in with: musectl auth login"
    case ":$caller_path:" in
        *":$bin:"*) ;;
        *) echo "If the new terminal does not find musectl, run: uv tool update-shell" ;;
    esac
}

main
