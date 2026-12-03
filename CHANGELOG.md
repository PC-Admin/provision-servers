
# Changelog

All notable changes to this project are listed here.


## 2026-12-03 (LXC containers)

spawn.yml and remove.yml can now create and delete Proxmox LXC containers as well as VMs, with Debian 13 or Ubuntu 26.04. Set `spawn_on_proxmox_type: lxc` on a host to make it a container. See [docs/proxmox_lxc_containers.md](docs/proxmox_lxc_containers.md).

### Upgrade notes

- Existing hosts don't change: `spawn_on_proxmox_type` defaults to `vm`.
- Before creating containers, enable the 'Container' content type on `proxmox_storage` and 'Container template' on `proxmox_import_storage`, then download their templates with upload-images.yml. The `agent@pve` token needs no new privileges. See [docs/proxmox_lxc_containers.md](docs/proxmox_lxc_containers.md#one-time-proxmox-setup).

### Added

- The `spawn_on_proxmox_type` variable, `vm` (the default) or `lxc`. spawn.yml and remove.yml fail on any other value.
- LXC containers, created unprivileged with nesting enabled from Proxmox's `debian-13-standard` and `ubuntu-26.04-standard` templates, in `proxmox_pool`. They use the same host variables as VMs, see the doc for the differences.
- Their SSH host key is scanned over the network, and only added to known_hosts if it matches a fingerprint Proxmox logged when it created the container. On re-runs it must match the key known_hosts already has for the container instead.
- remove.yml shuts containers down and deletes them through the Proxmox API, without connecting to them over SSH.
- The LXC template pins (`LXC_TEMPLATES`) and `--list-lxc` in `./image-creator.py`.
- upload-images.yml has each container's node download its LXC template from the Proxmox appliance index.
- [docs/proxmox_lxc_containers.md](docs/proxmox_lxc_containers.md).
- Two demo inventory examples for LXC containers, `dns01.testing.org` (Debian 13) and `dns02.testing.org` (Ubuntu 26.04).

### Changed

- The run_once VM tasks in spawn.yml skip containers, so a play can mix VMs and containers in any order.
- The config-changes role also checks containers for changes that need a restart.
- setup-server restarts SSH after changing its config, instead of reloading it. A reload makes a socket-activated sshd (as in the Debian LXC template) exit with an error. Open SSH sessions survive the restart.


## 2026-12-02 (agent API token)

spawn.yml and remove.yml can now run with a Proxmox API token that only covers one pool of VMs. VMs outside the pool are invisible to it, so remove.yml can't delete them. It still shuts them down over SSH first though, see the roadmap.

That token can't upload images, so uploads are now a separate step for a human: upload-images.yml asks for your Proxmox username and password and logs in with those. spawn.yml no longer uploads images. It checks each host's image is on its node, and tells you to run upload-images.yml when it isn't.

### Upgrade notes

- Without `proxmox_pool`, VMs are created outside any pool, as before. To switch to the restricted token, follow [docs/proxmox_api_token.md](docs/proxmox_api_token.md) and set `proxmox_pool` in `group_vars/all`.
- spawn.yml no longer uploads images, whatever token it uses. Run upload-images.yml after building a new image, or spawn.yml stops on the hosts that use it.

### Added

- The `proxmox_pool` variable. spawn.yml creates each VM in this pool.
- [docs/proxmox_api_token.md](docs/proxmox_api_token.md) sets up the `agent@pve` token. It only gets VM privileges on its pool, disk space on the VM storage and the vmbr0 bridge: no `Sys.*` privileges, no permission editing and no image uploads.
- upload-images.yml, which uploads each host's custom image to its Proxmox node, logging in with the Proxmox username and password you type in, and prints each host's image and whether it was just uploaded. Your login needs `Datastore.AllocateTemplate` and `Datastore.Audit` on the import storage, see [docs/proxmox_cloud_images.md](docs/proxmox_cloud_images.md#uploading-the-images).

### Changed

- spawn.yml no longer uploads images. Before creating anything, it checks each host's image is on its node's `proxmox_import_storage`, and stops that host with the upload-images.yml command to run if it isn't. It also no longer needs the image to be built on the machine running it.

### Removed

- `roles/spawn-server/tasks/upload_proxmox_images.yml`. Its tasks moved into upload-images.yml.


## 2026-12-02 (cloud images)

Proxmox VMs are now created from official cloud images, using only the Proxmox API. Nothing connects to the Proxmox hosts over SSH any more.

The Cloudflare DNS tasks now use a separate API token for each zone, each limited to its own zone, instead of the account's Global API Key.

### Upgrade notes

- `spawn_on_proxmox` is `true` or `false` again. Change `'clone'` and `'iso'` to `true` in your inventory files. spawn.yml and remove.yml now fail on any other value, instead of skipping the host.
- Add `proxmox_image` (`debian-13` or `ubuntu-26.04`) and `proxmox_import_storage` to each Proxmox host, and remove the old variables listed below.
- Run `pip install -r requirements.txt` in your venv, for the new `requests-toolbelt` package.
- Build the images with `./image-creator.py`, then enable the `import` content type on `proxmox_import_storage` and check your API token's privileges. See [docs/proxmox_cloud_images.md](docs/proxmox_cloud_images.md).
- VMs no longer get their CPU and memory from a template. Set `proxmox_kvm_cores` and `proxmox_kvm_memory`, or new VMs get Proxmox's defaults (1 core and 512 MB).
- The Cloudflare Global API Key is no longer used. Replace `cloudflare_api_token` in `group_vars/all` with `cloudflare_api_tokens`, a dictionary with one Cloudflare API token for each zone, keyed by zone name. Give each token the Zone > DNS > Edit permission on just that zone, see [docs/cloudflare_dns.md](docs/cloudflare_dns.md). Remove `cloudflare_email` from your inventory files. spawn.yml and remove.yml now fail on hosts with `cloudflare_dns: true` whose `cloudflare_zone_name` has no token.
- setup-server now disables SSH password logins, also on existing servers when spawn.yml is run again. Set `ssh_allow_password_login: true` on any host that needs them.

### Added

- `./image-creator.py`, which downloads pinned Debian 13 and Ubuntu 26.04 cloud images, verifies them, and saves copies with `qemu-guest-agent` installed in `images/`.
- spawn.yml uploads each custom image to the Proxmox nodes once, creates each VM's disk from it, and grows it to `proxmox_root_disk_size` before the first boot. Cloud-init sets the root SSH key and hostname.
- The `proxmox_image` and `proxmox_import_storage` variables.
- The `cloudflare_api_tokens` variable, a dictionary of Cloudflare API tokens keyed by zone name.
- Ubuntu 26.04 (resolute) support in the setup-server role.
- setup-server disables SSH password logins (`/etc/ssh/sshd_config.d/00-provision-servers.conf`), unless the new `ssh_allow_password_login` variable is `true`.
- [docs/proxmox_cloud_images.md](docs/proxmox_cloud_images.md).
- [docs/cloudflare_dns.md](docs/cloudflare_dns.md), on creating the Cloudflare API tokens.
- spawn.yml and remove.yml check there's a Cloudflare API token for each host's zone before creating or deleting anything.

### Changed

- Each VM's IP address and SSH host key are read through the guest agent API (`agent/network-get-interfaces` and `agent/file-read`), instead of running `qm guest` on the Proxmox host over SSH.
- The static IP step picks netplan or `/etc/network/interfaces` by what's on the host, not by its release name. The netplan config matches the NIC by its MAC address, and cloud-init is stopped from rewriting it.
- The static IP step is skipped if the host already has its static IP, so re-running spawn.yml leaves its network alone.
- The demo inventory examples use `spawn_on_proxmox: true` and `debian-13`.
- The Cloudflare DNS tasks authenticate with the API token for the host's zone (`cloudflare_api_tokens`), instead of the Global API Key and `cloudflare_email`.

### Removed

- The `'clone'` mode, along with the `proxmox_template`, `proxmox_template_host_key` and `proxmox_template_machine_id` variables, the machine-id regeneration and `docs/create_proxmox_templates.md`.
- The `'iso'` mode, along with the preseed file, the `proxmox_iso_storage` and `proxmox_iso` variables and `docs/proxmox_iso_installs.md`.
- The LVM root partition resize (`resize_root_partition.yml`), as the cloud images grow their own root filesystem.
- The unused `roles/provision (ehi stuff)/` role.
- The `scrutiny.bestozvapes.com` demo inventory example.
- Support for the Cloudflare Global API Key, along with the `cloudflare_api_token` and `cloudflare_email` variables.

### Fixed

- In runs with more than one host, every host got the facts of the last host gathered, so OS-specific setup tasks could run on the wrong hosts. This is an ansible-core 2.21 issue triggered by `run_once` debug and set_fact tasks, and spawn.yml no longer has any before facts are gathered.
- The DigitalOcean host key scan ran a shell pipeline with the `command` module, so the key added to known_hosts was wrong.
- spawn.yml no longer fails on hosts that aren't spawned on Proxmox or DigitalOcean, when it adds their host keys to known_hosts.
- In runs with more than one host, spawn.yml could drop entries from known_hosts, as the hosts updated the file at the same time. They now update it one at a time.
- On the first run the swapfile was left readable by all users until spawn.yml was run again. It's now set to mode 0600 before it's enabled.
- remove.yml no longer deletes the Cloudflare DNS records of hosts with `cloudflare_dns: false`.


## 2026-10-30

### Upgrade notes

- `spawn_on_proxmox` is no longer `true` or `false`. Change `true` to `'clone'` in your inventory files. If you don't, `spawn.yml` skips those hosts without failing, and `remove.yml` deletes their DNS records but leaves the VM running.
- Ansible now runs from a Python venv. Follow the new Prerequisites steps in the [README](README.md).

### Added

- An `'iso'` mode for Proxmox, which installs Debian from an ISO image on a Proxmox storage without any input (tested with Debian 13). See [docs/proxmox_iso_installs.md](docs/proxmox_iso_installs.md).
- The `proxmox_iso_storage` and `proxmox_iso` variables.
- `requirements.txt` and `requirements.yml` with pinned versions, installed into `.venv`.
- Debian 13 (trixie) support in the setup-server role.
- A demo inventory example for an ISO host (`scrutiny.bestozvapes.com`).
- [docs/proxmox_other_notes.md](docs/proxmox_other_notes.md) with fixes for common Proxmox errors.

### Changed

- `spawn_on_proxmox` now takes `'clone'`, `'iso'` or `false`.
- Proxmox tasks use the `community.proxmox` module names. The Proxmox login settings are set once, in `module_defaults` in `spawn.yml` and `remove.yml`.
- Proxmox API calls no longer check TLS certificates (`validate_certs: no`), as the nodes use self-signed certificates.
- The ufw role is installed from GitHub, as it's no longer on Ansible Galaxy.
- The guest agent IP check now really waits up to 180 seconds.
- The unattended-upgrades setup on Debian is a single task that only uncomments existing lines.
- The demo inventory examples (`matrix.testing.org`, `pg01.testing.org`, `pg02.testing.org`) use `spawn_on_proxmox: 'clone'` and Debian 12.

### Removed

- Debian 11 (bullseye) and Ubuntu 20.04 (focal) support.

### Fixed

- Conditions that newer ansible-core versions reject as errors, in `resize_root_partition.yml` and `swap_file.yml`.
- The demo inventory examples were missing `proxmox_root_disk_size`, which the playbook needs.
