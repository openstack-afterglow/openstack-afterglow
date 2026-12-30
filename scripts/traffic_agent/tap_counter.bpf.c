/* SPDX-License-Identifier: GPL-2.0
 *
 * Per-instance traffic counters from packet HEADERS on an instance tap.
 *
 * Default build: a socket filter that returns 0 for every packet, so no packet
 * is ever queued to user space and the instance's own packets are untouched.
 * -DHOOK_TC builds the same counter for a tc/tcx hook. It exists only for the
 * overhead comparison in docs/adr/0005 and is not shipped.
 *
 * Read: Ethernet addresses and type, IPv4/IPv6 addresses and protocol, the
 * TCP/UDP port pair and the TCP flags byte. Nothing after the L4 header.
 * The ephemeral port of a conversation is dropped here and never exported.
 */
#include <linux/bpf.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <bpf/bpf_endian.h>
#include <bpf/bpf_helpers.h>

#define DETAIL_ENTRIES 16384 /* per generation, for the whole node */
#define MAX_PORTS 256
#define PORT_QUOTA 1024 /* new detail keys per tap and generation */

#define F_LOCAL 1    /* the service port is on the instance */
#define F_OVERFLOW 2 /* peer and port folded: quota or map full */
#define F_GROUP 4    /* broadcast/multicast: the sender is not recorded */
#define F_PRIVATE 8  /* overflow only: the folded peer was a private address */

struct key {
	__u32 ifindex;
	__u8 family; /* 4, 6, or 0 for other ethertypes */
	__u8 proto;
	__u8 flags;
	__u8 pad;
	__u16 port; /* host order */
	__u16 pad2;
	__u8 peer[16];
};

struct value {
	__u64 in_packets, in_bytes, out_packets, out_bytes;
	__u32 syn_in, syn_out, synack_in, synack_out, rst_in, rst_out;
};

struct port {
	__u8 mac[6];
	__u16 pad;
	__u32 entries; /* new keys since the agent last took the counters */
};

struct state {
	__u32 active;      /* generation the program writes */
	__u32 sample_mask; /* 0: every packet; 2^n-1: one in 2^n, scaled back */
};

struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, DETAIL_ENTRIES);
	__type(key, struct key);
	__type(value, struct value);
} detail0 SEC(".maps"), detail1 SEC(".maps");

struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, MAX_PORTS);
	__type(key, __u32);
	__type(value, struct port);
} ports SEC(".maps");

struct {
	__uint(type, BPF_MAP_TYPE_ARRAY);
	__uint(max_entries, 1);
	__type(key, __u32);
	__type(value, struct state);
} states SEC(".maps");

/* 0: malformed/short headers, 1: could not be stored at all, 2: packets seen */
struct {
	__uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
	__uint(max_entries, 3);
	__type(key, __u32);
	__type(value, __u64);
} health SEC(".maps");

#ifdef HOOK_TC
#define PASS -1 /* TC_ACT_UNSPEC / TCX_NEXT */
#else
#define PASS 0 /* never queue the packet to this socket */
#endif

static __always_inline void count_health(__u32 index)
{
	__u64 *value = bpf_map_lookup_elem(&health, &index);
	if (value)
		*value += 1;
}

/* The first octet is not compared: libvirt replaces it on the tap, where the agent reads the address. */
static __always_inline int same_mac(const __u8 *a, const __u8 *b)
{
	return !(a[0] & 1) && a[1] == b[1] && a[2] == b[2] && a[3] == b[3] && a[4] == b[4] && a[5] == b[5];
}

static __always_inline int private_peer(const struct key *key)
{
	const __u8 *p = key->peer;
	if (key->family == 4)
		return p[0] == 10 || (p[0] == 172 && (p[1] & 0xf0) == 16) || (p[0] == 192 && p[1] == 168) ||
		       (p[0] == 100 && (p[1] & 0xc0) == 64) || (p[0] == 169 && p[1] == 254);
	return (p[0] & 0xfe) == 0xfc || (p[0] == 0xfe && (p[1] & 0xc0) == 0x80);
}

static __always_inline struct value *lookup(__u32 active, struct key *key)
{
	return active ? bpf_map_lookup_elem(&detail1, key) : bpf_map_lookup_elem(&detail0, key);
}

static __always_inline void insert(__u32 active, struct key *key)
{
	struct value zero = {};
	if (active)
		bpf_map_update_elem(&detail1, key, &zero, BPF_NOEXIST);
	else
		bpf_map_update_elem(&detail0, key, &zero, BPF_NOEXIST);
}

