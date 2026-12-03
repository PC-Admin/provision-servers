## Proxmox Backup Server

A Proxmox Backup Server (PBS) lets Proxmox back VMs up through an account that can make and restore backups, but can't prune or delete them. Plain Proxmox backup storage can't split those apart: whatever can make a backup there can also unprotect and delete it.

The PBS VM is installed from the official ISO without any input, then configured with Ansible:

- `./image-creator.py` downloads the pinned PBS ISO, verifies it against Proxmox's signed checksums, and saves a copy that installs itself as `images/<download>-auto.iso`, using Proxmox's [automated installer](https://pve.proxmox.com/wiki/Automated_Installation). The answer file it bakes in is [image-files/pbs-answer.toml](../image-files/pbs-answer.toml).
- upload-images.yml uploads it to `proxmox_import_storage` as ISO content, the same way as the cloud images.
- spawn.yml creates the VM with a blank disk and the ISO in its CD drive. The installer wipes the disk, installs PBS and powers the VM off. spawn.yml then removes the ISO, so a later boot can't fall through to it and reinstall over the VM, and starts the VM from its disk.
- On that first boot, [image-files/pbs-first-boot.sh](../image-files/pbs-first-boot.sh) switches to the no-subscription repository and installs `qemu-guest-agent` and `sudo`. From then on spawn.yml carries on as with any other VM: static IP, DNS record, known_hosts and setup-server.
- setup-proxmox-backup.yml configures PBS itself.


## What You Get

- A PBS VM at `server_url`, with its web UI at `https://<server_url>:8007`.
- A datastore called `agent` on the VM's second disk, so that disk's size is the most space the backups in it can take up.
- A prune job and garbage collection on the datastore, both run by PBS every day. They keep the last 3 backups of each VM, plus one a day for 7 days, one a week for 4 weeks and one a month for 6 months.
- A `pve-agent@pbs` user with the `DatastoreBackup` role on that datastore only. Through its API token, Proxmox can make backups and list and restore its own, but not prune or delete them.

What it doesn't give you is a server an agent can't tamper with. As spawned, the VM is in the agent's pool and accepts the agent's SSH key, see [Making It Trustworthy](#making-it-trustworthy).


## One-Time Proxmox Setup

1) Enable the 'ISO image' content type on the storage you use for `proxmox_import_storage`, alongside 'Import': Datacenter > Storage > Edit > Content.

2) The API token needs `VM.Config.CDROM` on its VMs, to remove the installer ISO once PBS is installed. The ISO wipes the VM's disk without asking, so left in the CD drive, a later boot that fell through to it would reinstall over the VM. The `agent@pve` token from [proxmox_api_token.md](proxmox_api_token.md) has it. If you made its `AgentUser` role before it was added, add it now:
```
sudo /usr/sbin/pveum role modify AgentUser --privs "VM.Config.CDROM" --append 1
```

Proxmox only checks it when the ISO is removed, so without it PBS still installs, then spawn.yml stops with a 403 error, see [Troubleshooting](#troubleshooting).

The other privileges are the same as for the cloud images, see [proxmox_cloud_images.md](proxmox_cloud_images.md#one-time-proxmox-setup).


## Building the ISO

1) Install the tools `./image-creator.py` needs to build an ISO:
```
sudo apt install xorriso gpgv openssl
```

2) Build it, giving the public SSH key that should be able to log in as root on the PBS VMs installed from it:
```
./image-creator.py pbs-4 --ssh-key ~/.ssh/id_ed25519.pub
```

The script downloads Proxmox's `proxmox-auto-install-assistant` package, pinned to a checksum, and runs it from a temporary folder in `images/` to prepare the ISO. It doesn't need root, and doesn't install anything. The build takes a few minutes, mostly downloading the 1.4 GB ISO.

