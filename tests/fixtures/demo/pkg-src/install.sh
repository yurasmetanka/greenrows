#!/bin/sh
# demo add-on install: demo.jar into lsd/jars and its own line into lsd.sh, right after the start line
# (lib.sh lsd_put: edited on the unit, checked, then renamed over lsd.sh). An lsd.sh it can't edit: refused.
P=${0%/*}
. "${P%/pkg/*}/lib.sh"
J=$APP/eso/hmi/lsd/jars/demo.jar
read -r LINE < "$P/lsd.line"
[ -f "$LSD" ] && [ "`count_lines "$LSD" "$LSD_ANCHOR"`" = 1 ] || { echo "REFUSED: lsd.sh has no single start line"; exit 1; }
app_rw || { echo "REFUSED: $GR_WHY"; exit 1; }
if ! { cp "$P/demo.jar" "$J.part" && same "$J.part" "$P/demo.jar" && mv -f "$J.part" "$J"; }; then
    rm -f "$J.part"; app_ro; echo "FAILED: copy demo.jar: the unit is as before"; exit 2
fi
if ! lsd_put "$LINE" after; then
    rm -f "$J"; app_ro; echo "FAILED: $GR_WHY: the unit is as before"; exit 2
fi
sync 2>/dev/null
app_ro
echo "DONE"
