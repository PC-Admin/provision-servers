
# Ansible Provision Servers

This playbook configures 1 to N servers using either DigitalOcean or Proxmox (created from official cloud images), it can also adds/remove the DNS records for each server automatically using CloudFlare.

It also automatically adds new hosts to your known_hosts to allow for an immediate SSH connection, so you can start working sooner!

It was created as a devops tool to help me speed up testing... although it's gradually becoming a more general tool for deploying servers.


## Prerequisites

Ansible and the packages this playbook needs are installed into a Python virtual environment (venv). On Debian/Ubuntu creating a venv needs the `python3-venv` package:
```
sudo apt install python3-venv
```

Create the venv and install everything into it (only needed once):
```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ansible-galaxy install -r requirements.yml
```

The Galaxy collections and roles are installed into `.venv` as well (see [ansible.cfg](ansible.cfg)).

Load the venv each time you open a new terminal to use this playbook:
```
source .venv/bin/activate
```


## Prepare Proxmox Cloud Images

Proxmox VMs are created from official Debian 13 or Ubuntu 26.04 cloud images, using only the Proxmox API (no SSH to the Proxmox hosts). See [docs/proxmox_cloud_images.md](docs/proxmox_cloud_images.md) for the one-time Proxmox setup and the tools `./image-creator.py` needs.

A Proxmox Backup Server VM is installed from the official ISO instead, without any input. See [docs/proxmox_backup_server.md](docs/proxmox_backup_server.md).


## Setup Servers

1) Configure the [inventories/](inventories/) files for all the desired inventories and hosts appropriately.

2) Configure the DigitalOcean, Proxmox and CloudFlare API tokens in [group_vars/all](group_vars/all). CloudFlare needs a separate token for each zone, see [docs/cloudflare_dns.md](docs/cloudflare_dns.md). To create a Proxmox token that can only manage its own pool of VMs, see [docs/proxmox_api_token.md](docs/proxmox_api_token.md).
```
cp -n group_vars/all.example group_vars/all
nano group_vars/all
```

3) For Proxmox hosts, build the images into [images/](images/). This is only needed once, and again after changing an image's pin in [image-creator.py](image-creator.py). It skips anything that's already done. `--ssh-key` is the key that can log in as root on Proxmox Backup Server VMs, and is only needed to build its ISO. To build only the cloud images, name them instead: `./image-creator.py debian-13 ubuntu-26.04`

`./image-creator.py --ssh-key ~/.ssh/id_ed25519.pub`

4) Upload the images to your Proxmox nodes. spawn.yml never uploads images, and stops on any host whose image isn't on its node yet. This asks for your Proxmox username and password, skips images a node already has, and prints what it uploaded for each host. See [docs/proxmox_cloud_images.md](docs/proxmox_cloud_images.md#uploading-the-images) for the privileges your login needs:

`ansible-playbook -v -i inventories/demo/hosts upload-images.yml`

5) Run the spawn.yml playbook:

`ansible-playbook -v -i inventories/demo/hosts spawn.yml`

6) For Proxmox Backup Server hosts, configure PBS, then do the steps in [docs/proxmox_backup_server.md](docs/proxmox_backup_server.md#steps-done-by-hand):

`ansible-playbook -v -i inventories/demo/hosts setup-proxmox-backup.yml`


## Removing Servers

`ansible-playbook -v -i inventories/demo/hosts remove.yml`


## Tags

To only remove the CloudFlare DNS records, use the `cloudflare-dns` tag:

`ansible-playbook -v -i inventories/demo/hosts --tags cloudflare-dns remove.yml`


## Firewall Configuration

The `setup-firewall.yml` playbook can also configure UFW on your servers, to run it:

`ansible-playbook -v -i inventories/demo/hosts setup-firewall.yml`


## License

Copyright 2023 Michael Collins

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.


## Roadmap

- Replace the root@pam token with an agent@pve token that only covers a service VM pool. Prod VMs outside the pool become invisible to it, so a wrong remove.yml gets "not found" instead of a deleted VM. The playbook needs pool: service on VM create. Leave out all Sys.* permissions, permission editing, and image-upload rights. [DONE]

- Let agents make and restore backups, but never delete them: [DONE]
  - Context: On plain Proxmox backup storage this can't work. An agent that can make backups can also unprotect and delete them, and a "keep last N" setting lets it push old ones out by taking new ones.
  - A Proxmox Backup Server can do it. Connect it to Proxmox with a "backup only" account, which can create and restore but not prune or delete. Run pruning yourself, and give agent backups their own datastore with a disk quota.

- remove.yml shuts down over SSH first: it shuts down whatever server_url resolves to, before it touches the API. The token turns a wrong delete into "not found", but the shutdown still happens if the agent's key works on that host.

- Prod and demo inventories share [testing_servers]. Move prod out of the agent's checkout and make remove.yml require --limit.

- DNS delete matches by name only. Removing mash would also delete authentik's record. Double check the IP it resolves too, and add an ownership comment to records the tool creates.

- Check for reused/orphaned VMIDs on Proxmox with a separate script in ./scripts/. Reused VM IDs are a hole. A VM created with ID N can attach any leftover vm-N-disk-* volume and restore old backups for ID N, with no storage permission at all. This affects the orphaned disks of VM IDs 104/106/107/116/114. We need a way of examining these easily, perhaps through the proxmox api?

- Run the agent as its own Unix user. Keep it out of lxd, sudo and adm, and don't give it gid 1000. It gets its own ssh-agent holding only a dedicated ssh key, its own services-only tokens and its own repo clone. A side effect is that it can't trigger touch prompts on the admin's security keys.