The installer needs a root password, so the script makes a random one, puts only its hash in the ISO, and forgets it. Nobody knows it, set a real one later, see [Steps Done by Hand](#steps-done-by-hand).

`./image-creator.py` without any image names now builds the PBS ISO as well, so it needs `--ssh-key` too. To build only the cloud images, name them: `./image-creator.py debian-13 ubuntu-26.04`

The ISO is only built when it's missing. After changing the answer file, the first-boot script or the SSH key, delete `images/proxmox-backup-server_*-auto.iso` and build it again, then replace it on each node, see [Uploading the ISO](#uploading-the-iso).


## Uploading the ISO

Upload it the same way as the cloud images, with your own Proxmox login, see [proxmox_cloud_images.md](proxmox_cloud_images.md#uploading-the-images):
```
ansible-playbook -v -i inventories/test/hosts upload-images.yml --limit pbs.testing.org
```

It goes to `proxmox_import_storage` as ISO content, so it shows up under the storage's 'ISO Images'. A node that already has an ISO with the same name is skipped, so to replace a rebuilt one, delete the old one there first.


## Inventory Example

[inventories/test/](../inventories/test/) has an example with one PBS host. Copy it without the `.example` and change the values to yours, as for [inventories/demo/](../inventories/demo/):
```
cp -n inventories/test/hosts.example inventories/test/hosts
cp -n inventories/test/host_vars/pbs.testing.org/vars.yml.example inventories/test/host_vars/pbs.testing.org/vars.yml
```

A PBS host is set up like any other Proxmox host, with these differences:

- `proxmox_image: "pbs-4"` and `proxmox_backup_server: true`.
- `ansible_ssh_user=root` in the hosts file, as the ISO only adds your key to root.
- `ssh_key_file_public` must be the key the ISO was built with, the VM doesn't get it any other way.
- `proxmox_root_disk_size` must be more than 8 GB, the installer's minimum, and `proxmox_kvm_memory` at least 2048.
- `enable_swap: false`, as the installer makes its own swap.
- A second disk, `scsi1` in `proxmox_extra_disks`, for the datastore. Its size is the datastore's size.


## Spawning

```
ansible-playbook -v -i inventories/test/hosts spawn.yml --limit pbs.testing.org
```

The install takes a couple of minutes, and the first boot another one or two while it installs the guest agent. spawn.yml waits up to 15 minutes for the install to finish and 10 minutes for the guest agent, then carries on as usual. You can watch the install in the VM's Console in Proxmox.

setup-server skips systemd-resolved on PBS hosts, as PBS manages `/etc/resolv.conf` itself. setup-proxmox-backup.yml sets its nameservers instead.


## Configuring PBS

```
ansible-playbook -v -i inventories/test/hosts setup-proxmox-backup.yml --limit pbs.testing.org
```

It runs on hosts with `proxmox_backup_server: true`, and is safe to re-run. It:

- turns off the enterprise repository, which needs a subscription, and turns on `pbs-no-subscription`
- adds `server_url` to `/etc/hosts`, sets the search domain and nameservers (`nameserver_primary` and `nameserver_fallback`) and makes a new self-signed certificate for `server_url`, in place of the installer's placeholder name
- formats `scsi1` and makes the `agent` datastore on it, with the prune job and garbage collection schedule
- creates the `pve-agent@pbs` user, with no password, and gives it `DatastoreBackup` on `/datastore/agent`

At the end it prints the certificate's fingerprint, which Proxmox needs to connect to it. The datastore name, the retention settings and the schedules are in [roles/proxmox-backup/defaults/main.yml](../roles/proxmox-backup/defaults/main.yml).

It doesn't create the user's API token, as its secret would end up in Ansible's output. You do that by hand, below.


## Steps Done by Hand

1) Set a root password, to log in to the web UI as `root` with the 'Linux PAM' realm:
```
ssh -t root@pbs.testing.org passwd
```

2) Create the API token Proxmox will use, in an SSH session on the PBS VM. Its secret (`value`) is only printed once, so keep it for the next step:
```
proxmox-backup-manager user generate-token pve-agent@pbs pve
proxmox-backup-manager acl update /datastore/agent DatastoreBackup --auth-id 'pve-agent@pbs!pve'
```

A token only gets the permissions that both it and its user have, so it needs its own ACL as well.

3) Add the datastore as a storage in Proxmox: Datacenter > Storage > Add > Proxmox Backup Server.

| Field | Value |
|---|---|
| ID | `pbs-agent` |
| Server | `pbs.testing.org`, your `server_url` |
| Username | `pve-agent@pbs!pve` |
| Password | the token's secret |
| Datastore | `agent` |
| Fingerprint | from setup-proxmox-backup.yml's output |
| Backup Retention | Keep all backups |

Keep all backups is important. Pruning is PBS's job, and if the storage had its own retention settings, every backup would try to prune old ones with a token that isn't allowed to.

4) Let the agent token back up its VMs to the new storage. `VM.Backup` goes on its pool through its role, and `PVEDatastoreUser` is `Datastore.AllocateSpace` and `Datastore.Audit`:
```
sudo /usr/sbin/pveum role modify AgentUser --privs "VM.Backup" --append 1
sudo /usr/sbin/pveum acl modify /storage/pbs-agent --users agent@pve --roles PVEDatastoreUser
```

`VM.Backup` works with any storage the token has `Datastore.AllocateSpace` on, and it has that on the VM storage, to create disks. If that storage also has the 'VZDump backup file' content type, the agent can back up there too, and as plain Proxmox storage, delete those backups, along with any old backups there whose VMID it now owns. Untick that content type on the VM storage unless you need it: Datacenter > Storage > Edit > Content.

