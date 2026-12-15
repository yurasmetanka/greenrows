#!/bin/sh
# greenrows uninstall, lsd.sh part (called by greenrows.sh uninstall): our boot line out again by putting back
# the known lsd.sh without it (lsd/lsd.sh.*, greenrows/lsd.py): lsd.sh.gr -> lsd.sh.orig, lsd.sh.gr-<keys> ->
# lsd.sh.<keys> (an add-on's line stays). Written next to lsd.sh, checked, renamed over it, so lsd.sh is always
# the old or the new file. An lsd.sh we don't know is left alone (our line, if there, does nothing once
# /mnt/app/greenrows is gone: it checks [ -x .../greenrows.sh ] first).
. "${0%/*}/lib.sh"
LSDD=$APP/eso/hmi/lsd
L=$LSDD/lsd.sh
V=$GR/lsd
NEW=$LSDD/lsd.sh.greenrows-new
B=$LSDD/lsd.sh.greenrows-orig
FOUND=
for _v in "$V"/lsd.sh.*; do
    [ -f "$_v" ] && same "$L" "$_v" && { FOUND=${_v##*/lsd.sh.}; break; }
done
TO=
case "$FOUND" in
    gr) TO=lsd.sh.orig ;;
    gr-*) TO=lsd.sh.${FOUND#gr-} ;;
    "") echo "lsd.sh: not one we know, left as it is (the boot line, if there, does nothing without /mnt/app/greenrows)" ;;
    *) echo "lsd.sh: no boot line in it, left as it is" ;;
esac
app_rw || { echo "FAILED: $GR_WHY: lsd.sh not changed"; exit 1; }
if [ -n "$TO" ]; then
    rm -f "$NEW"
    # sync before the rename: a power cut right after it must find the new file's data on flash
    if cp -p "$L" "$NEW" && cat "$V/$TO" > "$NEW" && same "$NEW" "$V/$TO" && { sync 2>/dev/null; :; } &&
        mv -f "$NEW" "$L" && { sync 2>/dev/null; :; } && same "$L" "$V/$TO"; then
        echo "lsd.sh: boot line removed"
    else
        rm -f "$NEW"
        app_ro
        echo "FAILED: lsd.sh could not be written (it is the old or the new file, never half)"
        exit 1
    fi
fi
# our backup from the install: gone once it is a known lsd.sh (a hand-edited one stays for a look)
for _v in "$V"/lsd.sh.*; do
    [ -f "$_v" ] && same "$B" "$_v" && { rm -f "$B"; break; }
done
sync 2>/dev/null
app_ro
exit 0
