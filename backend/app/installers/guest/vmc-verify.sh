#!/bin/sh
# One-shot check run inside the installed system; the result is published through VMware GuestInfo.
PATH=/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin
. /etc/vmc/expected

IFACE=""
for attempt in $(seq 1 30); do
    IFACE=$(ip -4 route show default | awk '{for(i=1;i<NF;i++) if($i=="dev"){print $(i+1); exit}}')
    [ -n "$IFACE" ] && break
    sleep 2
done

listening() { ss -ltn | awk '{print $4}' | grep -qE "[:.]$1\$"; }
check() {
    case "$1" in
        ssh) listening 22 ;;
        nginx) systemctl is-active --quiet nginx && curl -fsS -o /dev/null http://127.0.0.1/ ;;
        apache) systemctl is-active --quiet apache2 && curl -fsS -o /dev/null http://127.0.0.1/ ;;
        postgresql) pg_isready -q ;;
    esac
}

json_list() { awk 'NF {printf "%s\"%s\"", sep, $1; sep=","}'; }
SERVICE_JSON=""
for service in $SERVICES; do
    status=fail
    for attempt in $(seq 1 24); do
        if check "$service"; then status=ok; break; fi
        sleep 5
    done
    SERVICE_JSON="$SERVICE_JSON${SERVICE_JSON:+,}\"$service\":\"$status\""
done

MAC=$(cat "/sys/class/net/$IFACE/address" 2>/dev/null)
IPV4=$(ip -4 -o addr show dev "$IFACE" scope global 2>/dev/null | awk '{split($4,a,"/"); print a[1]}' | json_list)
GATEWAY=$(ip -4 route show default | awk '{for(i=1;i<NF;i++) if($i=="via"){print $(i+1); exit}}')
RESOLV=/etc/resolv.conf
[ -f /run/systemd/resolve/resolv.conf ] && RESOLV=/run/systemd/resolve/resolv.conf
DNS=$(awk '$1=="nameserver" {print $2}' "$RESOLV" | json_list)

REPORT=$(printf '{"nonce":"%s","hostname":"%s","mac":"%s","ipv4":[%s],"gateway":"%s","dns":[%s],"services":{%s}}' \
    "$NONCE" "$(hostname -s)" "$MAC" "$IPV4" "$GATEWAY" "$DNS" "$SERVICE_JSON" | base64 -w0)

for attempt in $(seq 1 30); do
    if vmware-rpctool "info-set guestinfo.vmcreator.result $REPORT"; then
        touch /var/lib/vmc-verified
        exit 0
    fi
    sleep 5
done
exit 1