static __always_inline int count(struct __sk_buff *skb, int to_instance)
{
	__u32 zero = 0, ifindex = skb->ifindex;
	struct port *port = bpf_map_lookup_elem(&ports, &ifindex);
	struct state *state = bpf_map_lookup_elem(&states, &zero);
	if (!port || !state)
		return PASS;
	count_health(2);
	__u32 mask = state->sample_mask;
	if (mask && (bpf_get_prandom_u32() & mask))
		return PASS;

	__u8 head[34];
	if (bpf_skb_load_bytes(skb, 0, head, sizeof(head)) < 0) {
		count_health(0);
		return PASS;
	}
	struct key key = {.ifindex = ifindex};
	const __u8 *ours = to_instance ? head : head + 6;
	if (!same_mac(ours, port->mac)) {
		/* Flooded unicast belongs to somebody else: not counted. */
		if (!to_instance || !(head[0] & 1))
			return PASS;
		key.flags = F_GROUP;
	}
	__u16 type = (__u16)head[12] << 8 | head[13];
	__u32 l4 = 0;
	if (type == ETH_P_IP && (head[14] >> 4) == 4) {
		key.family = 4;
		key.proto = head[23];
		l4 = 14 + (head[14] & 15) * 4;
		if (((head[20] & 0x1f) | head[21]) != 0)
			l4 = 0; /* later fragment: no L4 header */
		if (!(key.flags & F_GROUP))
			__builtin_memcpy(key.peer, to_instance ? head + 26 : head + 30, 4);
	} else if (type == ETH_P_IPV6 && (head[14] >> 4) == 6) {
		key.family = 6;
		key.proto = head[20];
		l4 = 54;
		if (!(key.flags & F_GROUP) && bpf_skb_load_bytes(skb, to_instance ? 22 : 38, key.peer, 16) < 0) {
			count_health(0);
			return PASS;
		}
		/* At most two extension headers; longer chains keep that protocol number. */
		for (int i = 0; i < 2; i++) {
			__u8 ext[4];
			if (key.proto != 0 && key.proto != 43 && key.proto != 44 && key.proto != 60)
				break;
			if (bpf_skb_load_bytes(skb, l4, ext, sizeof(ext)) < 0) {
				l4 = 0;
				break;
			}
			__u8 fragment = key.proto == 44;
			key.proto = ext[0];
			if (fragment && (ext[2] | (ext[3] & 0xf8))) {
				l4 = 0;
				break;
			}
			l4 += fragment ? 8 : ((__u32)ext[1] + 1) * 8;
		}
	}

	__u8 tcp_flags = 0;
	__u32 header = l4;
	if (l4 && !(key.flags & F_GROUP) && (key.proto == 6 || key.proto == 17)) {
		__u8 pair[4];
		if (bpf_skb_load_bytes(skb, l4, pair, sizeof(pair)) == 0) {
			__u16 source = (__u16)pair[0] << 8 | pair[1];
			__u16 target = (__u16)pair[2] << 8 | pair[3];
			__u16 local = to_instance ? target : source;
			__u16 remote = to_instance ? source : target;
			/* The lower port is the service; two high ports have no service. */
			key.port = local <= remote ? local : remote;
			if (key.port >= 32768)
				key.port = 0;
			else if (local <= remote)
				key.flags |= F_LOCAL;
		}
		if (key.proto == 6) {
			__u8 bits[2];
			if (bpf_skb_load_bytes(skb, l4 + 12, bits, sizeof(bits)) == 0) {
				tcp_flags = bits[1];
				header += (bits[0] >> 4) * 4;
			}
		} else {
			header += 8;
		}
	}

	/* Offloaded super-packets are reported as the packets a wire would carry. */
	__u64 packets = 1, bytes = skb->len;
	__u32 gso = skb->gso_size;
	if (gso && header && skb->len > header) {
		packets = (skb->len - header + gso - 1) / gso;
		bytes += (packets - 1) * header;
	}
	packets *= mask + 1;
	bytes *= mask + 1;

	__u32 active = state->active & 1;
	struct value *value = lookup(active, &key);
	if (!value && port->entries < PORT_QUOTA) {
		__sync_fetch_and_add(&port->entries, 1);
		insert(active, &key);
		value = lookup(active, &key);
	}
	if (!value) {
		if (!(key.flags & F_GROUP) && private_peer(&key))
			key.flags |= F_PRIVATE;
		key.flags = (key.flags & (F_GROUP | F_PRIVATE)) | F_OVERFLOW;
		key.port = 0;
		__builtin_memset(key.peer, 0, sizeof(key.peer));
		if (key.proto != 6 && key.proto != 17 && key.proto != 1 && key.proto != 58)
			key.proto = 255;
		value = lookup(active, &key);
		if (!value) {
			insert(active, &key);
			value = lookup(active, &key);
		}
		if (!value) {
			count_health(1);
			return PASS;
		}
	}
	__u32 weight = mask + 1;
	if (to_instance) {
		__sync_fetch_and_add(&value->in_packets, packets);
		__sync_fetch_and_add(&value->in_bytes, bytes);
	} else {
		__sync_fetch_and_add(&value->out_packets, packets);
		__sync_fetch_and_add(&value->out_bytes, bytes);
	}
	if (tcp_flags & 0x06) {
		__u32 *counter;
		if (tcp_flags & 0x04)
			counter = to_instance ? &value->rst_in : &value->rst_out;
		else if (tcp_flags & 0x10)
			counter = to_instance ? &value->synack_in : &value->synack_out;
		else
			counter = to_instance ? &value->syn_in : &value->syn_out;
		__sync_fetch_and_add(counter, weight);
	}
	return PASS;
}

#ifdef HOOK_TC
SEC("tcx/ingress")
int from_instance(struct __sk_buff *skb)
{
	return count(skb, 0);
}

SEC("tcx/egress")
int to_instance(struct __sk_buff *skb)
{
	return count(skb, 1);
}
#else
SEC("socket")
int tap_counter(struct __sk_buff *skb)
{
	/* Two copies with constant offsets: without CAP_PERFMON the verifier refuses variable pointer arithmetic. */
	if (skb->pkt_type == PACKET_OUTGOING)
		return count(skb, 1);
	return count(skb, 0);
}
#endif

char LICENSE[] SEC("license") = "GPL";
