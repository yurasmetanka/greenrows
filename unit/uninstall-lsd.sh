#!/bin/sh
# greenrows uninstall, lsd.sh part (called by greenrows.sh uninstall): the boot line out of lsd.sh again, edited
# here and checked before it goes in (lib.sh lsd_drop: written next to lsd.sh, renamed over it, so lsd.sh is always
# the old or the new file). An add-on's own line stays. The backup the install made (lsd.sh.greenrows-orig) goes
# when lsd.sh is back to it; when something else changed lsd.sh since, it stays for a look.
. "${0%/*}/lib.sh"
B=$APP/eso/hmi/lsd/lsd.sh.greenrows-orig
if [ ! -f "$LSD" ] || [ "`count_lines "$LSD" "$LSD_LINE"`" = 0 ]; then
    echo "lsd.sh: no boot line in it, left as it is"
    exit 0
fi
app_rw || { echo "FAILED: $GR_WHY: lsd.sh not changed"; exit 1; }
if ! lsd_drop "$LSD_LINE"; then
    app_ro
    echo "FAILED: $GR_WHY"
    exit 1
fi
echo "lsd.sh: boot line removed"
if [ -f "$B" ]; then
    if same "$LSD" "$B"; then rm -f "$B"
    else echo "lsd.sh.greenrows-orig kept: lsd.sh changed since greenrows went in"
    fi
fi
sync 2>/dev/null
app_ro
exit 0
