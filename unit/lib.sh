#!/bin/sh
# GreenRows shared helpers, sourced by greenrows.sh and every module script (". "$GR/lib.sh"").
# Runs on the MMX (QNX 6.5 pdksh): no [[ ]], local, printf, arrays, grep, cksum, cmp, od, tr. Never read a
# binary with gawk (the MMX's drops NUL and bytes >= 0x80): files are compared by size (wc) + the CRC-32 the
# unit's gzip lists. /tmp holds no folders: RAM state is flat files /tmp/greenrows.<name>.
# GREENROWS_ROOT is for the offline tests only (a fake unit tree, tests/fakeunit.py).

R=${GREENROWS_ROOT:-}
APP=$R/mnt/app
GR=$APP/greenrows
T=$R/tmp/greenrows.
WC=$APP/armle/usr/bin/wc
GZ=$APP/armle/bin/gzip          # not named GZIP: gzip reads $GZIP as options
AWK=$APP/armle/usr/bin/gawk
SH=${GREENROWS_SH:-/bin/sh}      # the shell module scripts run in (tests: each shell under test)
PATH=/bin:/usr/bin:/sbin:/usr/sbin:/proc/boot:/mnt/app/armle/bin:/mnt/app/armle/sbin:/mnt/app/armle/usr/bin:/mnt/app/armle/usr/sbin:$PATH
[ -n "$R" ] && PATH=$R/fakebin:$PATH
# ksh93 has a builtin sleep that would bypass the tests' fake one (the MMX's pdksh has none)
SLEEP=sleep
[ -n "$R" ] && SLEEP=$R/fakebin/sleep
LD_LIBRARY_PATH=/mnt/app/root/lib-target:/eso/lib:/mnt/app/usr/lib:/mnt/app/armle/lib:/mnt/app/armle/lib/dll:/mnt/app/armle/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
export PATH LD_LIBRARY_PATH
unset MALLOC_ARENA_SIZE MALLOC_BAND_CONFIG_STR
GR_REMOUNTED=0

# say MSG: one line for GEM's console, also kept in /tmp/greenrows.log
say() { echo "$*"; echo "`date 2>/dev/null` $*" >> "${T}log" 2>/dev/null; }
# note MSG: only to /tmp/greenrows.log
note() { echo "`date 2>/dev/null` $*" >> "${T}log" 2>/dev/null; }
# u PATH: the unit path (without the test root) for messages
u() { echo "${1#$R}"; }

size() { echo `$WC -c < "$1"`; }
# crc32 FILE: "CRC SIZE" as the unit's GNU gzip lists it; gawk only parses gzip's text listing
crc32() {
    _gz=${T}crc$$.gz
    rm -f "$_gz"
    $GZ -c < "$1" > "$_gz" && $GZ -lv "$_gz" \
        | $AWK '$2 ~ /^[0-9a-f]+$/ { for (i = 3; i <= NF; i++) if ($i ~ /%$/) print $2, $(i - 1) }'
    rm -f "$_gz"
}
# same A B: both files exist with identical bytes (size from wc, then gzip's CRC-32 and length)
same() {
    [ -f "$1" ] && [ -f "$2" ] || return 1
    [ "`size "$1"`" = "`size "$2"`" ] || return 1
    _sa=`crc32 "$1"`
    _sb=`crc32 "$2"`
    [ -n "$_sa" ] && [ "$_sa" = "$_sb" ]
}

# putl LINE: LINE and a newline, byte for byte (pdksh: print -r; shells without print: a here-doc, which
# expands $1 but never its content; echo would eat backslashes or a leading -n)
if (print -r -- x) >/dev/null 2>&1; then putl() { print -r -- "$1"; }
else putl() { cat <<GR_EOF
$1
GR_EOF
}
fi
# same_tree A B: every file under A is in B with the same bytes (subshells keep the loop variables apart)
same_tree() {
    for _st in "$1"/*; do
        [ -e "$_st" ] || continue
        if [ -d "$_st" ]; then ( same_tree "$_st" "$2/${_st##*/}" ) || return 1
        else same "$_st" "$2/${_st##*/}" || return 1
        fi
    done
    return 0
}
# put_over SRC DST: DST gets SRC's bytes: written next to DST (owner and mode kept), checked, synced, renamed over
# it, checked again. DST is always the old or the new file, never half. 1 on failure (DST as before or new).
put_over() {
    _po=$2.greenrows-new
    rm -f "$_po"
    cp -p "$2" "$_po" && cat "$1" > "$_po" && same "$_po" "$1" && { sync 2>/dev/null; :; } &&
        mv -f "$_po" "$2" && { sync 2>/dev/null; :; } && same "$2" "$1" && return 0
    rm -f "$_po"
    return 1
}

