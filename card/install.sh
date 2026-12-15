#!/bin/sh
# GreenRows install / upgrade, from the card, on the MMX (dlphi.sh runs: on -f mmx /bin/sh <card>/GREENROWS/install.sh).
# Writes only: /mnt/app/greenrows/ (the unit tree, unit/ on the card), /mnt/app/eso/hmi/engdefs/GreenRows.esd,
# and lsd.sh (one boot line; the first time a backup lsd.sh.greenrows-orig next to it). Then remounts /mnt/app
# read-only. Log: GREENROWS/install.log on the card and /tmp/greenrows.log.
#   - every card file is checked against MANIFEST (size + gzip CRC-32) before anything changes, and every copy
#     again after it is written; the new tree is built in /mnt/app/greenrows.new and swapped in whole;
#   - an upgrade keeps conf/ (the saved switch states) and leaves a running drive logger alone;
#   - lsd.sh: our one boot line goes right before its start line, edited here and checked before it goes in (the
#     edit must be lsd.sh plus exactly that line; lib.sh lsd_put), written next to it and renamed over it, so it
#     is always the old or the new file; a byte-exact backup lsd.sh.greenrows-orig first. An lsd.sh it can't edit
#     that way (another software train): greenrows installs without its boot line (switches then hold till
#     restart only; status says so);
#   - the same VERSION again: only repairs what a software update may have taken (the page, the boot line);
#   - an add-on the old tree installed whose module this card doesn't carry keeps its module and package, so its
#     row can still uninstall it;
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
BACKUPL=$LSDD/lsd.sh.greenrows-orig
NEWSB=$GR.new
OLDSB=$GR.old
SWAPPED=0
REPAIR=0

card_rw "$CARD" || true
log() { say "$*"; echo "$*" >> "$LOGF" 2>/dev/null; }
refuse() { log "REFUSED: $*"; log "nothing was changed"; app_ro; exit 1; }
fail() {
    log "FAILED: $*"
    rm -f "$ESD.part" "$BACKUPL.part" 2>/dev/null
    if [ $REPAIR = 1 ]; then
        log "greenrows $UV stays installed; the next insert of this card tries again"
    elif [ $SWAPPED = 0 ]; then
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
# put_page / put_hook: steps 4 and 5, also the repair of a same-version insert
put_page() {
    cp "$GR/GreenRows.esd" "$ESD.part" && same "$ESD.part" "$GR/GreenRows.esd" && mv "$ESD.part" "$ESD" ||
        fail "GreenRows.esd"
}
put_hook() {  # HOOK: what happened, for the log
    HOOK=installed
    [ "`count_lines "$LSD" "$LSD_LINE"`" = 0 ] || return 0
    cp -p "$LSD" "$BACKUPL.part" && same "$BACKUPL.part" "$LSD" && mv -f "$BACKUPL.part" "$BACKUPL" ||
        fail "back up lsd.sh"
    if ! lsd_put "$LSD_LINE" before; then
        HOOK="not installed: $GR_WHY; switches hold till restart only"
        [ "`count_lines "$LSD" "$LSD_LINE"`" = 0 ] && rm -f "$BACKUPL"
    fi
}
# keep_addons: add-ons the old tree installed and this card doesn't carry: their module and package into the new
# tree (copied, checked), so "uninstall" still works for them and uninstall greenrows still waits for them
keep_addons() {
    [ -d "$GR/modules" ] || return 0
    for _md in "$GR"/modules/*; do
        _m=${_md##*/}
        [ -f "$_md/module.conf" ] && [ ! -d "$NEWSB/modules/$_m" ] || continue
        [ "`conf_val "$_md/module.conf" kind`" = addon ] || continue
        _co=`$SH "$_md/check" 2>/dev/null`
        _cs=   # its state: the last non-empty line, as greenrows.sh reads it
        while IFS= read -r _cl; do [ -n "$_cl" ] && _cs=$_cl; done <<GR_EOF
$_co
GR_EOF
        case "$_cs" in installed*) ;; *) continue ;; esac
        cp -R "$_md" "$NEWSB/modules/$_m" && same_tree "$_md" "$NEWSB/modules/$_m" || fail "keep add-on $_m"
        _p=`conf_val "$_md/module.conf" pkg`
        if [ -n "$_p" ] && [ -d "$GR/pkg/$_p" ] && [ ! -d "$NEWSB/pkg/$_p" ]; then
            mkdir -p "$NEWSB/pkg" && cp -R "$GR/pkg/$_p" "$NEWSB/pkg/$_p" &&
                same_tree "$GR/pkg/$_p" "$NEWSB/pkg/$_p" || fail "keep add-on $_m's package"
        fi
        log "kept add-on $_m: installed, not on this card; to uninstall it: a card that has it (its row), or an empty file GREENROWS/uninstall-$_m on this card"
    done
}

# the same build as installed: only a repair, and only when there is something to put back that can go back,
# at most once per MMI start (RAM flag), with this card's lib.sh the same as the unit's; the page put back is the
# unit's own copy (a module installed over Wi-Fi may have added rows to it) (no log line, no remount
# otherwise: this runs at every insert of an installed card)
UV=0
[ -f "$GR/VERSION" ] && read -r UV < "$GR/VERSION"
case "$UV" in ""|*[!0-9]*) UV=0 ;; esac
CV=
[ -f "$C/VERSION" ] && read -r CV < "$C/VERSION"
if [ "$UV" != 0 ] && [ "$UV" = "$CV" ]; then
    [ ! -f "${T}repair.tried" ] && [ -x "$WC" ] && [ -x "$GZ" ] && [ -x "$AWK" ] && [ -n "`crc32 "$GR/lib.sh"`" ] &&
        same "$C/unit/lib.sh" "$GR/lib.sh" && [ -f "$GR/GreenRows.esd" ] &&
        [ -d "$LSDD" ] && [ -d "$ENGDEFS" ] && has_main_screen || exit 0
    _page=0
    same "$GR/GreenRows.esd" "$ESD" || _page=1
    _hook=0
    [ -f "$LSD" ] && [ "`count_lines "$LSD" "$LSD_LINE"`" = 0 ] &&
        [ "`count_lines "$LSD" "$LSD_ANCHOR"`" = 1 ] && ! anchor_continued && _hook=1
    [ $_page = 0 ] && [ $_hook = 0 ] && exit 0
    REPAIR=1
    : > "${T}repair.tried"
    log "=== greenrows $UV repair from `u "$CARD"` (`date 2>/dev/null`): putting back:`[ $_page = 1 ] && echo ' the page'``[ $_hook = 1 ] && echo ' the boot line'`"
    app_rw || refuse "$GR_WHY"
    trap 'fail "interrupted"' INT HUP TERM
    [ $_page = 1 ] && put_page
    HOOK=installed
    [ $_hook = 1 ] && put_hook
    sync 2>/dev/null
    trap - INT HUP TERM
    app_ro
    log "DONE: greenrows $UV repaired; boot hook: $HOOK"
    exit 0
fi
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
if [ "$UV" -gt "$CV" ]; then log "DONE: greenrows $UV already installed (card has $CV), nothing to do"; exit 0; fi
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
keep_addons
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
put_page
# 5. the boot line in lsd.sh (lib.sh lsd_put; already there after an earlier install: nothing to do)
put_hook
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
