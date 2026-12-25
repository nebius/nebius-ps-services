from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..nebius.observations import ObservedDisk, ObservedInstance


class ChangeType(Enum):
    """Classification of configuration changes."""

    NO_CHANGE = "no_change"
    SAFE = "safe"  # Can apply via SSH config push (tunnel configs, PSKs, routing)
    DESTRUCTIVE = "destructive"  # Requires VM recreation (platform, disk, preset)


@dataclass
class VMSpec:
    """Normalized VM specification for comparison."""

    platform: str
    preset: str | None
    cores: int | None
    memory_gb: int | None
    disk_boot_image: str
    disk_type: str | int
    disk_gb: int | float
    disk_block_bytes: int
    num_nics: int
    source_image_id: str | None = None

    @classmethod
    def from_config(cls, vm_spec: dict) -> VMSpec:
        """Extract VMSpec from YAML vm_spec dict."""
        return cls(
            platform=vm_spec.get("platform") or "cpu-d3",
            preset=vm_spec.get("preset"),
            cores=vm_spec.get("cores"),
            memory_gb=vm_spec.get("memory_gb"),
            disk_boot_image=vm_spec.get("disk_boot_image")
            or vm_spec.get("image_family")
            or "ubuntu24.04-driverless",
            disk_type=vm_spec.get("disk_type", "network_ssd").upper(),
            disk_gb=vm_spec.get("disk_gb", 200),
            disk_block_bytes=vm_spec.get("disk_block_bytes", 4096),
            num_nics=int(vm_spec.get("num_nics", 1)),
            source_image_id=vm_spec.get("image_id"),
        )

    @classmethod
    def from_live_vm(
        cls, vm_obj: ObservedInstance, disk_obj: ObservedDisk, *, image_family: str
    ) -> VMSpec:
        """Extract VMSpec from live Nebius VM and disk observations.

        Args:
            vm_obj: Observed Compute instance
            disk_obj: Observed boot disk

        Returns:
            VMSpec normalized from live resources
        """
        platform = vm_obj.platform
        preset = vm_obj.preset
        cores = vm_obj.legacy_cores
        memory_gb = vm_obj.legacy_memory_gb
        # The comparison historically received the generated enum's number
        # and normalized it through ``_normalize_disk_type``'s numeric map.
        # A number this SDK does not name arrives as its decimal text.
        disk_type: str | int = _DISK_TYPE_NUMBERS.get(
            disk_obj.type, int(disk_obj.type) if disk_obj.type.isdecimal() else 0
        )
        size_bytes = disk_obj.size_bytes
        disk_block_bytes = disk_obj.block_size_bytes
        source_image_id = disk_obj.source_image_id
        network_interfaces = vm_obj.interfaces
        if (
            not platform
            or disk_type is None
            or not isinstance(size_bytes, int)
            or size_bytes <= 0
            or not isinstance(disk_block_bytes, int)
            or disk_block_bytes <= 0
            or not source_image_id
            or not image_family
            or not network_interfaces
        ):
            raise RuntimeError("Authoritative VM, disk, or source-image metadata is incomplete")
        # Preserve a fractional GiB value so non-GiB disks never compare equal
        # through truncation. Candidate sizes remain configured whole GiB.
        disk_gb = size_bytes / (1 << 30)
        if disk_gb.is_integer():
            disk_gb = int(disk_gb)
        num_nics = len(network_interfaces)
        disk_boot_image = image_family

        return cls(
            platform=platform,
            preset=preset,
            cores=cores,
            memory_gb=memory_gb,
            disk_boot_image=disk_boot_image,
            disk_type=disk_type,
            disk_gb=disk_gb,
            disk_block_bytes=disk_block_bytes,
            num_nics=num_nics,
            source_image_id=source_image_id,
        )


# Provider disk type names and their generated enum numbers (compute v1).
_DISK_TYPE_NUMBERS = {
    "UNSPECIFIED": 0,
    "NETWORK_SSD": 1,
    "NETWORK_HDD": 2,
    "NETWORK_SSD_NON_REPLICATED": 3,
    "NETWORK_SSD_IO_M3": 4,
}


@dataclass
class VMDiff:
    """Comparison result between desired and actual VM state."""

    change_type: ChangeType
    differences: list[str]  # Human-readable list of changes
    destructive_fields: list[str]  # Fields requiring recreation

    def has_changes(self) -> bool:
        """Returns True if any changes detected."""
        return self.change_type != ChangeType.NO_CHANGE

    def requires_recreation(self) -> bool:
        """Returns True if changes require VM recreation."""
        return self.change_type == ChangeType.DESTRUCTIVE

    def format_warning(self) -> str:
        """Format a user-friendly change summary (without recreation warning - CLI handles that)."""
        if not self.has_changes():
            return "No changes detected."

        if self.requires_recreation():
            lines = ["Destructive changes detected:"]
            for field in self.destructive_fields:
                lines.append(f"  • {field}")
            return "\n".join(lines)
        else:
            lines = ["Safe configuration changes detected:"]
            for diff in self.differences:
                lines.append(f"  • {diff}")

            # Only show SSH push message if VM exists and we're updating it
            # Don't show this for brand new VM creation
            if self.differences != ["VM does not exist (will create)"]:
                lines.append("")
                lines.append("These will be applied via SSH config push (no VM recreation needed).")

            return "\n".join(lines)


