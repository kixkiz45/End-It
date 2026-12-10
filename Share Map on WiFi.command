#!/bin/bash
# Same as "Start BADbandit", but phones on the same Wi-Fi can open the PUBLIC map too.
# The address to type on the phone is printed below once it starts. Close this window to stop sharing.
cd "$(dirname "$0")" || exit 1
BB_LAN=1 exec ./"Start BADbandit.command" "$@"
