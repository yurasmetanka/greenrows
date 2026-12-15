#!/bin/sh
# greenrows: the one entry point on the MMX (/mnt/app/greenrows/greenrows.sh). Docs: docs/modules.md.
#   greenrows.sh <switch> off|on|once     save the state (on = every boot; once = on till the next MMI restart,
#                                            a flag in /tmp, never saved) and apply it now
#   greenrows.sh <add-on> install|uninstall
#   greenrows.sh <action> run|<verb>     an action module's row (module.conf verbs=, default run)
#   greenrows.sh status                   one line per module, the boot report, the version
#   greenrows.sh boot                     from the lsd.sh line: applies every switch saved "on"; returns at
#                                            once, never prints, always exits 0
#   greenrows.sh card <mount>             a card came in (the card's dlphi.sh, via on -f mmx)
#   greenrows.sh uninstall                everything off, our lsd.sh line out, our files gone
# The green-menu page (GreenRows.esd) calls it with GEM's script key 0x0102 (path + parameters).
# Modules: modules/<name>/module.conf (name, kind = switch | addon | action, label, order) and their scripts:
# apply/check (switch), install/uninstall/check (addon), run/check (action: run gets the row's verb). Their
# last stdout line is the result shown on the console.

. "${0%/*}/lib.sh"
ME=$GR/greenrows.sh
LSD=$APP/eso/hmi/lsd/lsd.sh
ESD=$APP/eso/hmi/engdefs/GreenRows.esd
# the boot line (greenrows/lsd.py CORE_LINE; tests/test_install.py keeps them equal)
LSD_LINE='[ "$RUN_MODE" != swdl ] && [ -x /mnt/app/greenrows/greenrows.sh ] && /mnt/app/greenrows/greenrows.sh boot </dev/null >/dev/null 2>&1 &'

usage() {
    say "usage: greenrows.sh <module> off|on|once|install|uninstall|run, status, boot, card <mount>, uninstall"
    exit 2
}

# last_line CMD...: run CMD, print only its last non-empty output line (the module's result); rc = CMD's rc
last_line() {
    _ll_out=`"$@" 2>&1`
    _ll_rc=$?
    _ll=
    while read -r _l; do [ -n "$_l" ] && _ll=$_l; done <<EOF
$_ll_out
EOF
    echo "$_ll"
    return $_ll_rc
}

# mod_ok NAME: an installed module (a plain name, never a path)
mod_ok() {
    case "$1" in ""|*[!a-z0-9_]*) return 1 ;; esac
    [ -f "$GR/modules/$1/module.conf" ]
}
modules() {
    for _d in "$GR"/modules/*/module.conf; do
        [ -f "$_d" ] || continue
        _d=${_d%/module.conf}
        echo "${_d##*/}"
    done
}
# mscript MOD SCRIPT ARGS...: run a module script with the module shell
mscript() {
    _ms_m=$1
    _ms_s=$2
    shift 2
    [ -f "$GR/modules/$_ms_m/$_ms_s" ] || { echo "no $_ms_s in module $_ms_m"; return 3; }
    $SH "$GR/modules/$_ms_m/$_ms_s" "$@"
}

hook_installed() {
    [ -f "$LSD" ] || return 1
    while read -r _l; do [ "$_l" = "$LSD_LINE" ] && return 0; done < "$LSD"
    return 1
}

set_switch() {
    _m=$1
    _st=$2
    _label=`mod_label "$_m"`
    case "$_st" in
        on)   _saved=`conf_set "$_m" on` || { say "$_label: $_saved (nothing changed)"; exit 1; }
              once_set "$_m" 0 ;;
        once) _saved=`conf_set "$_m" off` || { say "$_label: $_saved (nothing changed)"; exit 1; }
              once_set "$_m" 1 ;;
        off)  _saved=`conf_set "$_m" off` || { say "$_label: $_saved (nothing changed)"; exit 1; }
              once_set "$_m" 0 ;;
    esac
    _res=`last_line mscript "$_m" apply "$_st"`
    _rc=$?
    say "$_label: `state_words "$_st"` - $_res"
    [ $_rc -eq 0 ] || exit 1
    exit 0
}

status() {
    _hook="not installed (settings are not applied at boot)"
    hook_installed && _hook=installed
    _v=?
    [ -f "$GR/VERSION" ] && read -r _v < "$GR/VERSION"
    echo "greenrows $_v, boot hook: $_hook"
    for _m in `modules`; do
        _label=`mod_label "$_m"`
        _chk=`last_line mscript "$_m" check`
        case "`mod_kind "$_m"`" in
            switch) _st=`state_of "$_m"`; echo "$_label: `state_words "$_st"` - $_chk" ;;
            *) echo "$_label: $_chk" ;;
        esac
    done
    if [ -f "${T}boot" ]; then
        read -r _b < "${T}boot"
        echo "boot: $_b"
    else
        echo "boot: no boot run since the last restart"
    fi
}

# card MOUNT: one of our cards came in (or is in at boot): make it writable, then let each switch react
card() {
    _c=$1
    case "$_c" in "$R"/fs/sd[ab]0) ;; *) say "card: not a card mount: $_c"; exit 2 ;; esac
    [ -d "$_c" ] || { say "card: $_c is not mounted"; exit 1; }
    our_card "$_c" || { note "card $_c: not ours (no GREENROWS/)"; exit 0; }
    card_rw "$_c" || note "card $_c: mount -uw failed"
    for _m in `modules`; do
        [ "`mod_kind "$_m"`" = switch ] || continue
        _st=`state_of "$_m"`
        [ "$_st" = off ] && continue
        [ -f "$GR/modules/$_m/card" ] || continue
        note "card $_c: $_m `last_line mscript "$_m" card "$_st" "$_c"`"
    done
    exit 0
}