class VMDiffAnalyzer:
    """Analyzes differences between desired and actual VM state."""

    # Fields that require VM recreation if changed
    # Note: num_nics is NOT in this list - expanding NICs is safe (attach operation)
    # Only shrinking NICs would be destructive (handled separately in compare())
    DESTRUCTIVE_FIELDS = {
        "platform",
        "preset",
        "disk_boot_image",
        "disk_type",
        "disk_block_bytes",
    }

    def compare(self, desired: VMSpec, actual: VMSpec | None) -> VMDiff:
        """Compare desired vs actual VM specifications.

        Args:
            desired: VMSpec from YAML configuration
            actual: VMSpec from live VM, or None if VM doesn't exist

        Returns:
            VMDiff describing the changes
        """
        if actual is None:
            # VM doesn't exist - this is a safe creation, not a destructive change
            # No --recreate-gw flag needed for initial creation
            return VMDiff(
                change_type=ChangeType.SAFE,
                differences=["VM does not exist (will create)"],
                destructive_fields=[],
            )

        differences: list[str] = []
        destructive_fields: list[str] = []

        # Check platform
        if desired.platform != actual.platform:
            differences.append(f"platform: {actual.platform} → {desired.platform}")
            destructive_fields.append(f"platform ({actual.platform} → {desired.platform})")

        if desired.preset != actual.preset:
            differences.append(f"preset: {actual.preset} → {desired.preset}")
            destructive_fields.append(f"preset ({actual.preset} → {desired.preset})")

        # Family aliases compare against the actual source image's metadata;
        # resolving a newer image in the same family does not trigger refresh.
        actual_image = actual.source_image_id if desired.source_image_id else actual.disk_boot_image
        desired_image = desired.source_image_id or desired.disk_boot_image
        if desired_image != actual_image:
            differences.append(f"disk_boot_image: {actual_image} → {desired_image}")
            destructive_fields.append(f"disk_boot_image ({actual_image} → {desired_image})")

        # Check disk type
        desired_dt = self._normalize_disk_type(desired.disk_type)
        actual_dt = self._normalize_disk_type(actual.disk_type)
        if desired_dt != actual_dt:
            differences.append(f"disk_type: {actual_dt} → {desired_dt}")
            destructive_fields.append(f"disk_type ({actual_dt} → {desired_dt})")

        # Both growth and shrink converge through staged replacement. Merely
        # classifying growth as safe never resized the live disk.
        if desired.disk_gb != actual.disk_gb:
            differences.append(f"disk_gb: {actual.disk_gb} → {desired.disk_gb}")
            destructive_fields.append(f"disk_gb ({actual.disk_gb}GiB → {desired.disk_gb}GiB)")

        # Check disk block size
        if desired.disk_block_bytes != actual.disk_block_bytes:
            differences.append(
                f"disk_block_bytes: {actual.disk_block_bytes} → {desired.disk_block_bytes}"
            )
            destructive_fields.append(
                f"disk_block_bytes ({actual.disk_block_bytes} → {desired.disk_block_bytes})"
            )

        # Check num_nics (expanding is safe, shrinking is destructive)
        if desired.num_nics != actual.num_nics:
            if desired.num_nics > actual.num_nics:
                differences.append(
                    f"num_nics: {actual.num_nics} → {desired.num_nics} (expanding - safe)"
                )
            else:
                differences.append(f"num_nics: {actual.num_nics} → {desired.num_nics} (SHRINKING)")
                destructive_fields.append(
                    f"num_nics shrink ({actual.num_nics} → {desired.num_nics})"
                )

        # Determine change type
        if not differences:
            return VMDiff(
                change_type=ChangeType.NO_CHANGE,
                differences=[],
                destructive_fields=[],
            )

        if destructive_fields:
            return VMDiff(
                change_type=ChangeType.DESTRUCTIVE,
                differences=differences,
                destructive_fields=destructive_fields,
            )

        return VMDiff(
            change_type=ChangeType.SAFE,
            differences=differences,
            destructive_fields=[],
        )

    @staticmethod
    def _normalize_disk_type(disk_type: str | int) -> str:
        """Normalize disk type for comparison.

        Handles both string names and numeric enum values from Nebius API.
        """
        # Handle numeric enum values from Nebius API
        # Common mappings: 1 = NETWORK_SSD, 2 = NETWORK_HDD, 3 = NETWORK_SSD_IO_M3
        if isinstance(disk_type, int):
            disk_type_map = {
                1: "NETWORK_SSD",
                2: "NETWORK_HDD",
                3: "NETWORK_SSD_IO_M3",
                4: "NETWORK_SSD_NONREPLICATED",
            }
            return disk_type_map.get(disk_type, "NETWORK_SSD")

        # Handle string values
        dt = str(disk_type).upper()
        # Map aliases to canonical values
        if dt in {"SSD", "NVME"}:
            return "NETWORK_SSD"
        if dt == "HDD":
            return "NETWORK_HDD"
        return dt
