#!/bin/sh
# demo add-on uninstall: its lsd.sh line out (lib.sh lsd_drop), the jar out.
P=${0%/*}
. "${P%/pkg/*}/lib.sh"
J=$APP/eso/hmi/lsd/jars/demo.jar
read -r LINE < "$P/lsd.line"
app_rw || { echo "FAILED: $GR_WHY"; exit 2; }
lsd_drop "$LINE" || { app_ro; echo "FAILED: $GR_WHY"; exit 2; }
rm -f "$J"
sync 2>/dev/null
app_ro
echo "DONE"
