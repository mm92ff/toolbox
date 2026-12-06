#!/bin/sh
set -eu

WARNING_FILE=${1:-}
if [ -z "$WARNING_FILE" ] || [ ! -f "$WARNING_FILE" ]; then
    echo "ERROR: PyInstaller warning file not found: $WARNING_FILE" >&2
    exit 1
fi

# Some distro Python builds omit uuid's optional native accelerator. The
# standard library handles this ImportError; allow only that exact optional
# import, while still rejecting missing application modules and other callers.
UNEXPECTED=$(
    grep -E '^(missing|excluded) module named ' "$WARNING_FILE" \
        | grep -Ev '^missing module named _uuid - imported by uuid \(optional\)$' \
        | grep -Ev \
            "module named (_winapi|winreg|nt |msvcrt|vms_lib|_scproxy|'java\\.lang'|java |\
_winreg|_wmi|_frozen_importlib_external|_frozen_importlib )" \
        || true
)

if [ -n "$UNEXPECTED" ]; then
    echo "ERROR: Unexpected PyInstaller module warnings were found:" >&2
    echo "$UNEXPECTED" >&2
    exit 1
fi
