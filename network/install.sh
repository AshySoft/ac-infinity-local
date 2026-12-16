#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
config=/etc/ac-infinity-local

if [[ $EUID -ne 0 ]]; then
    echo "run as root" >&2
    exit 1
fi

pacman -S --needed --noconfirm hostapd dnsmasq

install -d -m 0700 "$config"
install -m 0644 "$here/ac-infinity-local.nft" "$config/ac-infinity-local.nft"
install -m 0644 "$here/dnsmasq.conf" "$config/dnsmasq.conf"

if [[ ! -e $config/hostapd.conf ]]; then
    passphrase=$(openssl rand -hex 16)
    (umask 077 && sed "s/@PASSPHRASE@/$passphrase/" "$here/hostapd.conf.template" > "$config/hostapd.conf")
fi

for unit in "$here"/*.service; do
    install -m 0644 "$unit" /etc/systemd/system/
done
systemctl daemon-reload

echo "installed; start with: systemctl enable --now ac-infinity-local-ap.service ac-infinity-local-dhcp.service"
echo "the passphrase is the wpa_passphrase line of $config/hostapd.conf"
