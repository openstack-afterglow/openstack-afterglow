## Implementation

- [x] SQL 140, manifest, bootstrap and settings with an empty default
- [x] Address policy: allow list, deny list that wins, special addresses, own infrastructure, servers and floating IPs of this cloud, refusal when a lookup fails, check before every connection
- [x] Host key confirmation and pinning, check, add, check again, removal and removal of an unreachable server
- [x] One capability function for backend and dashboard; refusal of everything that needs OpenStack
- [x] Bookings, GPU selection, usage, packages and reboot over SSH
- [x] Wizard, detail and removal dialog, nine locales
- [x] Policy bypass, host key, cross-domain, rate limit and race tests; container with real sshd and systemd; MariaDB and MySQL bootstrap
- [x] User guide, API, administrator guide, changelog, architecture

## Not verified

- A real bare-metal server, a real GPU driver and a real reboot.
- The infrastructure lookup against a real Keystone, Nova and Neutron, and the names of real Nova service hosts from the controllers.
