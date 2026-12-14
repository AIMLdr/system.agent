#!/usr/bin/env bash
# systemagent.sh: the small shell version of system.agent. It watches and mails; its one repair is restarting a service.
# The Python version does more: see ../README.md
#
#   systemagent.sh --once              check once and exit: 0 fine, 1 something is wrong
#   systemagent.sh                     keep watching
#   systemagent.sh --config FILE       settings as KEY=value lines; by default /opt/aion/config/system_agent.conf
set -uo pipefail

readonly VERSION="0.0.3"

# --- Settings: only these names may be set in the file ---
declare -A CONF=(
    [MONITOR_INTERVAL]=60            [LOG_FILE]=""                  [ALERT_COOLDOWN]=3600
    [CPU_ALERT_THRESHOLD]=90         [MEM_ALERT_THRESHOLD]=90       [DISK_ALERT_THRESHOLD]=85
    [DISK_FILESYSTEM]="/"
    [NETWORK_CHECK_ENABLED]=true     [NETWORK_CHECK_HOST]="1.1.1.1"
    [SERVICE_NAME_TO_CHECK]=""       # for example ollama.service; empty: not checked
    [PORT_TO_CHECK]=""               # for example 11434; empty: not checked
    [PORT_EXPECTED_LISTEN_IP]="127.0.0.1"
    [EMAIL_ALERTS_ENABLED]=false     [EMAIL_RECIPIENT]=""
    [SELF_HEAL_ENABLED]=false        # restart SERVICE_NAME_TO_CHECK when it is not running
)
declare -A LAST_ALERT=()
CONFIG_FILE="/opt/aion/config/system_agent.conf"
ONCE=false
PROBLEMS=0

log() {
    local line
    line="$(date --iso-8601=seconds) $1 $2"
    echo "$line" >&2
    [[ -z "${CONF[LOG_FILE]}" ]] || echo "$line" >> "${CONF[LOG_FILE]}" 2>/dev/null || true
}

