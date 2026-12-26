# Durable Stampede GPU admission

A read-only quota check cannot serialize Nova creates across Drover workers and Afterglow replicas. Add a reservation authenticated with the shared service token: a one-server reservation with a globally single-use provisioning key. Serialize reservation decisions in MariaDB, including ordinary Afterglow GPU creates. Use verified GPU flavor requirements, current native usage, domain pool, project cap, and project GPU quota; do not guess missing policy or inventory.

Retain reservations through uncertain submission and never expire by age. Drover has no release endpoint: reconcile against the project and Nova server marker only when the server contributes to live quota usage. Retain terminal keys. Direct creation must safely distinguish undispatched work from possibly submitted work. Physical fit is separate and Nova remains the final scheduler.
