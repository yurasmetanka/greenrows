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
# log_card: the mount of the first card with MHS2_LOG/, SD2 before SD1 (empty when none)
log_card() {
    for _m in "$R/fs/sdb0" "$R/fs/sda0"; do
        [ -d "$_m/MHS2_LOG" ] && { echo "$_m"; return 0; }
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
