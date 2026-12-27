#!/bin/bash
# No pulls, networking, host packages, GPUs or systemd required. Runs the production script against fake APT/systemd.
set -euo pipefail
cd "$(dirname "$0")/.."
for release in 22.04 24.04; do
    docker run --rm --pull=never --network none --label 'purpose=AgentOS test' \
        --name "tarsus-external-dcgm-${release//./}-$$" \
        -v "$PWD/backend/app/data/install-external-dcgm.sh:/installer:ro" \
        -v "$PWD/scripts/test-external-dcgm-guest.sh:/test:ro" "ubuntu:$release" bash /test
done
