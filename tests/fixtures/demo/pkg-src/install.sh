#!/bin/sh
# demo add-on install: demo.jar into lsd/jars and its line into lsd.sh (lsd.sh replaced by the known file
# with the line: lsd.sh.orig -> lsd.sh.demo, lsd.sh.gr -> lsd.sh.gr-demo). Unknown lsd.sh: refused.
P=${0%/*}
. "${P%/pkg/*}/lib.sh"
L=$APP/eso/hmi/lsd/lsd.sh
J=$APP/eso/hmi/lsd/jars/demo.jar
FOUND=
for _v in "$P"/lsd.sh.*; do
    [ -f "$_v" ] && same "$L" "$_v" && { FOUND=${_v##*/lsd.sh.}; break; }
done
TO=
case "$FOUND" in
    "") echo "REFUSED: lsd.sh is not one this package knows"; exit 1 ;;
    orig) TO=lsd.sh.demo ;;
    gr) TO=lsd.sh.gr-demo ;;
esac
app_rw || { echo "REFUSED: $GR_WHY"; exit 1; }
if ! { cp "$P/demo.jar" "$J.part" && same "$J.part" "$P/demo.jar" && mv -f "$J.part" "$J"; }; then
    rm -f "$J.part"; app_ro; echo "FAILED: copy demo.jar: the unit is as before"; exit 2
fi
if [ -n "$TO" ] && ! { cp -p "$L" "$L.demo-new" && cat "$P/$TO" > "$L.demo-new" && same "$L.demo-new" "$P/$TO" &&
        mv -f "$L.demo-new" "$L"; }; then
    rm -f "$L.demo-new" "$J"; app_ro; echo "FAILED: lsd.sh: the unit is as before"; exit 2
fi
sync 2>/dev/null
app_ro
echo "DONE"
