#!/usr/bin/env bash
# One-time hardening + Docker install for a fresh Hetzner Cloud server
# (Ubuntu 24.04). Run as root, once:
#   ssh root@<server-ip> 'bash -s' < deploy/server-setup.sh
#
# What it does:
# - creates the `cubeats` deploy user with root's SSH key(s)
# - SSH: keys only, no root login, no passwords
# - firewall (ufw): only 22, 80, 443 in
# - automatic security updates, fail2ban for SSH
# - Docker Engine + compose plugin from Docker's official repo
# - 2 GB swap (frontend builds on a small server)
#
# BEFORE closing your root session, open a second terminal and check that
# `ssh cubeats@<server-ip>` works — root login is disabled at the end.
set -euo pipefail
DEPLOY_USER=${DEPLOY_USER:-cubeats}

[[ $EUID -eq 0 ]] || { echo "Run as root" >&2; exit 1; }
[[ -s /root/.ssh/authorized_keys ]] || { echo "No SSH key in /root/.ssh/authorized_keys — add your key in the Hetzner console first, or you'd be locked out." >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl git ufw fail2ban unattended-upgrades openssl

# --- deploy user ---
if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$DEPLOY_USER"
fi
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh"
install -m 600 -o "$DEPLOY_USER" -g "$DEPLOY_USER" /root/.ssh/authorized_keys "/home/$DEPLOY_USER/.ssh/authorized_keys"
# Passwordless sudo is NOT granted; use the Hetzner console/rescue for root work.

# --- Docker (official repo) ---
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
cat > /etc/docker/daemon.json <<'JSON'
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "5" } }
JSON
systemctl restart docker
# Note: the docker group is root-equivalent; it's the one user that deploys.
usermod -aG docker "$DEPLOY_USER"

# --- firewall ---
# Docker-published ports bypass ufw; only Caddy publishes (80/443), which
# are open anyway. Also add a Hetzner Cloud Firewall with the same 3 rules.
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

# --- updates + fail2ban ---
dpkg-reconfigure -f noninteractive unattended-upgrades
systemctl enable --now fail2ban

# --- swap ---
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# --- backups dir ---
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" /var/backups/cubeats

# --- SSH hardening (last, after the deploy user has keys) ---
cat > /etc/ssh/sshd_config.d/90-cubeats.conf <<'CONF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
CONF
sshd -t
systemctl reload ssh

echo
echo "Done. Test in a NEW terminal before closing this one:  ssh $DEPLOY_USER@<server-ip>"
