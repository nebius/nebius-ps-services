"""Canonical installation admission; combined product execution is not qualified yet."""


class InstallationUnavailable(ValueError):
    code = "combined_installation_unavailable"

    def __init__(self):
        super().__init__(self.code)


async def apply_installation(
    *, original_inputs, target_path, invocation_path, private_directory, cancel_event
):
    """Reject before inspecting inputs or taking ownership of files, processes or targets.

    Full product runtime assembly, original-intent reservation, Helm/Flux ownership,
    lifecycle reconciliation and independent postconditions remain required before
    enabling this boundary. Caller objects cannot grant that capability.
    """
    raise InstallationUnavailable()
