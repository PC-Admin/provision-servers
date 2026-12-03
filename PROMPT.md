# Next task: let the agent copy its backups out to a vault it can't touch

## What the user asked for

> Could an agent be configured so that I setup the sync job manually to a store I trust and it can't access, then it can run the sync job?
>
> That way it could later delete it's own backups accidentally, but also opt into syncing them out before any major work.
>
> So it would be like:
> -> run a backup
> -> run a sync to the secondary backup store (that it can't remove!)
> -> Make potentially destructive changes
> -> Destructively destroy it's own backup
> -> Inform me about how bad it's fucked up and I restore it from the synced out location

This starts with research. Find out whether Proxmox Backup Server (PBS) can let the agent **start** a sync job the user set up, without giving it any way to read, change or delete what's in the vault. Then **STOP** and present the options with a recommendation, and build only what the user picks.


## Background, don't re-open these

- **PBS is the backup target.** On plain Proxmox (PVE) backup storage, whatever can make a backup can also delete it. The previous task built a PBS VM and connected it to PVE with a backup-only token. Read [docs/proxmox_backup_server.md](docs/proxmox_backup_server.md) first. It's the user's guide to all of this, and "Steps Done by Hand" has a table of what the agent can and can't do.
- **Verified on 2026-12-03, with the agent token (`agent@pve!ansible`) going through the PVE storage `pbs-agent`:**

  | Action | Result |
  |---|---|
  | Back up, list, restore | Works |
  | Delete a backup | PVE lets it through, then PBS refuses: `missing Datastore.Modify\|Datastore.Prune on /datastore/agent` |
  | vzdump with `prune-backups` | PVE 403, needs `Datastore.Allocate` on the storage |
  | PVE `prunebackups` endpoint (dry run and real) | PBS refuses it the same way |
  | Protect or unprotect a backup, including one root protected on PBS | Works. PBS only checks that the caller's token owns the backup group. |

- **Protection is not a lock.** The agent can unprotect anything in the backup groups its token owns, and the daily prune job then removes it if the retention settings don't keep it. That's why the user wants a vault.
- **Backups belong to VMIDs.** spawn.yml takes the lowest free VMID. A new pool VM that gets a deleted VM's ID inherits that ID's backups: it can list, restore, protect and unprotect them. This was demonstrated with VMID 104.
- **The agent has no PBS credentials today.** It only reaches PBS through the PVE storage `pbs-agent`, and PVE keeps that token's secret. PVE probably has no API to start a PBS sync job **(verify)**. If so, letting the agent start one means giving it a PBS API token of its own.


## Current state

- **Previous work not committed yet.**
  - Branch `proxmox-backup-server` holds the whole PBS feature, tested and uncommitted, and waiting for the user's review:
    - image-creator.py `pbs-4`
    - `image-files/`
    - spawn-server ISO support
    - `roles/proxmox-backup/`
    - `setup-proxmox-backup.yml`
    - docs and CHANGELOG
    - the example `inventories/test/*.example`
  - **Ask the user whether it's committed before you start.** This task is a new roadmap item, so it gets its own branch and MR (e.g. `pbs-vault-sync`), started from that work once it's committed.
  - The user's README roadmap edits are part of that branch, including the backup item marked [DONE].
- **PBS test VM**
  - **Where:**
    - `proxmox-backups.perthchat2.org`, at 10.1.4.114
    - VMID 103 on node `jigglypuff`, in the agent's pool `service`
    - Inventory `inventories/test/hosts`, which is gitignored, like its `host_vars`
  - **Access:** SSH as root with `~/.ssh/testing2024`. The user has set a root password for the web UI; don't ask for it.
  - **Version:** PBS 4.2.15.
  - **Datastore:** `agent`, on its own disk (scsi1, 32 GB, `/mnt/datastore/agent`).
  - **Pruning and GC:**
    - prune job `agent-prune`, daily: keep-last 3, keep-daily 7, keep-weekly 4, keep-monthly 6
    - garbage collection daily
  - **Users and tokens:**
    - user `pve-agent@pbs`, with ACL `DatastoreBackup` on `/datastore/agent`
    - its token `pve-agent@pbs!pve`, made by the user, with its own `DatastoreBackup` ACL. Its secret is only in PVE's storage config.
  - **Leftover data:** two test backups of VMID 104 are in the datastore.
  - **Trust:** the VM is a services-plane throwaway, not trustworthy. It's in the agent's pool, and root accepts the agent's key. See "Making It Trustworthy" in the doc.
- **PVE**
  - **Storage `pbs-agent`:** connects to datastore `agent` with token `pve-agent@pbs!pve`, retention "keep all".
  - **Agent token `agent@pve!ansible`** (in `group_vars/all`, never read it):
    - role `AgentUser` on `/pool/service`, which now also includes `VM.Config.CDROM` and `VM.Backup`
    - `PVEDatastoreUser` on `/storage/Crucial_SSD` and on `/storage/pbs-agent`
    - `PVESDNUser` on vmbr0
  - **`Crucial_SSD`** has backup content enabled. The user knows; it's their call.
- **Lab:**
  - Node `jigglypuff`: 10.1.3.206, storage `Crucial_SSD`.
  - Throwaway VMs: use `service01.bestozvapes.com` (10.1.4.111, `inventories/demo/hosts`, debian-13). It's removed at the moment; spawn it when you need it and remove it afterwards. A restored copy keeps the original's name, so delete restored copies by VMID before running remove.yml.
- **DNS:** only the `perthchat2.org` zone has a Cloudflare token. `matrix.perthchat2.org` is live. Only ever create or delete records you made.
- **Useful PBS tools:**
  - **JSON output:** `proxmox-backup-manager <thing> list --output-format json` works for datastore, user, acl, prune-job and sync-job. `cert info` has no JSON.
  - **API calls as root:** `proxmox-backup-debug api get|set|create|delete <api path> --param ...`, run on the PBS VM. It's handy for experiments, e.g. `api set /admin/datastore/agent/protected --backup-type vm --backup-id 104 --backup-time <epoch> --protected true`.
  - **Local sync jobs exist:** `proxmox-backup-manager sync-job create <id> --store <target> --remote-store <source>`. `--remote` is optional, so it can sync between datastores on the same PBS. It also has `--owner`, `--ns`, `--group-filter` and `--max-depth`.


## Questions to answer first

Settle these from the PBS source (`src/api2/admin/sync.rs`, `src/api2/config/sync.rs`, `pbs-api-types`), the PBS docs (user management, sync jobs, the ransomware protection section), and then by testing on the PBS VM. Mark each answer as read or tested.

1. **Who can run an existing sync job** (`POST /admin/sync/{id}/run`)?
   - From memory, unverified: PBS checks the same things as for changing the job:
     - `Datastore.Backup` and `Datastore.Audit` on the target
     - plus being the job's `owner`, or `Datastore.Modify` on the target
     - plus `Datastore.Read` on a local source, or `Remote.Read` on a remote
   - If that's right:
     - **Owner is the agent's token:** the vault copies belong to the agent. With no `Prune` or `Modify` there, it can't delete them, but it can unprotect, read and restore them, and maybe write new backups straight into the vault. Is that acceptable?
     - **Owner is root:** the runner needs `Datastore.Modify` on the vault, which includes deleting. Not acceptable.
   - Find the smallest set of privileges that can start the job, and list everything else that set allows.
2. **Push jobs.** PBS 4 can push a datastore to a remote PBS. Check two things:
   - who can start a push job;
   - whether it writes with the remote's stored credentials (the user's) instead of the runner's.

   If starting it only needs privileges on the source side, this may be the clean answer.
