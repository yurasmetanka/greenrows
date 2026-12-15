#!/bin/sh
# GreenRows install / upgrade, from the card, on the MMX (dlphi.sh runs: on -f mmx /bin/sh <card>/GREENROWS/install.sh).
# Writes only: /mnt/app/greenrows/ (the unit tree, unit/ on the card), /mnt/app/eso/hmi/engdefs/GreenRows.esd,
# and lsd.sh (one boot line; the first time a backup lsd.sh.greenrows-orig next to it). Then remounts /mnt/app
# read-only. Log: GREENROWS/install.log on the card and /tmp/greenrows.log.
#   - every card file is checked against MANIFEST (size + gzip CRC-32) before anything changes, and every copy
#     again after it is written; the new tree is built in /mnt/app/greenrows.new and swapped in whole;
#   - an upgrade keeps conf/ (the saved switch states) and leaves a running drive logger alone;
#   - lsd.sh: replaced only by one of the known files in unit/lsd/ (greenrows/lsd.py), written next to it, checked,
#     renamed over it, so it is always the old or the new file. Another lsd.sh (another software train): the
#     greenrows installs without its boot line (switches then hold till restart only; status says so);
#   - VERSION is written last: a pull or power loss before that leaves no VERSION, so the next insert installs
#     again, and a half-copied tree is never taken for an installed one.
C=${0%/install.sh}
[ "$C" = "$0" ] && { echo "greenrows install: run me as .../GREENROWS/install.sh"; exit 2; }
CARD=${C%/GREENROWS}
. "$C/unit/lib.sh"
LOGF=$C/install.log
ESD=$APP/eso/hmi/engdefs/GreenRows.esd
ENGDEFS=$APP/eso/hmi/engdefs
LSDD=$APP/eso/hmi/lsd
L=$LSDD/lsd.sh
NEWL=$LSDD/lsd.sh.greenrows-new
BACKUPL=$LSDD/lsd.sh.greenrows-orig
NEWSB=$GR.new
OLDSB=$GR.old
SWAPPED=0

