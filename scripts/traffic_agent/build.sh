#!/bin/sh
# Rebuild tap_counter.json after changing tap_counter.bpf.c. Needs clang and libbpf headers (Ubuntu 24.04:
# apt-get install clang libbpf-dev). Compute nodes only receive the result. The backend test compares the hash.
set -eu
cd "$(dirname "$0")"
exec python3 build.py tap_counter.json
