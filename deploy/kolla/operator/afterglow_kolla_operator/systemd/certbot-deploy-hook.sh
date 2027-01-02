#!/bin/sh
# certbot runs every executable in renewal-hooks/deploy after a successful renewal.
# Start the sync without blocking certbot; its result is the unit's status.
exec systemctl start --no-block afterglow-haproxy-cert-sync.service
