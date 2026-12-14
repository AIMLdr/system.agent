#!/usr/bin/env bash
# Copy systemagent.sh into the AION chroot and run it there once, as the user aion. Run this on the host, as root.
#   sudo ./activate_aion_agent.sh [chroot folder] [user]
set -euo pipefail

readonly CHROOT_DIR="${1:-/opt/aion_chroot}"
readonly TARGET_USER="${2:-aion}"
SOURCE="$(dirname "$(readlink -f "$0")")/systemagent.sh"
readonly SOURCE
readonly INSIDE="/home/$TARGET_USER/systemagent.sh"

fail() { echo "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || fail "Run this with sudo."
[[ "$TARGET_USER" =~ ^[a-z_][a-z0-9_-]*$ ]] || fail "'$TARGET_USER' is not a user name."
[[ -d "$CHROOT_DIR" && "$(readlink -f "$CHROOT_DIR")" != "/" ]] || fail "$CHROOT_DIR is not a chroot folder."
[[ -f "$SOURCE" ]] || fail "systemagent.sh is not beside this script."
chroot "$CHROOT_DIR" id "$TARGET_USER" > /dev/null || fail "There is no user $TARGET_USER inside $CHROOT_DIR."

# Written from inside the chroot and as that user, so a link in the home folder cannot lead the copy anywhere else.
chroot "$CHROOT_DIR" su - "$TARGET_USER" -c "cat > '$INSIDE' && chmod 750 '$INSIDE'" < "$SOURCE"
echo "Installed $INSIDE in $CHROOT_DIR. Checking once:"
status=0
chroot "$CHROOT_DIR" su - "$TARGET_USER" -c "'$INSIDE' --once" || status=$?
echo "Finished with status $status (0: fine, 1: something is wrong). To keep it running, see docs/RUNNING.md."
exit "$status"
