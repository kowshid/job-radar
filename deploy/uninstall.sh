#!/usr/bin/env bash
# Turns Job Radar off and takes away what install.sh has put outside of this folder, except Google Chrome.
# The folder stays, with all your files.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -L /etc/systemd/system/job-radar.service ]; then
  sudo systemctl stop 'job-radar*'
  sudo systemctl disable -q job-radar.socket job-radar-collect.timer job-radar-send.timer
fi
sudo rm -rf /etc/systemd/system/job-radar{,-collect,-send}.service{,.d} /etc/systemd/system/job-radar-{collect,send}.timer
sudo rm -f /etc/systemd/system/job-radar.socket /etc/systemd/system/jobradar.slice
sudo rm -f /etc/apt/apt.conf.d/51job-radar
sudo systemctl daemon-reload
if [ -L /etc/nginx/sites-enabled/job-radar ]; then
  sudo rm /etc/nginx/sites-enabled/job-radar
  sudo systemctl reload nginx
fi
echo "Job Radar is off. To delete it for good, delete the folder $PWD"
echo "If nothing else needs Google Chrome: sudo apt remove google-chrome-stable"
