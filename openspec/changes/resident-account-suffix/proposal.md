# Resolve booking accounts on the guest

When a managed booking cannot use its preferred Linux user because another account owns it, use a deterministic suffix. Apply this to external servers and resident OpenStack guests. Keep account ownership on the guest and commit the resolved account to the booking before enabling access. Do not adopt a foreign account, even at the fallback name. No API schema or migration changes.
