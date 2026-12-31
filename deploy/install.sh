#!/usr/bin/env bash
# Sets up Job Radar on a server with Ubuntu, and brings it up to date after git has fetched a new version.
# It can be run again at any time.
#
#   deploy/install.sh                     the website and the nightly runs, only for this server
#   deploy/install.sh radar.example.com   also makes the website public under this domain, with nginx
#
# Everything stays in this folder. Outside of it, there are only links to the files in data/system,
# and Google Chrome with a line in /etc/apt/apt.conf.d that keeps it up to date.
set -euo pipefail
cd "$(dirname "$0")/.."
folder=$PWD
port=7152
services=(job-radar.service job-radar-collect.service job-radar-send.service)
starters=(job-radar.socket job-radar-collect.timer job-radar-send.timer) # these start the services

stop() {
  echo "$*" >&2
  exit 1
}

fill() {
  sed -e "s|@FOLDER@|$folder|g" -e "s|@USER@|$(id -un)|g" -e "s|@PORT@|$port|g" -e "s|@DOMAIN@|$domain|g" \
    -e "s|@READ@|$read_at|g" -e "s|@SEND@|$send_at|g" "$1"
}

# The other programs on this server are not restarted, even if Ubuntu wants to do that after an installation.
apt_get() {
  sudo env NEEDRESTART_SUSPEND=1 DEBIAN_FRONTEND=noninteractive apt-get -qq "$@" > /dev/null
}

[ "$(id -u)" != 0 ] || stop "Run this as your normal user, without sudo."
mkdir -p data/lists data/system data/private
chmod 700 data/private
if [ $# -gt 0 ]; then
  [[ $1 =~ ^[a-z0-9.-]+\.[a-z]+$ ]] || stop "Write only the domain, such as radar.example.com"
  echo "$1" > data/system/domain
fi
domain=$(cat data/system/domain 2> /dev/null || true)
if ! systemctl is-active -q job-radar.socket && [ -n "$(ss -ltnH "sport = :$port")" ]; then
  stop "Another program uses port $port. Change the port at the top of deploy/install.sh."
fi

echo "== Python"
if ! dpkg -s python3-venv curl > /dev/null 2>&1; then
  apt_get update
  apt_get install python3-venv curl
fi
[ -x .venv/bin/pip ] || python3 -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check --no-cache-dir -r requirements.txt
times=$(.venv/bin/python -c "from jobradar.clock import READ_AT, SEND_AT; print(READ_AT, SEND_AT)")
read -r read_at send_at <<< "$times"

echo "== Google Chrome"
if ! command -v google-chrome > /dev/null; then
  chrome=$(mktemp --suffix=.deb)
  curl -fsSL -o "$chrome" https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  chmod 644 "$chrome"
  apt_get update
  apt_get install "$chrome"
  rm -f "$chrome"
fi
# Ubuntu installs security updates by itself, but only its own. This adds the ones for Chrome.
echo 'Unattended-Upgrade::Origins-Pattern { "site=dl.google.com"; };' | sudo tee /etc/apt/apt.conf.d/51job-radar > /dev/null
google-chrome --version

echo "== Website and nightly runs"
fill deploy/limits.conf > data/system/limits.conf
for service in "${services[@]}"; do
  sudo mkdir -p "/etc/systemd/system/$service.d"
  sudo ln -sfn "$folder/data/system/limits.conf" "/etc/systemd/system/$service.d/limits.conf"
done
for unit in jobradar.slice "${services[@]}" "${starters[@]}"; do
  fill "deploy/$unit" > "data/system/$unit"
  sudo ln -sfn "$folder/data/system/$unit" "/etc/systemd/system/$unit"
done
sudo rm -f /etc/systemd/system/multi-user.target.wants/job-radar.service # the website once ran all the time
sudo systemctl daemon-reload
sudo systemctl stop job-radar.socket job-radar.service
sudo systemctl enable -q --now "${starters[@]}"
curl -fsS --max-time 60 -o /dev/null "http://127.0.0.1:$port/login" ||
  stop "The website did not start. This shows why: journalctl -u job-radar -n 50"
systemctl list-timers --no-pager --no-legend 'job-radar*'

# Does Chrome work with the same limits? Most sites can be read without it, so this is no reason to stop.
mapfile -t limits < <(grep -E '^[A-Za-z]+=' data/system/limits.conf)
sudo systemd-run -q --wait --pipe --collect -p "User=$(id -un)" -p "WorkingDirectory=$folder" "${limits[@]/#/--property=}" \
  "$folder/.venv/bin/python" -m jobradar.chrome || echo "Career pages that need Chrome can't be read." >&2

if [ -n "$domain" ]; then
  echo "== https://$domain"
  if [ ! -s data/private/origin.pem ] || [ ! -s data/private/origin.key ]; then
    stop "Save the certificate from Cloudflare as data/private/origin.pem and data/private/origin.key, and run this again."
  fi
  chmod 600 data/private/origin.*
  [[ $(openssl x509 -in data/private/origin.pem -noout -checkhost "$domain") == *"does match"* ]] ||
    stop "The certificate in data/private/origin.pem is not for $domain."
  if ! command -v nginx > /dev/null; then
    apt_get update
    apt_get install nginx
  fi
  fill deploy/nginx.conf > data/system/nginx.conf
  sudo ln -sfn "$folder/data/system/nginx.conf" /etc/nginx/sites-enabled/job-radar
  if ! sudo nginx -t -q; then
    sudo rm /etc/nginx/sites-enabled/job-radar
    stop "nginx did not accept this, so the domain is not set up. The other websites on this server are as before."
  fi
  sudo systemctl reload nginx
fi

echo "== Done"
[ -s data/private/users.txt ] || echo "Nobody can log in yet. Run: ./radar user you@example.com"
[ -s data/private/gmail.txt ] || echo "There is no Gmail account to send with yet. Run: ./radar gmail"
[ -s data/subscribers.txt ] || echo "Nobody gets the emails yet. Add the addresses on the website, under Settings."
