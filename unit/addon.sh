#!/bin/sh
# greenrows add-on rows: addon.sh install|uninstall|check <module folder>. Runs the add-on's own install.sh /
# uninstall.sh from its package in /mnt/app/greenrows/pkg/<pkg>/, so those stay the only code that touches the
# add-on's files. module.conf names:
#   pkg=<folder under pkg/>  env=<the installer's test-variable prefix>  args=<install/uninstall options>
#   files=<path under /mnt/app/eso/hmi>=<package file> ...   (what an install puts on the unit)
# and the module's optional compat script prints why this unit is not the one the add-on was built for.
# Last output line = the console result. Install/uninstall take effect at the next MMI restart.
. "${0%/*}/lib.sh"
VERB=$1
MD=$2
MOD=${MD##*/}
MC=$MD/module.conf
PKG=`conf_val "$MC" pkg`
P=$GR/pkg/$PKG/
E=`conf_val "$MC" env`
ARGS=`conf_val "$MC" args`
FILES=`conf_val "$MC" files`
HMI=$APP/eso/hmi
PENDING=${T}$MOD.pending
OUTF=${T}$MOD.out
# offline tests only: point the add-on's own scripts at the fake unit and its tools
if [ -n "$R" ] && [ -n "$E" ]; then
    eval "${E}_ROOT=\$R; ${E}_AWK=\$AWK; ${E}_WC=\$WC; ${E}_GZIP=\$GZ; export ${E}_ROOT ${E}_AWK ${E}_WC ${E}_GZIP"
fi

# on_unit: installed (every file the same as the package's), none, or other (some file there, not this build)
on_unit() {
    _all=1
    _any=0
    for _pair in $FILES; do
        _u=$HMI/${_pair%%=*}
        if [ -f "$_u" ]; then
            _any=1
            same "$_u" "$P${_pair#*=}" || _all=0
        else
            _all=0
        fi
    done
    if [ $_all = 1 ]; then echo installed; elif [ $_any = 1 ]; then echo other; else echo none; fi
}
# compat: empty when this unit is the one the add-on was built for, else the reason
compat() {
    [ -f "$MD/compat" ] || return 0
    _why=`$SH "$MD/compat" "$P" 2>&1`
    [ $? -eq 0 ] && return 0
    echo "${_why:-compatibility check failed}"
    return 1
}
# why_refused: the installer's own reason: a line "REFUSED: x", or the line before "...: NOTHING CHANGED"
why_refused() {
    _prev=
    _why=
    while read -r _l; do
        case "$_l" in
            REFUSED:*) _why=${_l#REFUSED: } ;;
            *": NOTHING CHANGED") [ -z "$_why" ] && _why=${_prev#*: } ;;
        esac
        _prev=$_l
    done < "$OUTF"
    echo "$_why"
}
last_out() {
    _ll=
    while read -r _l; do [ -n "$_l" ] && _ll=$_l; done < "$OUTF"
    echo "$_ll"
}

[ -n "$PKG" ] && [ -f "${P}install.sh" ] && [ -f "${P}uninstall.sh" ] || {
    echo "package not in this greenrows build (pkg/$PKG)"
    [ "$VERB" = check ] && exit 0
    exit 1
}

case "$VERB" in
    check)
        _st=`on_unit`
        case "$_st" in
            installed) [ -f "$PENDING" ] && echo "installed, pending restart" || echo installed ;;
            other) echo "installed, a different build (uninstall, then install)" ;;
            none)
                if [ -f "$PENDING" ]; then echo "uninstalled, pending restart"
                else
                    _why=`compat` || { echo "not for this unit: $_why"; exit 0; }
                    echo "not installed"
                fi ;;
        esac
        exit 0 ;;
    install)
        [ "`on_unit`" = installed ] && { echo "already installed"; exit 0; }
        _why=`compat` || { echo "not for this unit: $_why (nothing changed)"; exit 1; }
        $SH "${P}install.sh" $ARGS > "$OUTF" 2>&1
        _rc=$?
        if [ $_rc -eq 0 ]; then
            if [ "`on_unit`" = installed ]; then
                : > "$PENDING"
                echo "installed - takes effect at the next MMI restart"
                exit 0
            fi
            echo "failed: the files on the unit do not match the package after the install (log: /tmp/greenrows.$MOD.out)"
            exit 1
        fi
        _why=`why_refused`
        if [ $_rc -eq 1 ] && [ -n "$_why" ]; then echo "refused: $_why (nothing changed)"; exit 1; fi
        echo "failed: `last_out` (log: /tmp/greenrows.$MOD.out)"
        exit 1 ;;
    uninstall)
        _before=`on_unit`
        $SH "${P}uninstall.sh" $ARGS > "$OUTF" 2>&1
        _rc=$?
        _after=`on_unit`
        if [ $_rc -eq 0 ] && [ "$_after" = none ]; then
            if [ "$_before" = none ]; then echo "not installed, nothing to do"; exit 0; fi
            : > "$PENDING"
            echo "uninstalled - takes effect at the next MMI restart"
            exit 0
        fi
        echo "failed: `last_out` (log: /tmp/greenrows.$MOD.out)"
        exit 1 ;;
esac
echo "addon.sh: install, uninstall or check"
exit 2
