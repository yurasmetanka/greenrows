#!/bin/sh
# GreenRows drive log: logs what a plain shell on the MMX can see while the car is driven, to the card's
# MHS2_LOG/runN/ (the card in SD2 first, then SD1). Started (detached) by the drivelog module's apply/card
# scripts; one logger at a time (/tmp/greenrows.drivelog.pid, created with noclobber).
#   - once per run: the PPS tree (/ramdisk/pps: names + small objects), the boot performance merge log
#     (RCC /dev/shmem/Performance.txt), RCC processes, MMX sockets (is ExLAP on 25010 listening?), card space;
#   - the MMX system log (sloginfo) at tick 1, every SLOG_EVERY ticks and at the end of a run;
#   - every INTERVAL seconds: the MMX process table with CPU times (ps -Ae) to ticks/tN.txt, a ticks.csv line.
# No tick cap. A new runN starts when the tick clock jumps by more than JUMP seconds (the unit slept in
# standby); a card put back in gets a new logger and run (a pulled card ends this one within a tick). It stops when the card is gone, the switch is set off (stop file), or
# the card is full: less than MIN_FREE_MB free or run 99 reached -> MHS2_LOG/FULL says why (checked again at
# the next start, so freeing the card on the computer is enough). Old runs are never deleted.
# Writes only under <card>/MHS2_LOG/ and /tmp/greenrows.drivelog.*. Unit programs only in list modes.
# GREENROWS_LOG_INTERVAL (digits) and GREENROWS_CLOCK (a file holding the seconds) are for the offline tests.
. "${0%/modules/*}/lib.sh"
CARD=$1
INTERVAL=10
JUMP=60
MIN_FREE_MB=50
MAX_RUN=99
MAX_PPS=200
SLOG_EVERY=30
case "${GREENROWS_LOG_INTERVAL:-x}" in *[!0-9]*|"") ;; *) INTERVAL=$GREENROWS_LOG_INTERVAL ;; esac
CLOCKF=${GREENROWS_CLOCK:-}
PIDF=${T}drivelog.pid
STOPF=${T}drivelog.stop
RUNF=${T}drivelog.run
PS=$APP/armle/bin/ps
NETSTAT=$R/usr/sbin/netstat
PPS=$R/ramdisk/pps
TOP=$CARD/MHS2_LOG
ME=$$

case "$CARD" in "$R"/fs/sd[ab]0) ;; *) note "drivelog: not a card mount: $CARD"; exit 2 ;; esac
[ -d "$TOP" ] && our_card "$CARD" || exit 2

# one logger: the pid file is created exclusively; a stale one (its process gone) is replaced once
take_pid() { ( set -C; echo "$ME" > "$PIDF" ) 2>/dev/null; }
if ! take_pid; then
    pid_alive "$PIDF" && exit 0
    rm -f "$PIDF"
    take_pid || exit 0
fi
rm -f "$STOPF"
bye() {
    _o=
    [ -f "$PIDF" ] && read -r _o < "$PIDF"
    [ "$_o" = "$ME" ] && rm -f "$PIDF" "$RUNF"
    exit 0
}
trap bye INT TERM HUP

now() {
    if [ -n "$CLOCKF" ]; then _now=; read -r _now < "$CLOCKF"; echo "$_now"; else echo "${SECONDS:-}"; fi
}
have() { whence "$1" >/dev/null 2>&1 || command -v "$1" >/dev/null 2>&1 || type "$1" >/dev/null 2>&1; }
log() { echo "$*" >> "$LOG"; }
stamp() { log "== `date 2>/dev/null` $*"; }

