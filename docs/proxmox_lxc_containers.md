
## Create Proxmox LXC Containers

Set `spawn_on_proxmox_type: lxc` on a host with `spawn_on_proxmox: true`, and spawn.yml creates an LXC container for it instead of a VM. Without it, or with `vm`, the host is a VM as before, see [proxmox_cloud_images.md](proxmox_cloud_images.md). Like VMs, everything on the Proxmox side goes through the Proxmox API with your token.

Containers are created from Proxmox's own LXC templates, picked with the same `proxmox_image` values as VMs:

| `proxmox_image` | LXC template |
|---|---|
| `debian-13` | `debian-13-standard_13.6-1_amd64.tar.zst` (Debian 13 trixie) |
| `ubuntu-26.04` | `ubuntu-26.04-standard_26.04-1_amd64.tar.zst` (Ubuntu 26.04 LTS resolute) |

How it works:

- The template pins are in `LXC_TEMPLATES` in [image-creator.py](../image-creator.py), next to the VM images. Nothing is built for containers.
- upload-images.yml has each container's node download its template from the Proxmox appliance index into `proxmox_import_storage`, like `pveam download`. The node checks it against the index's checksum. spawn.yml never downloads templates, it stops on any container whose template isn't on its node yet.
- spawn.yml creates each container in `proxmox_pool`, unprivileged and with nesting enabled, like the Proxmox UI does by default (Proxmox warns that systemd in newer distributions like Debian 13 and Ubuntu 26.04 may need nesting), then starts it. Proxmox adds your SSH key (`ssh_key_file_public`) to root, and generates new SSH host keys for it.
- The playbook finds each container's IP address with the container's `interfaces` API call, no guest agent needed.
- Containers have no guest agent to read the SSH host key with, so the playbook scans it over the network (`ssh-keyscan`), and checks it before it changes known_hosts:
  - For a new container, the key must match a fingerprint in the log of the container's create task, where Proxmox printed them as it generated the keys.
  - On a re-run, the key must match the one known_hosts already has for `server_url`, as the create task may be gone by then (e.g. the container moved to another node, or the API token was replaced). If known_hosts has no key for it, the create task is checked instead.
  - A host key that doesn't match stops the playbook for that host, and leaves known_hosts as it was.
- remove.yml shuts each container down through the Proxmox API and deletes it. Unlike for VMs, nothing connects to the container over SSH. It only finds containers the token can see, so a VM, or a container outside the pool, with the same name is left alone.


## How the Host Variables Apply

Containers use the same host variables as VMs, with these differences:

| Variable | In a container |
|---|---|
| `proxmox_root_disk_size` | The size of the root disk, in GB, on `proxmox_storage`. |
| `proxmox_kvm_cores`, `proxmox_kvm_memory` | Its cores and memory. Without them it can use all of the node's cores, and gets 512 MB. |
| `proxmox_kvm_balloon`, `proxmox_kvm_shares` | Ignored, they're VM-only. |
| `proxmox_extra_disks` | Not supported. spawn.yml fails on a container that sets it. |
| `enable_swap`, `swap_size` | The swap the container may use (its Swap setting), as a container can't enable a swapfile itself. `enable_swap: false` sets it to 0. |
| `set_static_ip`, `static_ipv4_with_mask` | Set in the container's network settings (`net0`), see below. |
| `nameserver_primary`, `nameserver_fallback` | Set as the container's DNS servers when it's created, see below. Without them it uses the Proxmox node's. |

Re-running spawn.yml leaves existing containers alone, apart from their cores, memory and swap, which it sets again. Proxmox applies those straight away.


## Static IPs

Proxmox writes a container's network config (`/etc/network/interfaces` on Debian, `/etc/systemd/network/eth0.network` on Ubuntu) from the container's settings every time it starts, so a static IP set inside the container wouldn't last. Instead the container first gets an IP over DHCP, then setup-server puts `static_ipv4_with_mask` and the gateway it got from DHCP in the container's `net0`, and restarts it (a few seconds). The same goes for `/etc/hostname`, `/etc/hosts` and `/etc/resolv.conf`.

So `/etc/resolv.conf` lists `nameserver_primary` and `nameserver_fallback` directly, and the DNS search domain of the Proxmox node. It doesn't point at systemd-resolved like on a VM, so setup-server leaves systemd-resolved alone in containers, and doesn't install it on Debian.


## One-Time Proxmox Setup

1) Enable the 'Container' content type on `proxmox_storage`, and the 'Container template' content type on `proxmox_import_storage`: Datacenter > Storage > Edit > Content. The import storage needs to be a file-based storage (e.g. Directory, NFS), present on each node you create containers on.

2) The `agent@pve` token from [proxmox_api_token.md](proxmox_api_token.md) needs no new privileges for containers. It uses the same ones as for VMs:

| Where | Privileges | For |
|---|---|---|
| Import storage | `Datastore.Audit` | Using the template |
| Container storage | `Datastore.AllocateSpace` | The root disk |
| Containers (the pool) | `VM.Allocate` | Creating and deleting it, and enabling nesting |
| | `VM.Config.CPU`, `VM.Config.Memory`, `VM.Config.Disk`, `VM.Config.Network`, `VM.Config.Options` | Its settings |
| | `VM.PowerMgmt` | Starting, restarting and shutting it down |
| | `VM.Audit` | Reading its settings and IP addresses |
| Bridge | `SDN.Use` | Connecting it to vmbr0 |

It can also read the log of the create task, as it started that task. It still can't create privileged containers (that needs `Sys.Modify` on `/`), or set any feature other than nesting (only `root@pam` can).

3) Download the templates, see below.


## Downloading the Templates

Download each container's template to its node before spawn.yml uses it. This needs `Datastore.AllocateTemplate`, which the `agent@pve` token doesn't have, so it's done by upload-images.yml, which asks for your own Proxmox username and password. The same command uploads the VM images:
```
ansible-playbook -v -i inventories/demo/hosts upload-images.yml
```

It skips templates the node already has. At the end it prints each container's template, and whether it was just downloaded or was already there. Your login needs the same privileges as for uploading VM images, see [Uploading the Images](proxmox_cloud_images.md#uploading-the-images).

The node downloads the template from `download.proxmox.com`, so it needs internet access. It only knows the templates in its copy of the appliance index, which Proxmox updates daily. If the download fails with an unknown template, the node's index is older than the pin, or the pin is newer than the node's Proxmox version supports.


## Updating a Template

1) Look up the newer template's filename, in the Proxmox UI (a storage with the 'Container template' content type > CT Templates > Templates) or on a node with `pveam available --section system`.

2) Change its filename in `LXC_TEMPLATES` in [image-creator.py](../image-creator.py), then download it to each node with upload-images.yml. Existing containers aren't changed.

3) Delete the old template from each node's import storage (in the Proxmox UI: the storage > CT Templates).


## Notes

- Containers share the Proxmox node's kernel, so they can't load kernel modules or change most kernel settings, and some software (e.g. Docker) may need more than nesting.

- The root account has no password, log in with your SSH key.

- The Debian template doesn't include sudo, setup-server installs it.

- The templates keep their default timezone (UTC).
