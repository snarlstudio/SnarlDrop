#!/usr/bin/env bash
set -e
mkdir -p ~/.local/bin ~/.local/share/nemo/actions ~/.local/share/nemo-python/extensions ~/.config/systemd/user ~/Downloads/SnarlDrop

cp snarldrop_core.py android_drop_daemon.py snarldrop-send ~/.local/bin/
chmod +x ~/.local/bin/snarldrop_core.py ~/.local/bin/android_drop_daemon.py ~/.local/bin/snarldrop-send

cp snarldrop.nemo_action ~/.local/share/nemo/actions/
sed -i "s|/home/[^/]*/|$HOME/|g" ~/.local/share/nemo/actions/snarldrop.nemo_action

cp snarldrop_nemo_bar.py ~/.local/share/nemo-python/extensions/

cat << 'UNIT' > ~/.config/systemd/user/snarldrop.service
[Unit]
Description=SnarlDrop Wi-Fi Receiver Daemon
After=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 %h/.local/bin/android_drop_daemon.py
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
UNIT

systemctl --user daemon-reload
systemctl --user enable --now snarldrop.service
killall -9 nemo nemo-desktop 2>/dev/null || true
nohup nemo-desktop >/dev/null 2>&1 &
echo "✅ SnarlDrop Wi-Fi berhasil dipasang di Linux Mint!"
