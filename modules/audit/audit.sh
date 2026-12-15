#!/bin/sh
# GreenRows audit ("audit to card now" on the green-menu page): MHS2 read-only audit + backup, to the log
# card's MHS2_AUDIT/runN/ (SD2 before SD1).
# Started detached by the audit module's run script; one audit at a time (/tmp/greenrows.audit.pid). Every
# start is a new runN; runN/RESULT says complete or degraded (what is missing) when it finishes.
# It writes NOTHING to the unit:
#   - every file it creates goes through out_ok(), which refuses any path outside $OUT;
#   - the card itself is made writable by the greenrows (card_rw) before this starts;
#   - sqlite3 only ever opens the copies on the card, never the unit's databases;
#   - unit programs run only in their print/info modes (APUpdate -i, APUpdateLight -i, ifconfig,
#     mount, df, pidin, uname, ls, cat).
# Pulling the card while it runs is harmless to the unit (only the card's run dir is incomplete). Every copy
# is written to NAME.part1 and renamed to NAME only when complete, so a file under its real name is never a
# cut-off copy.
# QNX 6.5 /bin/sh (pdksh): no [[ ]], no local, no printf, no arrays, no echo escapes.
# GREENROWS_ROOT is for the offline tests only (a fake unit tree); on the car it is unset.

. "${0%/modules/*}/lib.sh"
SD=$1
ME=$$
PIDF=${T}audit.pid

# ---- refuse to run anywhere but on a card --------------------------------------------------------
refuse() { echo "audit: refusing to write to $SD (not a card)" >&2; exit 2; }
if [ -n "$R" ]; then
  case "$SD" in "$R"/fs/sd[ab]0) ;; *) refuse ;; esac
