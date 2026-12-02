#!/usr/bin/env bash
# One-command setup for the listener on a fresh Debian 12 machine (Google Cloud e2-micro).
# Run it twice:
#   1st run: installs packages, creates a 'listener' user and a deploy key, prints the
#            public key to add to the GitHub repository, then stops.
#   2nd run (after the key is added and the aisstream key is saved): clones the
#            repository and starts the listener as a service that restarts on reboot.
#   curl -fsSL https://raw.githubusercontent.com/xavierndavis-creator/shadow-fleet-tracker/main/deploy/setup.sh | sudo bash
set -euo pipefail
# Say where and why the script stopped, instead of exiting silently.
trap 'rc=$?; echo "setup stopped at line $LINENO (exit $rc): $BASH_COMMAND" >&2' ERR
REPO_SSH="git@github.com:xavierndavis-creator/shadow-fleet-tracker.git"
HOME_DIR=/home/listener
APP="$HOME_DIR/shadow-fleet-tracker"
ENV_FILE=/etc/shadow-fleet/listener.env

if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo."; exit 1; fi

echo "== Packages"
apt-get update -qq
apt-get install -y -qq git python3-venv python3-pip ca-certificates unattended-upgrades >/dev/null </dev/null
# Install security updates automatically, rebooting at 04:30 UTC when one needs it
# (the listener restarts by itself after a reboot).
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
cat > /etc/apt/apt.conf.d/52shadow-fleet-reboot <<'CONF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
CONF

# 1 GB of swap so a 1 GB machine never runs out of memory.
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q /swapfile /etc/fstab || echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

echo "== Listener user and deploy key"
id listener >/dev/null 2>&1 || useradd --create-home --shell /bin/bash listener
sudo -u listener bash -c '
  exec </dev/null
  mkdir -p ~/.ssh && chmod 700 ~/.ssh
  [ -f ~/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N "" -C "shadow-fleet-listener" -f ~/.ssh/id_ed25519
  ssh-keyscan -t ed25519 github.com 2>/dev/null >> ~/.ssh/known_hosts
  sort -u -o ~/.ssh/known_hosts ~/.ssh/known_hosts
  git config --global user.name "shadow-fleet-listener"
  git config --global user.email "shadow-fleet-listener@users.noreply.github.com"
'

mkdir -p /etc/shadow-fleet
if [ ! -f "$ENV_FILE" ]; then
  printf 'AISSTREAM_API_KEY=\nLISTEN_SECONDS=3600\nFEED_FINLAND=1\nFEED_NORWAY=0\n' > "$ENV_FILE"
fi
# Publish hourly, so a crash or restart loses at most an hour of unpublished positions.
sed -i 's/^LISTEN_SECONDS=10800$/LISTEN_SECONDS=3600/' "$ENV_FILE"
chmod 600 "$ENV_FILE"

# GitHub's test login always exits non-zero, so check its message instead of its status.
# Every command that could read standard input gets </dev/null: this script is often
# piped into bash, and a command reading stdin would swallow the rest of the script.
auth=$(sudo -u listener ssh -o BatchMode=yes -T git@github.com </dev/null 2>&1 || true)
if ! grep -q "successfully authenticated" <<<"$auth"; then
  echo
  echo "== Step for you: add this deploy key to GitHub, with write access"
  echo "   Repository > Settings > Deploy keys > Add deploy key, tick 'Allow write access'"
  echo
  cat "$HOME_DIR/.ssh/id_ed25519.pub"
  echo
  echo "Then save your aisstream key (it is never shown or logged):"
  echo "   sudo nano $ENV_FILE      # put the key after AISSTREAM_API_KEY="
  echo "and run this setup command again."
  exit 0
fi

if ! grep -q '^AISSTREAM_API_KEY=.\+' "$ENV_FILE"; then
  echo "The aisstream key is not saved yet: sudo nano $ENV_FILE, then run this again."
  exit 0
fi

echo "== Code"
if [ ! -d "$APP/.git" ]; then
  sudo -u listener git clone -q "$REPO_SSH" "$APP" </dev/null
else
  sudo -u listener git -C "$APP" pull -q --rebase origin main </dev/null
fi
sudo -u listener bash -c "cd '$APP' && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt" </dev/null
chmod +x "$APP/deploy/listen-loop.sh"

echo "== Service"
cp "$APP/deploy/shadow-fleet-listener.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable shadow-fleet-listener
systemctl restart shadow-fleet-listener
sleep 5
systemctl --no-pager --lines=5 status shadow-fleet-listener </dev/null || true
echo
echo "Done. The listener runs continuously and publishes every hour."
echo "Logs: sudo journalctl -u shadow-fleet-listener -f"
