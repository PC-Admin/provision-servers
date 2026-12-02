# Next task: human-only image uploads with `upload-images.yml`

## The decision

The user has decided:

> Keep image uploads human-only. New image builds are rare, and the user decides when to make them anyway. Add a small `upload-images.yml` playbook that asks the user for their Proxmox username and password and uses them to log in. Uploading a new image is then one command: they run it and type their username and password.

Don't propose these again. The user has already rejected them:
- Giving the agent token upload rights. It was tried and rolled back. An upload replaces any file with the same name, and prod VMs are created from the same images.
- A separate import storage for agents.
- Keeping an admin token in a file on disk.

## Current state

- **Uncommitted work:** branch `agent_security` holds the agent token work:
  - [docs/proxmox_api_token.md](docs/proxmox_api_token.md)
  - the top CHANGELOG entry, "2026-12-02 (agent API token)"
  - `pool:` in [roles/spawn-server/tasks/spawn_proxmox_vms.yml](roles/spawn-server/tasks/spawn_proxmox_vms.yml)
  - [group_vars/all.example](group_vars/all.example)
  - a README roadmap line marked `[DONE]`
- **What the agent token can do:** `group_vars/all` holds the `agent@pve!ansible` token. It has:
  - VM privileges on the pool `service`
  - `Datastore.AllocateSpace` and `Datastore.Audit` on `/storage/Crucial_SSD`
  - `SDN.Use` on vmbr0
- **Uploads fail with it:** it has no `Datastore.AllocateTemplate`, so uploads fail with `403 Permission check failed (/storage/Crucial_SSD, Datastore.AllocateTemplate)`.
- **spawn.yml still works:** its upload step ([roles/spawn-server/tasks/upload_proxmox_images.yml](roles/spawn-server/tasks/upload_proxmox_images.yml)) lists the storage first and skips images the node already has. So the agent token works as long as someone has uploaded the image. jigglypuff and gastly both have the current debian-13 and ubuntu-26.04 builds.

## What to build

1. **`upload-images.yml` in the repo root, next to spawn.yml:**
   - `hosts: testing_servers`, `gather_facts: false`.
   - `vars_prompt` for the Proxmox username (not private, e.g. defaulting to `root@pam`) and the password (`private: true`).
   - `module_defaults` for `group/community.proxmox.proxmox` set to `api_user` and `api_password` from the prompts, plus `validate_certs: no` like spawn.yml. Don't set any `api_token_*` values, so the agent token in `group_vars/all` isn't used. The installed community.proxmox 2.1.0 supports `api_password` (and `api_otp`), see `.venv/collections/ansible_collections/community/proxmox/plugins/module_utils/proxmox.py`.
   - Reuse the existing tasks with `import_tasks: roles/spawn-server/tasks/upload_proxmox_images.yml`, only for hosts with `spawn_on_proxmox: true`. Those tasks run once and loop over the play's hosts, and they already check that each host's image has been built.

2. **Docs.** Change every "upload new images yourself" to point at the new command:
   - [docs/proxmox_cloud_images.md](docs/proxmox_cloud_images.md): the "Uploading a new image also needs..." paragraph and step 2 of "Updating an Image".
   - [docs/proxmox_api_token.md](docs/proxmox_api_token.md): the upload bullet under Notes.
   - README: a short "Uploading Images" section with the command, like the other usage sections.
   - CHANGELOG: add it to the existing "2026-12-02 (agent API token)" entry, or ask the user.

   Also document:
   - The login needs `Datastore.AllocateTemplate` and `Datastore.Audit` on the import storage. `root@pam` already has them. Any other PAM user also has to exist in Proxmox (`pveum user add <name>@pam`) and needs an ACL on the storage.
   - A login protected by a security key (WebAuthn) can't work through the API. The playbook doesn't ask for a TOTP code.

3. **Optional, ask the user first:** make spawn.yml fail early with a clear "run upload-images.yml" message when a host's image isn't on its node, instead of the raw 403.

## Testing

- Run `ansible-playbook --syntax-check` on the new playbook.
- You can't run the playbook yourself, because it needs the user's password at an interactive prompt.
  - Never ask the user to paste their password into the chat, and don't pass it with `-e`.
  - Ask the user to run it, e.g. `ansible-playbook -i inventories/demo/hosts upload-images.yml --limit service01.bestozvapes.com`. The images are already uploaded, so it should log in and skip the upload.
- To test a real upload you need an image the node doesn't have yet. Only with the user's OK:
  1. Hardlink-copy an image in `images/` under an obvious test name.
  2. Pass `-e` to override `proxmox_image_files`. Extra vars beat its `set_fact`.
  3. Have the user run the playbook.
  4. The user deletes the test file afterwards (in the Proxmox UI, Crucial_SSD > Import).
- Throwaway test hosts: `service01`–`03.bestozvapes.com` in `inventories/demo/` (gitignored host_vars, static IPs 10.1.4.111–113, Cloudflare off).

## Rules

- Follow [CLAUDE.md](CLAUDE.md): never read, grep or print `group_vars/all`.
- **One roadmap item per MR.** This playbook replaces the upload ability the agent token took away, so it probably belongs in the agent token MR. Ask the user before committing.
- Every patch gets a CHANGELOG entry. Review the diff with the user before committing, and don't commit or push unless asked.
- Lay out tasks as in [STYLEGUIDE.md](STYLEGUIDE.md).
- The Bash sandbox can't start on this machine (no nested user namespaces), so shell commands need `dangerouslyDisableSandbox`.
- Run playbooks from the venv (`source .venv/bin/activate`), and always with `--limit`.
- **Known gap, out of scope:** `validate_certs: no` means the password is sent without checking the server's certificate. Mention it, but don't change it unless the user asks.
