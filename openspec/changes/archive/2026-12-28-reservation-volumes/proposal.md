# Volumes for high-performance reservations, and volume clone

A person with a running booking can see the volumes of their own project in the booking dialog, attach one or make a new one, and learn how. Nova attaches only volumes of the server's own project, so a volume of another project is moved with a Cinder transfer for the time of the booking. The server refuses that move without explicit consent. External servers have no Cinder attachment and get copy instructions instead.

A new volume is created in the user's own project with their own token. The guest formats it once, only when the server ledger says that Afterglow created it, Cinder shows no other origin, and the disk itself is blank. A multiattach volume is never mounted with ext4 or XFS: it goes to a cluster file system provisioner, and is refused while none is registered. The provisioner itself is a separate change.

The volume pages can clone a volume and say whether several instances may attach it.

No cloud call, deployment or change of the existing OCFS2 path is in scope.
