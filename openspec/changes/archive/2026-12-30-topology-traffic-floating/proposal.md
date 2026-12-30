# Floating IPs and traffic on the topology workbench

The single-canvas workbench only marks floating IPs with a badge and shows rates as raw text for networks.

- Floating IPs are devices of the picture: an address chip on the owner's card, unattached addresses on the external network, a highlighted path external network → router → switch → owner, and an entry in search, device list and inspector. One button hides them.
- Links take width and colour from measured rates, and dashes and arrows show the direction that carries more. The inspector shows receive/send and a sparkline. One button turns it off.
- Measured means `GET /networks/topology/traffic` as polled by the pages today. Router links, multi-NIC instances without per-port samples and anything else without a sample are drawn as not measured, never estimated.
- No new endpoint and no new polling. The network history endpoint is read once when a network is selected.

Out of scope: packet-metadata flow analytics (`feat/network-analytics`). `TopologyWorkbench` takes an optional `insight` snippet for it.
