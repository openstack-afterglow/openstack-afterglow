#!/bin/sh
# ISOLATED LAB ONLY. Rebuilds the compute node's hybrid path with two fake instances:
#   ns a -- tapA -- qbrA (iptables + conntrack) -- qvbA/qvoA -- br-int -- qvoB/qvbB -- qbrB -- tapB -- ns b
set -eu
[ "$(hostname)" = tarsus-trafficlab ] || { echo 'refusing: not the lab VM' >&2; exit 1; }
modprobe -a openvswitch br_netfilter pktgen nf_conntrack
sysctl -qw net.bridge.bridge-nf-call-iptables=1 net.bridge.bridge-nf-call-ip6tables=1 kernel.bpf_stats_enabled=0
ovs-vsctl --may-exist add-br br-int
for x in a b; do
	ip netns del "$x" 2>/dev/null || true
	for i in tap$x qbr$x qvo$x; do ip link del "$i" 2>/dev/null || true; done
	ovs-vsctl --if-exists del-port br-int qvo$x
done
sleep 1
n=1
for x in a b; do
	ip netns add $x
	ip link add tap$x type veth peer name eth0 netns $x
	ip link add qvb$x type veth peer name qvo$x
	ip link add qbr$x type bridge
	ip link set tap$x address fe:16:3e:00:00:0$n
	ip netns exec $x ip link set eth0 address fa:16:3e:00:00:0$n
	ip link set tap$x master qbr$x; ip link set qvb$x master qbr$x
	for i in tap$x qvb$x qvo$x qbr$x; do ip link set $i up; done
	ovs-vsctl add-port br-int qvo$x tag=1
	ip netns exec $x ip addr add 10.9.0.$n/24 dev eth0
	ip netns exec $x ip -6 addr add fd09::$n/64 dev eth0 nodad
	ip netns exec $x ip link set eth0 up; ip netns exec $x ip link set lo up
	n=$((n + 1))
done
iptables -F FORWARD
iptables -A FORWARD -m physdev --physdev-is-bridged -m state --state RELATED,ESTABLISHED -j ACCEPT
iptables -A FORWARD -m physdev --physdev-is-bridged -j ACCEPT
sleep 2
ip netns exec a ping -c2 -W2 10.9.0.2 | tail -2
