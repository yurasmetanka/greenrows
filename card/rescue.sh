#!/bin/sh
# Add-on rescue, without the HMI: a file GREENROWS/uninstall-<module> on the card makes dlphi.sh run this on the
# MMX (rescue.sh <module>). It runs that add-on's own uninstall.sh from the card's copy of its package (each file
# checked against MANIFEST first), writes GREENROWS/rescue-<module>.log and, when it worked, renames the marker to
# uninstall-<module>.done. Then restart the MMI. For an add-on that keeps the HMI from starting (no green menu).
C=${0%/rescue.sh}
[ "$C" = "$0" ] && exit 2
CARD=${C%/GREENROWS}
. "$C/unit/lib.sh"
MOD=$1
case "$MOD" in ""|*[!a-z0-9_]*) exit 2 ;; esac
OUT=$C/rescue-$MOD.log
MC=$C/unit/modules/$MOD/module.conf
card_rw "$CARD" || true
echo "=== $MOD rescue `date 2>/dev/null`" >> "$OUT"
done_marker() { mv "$C/uninstall-$MOD" "$C/uninstall-$MOD.done" 2>/dev/null; sync 2>/dev/null; }
_mc=
read -r _mc < "$C/MANIFEST.CRC"
if [ "`crc32 "$C/MANIFEST"`" != "$_mc" ]; then
    echo "REFUSED: card copy damaged: MANIFEST; nothing changed" >> "$OUT"
    exit 1
fi
# an add-on the unit kept at an upgrade from a card without it: its row's uninstall, run from the unit's copy
# (the card has none to check it against; the unit's tree is root's own)
if [ ! -f "$MC" ] && [ -f "$GR/modules/$MOD/module.conf" ] && [ "`conf_val "$GR/modules/$MOD/module.conf" kind`" = addon ]; then
    echo "this card has no $MOD module; the unit kept it: its own uninstall" >> "$OUT"
    rm -f "${T}$MOD.out"
    $SH "$GR/greenrows.sh" "$MOD" uninstall >> "$OUT" 2>&1
    _rc=$?
    [ -f "${T}$MOD.out" ] && cat "${T}$MOD.out" >> "$OUT"
    echo "rc=$_rc" >> "$OUT"
    [ $_rc = 0 ] && done_marker   # failed: the marker stays, the next insert tries again
    exit 0
fi
if [ ! -f "$MC" ] || [ "`conf_val "$MC" kind`" != addon ]; then
    echo "REFUSED: this card has no add-on module $MOD: nothing changed" >> "$OUT"
    exit 1
fi
PKG=`conf_val "$MC" pkg`
E=`conf_val "$MC" env`
ARGS=`conf_val "$MC" args`
_bad=
_has=
while read -r _crc _sz _rel; do
    case "$_rel" in "pkg/$PKG/"*) ;; *) continue ;; esac
    [ "$_rel" = "pkg/$PKG/uninstall.sh" ] && _has=1
    [ "`crc32 "$C/unit/$_rel"`" = "$_crc $_sz" ] || _bad="$_bad $_rel"
done < "$C/MANIFEST"
if [ -z "$_has" ]; then
    echo "REFUSED: this card has no $MOD package (pkg/$PKG/uninstall.sh): nothing changed" >> "$OUT"
    exit 1
fi
if [ -n "$_bad" ]; then
    echo "REFUSED: card copy damaged:$_bad; nothing changed" >> "$OUT"
    exit 1
fi
# offline tests only: the add-on's scripts take their unit paths and tools from these
if [ -n "$R" ] && [ -n "$E" ]; then
    eval "${E}_ROOT=\$R; ${E}_AWK=\$AWK; ${E}_WC=\$WC; ${E}_GZIP=\$GZ; export ${E}_ROOT ${E}_AWK ${E}_WC ${E}_GZIP"
fi
$SH "$C/unit/pkg/$PKG/uninstall.sh" $ARGS >> "$OUT" 2>&1
_rc=$?
echo "rc=$_rc" >> "$OUT"
[ $_rc = 0 ] && done_marker   # failed: the marker stays, the next insert tries again
exit 0
