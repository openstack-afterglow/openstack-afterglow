## Implementation

- [x] `composer-options` for an instance that keeps its GPUs, with its own host and allocation counted as free
- [x] `vcpus` and `ram_mb` resolved on the server, created through the composition service and waited for; `flavor_id` unchanged
- [x] Separate vCPU and memory controls that share the composer's component, with current and new values and reasons
- [x] `ConfirmTextField` in every dialog that asks for typed text
- [x] API and component tests: odd current size, quota and host limits, a flavor not ready yet, an old client
- [x] Nine locales, tutorial steps, experience catalogue, API and user documentation, changelog

## Not verified

- Real Keystone, Nova and Placement. The first change to a new combination on a real deployment is still to be tried.