3. **`remove-vanished`** must be off. Otherwise a sync after the agent deletes its own backups also deletes the vault copies. Check that whoever starts the job can't switch it on for that run.
4. **Scope.** Check whether a job can be limited to the agent's groups (`--group-filter`, `--ns`), so the agent can't use it to copy anything else.
5. **Abuse.** Check whether running the job over and over can fill the vault. Deduplication helps, and the vault has its own disk and prune job. Also check whether the vault's prune job then removes good copies, the way the agent's own prune job does.
6. **Fallback without an agent trigger.** The vault side pulls on a schedule, e.g. every 15 minutes, using a read-only token (`DatastoreReader` on `/datastore/agent`). This is the setup Proxmox recommends against ransomware. The open problem is how the agent confirms its backup reached the vault, when it can't see the vault.
7. **Confirming the copy.** Check whether the agent can read the log of a sync task it started (`/nodes/localhost/tasks/{upid}/log`, as the task's owner), so it can confirm its snapshot was copied without any access to the vault.


## Where the vault lives (ask the user)

- **On the same PBS VM, as a second datastore on its own disk (scsi2).** Today the agent can destroy it, as it can destroy the whole VM, and root accepts its key. This only works once that PBS is handed over to the platform plane:
  - out of the pool
  - the user's own key for root
  - root password and 2FA
- **On a second PBS on the platform plane,** cleaner. It can be spawned the same way and then handed over. For testing, a throwaway second PBS is fine, as long as the report says it isn't trustworthy.


## Design sketch, to confirm after the research

- **Done by the user, by hand:**
  - the vault datastore
  - the sync job, with `remove-vanished` off, an owner according to question 1, and a filter for the agent's groups
  - a prune job on the vault with longer retention
  - a PBS token for the agent with only the privileges questions 1 and 2 show it needs
  - that token's secret in `group_vars/all`. Propose the variable names, and add them to [group_vars/all.example](group_vars/all.example).
  - for restores from the vault, a PVE storage entry such as `pbs-vault`, which the agent token has no ACL on. Check the agent can't see it.
- **Done by this repo:**
  - a playbook the agent runs before risky work. It backs a VM up through PVE with the agent token, starts the sync job through the PBS API (`Authorization: PBSAPIToken=<user>@<realm>!<token>:<secret>`), waits for the task, and checks its log for the snapshot.
  - docs (a new section in [docs/proxmox_backup_server.md](docs/proxmox_backup_server.md), or a new doc), a CHANGELOG entry, and a README roadmap line
- **Decision for the user:** the user said accidental deletion of the agent's own backups is acceptable once copies are in the vault. Ask whether the agent should get `Datastore.Prune` or `Modify` on its own datastore `agent`, or stay backup-only. Default to backup-only.


## Steps and checkpoints

0. Ask whether the `proxmox-backup-server` work is committed. Create the new branch.
1. **Research questions 1–7 on paper.** Write the answers down with their sources.
2. **STOP.** Present the options with a recommendation:
   - which job runs: agent-run local sync, push, or scheduled pull from a second PBS
   - where the vault lives
   - whether the agent may delete on its own datastore

   The user picks.
3. **Experiment on the test PBS** to confirm the answers.
   - Tokens:
     - Ask the user to create any PBS token whose secret you'll need, and to put the secret in `group_vars/all`.
     - Never generate a token yourself in a way that prints its secret.
     - You can change a token's ACLs over SSH as root (`proxmox-backup-manager acl update ...`) without seeing its secret.
   - Throwaway datastores: a directory such as `/mnt/datastore/vault-test` is fine for experiments. Delete what you create afterwards.
4. **Build** what the user picked: playbook, docs, CHANGELOG, README.
5. **Test round,** and report a pass/fail table.

   | # | Test | Expected |
   |---|---|---|
   | 1 | Agent: back up a throwaway VM, start the sync job, read its task log | Works, and the snapshot is in the vault (check as root) |
   | 2 | Agent's PBS token: change, create or delete sync jobs, or start other jobs | Refused |
   | 3 | Agent's PBS token: list, read, restore, protect, unprotect, prune or delete in the vault | Refused, or exactly what question 1 said, written down |
   | 4 | Agent, through PVE: see or use the vault storage | Not visible |
   | 5 | Agent deletes its own backup (if allowed), then syncs again | The vault copy stays |
   | 6 | Starting the job with `remove-vanished` or another owner, if the API takes them | Refused or ignored |
   | 7 | User restores the VM from the vault | Works |
   | 8 | Vault prune and GC jobs | Run, and keep the copies the retention says |
   | 9 | The user's whole scenario end to end, on a throwaway VM | Matches the 5 steps the user listed |

6. **Wrap up.**
   - Review the diff with the user. Don't commit or push unless asked.
   - Clean up:
     - temporary helper playbooks in the repo root (the previous task used `check-*.yml` files)
     - throwaway VMs
     - test tokens and datastores


## Loose ends from the previous task

Not part of this task unless the user says so:

- remove.yml doesn't remove known_hosts entries. The user dropped this roadmap line.
- The "Set VM cores/memory" task in `roles/spawn-server/tasks/spawn_proxmox_vms.yml` uses POST `/config`. That returns 200 and runs the change in a background task, so a 403 there would go unnoticed. The ISO removal was switched to PUT for this reason.
- [docs/proxmox_api_token.md](docs/proxmox_api_token.md) step 3 has a stray `pveum acl delete /pool/agents ...` line.
- The PBS ISO's filename doesn't change when the answer file, first-boot script or SSH key change. A rebuild means deleting it in `images/` and on the node.
- The reused-VMID roadmap item now also covers backups, as described above.
- The auto mode classifier blocks Claude from running the downloaded `proxmox-auto-install-assistant`, so the user builds the PBS ISO themselves.


## Rules

- Follow [CLAUDE.md](CLAUDE.md): never read, grep or print `group_vars/all`. Ask the user for anything you think you need from it.
- **Keep secrets out of your context:** PBS and PVE token secrets, the root password and the user's Proxmox password.
- **Packaging:** one roadmap item per MR, and every patch gets a CHANGELOG entry. Lay out tasks as in [STYLEGUIDE.md](STYLEGUIDE.md).
- **Manual steps go in the docs:** any command the user has to run by hand also goes in the docs, with why it's needed and what happens without it.
- **Committing:** review the diff with the user before committing. Don't commit or push unless asked.
- **Running playbooks:** always from the venv (`source .venv/bin/activate`), and always with `--limit`. The prod inventory has live servers; don't touch it.
- **Sandbox:** it can't start on this machine (no nested user namespaces), so shell commands need `dangerouslyDisableSandbox`. `ansible-playbook` goes through the normal permission prompt.
- **Simple over clever:** the user prefers simple, conventional fixes that read like the rest of the repo. When a step needs a workaround, say so and offer the plain option first.