card_rw "$CARD" || true
log() { say "$*"; echo "$*" >> "$LOGF" 2>/dev/null; }
refuse() { log "REFUSED: $*"; log "nothing was changed"; app_ro; exit 1; }
fail() {
    log "FAILED: $*"
    rm -f "$ESD.part" "$NEWL" 2>/dev/null
    if [ $SWAPPED = 0 ]; then
        rm -rf "$NEWSB"
        [ -d "$OLDSB" ] && [ ! -d "$GR" ] && mv "$OLDSB" "$GR"
        log "the unit is as before"
    else
        log "the new files are in, VERSION is not: the next insert of this card installs again"
    fi
    sync 2>/dev/null
    app_ro
    exit 2
}
has_main_screen() {
    for _f in "$ENGDEFS"/*.esd; do
        [ -f "$_f" ] && [ "$_f" != "$ESD" ] || continue
        while read -r _w1 _w2 _rest || [ -n "$_w1" ]; do
            case "$_w1 $_w2" in [Ss][Cc][Rr][Ee][Ee][Nn]\ [Mm][Aa][Ii][Nn]) return 0 ;; esac
        done < "$_f"
    done
    return 1
}
# put_lsd SRC: lsd.sh := SRC, written next to it (owner and mode kept), checked, renamed over it
put_lsd() {
    rm -f "$NEWL"
    # sync before the rename: a power cut right after it must find the new file's data on flash, not an empty lsd.sh
    cp -p "$L" "$NEWL" && cat "$1" > "$NEWL" && same "$NEWL" "$1" && { sync 2>/dev/null; :; } &&
        mv -f "$NEWL" "$L" && { sync 2>/dev/null; :; } && same "$L" "$1"
}

log "=== greenrows install from `u "$CARD"` (`date 2>/dev/null`)"
[ -x "$WC" ] && [ -x "$GZ" ] && [ -x "$AWK" ] || refuse "no wc, gzip or gawk under /mnt/app/armle to check files with"
[ -f "$C/MANIFEST" ] && [ -f "$C/VERSION" ] && [ -f "$C/MANIFEST.CRC" ] || refuse "card incomplete: no MANIFEST or VERSION"
MCRC=`crc32 "$C/MANIFEST"`
[ -n "$MCRC" ] || refuse "gzip -lv gives no CRC-32 here: cannot check files"
MWANT=
read -r MWANT < "$C/MANIFEST.CRC"
[ "$MCRC" = "$MWANT" ] || refuse "card copy damaged: MANIFEST (copy the card again on the computer)"
CV=
read -r CV < "$C/VERSION"
case "$CV" in ""|*[!0-9]*) refuse "card VERSION is not a number" ;; esac
CB=
[ -f "$C/BUILD" ] && read -r CB < "$C/BUILD"
case "$CB" in ""|*[!0-9a-f]*) refuse "card BUILD is missing or not a hex id" ;; esac
UV=0
[ -f "$GR/VERSION" ] && read -r UV < "$GR/VERSION"
case "$UV" in ""|*[!0-9]*) UV=0 ;; esac
[ "$UV" -ge "$CV" ] && { log "DONE: greenrows $UV already installed (card has $CV), nothing to do"; exit 0; }
_n=0
while read -r _crc _sz _rel; do
    case "$_rel" in ""|/*|*..*) refuse "MANIFEST has a bad path: $_rel" ;; esac
    [ -f "$C/unit/$_rel" ] || refuse "card copy incomplete: $_rel missing"
    [ "`crc32 "$C/unit/$_rel"`" = "$_crc $_sz" ] || refuse "card copy damaged: $_rel (copy the card again on the computer)"
    _n=$((_n + 1))
done < "$C/MANIFEST"
for _f in greenrows.sh lib.sh GreenRows.esd; do
    [ -f "$C/unit/$_f" ] || refuse "card incomplete: unit/$_f missing"
done
log "card files checked: $_n (size + CRC-32)"
[ -d "$LSDD" ] && [ -d "$ENGDEFS" ] || refuse "no /mnt/app/eso/hmi/lsd or engdefs: not an MHS2 HMI tree"
has_main_screen || refuse "no 'screen main' in the green menu's .esd files: not the GEM layout we know"
app_rw || refuse "$GR_WHY"
trap 'fail "interrupted"' INT HUP TERM

# 1. the new tree, every copy checked. An earlier install cut off between its two renames left only
#    greenrows.old: it is the installed tree (with the saved switches), so it goes back first
if [ ! -d "$GR" ] && [ -d "$OLDSB" ]; then
    mv "$OLDSB" "$GR" || fail "put back greenrows.old"
    log "put back the tree an interrupted install had moved aside"
fi
rm -rf "$NEWSB" "$OLDSB"
while read -r _crc _sz _rel; do
    _d=$NEWSB/$_rel
    mkdir -p "${_d%/*}" && cp "$C/unit/$_rel" "$_d.part" && [ "`crc32 "$_d.part"`" = "$_crc $_sz" ] &&
        mv "$_d.part" "$_d" || fail "copy $_rel"
done < "$C/MANIFEST"
chmod -R 755 "$NEWSB" || fail "chmod"
rm -f "$NEWSB/VERSION" "$NEWSB/BUILD"
# 2. the saved switch states
if [ -d "$GR/conf" ]; then
    mkdir -p "$NEWSB/conf" || fail "conf"
    for _f in "$GR"/conf/*; do
        [ -f "$_f" ] || continue
        cp "$_f" "$NEWSB/conf/${_f##*/}" && same "$_f" "$NEWSB/conf/${_f##*/}" || fail "keep conf/${_f##*/}"
    done
    log "kept the saved switch states (conf/)"
fi
# 3. swap the trees
if [ -d "$GR" ]; then mv "$GR" "$OLDSB" || fail "move the old tree aside"; fi
mv "$NEWSB" "$GR" || fail "move the new tree in"
SWAPPED=1
rm -rf "$OLDSB"
# 4. the green-menu page
cp "$GR/GreenRows.esd" "$ESD.part" && same "$ESD.part" "$GR/GreenRows.esd" && mv "$ESD.part" "$ESD" ||
    fail "GreenRows.esd"
# 5. the boot line in lsd.sh
#    lsd/lsd.sh.<keys>: the unit's lsd.sh with our lines (greenrows/lsd.py); "gr" = the boot hook
TO=
HOOK=installed
FOUND=
for _v in "$GR"/lsd/lsd.sh.*; do
    [ -f "$_v" ] && same "$L" "$_v" && { FOUND=${_v##*/lsd.sh.}; break; }
done
case "$FOUND" in
    "") if [ -d "$GR/lsd" ]; then HOOK="not installed: lsd.sh is not one this card knows (another software?); switches hold till restart only"
        else HOOK="not installed: the card was built without --lsd; switches hold till restart only"; fi ;;
    gr|gr-*) ;;
    orig) TO=lsd.sh.gr ;;
    *) TO=lsd.sh.gr-$FOUND ;;
esac
[ -n "$TO" ] && [ ! -f "$GR/lsd/$TO" ] && { HOOK="not installed: no $TO on the card"; TO=; }
if [ -n "$TO" ]; then
    if [ ! -f "$BACKUPL" ]; then
        cp -p "$L" "$BACKUPL" && same "$BACKUPL" "$L" || fail "back up lsd.sh"
    fi
    put_lsd "$GR/lsd/$TO" || fail "write lsd.sh (it is the old or the new file, never half)"
fi
# 6. BUILD, then VERSION last: the tree's data on flash first, so a VERSION never stands for half-written files
sync 2>/dev/null
echo "$CB" > "$GR/BUILD.part" && mv "$GR/BUILD.part" "$GR/BUILD" || fail "BUILD"
echo "$CV" > "$GR/VERSION.part" && mv "$GR/VERSION.part" "$GR/VERSION" || fail "VERSION"
sync 2>/dev/null
trap - INT HUP TERM
app_ro
log "DONE: greenrows $CV installed (was ${UV:-none}); build $CB; boot hook: $HOOK"
log "green menu -> greenrows (reopen the green menu; a restart applies the boot line)"
exit 0
