# Bounded JWT clock-skew tolerance

## Why

Kolla HAProxy distributes API requests across controllers. A JWT issued by a controller whose clock is slightly ahead can be rejected by another controller because PyJWT validates `iat` with zero leeway. Both access and refresh rejection can end the browser session.

## What Changes

Allow `iat` at most 30 seconds in the future for Afterglow HS256 access and refresh JWTs. Keep expiration validation strict and reject malformed or farther-future `iat` claims. Log JWT rejection exception classes without token values.

## Scope

No session-store, signing-key, expiration, frontend, or deployment-topology changes. Controller time synchronization remains required; tolerance only absorbs bounded skew.

## Verification

Run the complete `backend/tests/test_auth_jwt.py` module. Review architecture and deployment documentation for the bounded tolerance and diagnostic behavior.
