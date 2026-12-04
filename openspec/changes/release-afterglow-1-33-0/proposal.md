# Afterglow 1.33.0

## Why

Publish the instance operations and usage approval changes that passed dev CI and prepare the authorized DMS Lab rollout.

## What Changes

Synchronize package and Helm metadata for minor release `1.33.0`. Include usage approval, schedule picker and topology updates, last boot, expiry warnings, disk allocation, and individual transitional-resource refresh. Exclude the separate uncommitted GPU monitoring changes.

The release includes additive SQL `111-instance-usage-approval`. Production needs an independently verified recovery point, operator dependencies and database/schema compatibility before cutover. Publication is not proof of a production rollout.
