#!/usr/bin/bash

sudo apt update && sudo apt upgrade -y
sudo apt install --no-install-recommends xorg lightdm cinnamon-core xfce4-terminal -y
sudo apt install python3-venv python3-pip git bubblewrap systemd-container iproute2 nftables curl -y