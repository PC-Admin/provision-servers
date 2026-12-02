# Ansible Style Guide

How tasks in this repo are laid out. When in doubt, match the file you're editing.

## Task key order

1. `name`
2. `delegate_to`
3. `become` (only if the task needs root)
4. The module and its arguments
5. `when`
6. Any other keywords, in this order: `loop` / `with_items`, `loop_control`, `until` / `delay` / `retries`, `async` / `poll`, `changed_when` / `failed_when`, `run_once`, `ignore_errors`
7. `tags`
8. `register`

```yaml
- name: Install necessary packages on target machine
  delegate_to: "{{ server_ipv4_final }}"
  become: true
  apt:
    pkg:
      - git
      - gpg
  when: ansible_facts['distribution_release'] in ['bookworm', 'trixie']
  until: apt_status is success
  delay: 6
  retries: 10
  tags: packages
  register: apt_status
```

## Where tasks run

- A task that touches something (the server or an API) states where it runs with `delegate_to`:
  - `localhost` for Proxmox, Cloudflare and DigitalOcean API calls. Older tasks use `127.0.0.1`, which does the same thing.
  - `"{{ server_ipv4_final }}"` for the server itself, or `"{{ server_ipv4 }}"` before the final IP is set.
- `set_fact`, `debug`, `assert` and `pause` don't need `delegate_to`.
- An API task that acts for every host runs once from localhost and loops over the play:

```yaml
- name: Start the new Proxmox VMs (sequentially)
  delegate_to: localhost
  community.proxmox.proxmox_kvm:
    api_host: "{{ proxmox_host }}"
    vmid: "{{ hostvars[item].vmid }}"
    node: "{{ hostvars[item].proxmox_node }}"
    state: started
  when: hostvars[item].vmid is defined
  loop: "{{ ansible_play_hosts }}"
  run_once: true
```

## Conditions

- Don't put `{{ }}` in a `when`.
- Pipe boolean variables through `| bool`: `when: spawn_on_proxmox | bool`.
- Put a single condition inline. Write several ANDed conditions as a list, or inline with each one in parentheses: `( a ) and ( b )`.
- Check the release against a list: `ansible_facts['distribution_release'] in ['jammy', 'resolute']`.
- `apt` tasks retry until they succeed (`until` / `delay: 6` / `retries: 10`, registered as `apt_status`), as in the first example.

## Names

- Use sentence case and say what the task does: `Set server hostname to the Server URL subdomain`.
- Add a suffix to tell related tasks apart: `(Ubuntu)`, `(Debian)`, `(1/3)`, `(sequentially)`.
- Leave names unquoted unless YAML needs the quotes.

## Values

- Indent with 2 spaces.
- Write booleans as `true` / `false`. Leave the few older `yes` / `no` values (such as `validate_certs: no`) as they are.
- Put Jinja in double quotes (`"{{ proxmox_host }}"`). Put regexes and file modes in single quotes (`regexp: '^#?DNS=.*$'`, `mode: '0644'`).
- Use `|` for multi-line commands.
- Give collection modules their full name, e.g. `community.general.cloudflare_dns`. Builtins appear in both short form (`apt`, `lineinfile`) and long form (`ansible.builtin.shell`); match the file you're editing.

## Files and comments

- Start each file with `---` and a blank line, and put one blank line between tasks.
- A role's `tasks/main.yml` is a list of `import_tasks`, each with a short `#` title above it:

```yaml
# Add Proxmox Disks
- import_tasks: "{{ role_path }}/tasks/add_proxmox_disks.yml"
  when: spawn_on_proxmox | bool
  tags: disks
```

- Explain why a task exists in a `#` line above it. Explain a single value with a comment at the end of its line: `validate_certs: no  # set this to yes in production if you have valid SSL certs`.