else
  case "$SD" in
    /fs/sd*|/net/*/fs/sd*|/fs/usb*|/net/*/fs/usb*) ;;
    *) refuse ;;
  esac
  case "$SD" in *..*|*/dev/*) refuse ;; esac
fi

# one audit at a time: the pid file is created exclusively; a stale one (its process gone) is replaced once
take_pid() { ( set -C; echo "$ME" > "$PIDF" ) 2>/dev/null; }
if ! take_pid; then
  pid_alive "$PIDF" && exit 0
  rm -f "$PIDF"
  take_pid || exit 0
fi
bye() {
  _o=
  [ -f "$PIDF" ] && read -r _o < "$PIDF"
  [ "$_o" = "$ME" ] && rm -f "$PIDF"
  exit ${1:-0}
}
trap bye INT TERM HUP

TOP=$SD/MHS2_AUDIT
mkdir -p "$TOP" 2>/dev/null || bye 3
N=1
until mkdir "$TOP/run$N" 2>/dev/null; do
  N=$((N + 1))
  [ $N -gt 99 ] && bye 4
done
OUT=$TOP/run$N
echo "`u "$OUT"`" > "${T}audit.run"
mkdir -p "$OUT/steps" "$OUT/txt" "$OUT/raw/private" || bye 5
TXT=$OUT/txt
RAW=$OUT/raw
PRIV=$RAW/private
LOG=$OUT/audit.log
A=1
mkdir "$OUT/steps/try$A" 2>/dev/null
ENTRY="greenrows audit"
# crcline FILE: "CRC SIZE FILE" from the unit's gzip (the MMX has no cksum)
crcline() { echo "`crc32 "$1"` ${1#$R}"; }

# ---- environment, as congobg's audimib.sh sets it (unit tools only; no binaries from the card)
M=$R/net/mmx
C=$R/net/rcc
PATH=$M/bin:$M/usr/bin:$M/sbin:$M/usr/sbin:$M/proc/boot:$M/mnt/app/armle/bin:$M/mnt/app/armle/sbin:$M/mnt/app/armle/usr/bin:$M/mnt/app/armle/usr/sbin:$PATH
LD_LIBRARY_PATH=$M/mnt/app/root/lib-target:$M/eso/lib:$M/mnt/app/usr/lib:$M/mnt/app/armle/lib:$M/mnt/app/armle/lib/dll:$M/mnt/app/armle/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
export PATH LD_LIBRARY_PATH

# ---- helpers -----------------------------------------------------------------------------------
log() { echo "$*" >> "$LOG"; }
stamp() { log "== `date 2>/dev/null` $*"; }
# pdksh has whence; `command -v` and `type` as fallbacks for other shells.
have() { whence "$1" >/dev/null 2>&1 || command -v "$1" >/dev/null 2>&1 || type "$1" >/dev/null 2>&1; }

# out_ok PATH: true only for a path inside this run's dir on the card.
out_ok() {
  case "$1" in
    "$OUT"/*) case "$1" in *..*) return 1 ;; esac; return 0 ;;
  esac
  log "REFUSED write outside the card: $1"
  MISSING="$MISSING refused"
  return 1
}

# cmd NAME CMD...: run a read-only command, output to txt/NAME.txt (committable text).
# pcmd NAME CMD...: same, to raw/private/NAME.txt (VIN, serials, MACs: stays off git).
cmd() { cmd_dst=$TXT/$1.txt; shift; run_to "$@"; }
pcmd() { cmd_dst=$PRIV/$1.txt; shift; run_to "$@"; }
run_to() {
  out_ok "$cmd_dst" || return 1
  echo "\$ $*   (attempt $A)" >> "$cmd_dst"
  "$@" >> "$cmd_dst" 2>&1
  cmd_rc=$?
  log "rc=$cmd_rc  $*"
  return $cmd_rc
}

# on_rcc NAME CMD...: same, run on the RCC node (`on -f rcc`), like the wiki's examples.
on_rcc() {
  on_name=$1
  if have on; then
    cmd "$@" || miss "$on_name"
  else
    log "skip (no 'on'): $*"
    miss "$on_name"
  fi
}

# keep TMP DST: rename a finished copy into place (both on the card). Without mv on the unit, copies
# are written straight to their real names (STAGE empty) and keep has nothing to do.
keep() {
  keep_src=$1
  keep_dst=$2
  [ "$keep_src" = "$keep_dst" ] && return 0
  out_ok "$keep_src" || return 1
  out_ok "$keep_dst" || return 1
  mv "$keep_src" "$keep_dst" 2>>"$LOG"
}

# grab SRC REL: copy one unit file to raw/REL (dirs made on the card only). Skipped when an earlier
# attempt already has it (only complete copies carry the real name).
grab() {
  grab_src=$R$1
  grab_dst=$RAW/$2
  grab_tmp=$grab_dst$STAGE
  [ -f "$grab_src" ] || { log "missing  $1"; return 1; }
  [ -f "$grab_dst" ] && return 0
  out_ok "$grab_tmp" || return 1
  mkdir -p "${grab_dst%/*}" 2>/dev/null
  if cat "$grab_src" > "$grab_tmp" 2>>"$LOG" && keep "$grab_tmp" "$grab_dst"; then
    log "copied   $1 -> raw/$2"
  else
    log "FAILED   $1"
    miss copy
  fi
}

# grab_tree SRC REL: copy a whole unit dir to raw/REL (via raw/REL.partA). A copy with errors
# (FAT32 can't hold some names or special files) keeps its .partA name and counts as missing.
grab_tree() {
  tree_src=$R$1
  tree_dst=$RAW/$2
  tree_tmp=$tree_dst$STAGE
  [ -d "$tree_src" ] || { log "missing  $1/"; return 1; }
  [ -d "$tree_dst" ] && return 0
  out_ok "$tree_tmp" || return 1
  mkdir -p "${tree_dst%/*}" 2>/dev/null
  if cp -R "$tree_src" "$tree_tmp" 2>>"$LOG"; then
    if keep "$tree_tmp" "$tree_dst"; then
      log "copied   $1/ -> raw/$2/"
    else
      log "FAILED   $1/ (left as raw/${tree_tmp#$RAW/})"
      miss copy
    fi
  else
    log "PARTIAL  $1/ -> raw/${tree_tmp#$RAW/} (see errors above; not a complete copy)"
    miss partial-copy
  fi
}

# nor NAME DEV...: raw read of the first NOR device node that exists to raw/nor/NAME.bin.
nor() {
  nor_dst=$RAW/nor/$1.bin
  nor_tmp=$nor_dst$STAGE
  shift
  nor_dev=
  for d in "$@"; do
    if [ -r "$R$d" ] && [ ! -d "$R$d" ]; then nor_dev=$R$d; break; fi
  done
  [ -n "$nor_dev" ] || { log "missing  NOR at $*"; miss nor; return 1; }
  [ -f "$nor_dst" ] && return 0
  out_ok "$nor_tmp" || return 1
  mkdir -p "$RAW/nor"
  if cat "$nor_dev" > "$nor_tmp" 2>>"$LOG" && keep "$nor_tmp" "$nor_dst"; then
    log "dumped   ${nor_dev#$R} -> ${nor_dst#$OUT/}"
  else
    log "FAILED   ${nor_dev#$R}"
    miss nor
  fi
}

# step NAME TEXT: true when step NAME still has to run in this run dir; step_done marks it finished
# and keeps what it could not get (miss WHAT) for the DONE line. A newer attempt (card reinserted
# while this process still ran) takes over: this one stops before its next step.
step() {
  step_name=$1
  step_miss=
  if [ -d "$OUT/steps/try$((A + 1))" ]; then
    log "stop     attempt $A: attempt $((A + 1)) started"
    bye 0
  fi
  if [ -f "$OUT/steps/$1" ]; then
    log "skip     step $1 (finished in an earlier attempt)"
    MISSING="$MISSING `cat "$OUT/steps/$1"`"
    return 1
  fi
  shift
  stamp "$*"
  return 0
}
# MISSING: what this attempt's steps could not get, plus what the skipped steps recorded earlier.
MISSING=
miss() { step_miss="$step_miss $1"; MISSING="$MISSING $1"; }
step_done() {
  step_file=$OUT/steps/$step_name
  step_tmp=$step_file$STAGE
  out_ok "$step_tmp" || return 1
  if echo "$step_miss" > "$step_tmp" && keep "$step_tmp" "$step_file"; then
    return 0
  fi
  log "FAILED   step mark $step_name"
  MISSING="$MISSING step-mark"
}

# ---- 0. who and where (every attempt) -----------------------------------------------------------
stamp "MHS2 read-only audit, $OUT (entry $ENTRY, attempt $A)"
log "expected train: MHS2_US_AU_P2037 / MU 0185"
NOTOOLS=
for t in ls cp mv cat mkdir date find sqlite3 on mount df pidin ifconfig uname; do
  have "$t" || NOTOOLS="$NOTOOLS $t"
done
# Copies go to NAME.partA and are renamed when complete; without mv they go straight to NAME.
if have mv; then STAGE=.part$A; else STAGE=; log "no mv: copies are not staged (a cut-off copy keeps its name)"; fi
log "tools missing on this unit:${NOTOOLS:- none}"
cmd identity uname -a
cmd identity id
cmd identity date
cmd identity ls -l "$SD"
pcmd environment set
cmd sd_space df -k "$SD"

# ---- 1. train and versions ---------------------------------------------------------------------
if step 1-versions versions; then
  grab /net/mmx/mnt/app/version_info.txt versions/mmx_app_version_info.txt || miss version-info
  on_rcc apupdate_info on -f rcc "$C/apps/bin/APUpdate" -i
  on_rcc apupdatelight_info on -f rcc "$C/ffs/usr/bin/APUpdateLight" -i
  cmd version_files ls -l "$M/etc" "$C/ffs/etc" "$M/mnt/app"
  step_done
fi

# ---- 2. NOR partitions and raw dumps -----------------------------------------------------------
if step 2-nor NOR; then
  cmd mounts mount
  cmd mounts df -k
  cmd nor_devices ls -l "$M/dev" "$C/dev"
  # The wiki's old dlphi.sh reads /net/<node>/dev/fs0; its hardware page writes /net/<node>/fs/dev/fs0.
  nor mmx_fs0 /net/mmx/dev/fs0 /net/mmx/fs/dev/fs0
  nor rcc_fs0 /net/rcc/dev/fs0 /net/rcc/fs/dev/fs0
  cmd nor_devices ls -l "$M/fs/dev" "$C/fs/dev"
  step_done
fi

# ---- 3. persistence / FFS trees ----------------------------------------------------------------
if step 3-persistence persistence and FFS; then
  cmd tree_rcc_persistence ls -lR "$C/persistence"
  cmd tree_rcc_ffs ls -lR "$C/ffs"
  cmd tree_mmx_persist ls -lR "$M/mnt/persist"
  cmd tree_mmx_system ls -lR "$M/mnt/system"
  grab_tree /net/rcc/persistence rcc/persistence
  grab_tree /net/rcc/ffs/etc rcc/ffs_etc
  grab_tree /net/mmx/mnt/persist mmx/persist
  grab_tree /net/mmx/mnt/system mmx/system
  grab_tree /net/mmx/etc mmx/etc
  step_done
fi

# ---- 4. HMI tree (jars) ------------------------------------------------------------------------
if step 4-hmi-tree HMI; then
  cmd hmi_lsd ls -lR "$M/mnt/app/eso/hmi/lsd"
  cmd tree_mmx_app ls -lR "$M/mnt/app"
  if true; then
    for f in "$M"/mnt/app/eso/hmi/lsd/*.jxe "$M"/mnt/app/eso/hmi/lsd/jars/*; do
      [ -f "$f" ] && cmd hmi_crc crcline "$f"
    done
    # tehfalcon's P2037/MU0185 fingerprint files (NAR HMI); ours runs an ER HMI, so expect differences.
    for f in "$M/mnt/app/eso/lib/libairplay.so" "$M/mnt/app/eso/bin/apps/dio_manager" \
             "$M/mnt/app/eso/bin/apps/dmdt" "$M/mnt/app/armle/lib/libnvss_video.so" \
             "$M/etc/eso/production/smartphone_integrator.json" "$M/etc/eso/production/dio_manager.json" \
             "$M/etc/eso/production/displaymanager.json" "$M/mnt/app/navigation/libPresentationController.so"; do
      [ -f "$f" ] && cmd fingerprint_crc crcline "$f"
    done
  fi
  step_done
fi

# ---- 5. 5F coding / entitlement (SWaP / EL) state ----------------------------------------------
# Coding and adaptation live in RCC persistence (copied in step 3). Here: the files a region converter or
# congobg's activator (github.com/congobg/MHS2_NAR_NAV) touches.
if step 5-swap SWaP / EL / converter traces; then
  cmd swap_state ls -l "$C/ffs/extbin/apps/bin/SWaP" "$C/apps/lib/libMetainfoParser.so" \
    "$C/ffs/usr/bin/InstallationManager" "$C/ffs/usr/bin/APUpdateLight" "$C/ffs/sbin/start_dlphi_script"
  cmd swap_state ls -lR "$C/persistence/SWaP" "$C/ffs/audimib" "$C/persistence/audimib"
  cmd swap_state cat "$C/ffs/etc/envsettings"
  [ -f "$C/ffs/etc/envsettings.bak" ] && cmd swap_state cat "$C/ffs/etc/envsettings.bak"
  cmd swap_state ls -l "$M/etc/boot"
  if true; then
    for f in "$C/ffs/extbin/apps/bin/SWaP" "$C/apps/lib/libMetainfoParser.so" \
             "$C/ffs/usr/bin/InstallationManager" "$C/ffs/audimib/SWaP" "$C/persistence/audimib/SWaP" \
             "$C/ffs/audimib/libMetainfoParser.so" "$C/persistence/audimib/libMetainfoParser.so"; do
      [ -f "$f" ] && cmd swap_crc crcline "$f"
    done
  fi
  grab /net/rcc/ffs/extbin/apps/bin/SWaP swap/SWaP
  grab /net/rcc/apps/lib/libMetainfoParser.so swap/libMetainfoParser.so
  grab /net/rcc/ffs/usr/bin/InstallationManager swap/InstallationManager
  grab /net/rcc/ffs/usr/bin/APUpdateLight swap/APUpdateLight
  grab /net/rcc/ffs/sbin/start_dlphi_script swap/start_dlphi_script
  grab /net/rcc/ffs/ifs/delphibin.ifs swap/delphibin.ifs
  grab /net/mmx/etc/boot/startup.sh swap/startup.sh
  grab /net/mmx/etc/boot/startup.sh.swap swap/startup.sh.swap
  grab_tree /net/rcc/ffs/audimib swap/ffs_audimib
  grab_tree /net/rcc/persistence/audimib swap/persistence_audimib
  step_done
fi

# ---- 6. sqlite: copy the DBs to the card, query only the copies --------------------------------
if step 6-sqlite sqlite; then
  for d in ramdisk persistence; do
    for db in vip_sys_db.sql pers_db.sql; do
      for sfx in "" -journal -wal -shm; do
        [ -f "$C/$d/$db$sfx" ] && grab "/net/rcc/$d/$db$sfx" "db/$d/$db$sfx"
      done
    done
  done
  # Queries run on a second copy (raw/private/dbq/): sqlite3 may roll back a journal it finds, and the
  # copy in raw/db/ must stay as the unit had it.
  if have sqlite3; then
    for d in ramdisk persistence; do
      for db in vip_sys_db.sql pers_db.sql; do
        for sfx in "" -journal -wal -shm; do
          [ -f "$C/$d/$db$sfx" ] && grab "/net/rcc/$d/$db$sfx" "private/dbq/$d/$db$sfx"
        done
      done
      v=$RAW/private/dbq/$d/vip_sys_db.sql
      p=$RAW/private/dbq/$d/pers_db.sql
      if [ -f "$v" ]; then
        pcmd "sqlite_$d" sqlite3 "$v" ".tables"
        pcmd "sqlite_$d" sqlite3 "$v" "select obj_id, obj_data from vipDB where obj_id in (100,121,138,156)"
        pcmd "sqlite_${d}_vipDB" sqlite3 "$v" "select * from vipDB"
      fi
      if [ -f "$p" ]; then
        pcmd "sqlite_$d" sqlite3 "$p" ".tables"
        pcmd "sqlite_$d" sqlite3 "$p" "select app_id, obj_id, obj_data from sysDB where app_id=31 and obj_id=4"
        pcmd "sqlite_${d}_sysDB" sqlite3 "$p" "select * from sysDB"
      fi
    done
  else
    log "no sqlite3 on the unit: the DB copies in raw/db/ are read on the computer"
    miss sqlite-queries
  fi
  step_done
fi

# ---- 7. network / USB (which USB-Ethernet driver the telnet session needs) ---------------------
if step 7-network network; then
  pcmd network ifconfig -a
  cmd processes pidin ar
  # Which USB-Ethernet chips the unit has drivers for (devn-/devnp-*.so: asix = DUB-E100 B1/C1,
  # mcs7830 = MosChip) and whether a WLAN interface exists; usblauncher/inetd config is in the etc copies.
  cmd usb_net_drivers ls -l "$M/proc/boot" "$C/proc/boot" "$M/lib/dll" "$C/lib/dll" "$M/mnt/app/armle/lib/dll"
  cmd usb_net_drivers ls -l "$M/dev/io-net" "$C/dev/io-net"
  step_done
fi

# ---- 8. logs and crash traces (listing; small text logs copied) --------------------------------
if step 8-logs logs; then
  cmd tree_ota ls -lR "$M/mnt/ota"
  cmd tree_coredumps ls -l "$C/persistence/coredumps"
  grab_tree /net/mmx/mnt/ota/system/logs mmx/ota_logs
  step_done
fi

# ---- 9. HMI Java code (last: the biggest copy, so a full card can't cost the steps above) -------
# Copied, not only listed: add-ons that patch the HMI are built against these exact classes, and
# greenrows build --lsd takes lsd.sh from here. lsd/ = lsd.sh, jars/, any lsd.jxe; then every other Java archive under
# /mnt/app/eso (the J9 class library), and any lsd/ archive that cp -R could not copy.
if step 9-hmi-code HMI code; then
  grab_tree /net/mmx/mnt/app/eso/hmi/lsd hmi/lsd
  if have find; then
    cmd hmi_java_files_try$A find "$M/mnt/app/eso" -type f -name "*.jar" -o -type f -name "*.jxe" -o -type f -name "*.zip"
    while read -r f; do
      case "$f" in
        "$M"/mnt/app/eso/hmi/lsd/*)
          grab "${f#$R}" "hmi/lsd/${f#$M/mnt/app/eso/hmi/lsd/}" ;;
        "$M"/mnt/app/eso/*) grab "${f#$R}" "hmi/eso/${f#$M/mnt/app/eso/}" ;;
      esac
    done < "$TXT/hmi_java_files_try$A.txt"
  else
    miss hmi-java-libs
  fi
  step_done
fi

# ---- 10. a listing of everything on the card (the MMX has no cksum), then RESULT -----------------
step 10-manifest manifest || true
cmd raw_listing ls -lR "$RAW"
MISSING=`echo $MISSING`
MISSING=${MISSING:+ $MISSING}
stamp "finished"
if [ -n "$MISSING" ]; then
  result_line="MHS2_AUDIT run$N finished, degraded, missing:$MISSING (tools missing:${NOTOOLS:- none})"
else
  result_line="MHS2_AUDIT run$N finished, complete"
fi
result_tmp=$OUT/RESULT$STAGE
echo "$result_line" > "$result_tmp" && keep "$result_tmp" "$OUT/RESULT" || log "FAILED   RESULT"
step_name=finished
step_miss=
step_done
log "status: $result_line"
sync
bye 0
