#!/bin/sh
# demo add-on uninstall: its lsd.sh line out (lsd.sh.demo -> lsd.sh.orig, lsd.sh.gr-demo -> lsd.sh.gr), the jar out.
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
    demo) TO=lsd.sh.orig ;;
    gr-demo) TO=lsd.sh.gr ;;
esac
app_rw || { echo "FAILED: $GR_WHY"; exit 2; }
if [ -n "$TO" ] && ! { cp -p "$L" "$L.demo-new" && cat "$P/$TO" > "$L.demo-new" && same "$L.demo-new" "$P/$TO" &&
        mv -f "$L.demo-new" "$L"; }; then
    rm -f "$L.demo-new"; app_ro; echo "FAILED: lsd.sh"; exit 2
fi
rm -f "$J"
sync 2>/dev/null
app_ro
echo "DONE"
