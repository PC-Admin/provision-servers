
## Create Proxmox VMs From Cloud Images

Proxmox VMs are created from official cloud images, a disk with the OS already installed that cloud-init configures on first boot. Everything on the Proxmox side goes through the Proxmox API with your token, nothing connects to the Proxmox hosts over SSH.

This is for hosts with `spawn_on_proxmox_type: vm`, the default. LXC containers (`spawn_on_proxmox_type: lxc`) are created from Proxmox's own LXC templates instead, see [proxmox_lxc_containers.md](proxmox_lxc_containers.md).

Two images are supported, picked with `proxmox_image` in each host's inventory file:

| `proxmox_image` | Image |
|---|---|
| `debian-13` | Debian 13 (trixie) `genericcloud` |
| `ubuntu-26.04` | Ubuntu 26.04 LTS (resolute) minimal |

How it works:

- `./image-creator.py` downloads each pinned image into [images/](../images/), verifies it against the official checksums, and saves a compressed copy with `qemu-guest-agent` installed as `images/<download>-custom.qcow2`. The custom images have never been booted, so they have no machine-id, SSH host keys or apt cache.
- upload-images.yml uploads each host's custom image to `proxmox_import_storage` on its node, as `import` content, logging in with your Proxmox username and password. It skips an image when a file with that name is already there, so each image is uploaded once per node.
- spawn.yml never uploads images. Before creating anything, it checks each host's image is on its node, and stops that host with a message to run upload-images.yml if it isn't.
- Each VM's root disk is imported from that image when the VM is created, then grown to `proxmox_root_disk_size` before its first boot. The image grows its own root partition and filesystem to fit.
- Proxmox's cloud-init drive adds your SSH key (`ssh_key_file_public`) to root, sets the hostname and gets an IP over DHCP.
- The playbook finds each VM's IP address and SSH host key through the guest agent, using the `agent/network-get-interfaces` and `agent/file-read` API calls.


## One-Time Proxmox Setup

1) Enable the 'Import' content type on the storage you'll use for `proxmox_import_storage`: Datacenter > Storage > Edit > Content. It needs to be a file-based storage (e.g. Directory, NFS), present on each node you spawn VMs on.

2) Check your API token has these privileges. The `agent@pve` token from [proxmox_api_token.md](proxmox_api_token.md) has exactly these, with the VM privileges limited to its pool:

| Where | Privileges |
|---|---|
| Import storage | `Datastore.Audit` |
| VM storage | `Datastore.AllocateSpace` |
| VMs | `VM.Allocate`, `VM.Audit`, `VM.PowerMgmt`, `VM.Config.Options`, `VM.Config.HWType`, `VM.Config.CPU`, `VM.Config.Memory`, `VM.Config.Disk`, `VM.Config.Network`, `VM.Config.Cloudinit`, `VM.GuestAgent.Audit`, `VM.GuestAgent.FileRead` |
| Bridge | `SDN.Use` |

Uploading a new image also needs `Datastore.AllocateTemplate` on the import storage. The `agent@pve` token leaves it out, so new images are uploaded with upload-images.yml, which logs in as you, see [Uploading the Images](#uploading-the-images).


## Building the Images

1) Install the tools `./image-creator.py` needs:
```
sudo apt install libguestfs-tools qemu-utils xz-utils gpgv ubuntu-cloudimage-keyring
```

2) libguestfs needs to read the host kernel, which Ubuntu makes readable only by root. Ubuntu resets this on kernel updates, so you may need to run it again later:
```
sudo chmod 0644 /boot/vmlinuz-*
```

3) Build both images, or only the ones named:
```
./image-creator.py
./image-creator.py debian-13
```

Each build takes a few minutes and needs internet access, as `qemu-guest-agent` is installed from the distro's mirror. The script checks its own prerequisites and skips any steps that are already done, so it's safe to re-run.

If `/dev/kvm` isn't accessible the build still works, just slower. Add yourself to the `kvm` group to fix it: `sudo usermod -aG kvm $USER`


## Uploading the Images

Upload each new image to your Proxmox nodes before spawn.yml uses it. spawn.yml never uploads images, so uploads stay with a human: upload-images.yml asks for your own Proxmox username and password and logs in with those:
```
ansible-playbook -v -i inventories/demo/hosts upload-images.yml
```

It uploads each host's image to that host's node, and skips images the node already has. At the end it prints each host's image, and whether it was just uploaded or was already there. Add `--limit` to only cover some hosts, e.g. the ones you're about to spawn. Hosts without `spawn_on_proxmox: true` are skipped. For LXC containers it has the node download their template instead, see [proxmox_lxc_containers.md](proxmox_lxc_containers.md#downloading-the-templates).

- Your login needs `Datastore.AllocateTemplate` and `Datastore.Audit` on the import storage. `root@pam` already has them. Any other user needs an ACL on the storage. A PAM user logs in with its Linux password on the node at `proxmox_host`, so it needs a Linux account with a password there, and has to be added to Proxmox as well:
```
sudo /usr/sbin/pveum user add <name>@pam
sudo /usr/sbin/pveum role add ImageUploader --privs "Datastore.AllocateTemplate,Datastore.Audit"
sudo /usr/sbin/pveum acl modify /storage/Storage_ID --users <name>@pam --roles ImageUploader
```

- Logins with two-factor authentication don't work. A security key (WebAuthn) can't be used through the API, and the playbook doesn't ask for a TOTP code.

- Like spawn.yml, it doesn't check the Proxmox server's certificate (`validate_certs: no`), so only run it from a network you trust.


## Updating an Image

The image pins are in the `IMAGES` dictionary at the top of [image-creator.py](../image-creator.py). To move to a newer upstream build:

1) Change the `url` and `build_id` of that image to the new dated build folder, then run `./image-creator.py`.

2) Upload the new image to each node with upload-images.yml, see [Uploading the Images](#uploading-the-images). Existing VMs aren't changed.

3) Delete the old custom image from `images/` and from each node's import storage (in the Proxmox UI: the storage > Import).


## Notes

- `proxmox_root_disk_size` must be at least the image's size: 3 GiB for Debian 13 and 3.5 GiB for Ubuntu 26.04. Disks can only be grown.

- Only VMs that are newly created get their disk resized, so re-running spawn.yml won't change an existing VM.

- Don't change a VM's cloud-init settings (Cloud-Init tab) after it's created. Proxmox treats any change as a new instance, so the VM gets new SSH host keys on its next boot.

- The root account has no password, log in with your SSH key. To use the Proxmox console, set one first over SSH with `passwd`.

- The images keep their default timezone (UTC) and locale (C.UTF-8).
