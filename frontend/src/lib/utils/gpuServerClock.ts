export interface ServerClockResponse {
	server_time: string;
	timezone: 'UTC';
}

export interface ServerClockSample {
	serverMs: number;
	monotonicMs: number;
}

/** Timestamp the reply at mid-RTT. Unbounded latency would make a skew warning unreliable. */
export function sampleServerClock(body: ServerClockResponse, sent: number, received: number): ServerClockSample | null {
	const serverMs = Date.parse(body?.server_time);
	const rtt = received - sent;
	if (body?.timezone !== 'UTC' || !Number.isFinite(serverMs) || rtt < 0 || rtt > 4_000) return null;
	return { serverMs, monotonicMs: sent + rtt / 2 };
}

/** Use a monotonic clock to advance the server reading even if the device's wall clock changes. */
export function readServerClock(sample: ServerClockSample, monotonicMs: number, deviceMs: number) {
	const serverMs = sample.serverMs + (monotonicMs - sample.monotonicMs);
	return { serverMs, skewed: Math.abs(deviceMs - serverMs) > 5_000 };
}
