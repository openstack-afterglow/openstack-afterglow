# Reservation VPN readiness

Private residents need a fixed IPv4 that the management worker can verify and reach, independently of the user's VPN. A private-only resident must not appear usable or receive booking SSH grants while the reservation VPN is unavailable. Direct access behavior stays unchanged by default.

This change does not provision Waygate resources until Waygate can support externally scoped reservation owners and durable managed gateway operations. See `docs/reservation-vpn.md` for the integration requirements and unresolved work.
