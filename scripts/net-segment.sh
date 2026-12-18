#!/usr/bin/env bash
# GridBench — segmentos de red para los equipos Modbus TCP simulados.
#
# El contenedor corre con network_mode: host, así que cualquier IP que exista en el host
# aparece en "Comunicaciones" y se puede elegir como IP de escucha de cada equipo
# (p. ej. cada inversor en su propia IP con el puerto 502, como en planta).
#
# Uso (requiere sudo; NO es persistente tras reiniciar — ver nota al final):
#   sudo ./net-segment.sh alias  <iface> <ip/prefijo> [<ip/prefijo> ...]   # IPs extra en una NIC real (visibles en la LAN)
#   sudo ./net-segment.sh dummy  <nombre> <ip/prefijo> [<ip/prefijo> ...]  # interfaz virtual aislada (solo este equipo)
#   sudo ./net-segment.sh range  <iface|nombre> <red/prefijo> <desde> <hasta>  # p. ej. 10.50.0.0/24 10 20
#   sudo ./net-segment.sh del    <iface|nombre> <ip/prefijo> [...]
#   sudo ./net-segment.sh drop   <nombre>                                  # borra una interfaz dummy
#        ./net-segment.sh list                                             # IPv4 actuales
#
# Ejemplos:
#   sudo ./net-segment.sh dummy gridbench0 10.50.0.1/24
#   sudo ./net-segment.sh range gridbench0 10.50.0.0/24 10 19     # 10.50.0.10 … 10.50.0.19
#   sudo ./net-segment.sh alias eno1 192.168.1.240/24 192.168.1.241/24
#
# Persistencia: añade las direcciones en netplan (/etc/netplan/*.yaml, "addresses:") o en
# NetworkManager (nmcli con +ipv4.addresses). Usa IPs libres de tu LAN para "alias".
set -euo pipefail

die() { echo "error: $*" >&2; exit 1; }
need_root() { [[ $EUID -eq 0 ]] || die "ejecuta con sudo"; }
valid_cidr() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/([0-9]|[12][0-9]|3[0-2])$ ]] || die "IP/prefijo inválido: $1"; }
valid_name() { [[ $1 =~ ^[a-zA-Z0-9_.-]{1,15}$ ]] || die "nombre de interfaz inválido: $1"; }
exists() { ip link show "$1" >/dev/null 2>&1; }

add_ips() {
  local dev=$1; shift
  for cidr in "$@"; do
    valid_cidr "$cidr"
    if ip -4 addr show dev "$dev" | grep -qw "${cidr%/*}"; then echo "ya existe $cidr en $dev"; continue; fi
    ip addr add "$cidr" dev "$dev" && echo "agregada $cidr en $dev"
  done
}

cmd=${1:-list}; shift || true
case "$cmd" in
  list)
    ip -4 -brief addr ;;
  alias)
    need_root; [[ $# -ge 2 ]] || die "uso: alias <iface> <ip/prefijo>..."
    valid_name "$1"; exists "$1" || die "no existe la interfaz $1"
    add_ips "$@" ;;
  dummy)
    need_root; [[ $# -ge 2 ]] || die "uso: dummy <nombre> <ip/prefijo>..."
    valid_name "$1"
    if ! exists "$1"; then ip link add "$1" type dummy && echo "creada interfaz $1"; fi
    ip link set "$1" up
    add_ips "$@" ;;
  range)
    need_root; [[ $# -eq 4 ]] || die "uso: range <iface> <red/prefijo> <desde> <hasta>"
    dev=$1 net=$2 from=$3 to=$4
    valid_name "$dev"; exists "$dev" || die "no existe la interfaz $dev"; valid_cidr "$net"
    [[ $from =~ ^[0-9]+$ && $to =~ ^[0-9]+$ && $from -ge 1 && $to -le 254 && $from -le $to ]] || die "rango inválido"
    base=${net%/*}; prefix=${net#*/}; base=${base%.*}
    for h in $(seq "$from" "$to"); do add_ips "$dev" "$base.$h/$prefix"; done ;;
  del)
    need_root; [[ $# -ge 2 ]] || die "uso: del <iface> <ip/prefijo>..."
    dev=$1; shift
    for cidr in "$@"; do valid_cidr "$cidr"; ip addr del "$cidr" dev "$dev" && echo "borrada $cidr"; done ;;
  drop)
    need_root; valid_name "${1:-}"
    [[ $(ip -d link show "$1" 2>/dev/null) == *dummy* ]] || die "$1 no es una interfaz dummy (no se borra una NIC real)"
    ip link del "$1" && echo "borrada interfaz $1" ;;
  *) die "comando desconocido: $cmd (alias|dummy|range|del|drop|list)" ;;
esac