With these in place, the agent token can (tested with the `agent@pve` token):

| Action | Result |
|---|---|
| Back up a pool VM to `pbs-agent` | Works |
| List and restore its backups, to a new VM in the pool | Works |
| Delete a backup | Proxmox lets the request through, then PBS refuses it: `missing Datastore.Modify\|Datastore.Prune` |
| Back up with its own `prune-backups` | Refused with a 403, needs `Datastore.Allocate` on the storage |
| Prune with Proxmox's prune endpoint (`prunebackups`) | Proxmox lets the request through, then PBS refuses it, as for a delete |
| Protect or unprotect a backup, including one you protected | Works, see [Making It Trustworthy](#making-it-trustworthy) |

A VM restored to a new VMID keeps the original's name. spawn.yml and remove.yml find VMs by name, so rename or delete the copy before running them for that host.

Backups belong to a VMID, not a VM. When a new pool VM gets the VMID of a deleted one, which spawn.yml does as it takes the lowest free VMID, the agent can list, restore, protect and unprotect that VMID's old backups. It still can't delete them.


## Making It Trustworthy

As spawned, the PBS VM is a services-plane throwaway, fine for testing but not for keeping backups away from an agent:

- It's in the agent token's pool, so the agent can destroy the VM along with its disks.
- Root accepts the SSH key it was built with. If that's the agent's key, the agent can simply delete the datastore.

Before you rely on it, hand it over to the platform plane:

1) Move the VM out of the agent's pool: Datacenter > Pools > `service` > Members, or `sudo /usr/sbin/pveum pool modify service --vms <VMID> --delete 1`.

2) Replace root's `/root/.ssh/authorized_keys` on the VM with your own key (ideally a security key), and check you can still log in before closing your session.

3) Set a root password (see above) and add two-factor authentication for root in the web UI: Configuration > Access Control > Two Factor Authentication.

Also keep in mind:

- The ISO carries the SSH public key and the root password hash it was built with, and it's stored on `proxmox_import_storage` on each node.
- The agent can't delete or prune backups, but it can protect and unprotect them. PBS only checks that its token owns the backup group, not who set the protection.
  - Prune jobs skip protected backups, so the agent can stop old backups being pruned. The datastore's own disk is what limits that.
  - It can unprotect a backup you protected, after which the prune job removes it if your retention settings don't keep it. So protection doesn't keep a backup from the agent.
  - Making lots of new backups only pushes out older ones from the same day. The prune job keeps the newest backup of each of the last 7 days, 4 weeks and 6 months, and the agent can't backdate a backup.
  - To keep a backup longer than the prune job would, copy it somewhere the agent can't reach, e.g. with a sync job to another datastore, or better, another PBS. The copies there belong to the sync job's owner, and the agent has no access to that datastore.


## Moving to a New PBS Release

The ISO pin is the `pbs-4` entry in the `IMAGES` dictionary at the top of [image-creator.py](../image-creator.py).

1) Change its `url` and `build_id` to the new ISO, from https://enterprise.proxmox.com/iso/. The checksums are checked against `SHA256SUMS` in the same folder, signed by the release keys in `PINNED`.

2) If the new ISO needs a newer `proxmox-auto-install-assistant`, update its `url` and `digest` in `PINNED`, from the `Packages` index of the PBS no-subscription repository.

3) Build it, upload it, and delete the old ISO from `images/` and each node.

Only new VMs are installed from the ISO. Existing PBS VMs are upgraded in place with apt, as usual for PBS. For a new major release, follow Proxmox's upgrade guide for it.


## Troubleshooting

- **spawn.yml fails at 'Remove the installer ISO' with `403 Permission check failed (/vms/<VMID>, VM.Config.CDROM)`:** add the privilege, see [One-Time Proxmox Setup](#one-time-proxmox-setup). PBS is installed, but the VM still has the ISO in its CD drive and is switched off. Remove it with remove.yml and spawn it again.

- **spawn.yml stopped while PBS was installing:** remove the VM with remove.yml and spawn it again. spawn.yml only removes the ISO from VMs it just created.

- **The guest agent never answers:** the first-boot script couldn't install it, usually because the VM had no internet access. Nobody knows the root password, so find the VM's IP from your DHCP server, SSH in as root with your key and read the script's output: `journalctl -b -u 'proxmox-first-boot*'`

- **The installer stops at an error:** check the VM's Console in Proxmox. A too small `proxmox_root_disk_size` or too little memory are the usual causes.

- **Your browser warns about the certificate:** it's self-signed. Check its fingerprint matches the one setup-proxmox-backup.yml printed.
