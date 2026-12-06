#!/bin/sh
# Run native desktop drops without touching the user's display or Desktop.
set -eu
PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYTHON_BIN=${TOOLBOX_PYTHON:-"$PROJECT_ROOT/.venv/bin/python"}
for REQUIRED_COMMAND in xvfb-run dbus-run-session nemo-desktop xwininfo; do
    if ! command -v "$REQUIRED_COMMAND" >/dev/null 2>&1; then
        echo "ERROR: Native desktop drag test requires $REQUIRED_COMMAND." >&2
        exit 1
    fi
done
TEST_BUS_ROOT=$(mktemp -d)
trap 'rm -rf -- "$TEST_BUS_ROOT"' EXIT HUP INT TERM
# No host service directories: the private bus must not activate the user's
# portals, keyring, or volume-monitor services during an integration test.
cat >"$TEST_BUS_ROOT/bus.conf" <<'EOF'
<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=/tmp</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
  </policy>
</busconfig>
EOF
xvfb-run -a -s "-screen 0 1280x800x24 -ac" \
    dbus-run-session --config-file="$TEST_BUS_ROOT/bus.conf" -- \
    env QT_QPA_PLATFORM=xcb TOOLBOX_NATIVE_DND_ISOLATED=1 \
    "$PYTHON_BIN" "$PROJECT_ROOT/scripts/nemo_desktop_dnd_probe.py"
