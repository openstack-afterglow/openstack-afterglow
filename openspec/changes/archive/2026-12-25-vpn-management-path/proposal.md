# Management path for private-only GPU residents

## Why

A resident instance registered with `vpn_only` never became ready in production. Management SSH went to the tenant
address, which the controllers cannot route to; the creation path attached a floating IP that nobody recorded; and the
project's default security group kept SSH closed. Existing tests replaced the creation path and missed all three.

## What changes

- Afterglow owns one floating IP on an explicitly named external network and one security group per private-only
  managed resident. The address is used for its own SSH only; people are given the private address.
- `[reservation_vpn] management_network_id` and `management_source_cidrs` are required to register one.
- Both resources are found by the resident ID they carry in Neutron, so there is no migration.
- Security groups that admit SSH or an extra port from outside the gateway side are refused, or left out when they were
  added by default.
- An ordinary managed resident whose groups admit no SSH says so instead of staying "starting".

## Out of scope

- Linked instances: Neutron is still never changed for them.
- Limiting the group to the single gateway address instead of the instance's subnet.