boot_run() {
    echo "running" > "${T}boot"
    _n=0
    for _m in `modules`; do
        [ "`mod_kind "$_m"`" = switch ] && [ "`conf_get "$_m"`" = on ] || continue
        _n=$((_n + 1))
        ( GR_BOOT=1; export GR_BOOT; last_line mscript "$_m" apply on > "${T}boot.$_m"; echo "rc=$?" >> "${T}boot.$_m" ) &
    done
    for _c in "$R/fs/sdb0" "$R/fs/sda0"; do
        our_card "$_c" && card_rw "$_c"
    done
    wait
    _errs=
    for _m in `modules`; do
        [ -f "${T}boot.$_m" ] || continue
        _res=
        _rc=
        while read -r _l; do
            case "$_l" in rc=*) _rc=${_l#rc=} ;; *) _res=$_l ;; esac
        done < "${T}boot.$_m"
        rm -f "${T}boot.$_m"
        [ "$_rc" = 0 ] || _errs="$_errs; $_m: $_res"
    done
    _errs=${_errs#; }
    echo "$_n applied, errors: ${_errs:-none}" > "${T}boot"
    note "boot: $_n applied, errors: ${_errs:-none}"
}

uninstall() {
    # add-ons still installed: their only on-unit uninstall is here (pkg/), so they go first
    _still=
    for _m in `modules`; do
        [ "`mod_kind "$_m"`" = addon ] || continue
        case "`last_line mscript "$_m" check`" in
            installed*) _still="${_still:+$_still, }`mod_label "$_m"`" ;;
        esac
    done
    if [ -n "$_still" ]; then
        say "uninstall greenrows: refused: uninstall these first, they can only be removed from here: $_still (nothing changed)"
        exit 1
    fi
    say "greenrows: uninstall"
    _bad=
    for _m in `modules`; do
        [ "`mod_kind "$_m"`" = switch ] || continue
        once_set "$_m" 0
        _res=`last_line mscript "$_m" apply off` || _bad="${_bad:+$_bad, }`mod_label "$_m"`"
        say "`mod_label "$_m"`: $_res"
    done
    if [ -n "$_bad" ]; then   # their scripts stay: off again (or a restart) first, then uninstall
        say "FAILED: not switched off: $_bad: greenrows stays installed (restart the MMI, then uninstall)"
        exit 1
    fi
    [ -f "$GR/uninstall-lsd.sh" ] && { $SH "$GR/uninstall-lsd.sh" || { say "FAILED: lsd.sh: greenrows stays installed"; exit 1; }; }
    for _c in "$R/fs/sdb0" "$R/fs/sda0"; do
        our_card "$_c" || continue
        if card_rw "$_c" && mkdir -p "$_c/GREENROWS" 2>/dev/null && : > "$_c/GREENROWS/NO_INSTALL"; then
            say "card `u "$_c"`: GREENROWS/NO_INSTALL written (the card will not install it again)"
        else
            say "card `u "$_c"`: could not write GREENROWS/NO_INSTALL: pull it, or it installs greenrows again at its next insert"
        fi
    done
    app_rw || { say "FAILED: $GR_WHY"; exit 1; }
    rm -f "$ESD"
    rm -rf "$GR"
    sync 2>/dev/null
    app_ro
    rm -f "${T}"*.once "${T}boot" 2>/dev/null
    if [ -d "$GR" ] || [ -f "$ESD" ]; then say "FAILED: some files are left in /mnt/app/greenrows"; exit 1; fi
    say "greenrows: uninstalled; the green-menu page goes at the next MMI restart"
    exit 0
}

case "$1" in
    status) [ $# -eq 1 ] || usage; status; exit 0 ;;
    boot)
        [ $# -eq 1 ] || exit 0
        ( $SH "$ME" boot-run </dev/null >/dev/null 2>&1 & ) </dev/null >/dev/null 2>&1
        exit 0 ;;
    boot-run) boot_run </dev/null >/dev/null 2>&1; exit 0 ;;
    card) [ $# -eq 2 ] || usage; card "$2" ;;
    uninstall) [ $# -eq 1 ] || usage; uninstall ;;
esac
[ $# -eq 2 ] || usage
mod_ok "$1" || { say "unknown module: $1"; exit 2; }
# an action's rows: module.conf verbs= (default run); each runs the module's run script with the verb
_verb=
if [ "`mod_kind "$1"`" = action ]; then
    for _v in `conf_val "$GR/modules/$1/module.conf" verbs || echo run`; do
        [ "$_v" = "$2" ] && _verb=$2
    done
fi
case "`mod_kind "$1"`:$2" in
    switch:off|switch:on|switch:once) set_switch "$1" "$2" ;;
    addon:install|addon:uninstall|action:$_verb)
        if [ -n "$_verb" ]; then _res=`last_line mscript "$1" run "$2"`; else _res=`last_line mscript "$1" "$2"`; fi
        _rc=$?
        say "`mod_label "$1"`: $_res"
        [ $_rc -eq 0 ] && exit 0
        exit 1 ;;
esac
say "`mod_label "$1"`: no such choice: $2"
exit 2
