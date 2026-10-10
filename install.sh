#!/bin/sh
# Claude Code delete guard: one-line installer for macOS and Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.sh | sh -s -- --uninstall
#
# Finds a working Python 3 (skipping the macOS /usr/bin/python3 stub when the
# Command Line Tools are missing), downloads guard_delete.py and install.py,
# and runs install.py with that Python. Arguments are passed on to install.py.
# GUARD_DELETE_SRC=<folder> uses local files instead of downloading.

set -eu

BASE_URL="${GUARD_DELETE_URL:-https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main}"

die() {
    echo "[delete-guard] ERROR: $*" >&2
    exit 1
}

# Prints the absolute path of a working Python >= 3.6, or nothing.
find_python() {
    for c in python3 python; do
        p=$(command -v "$c" 2>/dev/null) || continue
        # On macOS /usr/bin/python3 is a stub that pops an install dialog
        # unless the Command Line Tools are installed.
        if [ "$(uname -s)" = "Darwin" ] && [ "$p" = "/usr/bin/python3" ] \
            && ! xcode-select -p >/dev/null 2>&1; then
            continue
        fi
        exe=$("$p" -c 'import sys; assert sys.version_info >= (3, 6); print(sys.executable)' 2>/dev/null) || continue
        if [ -n "$exe" ] && [ -x "$exe" ]; then
            echo "$exe"
            return 0
        fi
    done
    return 1
}

PY=$(find_python) || {
    if [ "$(uname -s)" = "Darwin" ]; then
        die "No working Python 3.6+ found. Install one with 'xcode-select --install' or 'brew install python', or from https://www.python.org/downloads/ , then run this again."
    fi
    die "No working Python 3.6+ found. Install python3 with your package manager (for example 'sudo apt install python3'), then run this again."
}
echo "[delete-guard] Using Python: $PY"

if [ -n "${GUARD_DELETE_SRC:-}" ]; then
    SRC="$GUARD_DELETE_SRC"
else
    SRC=$(mktemp -d 2>/dev/null || mktemp -d -t guard_delete)
    trap 'rm -f "$SRC/guard_delete.py" "$SRC/install.py"; rmdir "$SRC" 2>/dev/null || true' EXIT
    for f in guard_delete.py install.py; do
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL "$BASE_URL/$f" -o "$SRC/$f" || die "Download failed: $BASE_URL/$f"
        elif command -v wget >/dev/null 2>&1; then
            wget -q "$BASE_URL/$f" -O "$SRC/$f" || die "Download failed: $BASE_URL/$f"
        else
            die "Need curl or wget to download $BASE_URL/$f"
        fi
    done
fi

"$PY" "$SRC/install.py" --source "$SRC" "$@"