# out_ok PATH: true only for a path inside this run's dir on the card
out_ok() {
    case "$1" in
        "$OUT"/*) case "$1" in *..*) return 1 ;; esac; return 0 ;;
    esac
    log "REFUSED write outside the run dir: $1"
    return 1
}
cmd() { cmd_dst=$OUT/txt/$1.txt; shift; run_to "$@"; }
pcmd() { cmd_dst=$OUT/raw/private/$1.txt; shift; run_to "$@"; }
run_to() {
    out_ok "$cmd_dst" || return 1
    echo "\$ $*" >> "$cmd_dst"
    "$@" >> "$cmd_dst" 2>&1
    run_rc=$?
    log "rc=$run_rc  $*"
    return $run_rc
}
# keep TMP DST: rename a finished file into place (both in the run dir)
keep() {
    keep_src=$1
    keep_dst=$2
    out_ok "$keep_src" || return 1
    out_ok "$keep_dst" || return 1
    mv "$keep_src" "$keep_dst" 2>>"$LOG"
}
# grab SRC REL: copy one unit file to raw/REL
grab() {
    grab_src=$R$1
    grab_dst=$OUT/raw/$2
    [ -f "$grab_src" ] || { log "missing  $1"; return 1; }
    out_ok "$grab_dst" || return 1
    mkdir -p "${grab_dst%/*}" 2>/dev/null
    if cat "$grab_src" > "$grab_dst" 2>>"$LOG"; then log "copied   $1 -> raw/$2"; else log "FAILED   $1"; fi
}
# free_mb: the card's free space in MB (empty when df gives nothing usable)
free_mb() {
    df -k "$CARD" 2>/dev/null | while read -r _d _t _u _a _p _m; do
        case "$_a" in ""|*[!0-9]*) ;; *) echo $((_a / 1024)) ;; esac
    done
}
# full WHY: MHS2_LOG/FULL says why the logger stopped; then stop
full() {
    echo "MHS2_LOG full: $1 (the logger stopped; free the card on the computer, it starts again at the next insert)" > "$TOP/FULL.part" 2>/dev/null &&
        mv "$TOP/FULL.part" "$TOP/FULL" 2>/dev/null
    [ -n "$OUT" ] && [ -d "$OUT" ] && end_run "card full: $1"
    sync
    bye
}
# end_run WHY: runN/END says how the run ended
end_run() {
    end_line="MHS2_LOG run$N: $1 after $TICK ticks every ${INTERVAL}s (log.log has every rc)"
    if out_ok "$OUT/END.part" && echo "$end_line" > "$OUT/END.part" && keep "$OUT/END.part" "$OUT/END"; then
        log "status: $end_line"
    fi
    sync
}
# new_run: the next free runN (mkdir is atomic) and its one-shot probes
new_run() {
    N=1
    until mkdir "$TOP/run$N" 2>/dev/null; do
        [ -d "$TOP" ] || bye
        N=$((N + 1))
        [ $N -gt $MAX_RUN ] && { OUT=; full "$MAX_RUN runs on the card"; }
    done
    OUT=$TOP/run$N
    mkdir -p "$OUT/txt" "$OUT/ticks" "$OUT/raw/private" || bye
    LOG=$OUT/log.log
    CSV=$OUT/ticks.csv
    TICK=0
    echo "`u "$CARD"` run$N" > "$RUNF"
    stamp "MHS2 drive log (greenrows), `u "$OUT"`, a tick every ${INTERVAL}s"
    NOTOOLS=
    for t in on ps netstat sloginfo pidin ls cat df date mv sleep find sync; do
        have "$t" || NOTOOLS="$NOTOOLS $t"
    done
    log "tools missing on this unit:${NOTOOLS:- none}"
    cmd identity uname -a
    cmd identity date
    cmd sd_space df -k "$CARD"
    pcmd pps_tree ls -lR "$PPS"
    if have find && [ -d "$PPS" ]; then
        cmd_dst=$OUT/txt/pps_objects.txt
        run_to find "$PPS" -type f
        PPS_N=0
        while read -r f; do
            case "$f" in "$PPS"/*) ;; *) continue ;; esac
            case "$f" in */.*|*..*) continue ;; esac
            PPS_N=$((PPS_N + 1))
            [ $PPS_N -gt $MAX_PPS ] && { log "pps: more than $MAX_PPS objects, rest only listed"; break; }
            grab "${f#$R}" "private/pps/${f#$PPS/}"
        done < "$OUT/txt/pps_objects.txt"
    fi
    grab /net/rcc/dev/shmem/Performance.txt boot/Performance.txt
    cmd processes_rcc on -f rcc pidin ar
    pcmd sockets_start "$NETSTAT" -an
    out_ok "$CSV" && echo "tick,elapsed_s,date,ps_rc" >> "$CSV"
    START=`now`
    LAST=$START
}

# ---- start ----------------------------------------------------------------------------------------
rm -f "$TOP/FULL" 2>/dev/null
_free=`free_mb`
[ -n "$_free" ] && [ "$_free" -lt $MIN_FREE_MB ] && { OUT=; full "less than $MIN_FREE_MB MB free (${_free} MB)"; }
OUT=
new_run
note "drivelog: logging to `u "$OUT"`"

while :; do
    [ -d "$OUT" ] || bye                                   # card pulled: nothing left to write to
    [ -f "$STOPF" ] && { rm -f "$STOPF"; end_run "stopped by switch"; bye; }
    _now=`now`
    if [ -n "$_now" ] && [ -n "$LAST" ] && [ $((_now - LAST)) -gt $((INTERVAL + JUMP)) ]; then
        end_run "clock jumped $((_now - LAST))s (standby)"
        new_run
        _now=`now`
    fi
    LAST=$_now
    _free=`free_mb`
    [ -n "$_free" ] && [ "$_free" -lt $MIN_FREE_MB ] && full "less than $MIN_FREE_MB MB free (${_free} MB)"
    TICK=$((TICK + 1))
    tick_dst=$OUT/ticks/t$TICK.txt
    tick_tmp=$tick_dst.part
    tick_date=`date 2>/dev/null`
    out_ok "$tick_tmp" || bye
    echo "# tick $TICK  $tick_date" > "$tick_tmp" || bye
    cmd_dst=$tick_tmp
    run_to "$PS" -Ae
    ps_rc=$run_rc
    keep "$tick_tmp" "$tick_dst" || log "FAILED   tick $TICK rename"
    if [ -n "$_now" ] && [ -n "$START" ]; then elapsed=$((_now - START)); else elapsed=$(((TICK - 1) * INTERVAL)); fi
    echo "$TICK,$elapsed,$tick_date,$ps_rc" >> "$CSV" || bye
    echo "`u "$CARD"` run$N tick $TICK" > "$RUNF"
    sync                                                  # QNX's FAT cache: a pull loses at most this tick
    if [ $TICK -eq 1 ] || [ $((TICK % SLOG_EVERY)) -eq 0 ]; then
        pcmd slog_t$TICK sloginfo
    fi
    $SLEEP "$INTERVAL"
done
