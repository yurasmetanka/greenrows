#!/bin/sh
# hello add-on uninstall: Hello.esd out of the green menu's page folder.
P=${0%/*}
. "${P%/pkg/*}/lib.sh"
E=$APP/eso/hmi/engdefs/Hello.esd
[ -f "$E" ] || { echo "DONE: not installed"; exit 0; }
app_rw || { echo "FAILED: $GR_WHY"; exit 2; }
rm -f "$E"
sync 2>/dev/null
app_ro
[ -f "$E" ] && { echo "FAILED: Hello.esd is still there"; exit 2; }
echo "DONE"
exit 0
