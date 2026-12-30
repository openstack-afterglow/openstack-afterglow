#!/bin/bash
# ISOLATED LAB ONLY. Runs the real systemd unit against a local HTTPS receiver on the path built by setup.sh and
# checks: capabilities, memory and CPU, no payload in memory or reports, a crash that no instance notices, the off file.
set -u
[ "$(hostname)" = tarsus-trafficlab ] || { echo 'refusing: not the lab VM' >&2; exit 1; }
cd "$(dirname "$0")/.."
ip link set tapa down; ip link set tapa name tapaaaaaaaa-11; ip link set tapaaaaaaaa-11 up
ip link set tapb down; ip link set tapb name tapbbbbbbbb-22; ip link set tapbbbbbbbb-22 up
id afterglow-traffic >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin afterglow-traffic
install -d /opt/afterglow-traffic /etc/afterglow-traffic
install -m 0644 agent.py bpf.py tap_counter.json /opt/afterglow-traffic/
install -m 0644 afterglow-traffic-agent.service /etc/systemd/system/
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
	-keyout /tmp/lab.key -out /etc/afterglow-traffic/ca.pem 2>/dev/null
chmod 0644 /etc/afterglow-traffic/ca.pem
(umask 077; openssl rand -hex 32 >/etc/afterglow-traffic/node-key)
echo '{"host_id":"lab","url":"https://localhost:8443","ca_file":"/etc/afterglow-traffic/ca.pem"}' >/etc/afterglow-traffic/agent.json
rm -f /etc/afterglow-traffic/off /tmp/reports.jsonl
cat >/tmp/receiver.py <<'P'
import http.server, ssl
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        open("/tmp/reports.jsonl", "ab").write(body + b"\n")
        self.send_response(202); self.end_headers(); self.wfile.write(b'{"collect":true}')
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 8443), H)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/etc/afterglow-traffic/ca.pem", "/tmp/lab.key")
s.socket = c.wrap_socket(s.socket, server_side=True); s.serve_forever()
P
pkill -f /tmp/receiver.py; python3 /tmp/receiver.py & receiver=$!
systemctl daemon-reload; systemctl reset-failed afterglow-traffic-agent; systemctl restart afterglow-traffic-agent; sleep 12
pid=$(systemctl show -p MainPID --value afterglow-traffic-agent)
[ "$pid" -gt 1 ] || { journalctl -u afterglow-traffic-agent --no-pager | tail -5; kill $receiver; exit 1; }
echo "user: $(ps -o user= -p "$pid")"; grep -E 'CapEff|NoNewPrivs' /proc/"$pid"/status; ss -lntup | grep -c "pid=$pid" || true
# A marker payload in both directions, for three minutes, next to a steady ping.
ip netns exec b sh -c 'while :; do head -c 200000 /dev/zero | tr "\0" "T" | sed "s/^/TARSUS-SECRET-PAYLOAD/" | nc -l -q1 8080 >/dev/null; done' & server=$!
ip netns exec a ping -i 0.1 -c 1800 10.9.0.2 >/tmp/ping.txt & ping=$!
for _ in $(seq 60); do echo TARSUS-SECRET-PAYLOAD | ip netns exec a nc -w1 10.9.0.2 8080 >/dev/null; sleep 1.5; done
echo "marker in reports: $(grep -c TARSUS-SECRET /tmp/reports.jsonl)"
gcore=$(python3 - "$pid" <<'P'
import re, sys
pid, found = sys.argv[1], 0
memory = open(f"/proc/{pid}/mem", "rb", 0)
for line in open(f"/proc/{pid}/maps"):
    low, high = (int(v, 16) for v in line.split()[0].split("-"))
    if " r" in line[:line.index("-") + 25]:
        try:
            memory.seek(low); found += memory.read(high - low).count(b"TARSUS-SECRET")
        except (OSError, ValueError, OverflowError):
            pass
print(found)
P
)
echo "marker in agent memory: $gcore"
grep -E 'VmRSS|VmHWM' /proc/"$pid"/status
systemctl show -p CPUUsageNSec -p MemoryCurrent -p MemoryPeak -p ActiveEnterTimestamp afterglow-traffic-agent; date
echo '--- kill -9'; kill -9 "$pid"; sleep 1; grep -c . /proc/net/packet; bpftool prog show | grep -c ag_tap || true
wait $ping; tail -2 /tmp/ping.txt
echo '--- off file'; systemctl reset-failed; systemctl restart afterglow-traffic-agent; sleep 11; bpftool prog show | grep -c ag_tap
touch /etc/afterglow-traffic/off; sleep 11; echo "programs after off: $(bpftool prog show | grep -c ag_tap)"
echo "reports: $(wc -l </tmp/reports.jsonl) lines, $(wc -c </tmp/reports.jsonl) bytes"; tail -1 /tmp/reports.jsonl | cut -c1-900
journalctl -u afterglow-traffic-agent --no-pager | tail -8
systemctl stop afterglow-traffic-agent; kill $server $receiver; pkill -f 'nc -l'; true
