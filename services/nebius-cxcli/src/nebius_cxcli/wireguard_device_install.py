"""Install a protected device profile and transfer ownership to the native boot service."""

from __future__ import annotations

import base64
import hashlib
import json
import platform
import sys
from pathlib import Path

from .wireguard_device_profile import parse_profile, read_profile
from .wireguard_device_service import DeviceService, public_identity
from .wireguard_device_tools import linux_tools, mac_tools
from .wireguard_local_host import LocalHost


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def pack(data):
    return base64.b64encode(data).decode() if data is not None else None


def unpack(value):
    return base64.b64decode(value, validate=True) if value is not None else None


class Installation:
    def __init__(self, host, profile):
        self.host = host
        self.profile = profile
        self.service = DeviceService(host, profile.name)
        self.directory = host.state / profile.name
        self.receipt = self.directory / "installed.json"
        self.pending = self.directory / "pending.json"
        self.manual = self.directory / "previous" / (profile.name + ".conf")

    def save(self, path, data):
        self.host.write(path, json.dumps(data).encode())

    def restore_file(self, path, data, mode):
        if self.host.read(path) == data:
            return
        if data is None:
            if self.host.exists(path):
                self.host.run(["rm", path])
        else:
            self.host.write(path, data, mode=mode)

    def rollback(self, journal):
        host, service, profile = self.host, self.service, self.profile
        old_conf, old_def, old_receipt = (
            unpack(journal[key]) for key in ("config", "definition", "receipt")
        )
        current_def = host.read(service.definition)
        for path, current, old, expected in (
            (
                service.config,
                host.read(service.config, private=True),
                old_conf,
                journal["candidate"],
            ),
            (service.definition, current_def, old_def, journal["service"]),
        ):
            if digest(current) not in (digest(old), expected):
                raise RuntimeError(f"Recovery found an intervening edit at {path}.")
        service.check_service_owner(staged_reload=current_def != old_def)
        old_profile = parse_profile(profile.name, old_conf) if old_conf else profile
        if journal["manual"]:
            old_profile = parse_profile(profile.name, host.read(self.manual, private=True))
        iface = service.interface()
        if (
            service.loaded()
            and not journal["loaded"]
            and (
                journal["phase"] != "activating"
                or digest(host.read(service.definition)) != journal["service"]
            )
        ):
            raise RuntimeError("A different service took ownership during handoff.")
        if (
            iface
            and not service.loaded()
            and (not journal["manual"] or not service.manual_allowed(iface, old_profile))
        ):
            raise RuntimeError("A different network manager now owns the tunnel.")
        if iface and host.text(["wg", "show", iface, "public-key"]).encode() != public_identity(
            profile
        ):
            raise RuntimeError("Another device now owns the interface. Inspect it before recovery.")
        # A running previous tunnel may have survived a failure before the transition.
        previous_intact = bool(
            iface
            and service.matches(old_profile, iface)
            and (
                journal["manual"] and not service.loaded() or journal["loaded"] and service.loaded()
            )
            and host.read(service.config) == old_conf
            and host.read(service.definition) == old_def
        )
        if not previous_intact:
            if service.loaded() or (not host.mac and host.read(service.definition) is not None):
                service.stop()
            iface = service.interface()
            if iface:
                teardown = (
                    self.manual
                    if journal["manual"] and not host.exists(service.config)
                    else service.config
                )
                if host.read(teardown, private=True) is None:
                    raise RuntimeError("The live tunnel has no verified teardown profile.")
                service.quick("down", teardown)
        if not host.mac and not journal["enabled"] and service.enabled():
            service.disable()
        self.restore_file(service.config, old_conf, "0600")
        self.restore_file(service.definition, old_def, "0644")
        self.restore_file(self.receipt, old_receipt, "0600")
        if not host.mac:
            host.run(["systemctl", "daemon-reload"])
            service.check_service_owner()
            if journal["loaded"] and not previous_intact:
                host.run(["systemctl", "start", service.unit], timeout=65)
            if journal["enabled"] and not service.enabled():
                host.run(["systemctl", "enable", service.unit])
        else:
            try:
                if journal["loaded"] and not previous_intact:
                    # A previously running job may have startup disabled.
                    # launchd requires it to be enabled during bootstrap.
                    if service.mac_disabled():
                        host.run(["launchctl", "enable", service.unit])
                    host.run(["launchctl", "bootstrap", "system", service.definition])
            finally:
                if service.mac_disabled() != journal["mac_disabled"]:
                    host.run(
                        [
                            "launchctl",
                            "disable" if journal["mac_disabled"] else "enable",
                            service.unit,
                        ]
                    )
        if journal["manual"] and not previous_intact:
            service.quick("up", self.manual)
        if journal["live"]:
            service.wait_live(old_profile)
        if (
            service.enabled() != journal["enabled"]
            or service.loaded() != journal["loaded"]
            or service.recovery_state(profile, service.interface()) != journal["baseline"]
            or bool(service.interface()) != journal["live"]
            or journal["live"]
            and not service.matches(old_profile, service.interface())
        ):
            raise RuntimeError("Previous interface, routes or boot service could not be verified.")
        self.finish()

    def finish(self):
        self.host.run(["rm", "-f", self.pending])
        self.host.run(["rm", "-f", self.manual])

    def apply(self, confirm):
        host, service, profile = self.host, self.service, self.profile
        host.directory(self.directory)
        host.check_node(self.directory, directory=True, private=True)
        desired, definition = profile.encode(), service.definition_bytes()
        record = {"profile": digest(desired), "service": digest(definition)}
        pending = host.read(self.pending, private=True)
        if pending is None and host.exists(self.manual):
            # A process can exit between cleaning the journal and its private backup.
            host.run(["rm", self.manual])
        if pending is not None:
            journal = json.loads(pending)
            if journal["candidate"] != record["profile"] or journal["service"] != record["service"]:
                raise RuntimeError(
                    "Retry the interrupted installation using its original device profile."
                )
            if (
                journal["phase"] == "activating"
                and host.read(service.config, private=True) == desired
                and host.read(service.definition) == definition
                and service.enabled()
                and service.loaded()
            ):
                iface = service.interface()
                service.preflight(profile, iface)
                if iface and service.matches(profile, iface):
                    self.save(self.receipt, record)
                    self.finish()
                    return "Recovered installation", service.traffic(profile, iface)
            self.rollback(journal)
        old_conf = host.read(service.config, private=True)
        old_def = host.read(service.definition)
        old_receipt = host.read(self.receipt, private=True)
        owned = old_receipt is not None
        if owned and json.loads(old_receipt) != {
            "profile": digest(old_conf),
            "service": digest(old_def),
        }:
            raise RuntimeError(
                "The installed profile or boot service was edited outside cxcli. Inspect it before retrying."
            )
        if old_conf is not None:
            old = parse_profile(profile.name, old_conf)
            if old.peer != profile.peer or public_identity(old) != public_identity(profile):
                raise RuntimeError("A different device or peer already owns this profile name.")
        else:
            old = profile
        loaded, enabled, iface = service.loaded(), service.enabled(), service.interface()
        service.preflight(profile, iface)
        if not owned and (old_def is not None or loaded or enabled):
            raise RuntimeError(
                "An existing boot service owns this name. Resolve it with its current manager."
            )
        if iface and not service.matches(old, iface):
            raise RuntimeError(
                "The active interface, peer or routes differ from the supplied device profile."
            )
        manual = bool(iface and not loaded)
        if manual and not service.manual_allowed(iface, old):
            raise RuntimeError(
                "Another VPN manager owns the interface. Use that manager to release it."
            )
        if owned and old_conf == desired and old_def == definition and loaded and enabled and iface:
            return "Already configured", service.traffic(profile, iface)
        if manual:
            prompt = f"Confirm {profile.name}.conf started the existing manual wg-quick tunnel. Transfer it to the boot service now? Routes and DNS may briefly disconnect."
        elif old_conf is not None and (not owned or old_conf != desired):
            prompt = f"Apply the supplied settings to {profile.name} and transfer it to the managed boot service? Active routes and DNS may briefly disconnect."
        else:
            prompt = ""
        if prompt and not confirm(prompt):
            raise RuntimeError(
                "WireGuard installation cancelled before changing the profile or live routes."
            )
        if manual or loaded:
            service.validate_handoff(self.directory / "staging", definition)
        # Recheck after a human prompt, before recording any authority to tear down a tunnel.
        if (
            service.interface() != iface
            or service.loaded() != loaded
            or service.enabled() != enabled
            or host.read(service.config, private=True) != old_conf
            or host.read(service.definition) != old_def
            or iface
            and not service.matches(old, iface)
            or manual
            and not service.manual_allowed(iface, old)
        ):
            raise RuntimeError(
                "The tunnel or its manager changed during setup. Rerun to inspect its new state."
            )
        service.preflight(profile, iface)
        baseline = service.recovery_state(profile, iface)
        if manual:
            host.write(self.manual, old.encode())
        journal = {
            "config": pack(old_conf),
            "definition": pack(old_def),
            "receipt": pack(old_receipt),
            "candidate": record["profile"],
            "baseline": baseline,
            "phase": "previous",
            "service": record["service"],
            "manual": manual,
            "live": bool(iface),
            "loaded": loaded,
            "enabled": enabled,
            "mac_disabled": service.mac_disabled() if host.mac else False,
        }
        self.save(self.pending, journal)
        try:
            if manual:
                service.quick("down", self.manual)
            elif loaded and (not iface or old_conf != desired or old_def != definition):
                service.stop()
            if old_conf != desired:
                host.write(service.config, desired)
            if old_def != definition:
                host.write(service.definition, definition, mode="0644")
            journal["phase"] = "activating"
            self.save(self.pending, journal)
            service.apply()
            iface = service.wait(profile)
            traffic = service.traffic(profile, iface)
            self.save(self.receipt, record)
        except (Exception, KeyboardInterrupt) as error:
            try:
                self.rollback(journal)
            except (Exception, KeyboardInterrupt) as recovery:
                raise RuntimeError(
                    f"WireGuard setup failed. Recovery incomplete: {recovery} Protected recovery data is in {self.directory}."
                ) from None
            raise RuntimeError(
                f"WireGuard setup failed. Previous local state restored. {error}"
            ) from None
        self.finish()
        return ("Reconfigured" if owned else "Installed"), traffic


def install_client(path: Path, confirm):
    profile = read_profile(path)
    system = platform.system()
    if system not in ("Darwin", "Linux"):
        raise RuntimeError("WireGuard boot installation supports macOS and Linux with systemd.")
    host = LocalHost(system)
    host.authorize()
    with host.lock():
        if host.mac:
            mac_tools(host)
        else:
            linux_tools(host, bool(profile.dns))
        outcome, traffic = Installation(host, profile).apply(
            lambda message: sys.stdin.isatty() and confirm(message)
        )
    return f"{outcome}: {profile.name}. Boot enabled. Local tunnel active. Peer traffic {'observed' if traffic else 'not yet verified'}."
