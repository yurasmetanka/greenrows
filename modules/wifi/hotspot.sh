#!/bin/sh
# Wi-Fi hotspot profile helpers, sourced after lib.sh (wifi's check and run; the wireless-AA module may share them).
# connectionmanager keeps the whole hotspot profile as one text value, persistence partition 0x3F57B91D key 2:
#   { "Role": 1, "WLANAP": { ... "Channel": 11, ... "Key0": "<passphrase>", ... "SSID": "Audi_MMI_1234",
#     "SSIDBroadcast": false }, "WLANActive": true, "WLANClient": [ ] }
# (keys 3 = default channel, 4 = tx power dBm, ints). It reads key 2 only once, at its start, and saves its own copy
# back over it on HMI Wi-Fi actions, AP on/off and channel changes (a key 3 write too): so only key 2 is ever
# written, only Key0 / SSIDBroadcast / Channel in it change, and the MMI is restarted right after.
# Partition 0x1B800E1 (connectionmanager's published copy, reset/AP triggers) is never touched.
PC=$APP/eso/bin/apps/pc
HS_NS=0x3F57B91D
IPL_CONFIG_DIR=/etc/eso/production
export IPL_CONFIG_DIR
Q='"'
NL='
'
# CR: the one carriage return a Windows-edited file may carry (gawk prints it; it is ASCII)
CR=`echo | $AWK '{ print "\r" }'`

# hs_pc ARGS...: pc as the stock GEM scripts run it (from /eso/bin, their environment); stdout and stderr
hs_pc() { ( cd "$APP/eso/bin" 2>/dev/null; "$PC" "$@" ) 2>&1; }

# hs_one TEXT PATTERN: PATTERN occurs exactly once in TEXT
hs_one() {
    case "$1" in *"$2"*) ;; *) return 1 ;; esac
    _h1=${1#*"$2"}
    case "$_h1" in *"$2"*) return 1 ;; esac
    return 0
}

# hs_str TEXT NAME: the text of "NAME": "..." in TEXT
hs_str() {
    _hp="$Q$2$Q: $Q"
    _h1=${1#*"$_hp"}
    echo "${_h1%%"$Q"*}"
}

# hs_check TEXT: TEXT is a hotspot profile we can edit; sets HS_SSID HS_KEY HS_BC HS_CH, or HS_WHY and returns 1
hs_check() {
    HS_WHY=
    case "$1" in
        "{"*"}") ;;
        *) _h2=${1%%"$NL"*}; HS_WHY="pc printed ${_h2:-nothing}"; return 1 ;;
    esac
    # echo (pdksh's and dash's) would turn a backslash sequence into another byte: such a text is never edited
    case "$1" in *\\*) HS_WHY="it holds a backslash"; return 1 ;; esac
    # the four fields once each, all inside the one "WLANAP" object (which holds no nested object)
    hs_one "$1" "$Q""WLANAP$Q: {" || { HS_WHY="not one \"WLANAP\" object in it"; return 1; }
    _hp="$Q""WLANAP$Q: {"
    _h3=${1#*"$_hp"}
    _h3=${_h3%%"}"*}
    for _h2 in "SSID$Q: $Q" "Key0$Q: $Q" "SSIDBroadcast$Q: " "Channel$Q: "; do
        _hp="$Q$_h2"
        _hn=${_h2%%"$Q"*}
        hs_one "$1" "$_hp" || { HS_WHY="not one $_hn in it"; return 1; }
        case "$_h3" in *"$_hp"*) ;; *) HS_WHY="$_hn is not in WLANAP"; return 1 ;; esac
    done
    HS_SSID=`hs_str "$1" SSID`
    HS_KEY=`hs_str "$1" Key0`
    # visible and channel are kept as the unit wrote them (live 2026-12-15: SSIDBroadcast is not a bare
    # true/false on this unit); only true/false and plain numbers are ever changed (run checks that)
    HS_BC=`hs_tok "$1" SSIDBroadcast`
    HS_CH=`hs_tok "$1" Channel`
    [ -n "$HS_BC" ] || { HS_WHY="SSIDBroadcast has no value"; return 1; }
    [ -n "$HS_CH" ] || { HS_WHY="Channel has no value"; return 1; }
    return 0
}

# hs_read: key 2 into HS (as pc printed it, trailing newlines dropped) and hs_check it
hs_read() {
    HS=`hs_pc s:$HS_NS:2`
    hs_check "$HS"
}

# hs_tok TEXT NAME: NAME's value as written: "..." (quotes kept, empty when not closed) or a bare word up to
# a comma, space, } or line end
hs_tok() {
    _hp="$Q$2$Q: "
    _h1=${1#*"$_hp"}
    case "$_h1" in
        "$Q"*)
            _h1=${_h1#"$Q"}
            case "$_h1" in *"$Q"*) _h1=${_h1%%"$Q"*}; echo "$Q$_h1$Q" ;; esac ;;
        *)
            _h1=${_h1%%"$NL"*}
            _h1=${_h1%%,*}
            _h1=${_h1%% *}
            _h1=${_h1%%"}"*}
            [ -n "$CR" ] && _h1=${_h1%%"$CR"*}
            echo "$_h1" ;;
    esac
}

# hs_words BC: hidden / visible (true / false), else the unit's own value
hs_words() {
    case "$1" in true) echo visible ;; false) echo hidden ;; *) echo "visible=$1" ;; esac
}
# hs_summary: "SSID, hidden, channel N, password P" of the last hs_check
hs_summary() {
    _h7=
    [ "$HS_CH" -gt 14 ] 2>/dev/null && _h7=" (5 GHz, untested)"
    echo "$HS_SSID, `hs_words "$HS_BC"`, channel $HS_CH$_h7, password $HS_KEY"
}

# hs_set TEXT NAME VALUE str|word: TEXT with NAME's value replaced (NAME occurs once: hs_check)
hs_set() {
    if [ "$4" = str ]; then _h3="$Q$2$Q: $Q"; else _h3="$Q$2$Q: "; fi
    _h4=${1%%"$_h3"*}
    _h5=${1#*"$_h3"}
    if [ "$4" = str ]; then
        _h5=${_h5#*"$Q"}
        echo "$_h4$_h3$3$Q$_h5"
    else
        _h6=`hs_tok "$1" "$2"`
        echo "$_h4$_h3$3${_h5#"$_h6"}"
    fi
}

# hs_valid_key KEY: the HMI's own passphrase rule (8..63 of A-Z a-z 0-9 # * + _ -); else the reason, return 1.
# Anything else makes connectionmanager derive an all-zero PSK: nobody could join.
hs_valid_key() {
    case "$1" in *[!A-Za-z0-9#*+_-]*) echo "password may only hold A-Z a-z 0-9 # * + _ -"; return 1 ;; esac
    [ ${#1} -ge 8 ] && [ ${#1} -le 63 ] && return 0
    echo "password must be 8..63 characters (it has ${#1})"
    return 1
}
