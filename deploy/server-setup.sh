#!/usr/bin/env bash
# Sets up or updates the app on an Ubuntu server. Safe to run again: data and settings are kept.
# Run by push.ps1:  sudo bash server-setup.sh <web address>
set -euo pipefail

SITE="$1"
APP=/opt/vendor-onboarding        # the code; replaced on every update
DATA=/var/lib/vendor-onboarding   # the database and uploads; never replaced
USER_NAME=vendorapp
export DEBIAN_FRONTEND=noninteractive

echo "== spare memory on disk"
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
swapon -a

echo "== packages"
if ! command -v caddy >/dev/null || ! dpkg -s python3-venv sqlite3 >/dev/null 2>&1; then
  apt-get -qq update
  apt-get -qq install -y python3-venv sqlite3 caddy >/dev/null
fi

echo "== app"
id "$USER_NAME" >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin "$USER_NAME"
mkdir -p "$APP" "$DATA"
[ -f "$APP/backend/.env" ] && cp -p "$APP/backend/.env" /root/vendor-onboarding.env
rm -rf "$APP/backend" "$APP/frontend"
tar -xzf /tmp/vendor-onboarding.tgz -C "$APP"
rm -f /tmp/vendor-onboarding.tgz
if [ -f /tmp/vendor-onboarding.env ]; then  # new settings were sent
  tr -d '\r' < /tmp/vendor-onboarding.env > "$APP/backend/.env"; rm -f /tmp/vendor-onboarding.env
elif [ -f /root/vendor-onboarding.env ]; then
  cp /root/vendor-onboarding.env "$APP/backend/.env"
fi
chown -R root:"$USER_NAME" "$APP" && chmod -R g+rX,o-rwx "$APP"
chown -R "$USER_NAME":"$USER_NAME" "$DATA" && chmod 750 "$DATA"
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --no-cache-dir --disable-pip-version-check -r "$APP/backend/requirements.lock.txt"
chown -R root:"$USER_NAME" "$APP/venv" && chmod -R g+rX "$APP/venv"

echo "== service"
cat > /etc/systemd/system/vendor-onboarding.service <<UNIT
[Unit]
Description=Arka, vendor onboarding
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$APP/backend
Environment=DATA_DIR=$DATA PYTHONDONTWRITEBYTECODE=1
ExecStart=$APP/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
Restart=always
RestartSec=3
MemoryMax=650M
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DATA

[Install]
WantedBy=multi-user.target
UNIT

cat > /usr/local/bin/vendor-app <<'TOOL'
#!/usr/bin/env bash
# Runs one of the app's own commands on the live data:  sudo vendor-app app.set_password admin admin
cd /opt/vendor-onboarding/backend
exec sudo -u vendorapp env DATA_DIR=/var/lib/vendor-onboarding PYTHONDONTWRITEBYTECODE=1 ../venv/bin/python -m "$@"
TOOL
chmod 755 /usr/local/bin/vendor-app

echo "== https"
cat > /etc/caddy/Caddyfile <<CADDY
$SITE {
	encode gzip
	request_body {
		max_size 85MB
	}
	header Strict-Transport-Security "max-age=86400"
	reverse_proxy 127.0.0.1:8000
}
CADDY

echo "== web ports"
for port in 80 443; do
  iptables -C INPUT -p tcp --dport $port -m state --state NEW -j ACCEPT 2>/dev/null ||
    iptables -I INPUT 5 -p tcp --dport $port -m state --state NEW -j ACCEPT
done
iptables-save > /etc/iptables/rules.v4

echo "== daily backup, kept for a week"
cat > /etc/cron.daily/vendor-onboarding-backup <<'BACKUP'
#!/usr/bin/env bash
set -e
umask 077
mkdir -p /var/backups/vendor-onboarding && cd /var/backups/vendor-onboarding
sqlite3 /var/lib/vendor-onboarding/app.db ".backup 'app-$(date +%F).db'"
tar -czf "uploads-$(date +%F).tgz" -C /var/lib/vendor-onboarding uploads 2>/dev/null || true
find . -type f -mtime +7 -delete
BACKUP
chmod 755 /etc/cron.daily/vendor-onboarding-backup

systemctl daemon-reload
systemctl enable -q vendor-onboarding caddy
systemctl restart vendor-onboarding
systemctl reload-or-restart caddy
sleep 4
systemctl is-active vendor-onboarding caddy
