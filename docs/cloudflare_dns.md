## Cloudflare DNS

spawn.yml can create the DNS records for each server in Cloudflare, and remove.yml can delete them. It's turned on for each host in its inventory file:

| Variable | Meaning |
|---|---|
| `cloudflare_dns` | `true` to manage the host's DNS records in Cloudflare. If it's `false`, spawn.yml prints the records to create yourself. |
| `cloudflare_zone_name` | The Cloudflare zone (domain) the records go in, e.g. `testing.org`. |
| `server_subdomains` | The names to create in that zone, e.g. `[ 'matrix', 'element' ]`. |

spawn.yml creates an A record for each name, pointing to the server's static IP (`static_ipv4_with_mask`) or the IP it got over DHCP. It only creates AAAA records for servers with no IPv4 address. The records have a TTL of 2 minutes and aren't proxied.

The playbooks log in to Cloudflare with an API token. Cloudflare can limit a token to whole zones, but not to single records, so this uses a separate token for each zone. A leaked token then only exposes the one zone.


## Create a Token

Create one token for each zone you use:

1) In the Cloudflare dashboard, go to My Profile > API Tokens > Create Token, and create a custom token (not one from a template).

2) Give the token a name, e.g. `provision-servers`.

3) Under Policies, set the zone to Include > Specific zone > your zone. Use only one zone per token.

4) In the permission groups, open "DNS & Zones" and tick Read and Edit for DNS. No other permissions are needed.

![The Cloudflare token form, with Include > Specific zone > perthchat2.org and DNS: Read + Edit](cloudflare_api_token.png)

5) Optionally, harden the token further down the same page:
   - Client IP Address Filtering: only accept the token from the public IP address you run the playbooks from.
   - TTL: give the token an end date. Once it expires the Cloudflare tasks fail, and you need to create a new token.

6) Create the token and copy it. Cloudflare only shows it once.


## Add the Tokens to `group_vars/all`

Add each token to the `cloudflare_api_tokens` dictionary in [group_vars/all](../group_vars/all), under its zone. The zone has to match `cloudflare_zone_name` exactly:
```
cloudflare_api_tokens:
  testing.org: "<< Cloudflare API Token for testing.org >>"
  bestozvapes.com: "<< Cloudflare API Token for bestozvapes.com >>"
```

spawn.yml and remove.yml check this first. They fail on any host with `cloudflare_dns: true` whose zone has no token, before creating or deleting its server.


## Notes

- remove.yml deletes every A and AAAA record with the names in `server_subdomains`, including any records the playbook didn't create.

- To only delete a server's DNS records, run remove.yml with `--tags cloudflare-dns`. To delete a server but leave its DNS records alone, use `--skip-tags cloudflare-dns`. This also works for a zone you have no token for.
