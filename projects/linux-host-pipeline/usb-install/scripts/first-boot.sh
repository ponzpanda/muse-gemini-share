#!/usr/bin/env bash
# D588/V first-boot setup (run manually over SSH after install, review first).
# Idempotent-ish. Does NOT install Tailscale/T3/agy (sign-in is user-operated)
# and does NOT run powertop --auto-tune unconditionally (NIC/WoL protection).
set -euo pipefail

echo "== identity / network =="
hostnamectl
ip -brief address
ip route

echo "== verify SSH effective config (must be key-only) =="
sudo sshd -T | grep -Ei '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin|pubkeyauthentication) '

echo "== time sync (collector timestamps depend on this) =="
sudo systemctl enable --now chrony
chronyc tracking || true

echo "== NIC power management + Wake-on-LAN pinning =="
IFACE="$(ip -o route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}')"
echo "primary iface: ${IFACE:-unknown}"
if [ -n "${IFACE:-}" ]; then
  sudo tee /etc/systemd/system/nic-wol-pin.service >/dev/null <<EOF
[Unit]
Description=Pin NIC runtime PM on and enable Wake-on-LAN (magic packet)
After=network.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'echo on > /sys/class/net/${IFACE}/device/power/control; /usr/sbin/ethtool -s ${IFACE} wol g'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
  sudo systemctl daemon-reload
  sudo systemctl enable --now nic-wol-pin.service
  sudo ethtool "$IFACE" | grep -i 'wake-on' || true
fi
# NOTE: if powertop --auto-tune is ever applied, re-run nic-wol-pin afterwards
# and re-test WoL + 24h collector continuity. Never auto-tune unconditionally.

echo "== unattended-upgrades: security only, NO automatic reboot =="
sudo tee /etc/apt/apt.conf.d/52unattended-local >/dev/null <<'EOF'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
EOF
# Reboot policy: planned weekly maintenance window (not deep-night auto-reboot,
# which would collide with US market hours / shadow evaluation).

echo "== log caps =="
sudo systemctl restart systemd-journald || true
journalctl --disk-usage || true

echo "== disk health snapshot =="
lsblk -o NAME,SIZE,TYPE,MODEL
sudo smartctl --scan || true

echo "== done. Next (separate, user-approved steps) =="
echo "1) Router DHCP reservation for this MAC (planned .161)"
echo "2) Tailscale install + sign-in (user operation)"
echo "3) AC-recovery + WoL physical tests"
echo "4) Collector parallel run (see COLLECTOR-MIGRATION.md)"
