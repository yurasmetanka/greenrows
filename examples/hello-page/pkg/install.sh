#!/bin/sh
# hello add-on install: Hello.esd into the green menu's page folder (written as .part, checked, renamed).
# Runs from /mnt/app/greenrows/pkg/hello/ and uses greenrows' lib.sh helpers (same, app_rw, app_ro).
# Exit 0 = installed; 1 with a "REFUSED: why" line = nothing changed; 2 = failed.
P=${0%/*}
. "${P%/pkg/*}/lib.sh"
E=$APP/eso/hmi/engdefs/Hello.esd
[ -d "$APP/eso/hmi/engdefs" ] || { echo "REFUSED: no green-menu page folder"; exit 1; }
if [ -f "$E" ] && ! same "$E" "$P/Hello.esd"; then echo "REFUSED: another Hello.esd is there"; exit 1; fi
app_rw || { echo "REFUSED: $GR_WHY"; exit 1; }
if cp "$P/Hello.esd" "$E.part" && same "$E.part" "$P/Hello.esd" && mv -f "$E.part" "$E"; then
    sync 2>/dev/null
    app_ro
    echo "DONE"
    exit 0
fi
rm -f "$E.part"
app_ro
echo "FAILED: copy Hello.esd: the unit is as before"
exit 2