# ---- lsd.sh, the HMI's start script: greenrows' boot line goes right before the anchor line, an add-on's own
# line (if it has one) right after it. Edited here on the unit, and checked before it goes in: the edited copy
# must be lsd.sh plus exactly that line (size, one copy, and taking it out again gives lsd.sh back byte for byte).
LSD=$APP/eso/hmi/lsd/lsd.sh
LSD_ANCHOR='VMOPTIONS="$VMOPTIONS -Dde.audi.tghu.traceConfig=$BASE_DIR/lsd/traceConfig.properties"'
LSD_LINE='[ "$RUN_MODE" != swdl ] && [ -x /mnt/app/greenrows/greenrows.sh ] && /mnt/app/greenrows/greenrows.sh boot </dev/null >/dev/null 2>&1 &'
# count_lines FILE LINE: how many lines of FILE are exactly LINE
count_lines() {
    _cn=0
    while IFS= read -r _cl || [ -n "$_cl" ]; do
        [ "$_cl" = "$2" ] && _cn=$((_cn + 1))
    done < "$1"
    echo $_cn
}
# lsd_edit IN OUT MODE LINE: IN copied to OUT line by line; MODE before / after: LINE next to the anchor line,
# drop: every LINE left out, keep: a plain copy
lsd_edit() {
    while IFS= read -r _el || [ -n "$_el" ]; do
        if [ "$3" = drop ] && [ "$_el" = "$4" ]; then continue; fi
        if [ "$3" = before ] && [ "$_el" = "$LSD_ANCHOR" ]; then putl "$4"; fi
        putl "$_el"
        if [ "$3" = after ] && [ "$_el" = "$LSD_ANCHOR" ]; then putl "$4"; fi
    done < "$1" > "$2"
}
# lsd_put LINE before|after: LINE into lsd.sh next to the anchor (nothing to do when it is there). 1 with the
# reason in GR_WHY when lsd.sh is not one it can edit (lsd.sh then unchanged). /mnt/app must be writable.
lsd_put() {
    GR_WHY=
    [ -f "$LSD" ] || { GR_WHY="no lsd.sh"; return 1; }
    [ "`count_lines "$LSD" "$1"`" = 0 ] || return 0
    [ "`count_lines "$LSD" "$LSD_ANCHOR"`" = 1 ] ||
        { GR_WHY="lsd.sh has not exactly one start line to put it next to (another software?)"; return 1; }
    anchor_continued && { GR_WHY="the line before lsd.sh's start line goes on with a backslash"; return 1; }
    lsd_checked "$1" "$2" $((`size "$LSD"` + ${#1} + 1)) 1
}
# anchor_continued: 0 when the line before the anchor ends with a backslash (a line put before the anchor would
# then become part of it)
anchor_continued() {
    _ap=
    while IFS= read -r _al || [ -n "$_al" ]; do
        if [ "$_al" = "$LSD_ANCHOR" ]; then
            case "$_ap" in *\\) return 0 ;; esac
            return 1
        fi
        _ap=$_al
    done < "$LSD"
    return 1
}
# lsd_drop LINE: every LINE out of lsd.sh (nothing to do when there is none); 1 with GR_WHY as lsd_put
lsd_drop() {
    GR_WHY=
    [ -f "$LSD" ] || return 0
    _ln=`count_lines "$LSD" "$1"`
    [ "$_ln" = 0 ] && return 0
    lsd_checked "$1" drop $((`size "$LSD"` - _ln * (${#1} + 1))) 0
}
# lsd_checked LINE MODE SIZE COUNT: the edited copy in /tmp, checked (a plain copy is lsd.sh byte for byte, the
# edit has SIZE bytes and COUNT copies of LINE, and an "add" taken out again is lsd.sh), then put over lsd.sh
lsd_checked() {
    _ln_new=${T}lsd.new
    _ln_chk=${T}lsd.chk
    rm -f "$_ln_new" "$_ln_chk"
    if lsd_edit "$LSD" "$_ln_chk" keep "" && same "$_ln_chk" "$LSD" &&
        lsd_edit "$LSD" "$_ln_new" "$2" "$1" && [ "`size "$_ln_new"`" = "$3" ] &&
        [ "`count_lines "$_ln_new" "$1"`" = "$4" ] &&
        { [ "$2" = drop ] || { lsd_edit "$_ln_new" "$_ln_chk" drop "$1" && same "$_ln_chk" "$LSD"; }; }; then
        if put_over "$_ln_new" "$LSD"; then rm -f "$_ln_new" "$_ln_chk"; return 0; fi
        GR_WHY="lsd.sh could not be written (it is the old or the new file, never half)"
    else
        GR_WHY="the edited lsd.sh did not check out (lsd.sh not changed)"
    fi
    rm -f "$_ln_new" "$_ln_chk"
    return 1
}

# app_rw: /mnt/app writable (remounted when it is not); returns 1 with the reason in GR_WHY when it can't be
app_rw() {
    GR_WHY=
    [ -w "$APP" ] && { [ ! -d "$GR" ] || [ -w "$GR" ]; } && return 0
    GR_REMOUNTED=1
    mount -uw "$APP" 2>/dev/null || { GR_REMOUNTED=0; GR_WHY="mount -uw /mnt/app failed"; return 1; }
    return 0
}
# app_ro: back to read-only when app_rw remounted it
app_ro() {
    [ "$GR_REMOUNTED" = 1 ] || return 0
    GR_REMOUNTED=0
    mount -ur "$APP" 2>/dev/null || note "WARNING: mount -ur /mnt/app failed"
}

# conf_val FILE KEY: the value of KEY=... in a module.conf-style file
conf_val() {
    [ -f "$1" ] || return 1
    while IFS='=' read -r _k _v || [ -n "$_k" ]; do
        [ "$_k" = "$2" ] && { echo "$_v"; return 0; }
    done < "$1"
    return 1
}
mod_label() { conf_val "$GR/modules/$1/module.conf" label || echo "$1"; }
mod_kind() { conf_val "$GR/modules/$1/module.conf" kind; }

# conf_get MOD: the saved state, off or on (anything else reads as off)
conf_get() {
    _c=off
    [ -f "$GR/conf/$1" ] && read -r _c < "$GR/conf/$1"
    [ "$_c" = on ] && echo on || echo off
}
# conf_set MOD off|on: save it (remount, .part, compare, rename, remount read-only). On failure prints
# "not saved: <reason>", leaves the saved state as it was and returns 1.
conf_set() {
    [ "`conf_get "$1"`" = "$2" ] && return 0
    app_rw || { echo "not saved: $GR_WHY"; return 1; }
    _f=$GR/conf/$1
    if mkdir -p "$GR/conf" 2>/dev/null && echo "$2" > "$_f.part" 2>/dev/null; then
        _got=
        read -r _got < "$_f.part"
        if [ "$_got" = "$2" ] && mv "$_f.part" "$_f" 2>/dev/null; then
            sync 2>/dev/null
            app_ro
            return 0
        fi
    fi
    rm -f "$_f.part" 2>/dev/null
    app_ro
    echo "not saved: cannot write `u "$_f"`"
    return 1
}

# once_get MOD: 1 when "on till restart" is set (a flag in the MMX's RAM /tmp: a restart forgets it)
once_get() { [ -f "${T}$1.once" ] && echo 1 || echo 0; }
once_set() {
    if [ "$2" = 1 ]; then : > "${T}$1.once"; else rm -f "${T}$1.once"; fi
}
# state_of MOD: off, on or once
state_of() {
    if [ "`conf_get "$1"`" = on ]; then echo on
    elif [ "`once_get "$1"`" = 1 ]; then echo once
    else echo off
    fi
}
state_words() {
    case "$1" in on) echo "on (every boot)" ;; once) echo "on till restart" ;; *) echo off ;; esac
}

# our_card MOUNT: true when the card holds GREENROWS/ (a card `greenrows prepare` made)
our_card() { [ -d "$1/GREENROWS" ]; }
# log_card: the mount of the first of our cards with MHS2_LOG/, SD2 before SD1 (empty when none)
log_card() {
    for _m in "$R/fs/sdb0" "$R/fs/sda0"; do
        our_card "$_m" && [ -d "$_m/MHS2_LOG" ] && { echo "$_m"; return 0; }
    done
    return 1
}
# card_rw MOUNT: the unit mounts cards read-only; remount one of ours read-write (only the card)
card_rw() {
    our_card "$1" || return 1
    [ -w "$1" ] && [ -w "$1/GREENROWS" ] && return 0
    mount -uw "$1" 2>/dev/null
}

# pid_alive FILE: the pid in FILE runs
pid_alive() {
    [ -f "$1" ] || return 1
    _p=
    read -r _p _rest < "$1"
    case "$_p" in ""|*[!0-9]*) return 1 ;; esac
    kill -0 "$_p" 2>/dev/null
}
