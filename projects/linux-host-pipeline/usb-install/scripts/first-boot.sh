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
SSHD_T="$(sudo sshd -T)"
echo "$SSHD_T" | grep -Ei '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin|pubkeyauthentication) '
# D2-08: assert key-only before proceeding (esp. before ufw enable)
for kv in 'passwordauthentication no' 'kbdinteractiveauthentication no' 'pubkeyauthentication yes'; do
  echo "$SSHD_T" | grep -qi "^${kv}$" || { echo "NG: sshd effective config missing '${kv}' - aborting"; exit 1; }
done
echo "OK: sshd key-only asserted"

echo "== time sync (collector timestamps depend on this) =="
sudo systemctl enable --now chrony
chronyc tracking || true

echo "== NIC power management + Wake-on-LAN pinning =="
# USB-05: pick a physical wired NIC only. Do NOT use "ip route get" (after
# Tailscale it can return tailscale0; offline it fails under set -e).
# Override with: IFACE=enp0s31f6 bash first-boot.sh
IFACE="${IFACE:-}"
if [ -z "$IFACE" ]; then
  for d in /sys/class/net/en* /sys/class/net/eth*; do
    [ -e "$d" ] || continue
    [ -e "$d/device" ] || continue  # physical device only, skip virtual
    IFACE="$(basename "$d")"; break
  done
fi
echo "primary iface: ${IFACE:-unknown}"
if [ -n "${IFACE:-}" ] && [ -e "/sys/class/net/${IFACE}/device/power/control" ]; then
  sudo tee /etc/systemd/system/nic-wol-pin.service >/dev/null <<EOF
[Unit]
Description=Pin NIC runtime PM on and enable Wake-on-LAN (magic packet)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'echo on > /sys/class/net/${IFACE}/device/power/control; /usr/sbin/ethtool -s ${IFACE} wol g'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
  # udev rule: re-apply on device add (covers late NIC init / re-enumeration)
  sudo tee /etc/udev/rules.d/99-nic-wol.rules >/dev/null <<'EOF'
ACTION=="add", SUBSYSTEM=="net", KERNEL=="en*", ATTR{device/power/control}="on", RUN+="/usr/sbin/ethtool -s $name wol g"
ACTION=="add", SUBSYSTEM=="net", KERNEL=="eth*", ATTR{device/power/control}="on", RUN+="/usr/sbin/ethtool -s $name wol g"
EOF
  sudo udevadm control --reload-rules || true
  sudo systemctl daemon-reload
  sudo systemctl enable --now nic-wol-pin.service
  # D2-05: assert Wake-on: g (not just display)
  if sudo ethtool "$IFACE" | grep -q 'Wake-on: g'; then
    echo "OK: Wake-on: g asserted on ${IFACE}"
  else
    echo "NG: Wake-on is not g on ${IFACE}"; sudo ethtool "$IFACE" | grep -i 'wake-on' || true; exit 1
  fi
  echo "NOTE: netplan wakeonlan: true is set in autoinstall user-data (D2-05); verify /etc/netplan/*.yaml on device."
else
  echo "WARN: no physical wired NIC with power/control found; WoL pinning skipped (check ls /sys/class/net)"
fi
# NOTE: if powertop --auto-tune is ever applied, re-run nic-wol-pin afterwards
# and re-test WoL + 24h collector continuity. Never auto-tune unconditionally.

echo "== unattended-upgrades: security only, NO automatic reboot =="
sudo tee /etc/apt/apt.conf.d/52unattended-local >/dev/null <<'EOF'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
EOF
echo "== verify unattended-upgrades effective config (USB-07) =="
apt-config dump | grep -i 'Automatic-Reboot' || true
# Phase 5 (T3/agy) will need: sudo loginctl enable-linger ops
# (check only here; enabling is a Phase 5 step, not first-boot default)
loginctl show-user ops -p Linger 2>/dev/null || true
# Reboot policy: planned weekly maintenance window (not deep-night auto-reboot,
# which would collide with US market hours / shadow evaluation).

echo "== powertop must NOT be auto-enabled (D2-09) =="
systemctl is-enabled powertop 2>/dev/null || echo "powertop not enabled (expected)"
echo "== ufw minimal firewall (SSH key-only already; tighten LAN subnet after reservation) =="
# D2-08: confirm key login works from a second terminal before enabling firewall
if [ -t 0 ]; then
  read -r -p "別ターミナルで鍵ログイン確認済みですか? [yes/no] " ans
  [ "$ans" = "yes" ] || { echo "NG: confirm key login first, then re-run"; exit 1; }
fi
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow in on tailscale0 2>/dev/null || true
sudo ufw --force enable
sudo ufw status verbose || true
# TODO after DHCP reservation: replace broad OpenSSH allow with LAN subnet + tailscale0 only.

echo "== zram (SSD-wear-free swap cushion; package installed via autoinstall) =="
sudo tee /etc/systemd/zram-generator.conf >/dev/null <<'EOF'
[zram0]
zram-size = ram / 2
compression-algorithm = zstd
EOF
sudo systemctl daemon-reload
sudo systemctl start systemd-zram-setup@zram0.service 2>/dev/null || echo "zram start deferred to next boot"
swapon --show || true
# Collector/SSH OOM protection is set per-unit later: OOMScoreAdjust=-500
# on collector + ssh units when those units are created (Phase 4).

echo "== log caps =="
sudo systemctl restart systemd-journald || true
journalctl --disk-usage || true

echo "== disk health snapshot =="
lsblk -o NAME,SIZE,TYPE,MODEL
sudo smartctl --scan || true

echo "== done. Next (separate, user-approved steps) =="
echo "1) Router DHCP reservation for this MAC (planned <reserved-ip>)"
echo "2) Tailscale install + sign-in (user operation)"
echo "3) AC-recovery + WoL physical tests"
echo "4) Collector parallel run (see COLLECTOR-MIGRATION.md)"
