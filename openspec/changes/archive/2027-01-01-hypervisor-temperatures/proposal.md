# Hypervisor temperatures and GPU readings

Show host temperatures and GPU temperature/utilization, current value and one-hour trend, in the administrator hypervisor table and its expanded row.

Host temperatures come from the node exporters Prometheus already scrapes. Passthrough GPUs are bound to vfio-pci, so only a DCGM exporter inside the owning VM can read them; its series are joined to the hypervisor through the Nova server. GPUs without a reading carry a reason and unallocated GPUs are named as not measurable. Nothing is estimated.

One new administrator-only read, `GET /api/v1/admin/host-sensors`, with a fixed number of Prometheus queries and a snapshot shared by all administrators. No configuration, schema or dependency change. External and resident GPU servers are out of scope: this page does not list them.