trim() { local s="$1"; s="${s#"${s%%[![:space:]]*}"}"; printf '%s' "${s%"${s##*[![:space:]]}"}"; }

load_config() {
    [[ -r "$CONFIG_FILE" ]] || { log INFO "no settings at $CONFIG_FILE: using the defaults"; return; }
    local key value
    while IFS='=' read -r key value || [[ -n "$key" ]]; do
        key=$(trim "$key"); value=$(trim "$value")
        [[ -z "$key" || "$key" == '#'* || "$key" == ';'* ]] && continue
        value="${value#\"}"; value="${value%\"}"
        if [[ ! "$key" =~ ^[A-Z_]+$ || -z "${CONF[$key]+known}" ]]; then
            log WARNING "unknown setting '$key', ignored"
        elif [[ "${CONF[$key]}" =~ ^[0-9]+$ && ! "$value" =~ ^[0-9]{1,6}$ ]]; then
            log WARNING "$key should be a whole number; using ${CONF[$key]}"
        else
            CONF[$key]="$value"
        fi
    done < "$CONFIG_FILE"
    (( 10#${CONF[MONITOR_INTERVAL]} >= 10 )) || CONF[MONITOR_INTERVAL]=10
}

# problem KEY TEXT: log it, and mail it at most once per cooldown
problem() {
    local now
    now=$(date +%s)
    PROBLEMS=$((PROBLEMS + 1))
    log WARNING "$2"
    [[ "${CONF[EMAIL_ALERTS_ENABLED]}" == "true" && -n "${CONF[EMAIL_RECIPIENT]}" ]] || return 0
    (( now - ${LAST_ALERT[$1]:-0} >= 10#${CONF[ALERT_COOLDOWN]} )) || return 0
    if echo "$2" | mail -s "[system.agent] $(hostname): $1" -- "${CONF[EMAIL_RECIPIENT]}"; then
        LAST_ALERT[$1]=$now
    else
        log ERROR "the alert could not be sent: is 'mail' installed?"
    fi
}

check_cpu() {
    local a b use
    cpu_ticks() { awk '/^cpu /{print $2+$3+$4+$7+$8+$9, $2+$3+$4+$5+$6+$7+$8+$9}' /proc/stat; }
    a=$(cpu_ticks); sleep 1; b=$(cpu_ticks)
    use=$(awk -v a="$a" -v b="$b" 'BEGIN{split(a,x," ");split(b,y," ");d=y[2]-x[2];printf("%d", (d > 0) ? 100*(y[1]-x[1])/d : 0)}')
    log INFO "processor $use%"
    (( use <= 10#${CONF[CPU_ALERT_THRESHOLD]} )) || problem cpu "processor at $use%, above ${CONF[CPU_ALERT_THRESHOLD]}%"
}

check_memory() {
    local use
    use=$(awk '/^MemTotal/{t=$2}/^MemAvailable/{a=$2}END{printf "%d", 100*(t-a)/t}' /proc/meminfo)
    log INFO "memory $use%"
    (( use <= 10#${CONF[MEM_ALERT_THRESHOLD]} )) || problem memory "memory at $use%, above ${CONF[MEM_ALERT_THRESHOLD]}%"
}

check_disk() {
    local use
    use=$(df -P -- "${CONF[DISK_FILESYSTEM]}" 2>/dev/null | awk 'NR==2{sub("%","",$5);print $5}')
    [[ "$use" =~ ^[0-9]+$ ]] || { problem disk "disk ${CONF[DISK_FILESYSTEM]} could not be read"; return; }
    log INFO "disk ${CONF[DISK_FILESYSTEM]} $use%"
    (( use <= 10#${CONF[DISK_ALERT_THRESHOLD]} )) || problem disk "disk ${CONF[DISK_FILESYSTEM]} at $use%, above ${CONF[DISK_ALERT_THRESHOLD]}%"
}

check_network() {
    [[ "${CONF[NETWORK_CHECK_ENABLED]}" == "true" ]] || return 0
    ping -c 1 -W 5 -- "${CONF[NETWORK_CHECK_HOST]}" > /dev/null 2>&1 || problem network "no answer from ${CONF[NETWORK_CHECK_HOST]}"
}

check_service() {
    local name="${CONF[SERVICE_NAME_TO_CHECK]}"
    [[ -n "$name" ]] || return 0
    systemctl is-active --quiet -- "$name" && { log INFO "$name is running"; return 0; }
    problem service "$name is not running"
    [[ "${CONF[SELF_HEAL_ENABLED]}" == "true" ]] || return 0
    if sudo -n systemctl restart -- "$name"; then log WARNING "restarted $name"; else log ERROR "could not restart $name: see docs/SAFETY.md for the sudo rule"; fi
}

check_port() {
    local port="${CONF[PORT_TO_CHECK]}" want="${CONF[PORT_EXPECTED_LISTEN_IP]}" where
    [[ "$port" =~ ^[0-9]+$ ]] || return 0
    where=$(ss -Htln "sport = :$port" 2>/dev/null | awk '{sub(/:[0-9]+$/,"",$4);gsub(/[][]/,"",$4);print $4}' | sort -u | paste -sd' ')
    if [[ -z "$where" ]]; then
        problem port "nothing is listening on port $port"
    elif [[ "$want" != "any" && "$where" != "$want" ]]; then
        problem port "port $port is open on $where, expected only $want"
    else
        log INFO "port $port is open on $where"
    fi
}

while (( $# )); do
    case "$1" in
        --once) ONCE=true ;;
        --config) CONFIG_FILE="${2:?--config needs a file}"; shift ;;
        --version) echo "systemagent.sh $VERSION"; exit 0 ;;
        -h|--help) sed -n '2,8s/^# \{0,1\}//p' "$0"; exit 0 ;;
        *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
    shift
done

load_config
trap 'log INFO "stopped"; exit 0' TERM INT HUP
log INFO "systemagent.sh $VERSION as $(id -un)"
while true; do
    PROBLEMS=0
    check_cpu; check_memory; check_disk; check_network; check_service; check_port
    if $ONCE; then (( PROBLEMS == 0 )); exit; fi
    sleep "$((10#${CONF[MONITOR_INTERVAL]}))" & wait $!
done
