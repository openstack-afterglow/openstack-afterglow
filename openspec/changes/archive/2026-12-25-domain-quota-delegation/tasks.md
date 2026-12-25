# Tasks

- [x] Backup count and per-volume size in the shared quota fields, with use and the derived backup capacity.
- [x] Growth-only checks, explicit handling of unlimited values, confirmed limits below the allocation.
- [x] Definite refusals per service without a domain fence; explicit retry of the unfinished services.
- [x] Activity log entries for domain limits, defaults, manager edits and administrator exceptions.
- [x] Administrator page that starts from the domains; manager page with the remaining room; nine locales.
- [x] Tests with fake OpenStack clients and a real MariaDB, documentation, changelog, experience catalogue.

## Not included

- A manager request for a higher native domain limit. It needs a durable table; the GPU request flow is unchanged.
- Limits per volume type.

## Not verified

- Real Nova, Cinder, Neutron and Manila, and a real browser session.
