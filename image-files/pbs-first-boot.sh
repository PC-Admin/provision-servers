#!/bin/sh
# Runs once, on the first boot after the unattended install, once the network is up. Its output
# is in the journal (journalctl -b -u 'proxmox-first-boot*').
#
# spawn.yml finds the VM's IP and SSH host key through qemu-guest-agent, and the setup-server role
# runs its tasks with sudo, and PBS installs neither. Installing them needs a working repository,
# and the enterprise one answers with a 401 without a subscription, so this switches to
# pbs-no-subscription first. roles/proxmox-backup manages the repositories from then on.
set -eu

echo 'Enabled: false' >> /etc/apt/sources.list.d/pbs-enterprise.sources
cat > /etc/apt/sources.list.d/proxmox.sources <<SOURCES
Types: deb
URIs: http://download.proxmox.com/debian/pbs
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: pbs-no-subscription
Signed-By: /usr/share/keyrings/proxmox-archive-keyring.gpg
SOURCES

apt-get -o DPkg::Lock::Timeout=300 update
DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y qemu-guest-agent sudo
systemctl start qemu-guest-agent
