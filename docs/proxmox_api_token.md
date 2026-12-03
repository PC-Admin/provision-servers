## Proxmox API Token

The playbooks only talk to Proxmox through its API, using the token in [group_vars/all](../group_vars/all). These steps create an `agent@pve` token that can only manage VMs in the `service` pool. VMs outside the pool are invisible to it, so it can't change or delete them. It also has no `Sys.*` privileges, can't edit permissions and can't upload images.


## Create the Token

Run the commands on any Proxmox node, they apply to the whole cluster.

1) Create the pool and the user. A pve-realm user with no password can't log in, only its token works:
```
sudo /usr/sbin/pveum pool add service --comment "Throwaway VMs managed by the agent token"
sudo /usr/sbin/pveum user add agent@pve --comment "provision-servers agent, API token only"
```

2) Create a role with only the VM privileges the playbooks use, and give it to the user on the pool:
```
sudo /usr/sbin/pveum role add AgentUser --privs "VM.Allocate,VM.Audit,VM.PowerMgmt,VM.Config.Options,VM.Config.HWType,VM.Config.CPU,VM.Config.Memory,VM.Config.Disk,VM.Config.CDROM,VM.Config.Network,VM.Config.Cloudinit,VM.GuestAgent.Audit,VM.GuestAgent.FileRead"
sudo /usr/sbin/pveum acl modify /pool/service --users agent@pve --roles AgentUser
```

3) Let it create disks on the storage set in `proxmox_storage`. The built-in role `PVEDatastoreUser` is exactly `Datastore.AllocateSpace` and `Datastore.Audit`:
```
sudo /usr/sbin/pveum acl modify /storage/Storage_ID --users agent@pve --roles PVEDatastoreUser
sudo /usr/sbin/pveum acl delete /pool/agents --users agent@pve --roles AgentUser
```

If `proxmox_import_storage` is a different storage, the token only needs `Datastore.Audit` on that one.

4) Let it connect VMs to vmbr0 only, not to all of SDN. `PVESDNUser` is `SDN.Use` and `SDN.Audit`:
```
sudo /usr/sbin/pveum acl modify /sdn/zones/localnetwork/vmbr0 --users agent@pve --roles PVESDNUser
```

5) Create the token. Its secret (`value`) is only printed once:
```
sudo /usr/sbin/pveum user token add agent@pve ansible --privsep 0 --expire $(date -d 2027-12-02 +%s) --comment "provision-servers agent"
┌──────────────┬───────────────────────────────────────────────────────────────────────────┐
│ key          │ value                                                                     │
╞══════════════╪═══════════════════════════════════════════════════════════════════════════╡
│ full-tokenid │ agent@pve!ansible                                                         │
├──────────────┼───────────────────────────────────────────────────────────────────────────┤
│ info         │ {"comment":"provision-servers agent","expire":"1827676800","privsep":"0"} │
├──────────────┼───────────────────────────────────────────────────────────────────────────┤
│ value        │ xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx                                      │
└──────────────┴───────────────────────────────────────────────────────────────────────────┘
```

`--privsep 0` gives the token exactly the user's permissions. That's safe because the user has no password and only exists for this token.

6) Check the token's permissions. Nothing should appear outside those three paths:
```
sudo /usr/sbin/pveum user token permissions agent@pve ansible
┌───────────────────────────────┬─────────────────────────────┐
│ ACL path                      │ Permissions                 │
╞═══════════════════════════════╪═════════════════════════════╡
│ /pool/service                 │ VM.Allocate (*)             │
│                               │ VM.Audit (*)                │
│                               │ VM.Config.CDROM (*)         │
│                               │ VM.Config.CPU (*)           │
│                               │ VM.Config.Cloudinit (*)     │
│                               │ VM.Config.Disk (*)          │
│                               │ VM.Config.HWType (*)        │
│                               │ VM.Config.Memory (*)        │
│                               │ VM.Config.Network (*)       │
│                               │ VM.Config.Options (*)       │
│                               │ VM.GuestAgent.Audit (*)     │
│                               │ VM.GuestAgent.FileRead (*)  │
│                               │ VM.PowerMgmt (*)            │
├───────────────────────────────┼─────────────────────────────┤
│ /sdn/zones/localnetwork/vmbr0 │ SDN.Audit (*)               │
│                               │ SDN.Use (*)                 │
├───────────────────────────────┼─────────────────────────────┤
│ /storage/Crucial_SSD          │ Datastore.AllocateSpace (*) │
│                               │ Datastore.Audit (*)         │
└───────────────────────────────┴─────────────────────────────┘
Permissions marked with '(*)' have the 'propagate' flag set.
```

7) Add the token to [group_vars/all](../group_vars/all), replacing any `root@pam` token:
```
proxmox_user: "agent@pve"
proxmox_token_id: "ansible"
proxmox_token_secret: "<< Token Secret >>"
proxmox_pool: "service"
```


## Notes

- spawn.yml creates each VM in `proxmox_pool`. The token can't create VMs outside the pool, so without it the create fails with a 403 error.

- The token can't upload images, and spawn.yml doesn't try: it stops on any host whose image isn't on its node yet. Upload each new image first with upload-images.yml, which logs in with your own Proxmox username and password, see [proxmox_cloud_images.md](proxmox_cloud_images.md#uploading-the-images).

- `VM.Config.CDROM` is only used for VMs installed from an ISO, such as the Proxmox Backup Server, see [proxmox_backup_server.md](proxmox_backup_server.md). That ISO installs itself onto the VM's disk without asking, wiping whatever is there. So once the install is done, spawn.yml removes it from the VM's CD drive, where a later boot could fall through to it and reinstall over the VM. Proxmox only checks this privilege when a CD is removed or changed, not when a VM is created with one, so without it the install still runs, then spawn.yml stops with a 403 error when it tries to remove the ISO. To add it to an `AgentUser` role made before it was in the list above:
```
sudo /usr/sbin/pveum role modify AgentUser --privs "VM.Config.CDROM" --append 1
```

- To let the token manage an existing VM, add it to the pool:
```
sudo /usr/sbin/pveum pool modify service --vms <VMID>
```
