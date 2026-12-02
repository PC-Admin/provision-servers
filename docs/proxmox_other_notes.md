
# Proxmox Other Notes

## Common Issues


### "QEMU guest agent is not running"

```
TASK [spawn-server : Probe the QEMU guest agent API for each VMs network details for up to 180 seconds] ***
FAILED - RETRYING: [haproxy-01.michael5collins.com -> localhost]: spawn-server : Probe the QEMU guest agent API for each VMs network details for up to 180 seconds (1 retries left).
failed: [haproxy-01.michael5collins.com -> localhost] (item=haproxy-01.michael5collins.com) => {... "msg": "Status code was 500 and not [200]: HTTP Error 500: QEMU guest agent is not running", "status": 500 ...}
```

The API returns this error until `qemu-guest-agent` has started in the VM, so the first retry or two are normal. If it never succeeds, check the VM was created from a custom image built by `./image-creator.py` (the official images don't include the agent), and that it booted (look at the VM's console in the Proxmox UI). Resetting the VM can help if the agent didn't start on the first boot.


### "storage 'X' does not support 'import' content"

Enable the `import` content type on the storage set in `proxmox_import_storage`: Datacenter > Storage > Edit > Content.


### 401 errors from the Proxmox API

The API token has probably expired, regenerate it and update `proxmox_token_secret` in `group_vars/all`.
