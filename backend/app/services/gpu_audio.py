"""The HDMI audio function of a GPU in approved profiles and PCI alias requests.

Nova claims every PCI alias on its own, so ``gpu:1,gpu-audio:1`` may take the two functions from different
cards. Both functions of one card share an IOMMU group, and the second GPU on that host then cannot start.
A profile loses its audio function one GPU model at a time. ``detached_audio`` keeps the earlier request, for
three reasons: flavor IDs and reservation fingerprints are digests of it and must not change, servers that still
have the audio function must stay countable, and it is the way back.
"""

from __future__ import annotations

from app.models.flavor_automation import alias_counts

ALIAS_SPEC = "pci_passthrough:alias"


def is_audio(name: str, resource: str = "") -> bool:
    """A companion is not automatically an audio function."""
    if "audio" in name.lower():
        return True
    from app.services.gpu_inventory import PCI_DEVICE_MAP

    parts = resource.split("_")
    device = PCI_DEVICE_MAP.get(parts[2], {}).get(parts[3]) if len(parts) == 4 else None
    return isinstance(device, dict) and device.get("is_audio") is True


def attached(profile) -> dict[str, str]:
    """Audio aliases that the profile requests now, with their resource classes."""
    return {
        name: resource
        for name, resource in profile["alias_resource_classes"].items()
        if resource != profile["resource_class"] and is_audio(name, resource)
    }


def known(profile) -> dict[str, str]:
    """Audio aliases that servers of this profile may have, also after the profile lost them."""
    return attached(profile) | (profile.get("detached_audio") or {}).get("alias_resource_classes", {})


def without(alias: str, names) -> str:
    """``alias`` without ``names``; order and counts of the other entries stay."""
    entries = [entry.strip() for entry in alias.split(",")]
    return ",".join(entry for entry in entries if entry.rpartition(":")[0] not in names)


def scaled(alias: str, count: int) -> str:
    return ",".join(f"{name}:{amount * count}" for name, amount in alias_counts({ALIAS_SPEC: alias}).items())


def _requirements(alias, resources):
    result = {}
    for name, amount in alias_counts({ALIAS_SPEC: alias}).items():
        result[resources[name]] = result.get(resources[name], 0) + amount
    return result


def _with_alias(profile, alias, resources):
    result = {key: value for key, value in profile.items() if key != "detached_audio"}
    result["extra_specs"] = {**profile["extra_specs"], ALIAS_SPEC: alias}
    result["alias_resource_classes"] = resources
    result["resource_requirements"] = _requirements(alias, resources)
    return result


def with_audio(profile):
    """The profile as it was before its audio function was removed; any other profile unchanged."""
    record = profile.get("detached_audio")
    if not record:
        return {key: value for key, value in profile.items() if key != "detached_audio"}
    return _with_alias(profile, record["alias"], profile["alias_resource_classes"] | record["alias_resource_classes"])


def detach(profile):
    """The profile without its audio function, or unchanged when it does not request one."""
    audio = attached(profile)
    if not audio:
        return profile
    alias = profile["extra_specs"][ALIAS_SPEC]
    result = _with_alias(
        profile,
        without(alias, audio),
        {name: resource for name, resource in profile["alias_resource_classes"].items() if name not in audio},
    )
    result["detached_audio"] = {"alias": alias, "alias_resource_classes": audio}
    return result


def alias_requests(profile) -> tuple[str, ...]:
    """The PCI requests per GPU that mean this profile: the current one, and the one with or without audio."""
    current = profile["extra_specs"].get(ALIAS_SPEC)
    if not current:
        return ()
    other = with_audio(profile) if profile.get("detached_audio") else detach(profile)
    return tuple(dict.fromkeys((current, other["extra_specs"][ALIAS_SPEC])))
