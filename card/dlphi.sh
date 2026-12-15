#!/bin/sh
# The greenrows card's entry. The RCC's card runner (start_dlphi_script) runs /net/mmx/fs/sda0/dlphi.sh (SD1)
# and /net/mmx/fs/sdb0/dlphi.sh (SD2) once per insertion, on the RCC. This:
#   1. GREENROWS/uninstall-<module> on the card: uninstalls that add-on without the HMI (rescue.sh)
#   2. installs or upgrades the greenrows on the MMX when its VERSION is missing or lower than the card's
#      (VERSION = the card's build time); the same VERSION: install.sh puts back the page or boot line if a
#      software update took them,
#      unless GREENROWS/NO_INSTALL is on the card (written by "uninstall greenrows")
#   3. tells greenrows a card came in (it makes our cards writable; switches with a card hook react)
# Everything runs on the MMX (on -f mmx) with MMX paths (/fs/sdX0, /mnt/app). Docs: docs/install.md.
# GREENROWS_ROOT / GREENROWS_SH are for the offline tests only.
case "$0" in
  */*) D=${0%/*} ;;
  *) D=`pwd` ;;
esac
R=${GREENROWS_ROOT:-}
[ -n "$R" ] && PATH=$R/fakebin:$PATH
SH=${GREENROWS_SH:-/bin/sh}
case "$D" in
  "$R"/net/mmx/fs/sd[ab]0|"$R"/fs/sd[ab]0) ;;
  *) exit 1 ;;
esac
CARD=$R/fs/${D##*/}
UNIT=$R/net/mmx/mnt/app/greenrows
MMXSB=$R/mnt/app/greenrows
for _m in "$D"/GREENROWS/uninstall-*; do
  case "$_m" in *.done) continue ;; esac
  [ -f "$_m" ] && on -f mmx $SH "$CARD/GREENROWS/rescue.sh" "${_m##*/uninstall-}"
done
if [ ! -f "$D/GREENROWS/NO_INSTALL" ] && [ -f "$D/GREENROWS/VERSION" ]; then
  CV=
  read -r CV < "$D/GREENROWS/VERSION"
  UV=0
  [ -f "$UNIT/VERSION" ] && read -r UV < "$UNIT/VERSION"
  case "$UV" in ""|*[!0-9]*) UV=0 ;; esac
  # a higher VERSION (the build time) upgrades, the same one repairs, a lower one never runs: two cards in never
  # swap back and forth
  case "$CV:$UV" in
    *[!0-9:]*|:*) ;;
    *) [ "$UV" -le "$CV" ] && on -f mmx $SH "$CARD/GREENROWS/install.sh" ;;
  esac
fi
[ -f "$UNIT/greenrows.sh" ] && on -f mmx $SH "$MMXSB/greenrows.sh" card "$CARD"
exit 0
