"""Observe mounted native passive policy and collect fresh native execution proof."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TYPE_CHECKING, Any

from .soperator_checks_policy import checks_digest
from .soperator_passive_policy import passive_phase_overrides
from .soperator_receipt_io import read_owner_only_json, write_owner_only_json

if TYPE_CHECKING:
    from .soperator_checks import SoperatorChecksExecution

import hashlib
import re
from pathlib import Path

_PROBE_SOURCE = Path(__file__).with_name("soperator_passive_probe.py").read_text()
_VERDICT_SOURCE = Path(__file__).with_name("soperator_checks_verdict.py").read_text()
# Both modules use only the standard library. Inject the canonical validator
# without installing cxcli on workers or maintaining a second report parser.
_PROBE = (
    "native_verdict = {}\n"
    f"exec({_VERDICT_SOURCE!r}, native_verdict)\n"
    "native_probe = {'__name__': __name__, '__package__': None, "
    "'health_verdict': native_verdict['health_verdict']}\n"
    f"exec({_PROBE_SOURCE!r}, native_probe)"
)


class PassivePending(RuntimeError):
    """Await the next native periodic run without repeating completed evidence."""


def _status_map_entries(rows: Any, key: str) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get(key), str) or not row[key]
        for row in rows
    ):
        raise RuntimeError("passive worker status contains an invalid map list")
    if len({row[key] for row in rows}) != len(rows):
        raise RuntimeError("passive worker status contains duplicate map identities")
    return sorted(rows, key=lambda row: row[key])


def _canonical_container_status(status: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize only Kubernetes-declared map lists; retain health and identity."""
    result = copy.deepcopy(dict(status))
    if "allocatedResourcesStatus" in result:
        resources = _status_map_entries(result["allocatedResourcesStatus"], "name")
        for resource in resources:
            if "resources" in resource:
                resource["resources"] = _status_map_entries(resource["resources"], "resourceID")
        result["allocatedResourcesStatus"] = resources
    if "volumeMounts" in result:
        result["volumeMounts"] = _status_map_entries(result["volumeMounts"], "mountPath")
    return result


class PassiveDiagnostics:
    def __init__(self, checks: SoperatorChecksExecution) -> None:
        self.checks = checks
        self._pending_reason = ""

    @property
    def state(self) -> dict[str, Any]:
        return self.checks.state.setdefault("passive", {})

    def _expected(self, *, paused: bool) -> dict[str, Any]:
        policy = self.checks.policy.passive
        entries = copy.deepcopy(policy["entries"])
        rendered = policy.get("opaque") or {}
        if paused:
            overrides = passive_phase_overrides(
                policy,
                self.checks.state["reservation"],
                fresh_install=self.checks.state.get("freshInstall", False),
            )
            for name, row in overrides.items():
                if row.get("enabled") is False:
                    entries.pop(name)
                else:
                    entries[name] = json.loads(row["customConfig"])
        return {
            "scheduler": policy["scheduler"],
            "scripts": [
                name
                for name in policy["scripts"]
                if not (
                    paused
                    and self.checks.state.get("freshInstall")
                    and name in policy["diagnostics"]
                )
            ],
            "hashes": {
                # A script the chart renders as a template is mounted rendered.
                name: hashlib.sha256(
                    (
                        rendered[name]
                        if "{{" in text and isinstance(rendered.get(name), str)
                        else text
                    )
                    .rstrip("\n")
                    .encode()
                ).hexdigest()
                for name, text in policy["scripts"].items()
                if not (
                    paused
                    and self.checks.state.get("freshInstall")
                    and name in policy["diagnostics"]
                )
            },
            "config": [entries[name] for name in sorted(entries)],
            "diagnostics": [entries[name] for name in policy["diagnostics"] if name in entries],
            "diagnosticScripts": {
                entries[name]["command"]: name for name in policy["diagnostics"] if name in entries
            },
            "proofRoles": {
                name: policy["proofRoles"][name]
                for name in policy["diagnostics"]
                if name in entries
            },
        }

    def _report_limitations(self, result: Mapping[str, Any]) -> None:
        for row in result.get("verdicts", []):
            if row.get("proofRole") != "supporting-only":
                continue
            script = row["script"]
            reported = self.state.setdefault("supportingLimitations", {})
            if script in reported:
                continue
            limitation = row["limitation"]
            self.checks.emit(
                f"Passive diagnostic {script}: supporting native evidence only; {limitation}. "
                "This is not a measured PASS. Required measurements and fresh active "
                "acceptance remain mandatory."
            )
            reported[script] = limitation
            self.checks._save()

    def _observe(self, worker: str, expected: dict[str, Any], mode: str) -> dict[str, Any]:
        pod = self.checks._get("pod", worker)
        metadata = pod.get("metadata", {})
        statuses = pod.get("status", {}).get("containerStatuses", [])
        container = [row for row in statuses if row.get("name") == "slurmd"]
        if not metadata.get("uid") or len(container) != 1 or not container[0].get("ready"):
            raise RuntimeError("passive worker identity/readiness is unavailable")
        before_status = _canonical_container_status(container[0])
        identity = {
            "uid": metadata["uid"],
            "container": container[0].get("containerID"),
            "restarts": container[0].get("restartCount"),
            "node": pod["spec"]["nodeName"],
        }
        self.checks.authority()
        result = self.checks.kube(
            [
                "exec",
                "-n",
                "soperator",
                worker,
                "-c",
                "slurmd",
                "--",
                "python3",
                "-c",
                _PROBE,
                json.dumps({**expected, "worker": worker}),
                mode,
            ],
            None,
        )
        if result.get("worker") != worker:
            raise RuntimeError("passive evidence belongs to a different worker")
        after = self.checks._get("pod", worker)
        after_container = [
            row
            for row in after.get("status", {}).get("containerStatuses", [])
            if row.get("name") == "slurmd"
        ]
        if (
            after.get("metadata", {}).get("uid") != identity["uid"]
            or after.get("spec", {}).get("nodeName") != identity["node"]
            or len(after_container) != 1
            or _canonical_container_status(after_container[0]) != before_status
        ):
            raise RuntimeError("passive worker changed during observation")
        return {**result, "identity": identity}

    @staticmethod
    def _compact(result: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in result.items() if key not in {"hashes", "config"}}

    def _worker_path(self, worker: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", worker) or worker in {".", ".."}:
            raise RuntimeError("invalid passive worker receipt identity")
        # Flat lifecycle receipts are preserved by render and authenticated recovery;
        # a nested directory would be mistaken for desired generated configuration.
        return self.checks.path.with_name(self.checks.path.stem + "-passive-" + worker + ".json")

    def _worker_receipt(
        self,
        worker: str,
        digest: str,
        result: dict[str, Any] | None = None,
        *,
        invalidate: bool = False,
    ) -> dict[str, Any] | None:
        path = self._worker_path(worker)
        binding = {"operation": self.checks.state["operation"], "policy": digest, "worker": worker}
        if result is not None or invalidate:
            self.checks.authority()
            evidence = self._compact(result) if result is not None and not invalidate else None
            write_owner_only_json(path, {"binding": binding, "evidence": evidence})
            return evidence
        if not path.exists():
            return None
        payload = read_owner_only_json(path, label="passive worker acceptance")
        if not isinstance(payload, dict) or payload.get("binding") != binding:
            raise RuntimeError("passive worker receipt belongs to a different execution")
        evidence = payload.get("evidence")
        if evidence is not None and not isinstance(evidence, dict):
            raise RuntimeError("invalid passive worker evidence")
        return evidence

    def _scheduler(self) -> None:
        from .soperator_passive_scheduler import verify_scheduler

        verify_scheduler(
            self.checks.slurm("scontrol show config"),
            self.checks.policy.passive.get("scheduler", {}),
        )

    def _fallback_expected(self, *, freeze_source: bool = True) -> dict[str, Any]:
        cm = self.checks._get("configmap", "slurm-scripts")
        data = cm.get("data", {})
        if self.state.get("customSource"):
            if freeze_source:
                frozen = self.state.setdefault("sourceFallbackData", copy.deepcopy(data))
                self.checks._save()
            else:
                frozen = self.state.get("sourceFallbackData")
        else:
            frozen = self.checks.policy.passive.get("opaque")
        if not isinstance(frozen, dict) or data != frozen:
            raise RuntimeError(
                "opaque passive configuration differs from its frozen desired contract"
            )
        config = json.loads(data.get("checks.json", "null"))
        if not cm.get("metadata", {}).get("uid") or not isinstance(config, list):
            raise RuntimeError("fallback passive configuration is unavailable")
        reservation = self.checks.state.get("reservation")
        if reservation and any(
            reservation in row.get("skip_for_reservation_prefixes", []) for row in config
        ):
            raise RuntimeError("cannot claim enabled fallback while owned suppression remains")
        scripts = {name: value for name, value in data.items() if name != "checks.json"}
        if not scripts:
            raise RuntimeError("fallback passive scripts are unavailable")
        return {
            "scripts": list(scripts),
            "hashes": {
                name: hashlib.sha256(value.rstrip("\n").encode()).hexdigest()
                for name, value in scripts.items()
            },
            "config": config,
            "diagnostics": [],
            "configUid": cm["metadata"]["uid"],
        }

    def verify(
        self, *, paused: bool, fresh: bool = False, scheduler: bool = True
    ) -> dict[str, Any]:
        policy = self.checks.policy.passive
        fallback = (
            not policy.get("supported")
            or self.state.get("status") == "enabled-fallback"
            or self.state.get("fallbackIntent", False)
        )
        if fallback and paused:
            raise RuntimeError("unsupported passive policy cannot be declared paused")
        if scheduler:
            self._scheduler()
        expected = (
            self._fallback_expected()
            if not policy.get("supported") or self.state.get("customSource")
            else self._expected(paused=paused)
        )
        inventory = self.checks._node_inventory()
        if paused:
            self.checks._verify_isolation()
            self.checks._reservation(self.checks.state["reservation"])
        digest = checks_digest(expected)
        old = self.state.get("acceptance", {})
        results = {}
        waiting: list[str] = []
        periodic = policy.get("scheduler", {}).get("HealthCheckInterval", "0") != "0"
        # Bound transport to 16 workers; persist successful workers individually
        # so interruption never requires blindly repeating the whole cluster.
        with ThreadPoolExecutor(max_workers=min(16, len(inventory))) as pool:
            pending = {}
            for worker, resources in inventory.items():
                detail = {
                    **expected,
                    "resources": resources,
                    "reservation": self.checks.state.get("reservation", ""),
                    "baseline": self.state.get("baseline", {}).get(worker),
                }
                prior = (
                    old.get("workers", {}).get(worker) if old.get("policy") == digest else None
                ) or (self._worker_receipt(worker, digest) if fresh else None)
                mode = (
                    "paused"
                    if paused
                    else "accept"
                    if fresh and periodic and not fallback and prior is None
                    else "observe"
                )
                pending[pool.submit(self._observe, worker, detail, mode)] = (worker, detail, prior)
            for future in as_completed(pending):
                worker, detail, prior = pending[future]
                result = future.result()
                if result["hashes"] != expected["hashes"] or result["config"] != expected["config"]:
                    raise RuntimeError(
                        "effective passive policy has not converged on "
                        + worker
                        + " ("
                        + (
                            ", ".join(
                                sorted(
                                    name
                                    for name in expected["hashes"].keys() | result["hashes"].keys()
                                    if expected["hashes"].get(name) != result["hashes"].get(name)
                                )
                            )
                            or "check configuration"
                        )
                        + " differs)"
                    )
                if paused and (result["running"] or not result.get("suppressed")):
                    raise RuntimeError("existing passive execution has not quiesced")
                baseline = detail.get("baseline")
                if (
                    fresh
                    and baseline
                    and (
                        result["identity"] != baseline["identity"]
                        or result["boot"] != baseline["boot"]
                    )
                ):
                    replacement = self._observe(worker, detail, "baseline")
                    self.state["baseline"][worker] = self._compact(replacement)
                    old.get("workers", {}).pop(worker, None)
                    self.checks._save()
                    self._worker_receipt(worker, digest, invalidate=True)
                    waiting.append(worker + ": replaced or restarted since its baseline")
                    continue
                if result.get("pending"):
                    waiting.append(worker + ": no finished native run since its baseline")
                    continue
                if fresh and prior is not None:
                    if result["identity"] == prior["identity"] and result["boot"] == prior["boot"]:
                        result = prior
                    else:
                        # A prior attempt may have saved the replacement baseline
                        # before invalidating its sidecar. Keep that boundary.
                        old.get("workers", {}).pop(worker, None)
                        self.checks._save()
                        self._worker_receipt(worker, digest, invalidate=True)
                        result = self._observe(
                            worker, detail, "observe" if fallback or not periodic else "accept"
                        )
                        if result.get("pending"):
                            waiting.append(worker + ": no finished native run since its baseline")
                            continue
                result = self._compact(result)
                if fresh:
                    self._report_limitations(result)
                results[worker] = result
                if fresh and result != prior:
                    self._worker_receipt(worker, digest, result)
        if waiting:
            raise PassivePending(
                "waiting for fresh native periodic passive evidence; " + "; ".join(sorted(waiting))
            )
        self.state.update(
            status="enabled-fallback"
            if fallback
            else "accepted"
            if fresh
            else "paused"
            if paused
            else "restored",
            policy=digest,
            workers=results,
        )
        if fresh:
            self.state["acceptance"] = {
                "status": "enabled-fallback" if fallback else "accepted",
                "policy": digest,
                "workers": results,
            }
        if fallback:
            self.state.setdefault(
                "reason", policy.get("reason", "unsupported passive execution contract")
            )
            self.checks.emit(self.state["reason"])
        self.state.pop("fallbackIntent", None)
        self.checks._save()
        return self.state

    def begin_acceptance(self) -> None:
        workers = self.checks._node_inventory()
        baseline = dict(self.state.get("baseline", {}))
        missing = workers.keys() - baseline.keys()
        if not missing:
            return
        expected = (
            self._expected(paused=False)
            if self.checks.policy.passive.get("supported")
            else self._fallback_expected()
        )
        waiting: list[str] = []
        with ThreadPoolExecutor(max_workers=min(16, len(missing))) as pool:
            pending = {
                pool.submit(self._observe, worker, expected, "baseline"): worker
                for worker in missing
            }
            for future in as_completed(pending):
                result = future.result()
                if (
                    result["hashes"] != expected["hashes"]
                    or result["config"] != expected["config"]
                    or result["running"]
                ):
                    waiting.append(
                        pending[future]
                        + ": "
                        + (
                            "scripts differ ("
                            + ", ".join(
                                sorted(
                                    name
                                    for name in expected["hashes"].keys() | result["hashes"].keys()
                                    if expected["hashes"].get(name) != result["hashes"].get(name)
                                )
                            )
                            + ")"
                            if result["hashes"] != expected["hashes"]
                            else "check configuration differs"
                            if result["config"] != expected["config"]
                            else "a native check is still running"
                        )
                    )
                    continue
                baseline[pending[future]] = self._compact(result)
        self.state["baseline"] = baseline
        self.checks._save()
        if waiting:
            raise PassivePending(
                "waiting for restored passive policy and native runner quiescence; "
                + "; ".join(sorted(waiting))
            )

    def accept_ready(self) -> bool:
        try:
            self.begin_acceptance()
            self.verify(paused=False, fresh=True)
        except PassivePending as pending:
            # Say what is being waited for once, so a wait that cannot end is visible.
            if str(pending) != self._pending_reason:
                self._pending_reason = str(pending)
                self.checks.emit("Passive checks: " + self._pending_reason)
            return False
        return True

    def collect_job(self, entry: dict[str, Any]) -> None:
        if (
            not self.checks.policy.passive.get("supported")
            or self.state.get("status") == "enabled-fallback"
        ):
            return
        if entry.get("passiveEvidence"):
            return
        job_id = entry["slurmIds"][0]
        raw = self.checks.slurm("scontrol show job " + job_id + " -o")
        live_job = dict(re.findall(r"(?:^|\s)(\w+)=(\S+)", raw))
        attempt = live_job.get("Restarts", "")
        if (
            live_job.get("JobId") != job_id
            or live_job.get("JobState") != "COMPLETED"
            or not attempt.isdecimal()
        ):
            raise RuntimeError("native passive acceptance lacks an exact completed Slurm attempt")
        workers = entry["slurmResult"]["nodes"]
        inventory = self.checks.state["acceptance"]["resources"]
        if not workers or any(worker not in inventory for worker in workers):
            raise RuntimeError("native passive job allocation is outside the worker inventory")
        evidence = {}
        for worker in workers:
            expected = {
                **self._expected(paused=False),
                "resources": inventory[worker],
                "baseline": self.state["baseline"][worker],
                "job": job_id,
                "attempt": attempt,
            }
            contexts = {}
            for context in ("prolog", "epilog"):
                result = self._observe(worker, {**expected, "context": context}, "job")
                if result.get("pending"):
                    raise PassivePending("waiting for native acceptance job hook evidence")
                if result["hashes"] != expected["hashes"] or result["config"] != expected["config"]:
                    raise RuntimeError("native passive job contract changed")
                baseline = expected["baseline"]
                if result["identity"] != baseline["identity"] or result["boot"] != baseline["boot"]:
                    raise RuntimeError(
                        "native passive job worker changed since acceptance admission"
                    )
                self._report_limitations(result)
                contexts[context] = self._compact(result)
            evidence[worker] = contexts
        if self.checks.slurm("scontrol show job " + job_id + " -o") != raw:
            raise RuntimeError("native passive Slurm attempt changed during observation")
        entry["passiveEvidence"] = {"job": job_id, "attempt": attempt, "workers": evidence}
        self.checks._save()

    def verify_acceptance(self, *, sealed: bool) -> None:
        from .soperator_deployment_profile import is_fast_coverage

        coverage = self.checks.policy.diagnostics
        if coverage and (
            not is_fast_coverage(coverage)
            or self.checks.policy.passive.get("supported") is not True
            or self.checks.policy.passive.get("diagnostics") != []
        ):
            raise RuntimeError("Fast passive acceptance requires exact frozen coverage")
        proof = self.state.get("acceptance", {})
        if proof.get("status") not in {"accepted", "enabled-fallback"}:
            raise RuntimeError(
                "fresh passive acceptance or verified enabled fallback is incomplete"
            )
        if set(proof.get("workers", {})) != set(self.checks.state["acceptance"]["workers"]):
            raise RuntimeError("passive acceptance does not cover the complete worker inventory")
        # Fast disables the diagnostic Slurm jobs supplying these hook reports.
        # Its mandatory final ordinary-user smoke owns job-execution readiness;
        # bootstrap acceptance must not invent diagnostic hook proof or a PASS.
        # Worker coverage and current passive-policy verification still apply.
        if proof.get("status") == "accepted" and not coverage:
            required = {
                rule.name for rule in self.checks.policy.readiness if rule.check_type == "slurmJob"
            }
            covered_workers: set[str] = set()
            for entry in self.checks.state["jobs"].values():
                if entry["check"] not in required:
                    continue
                hooks = entry.get("passiveEvidence", {})
                if (
                    entry.get("slurmIds") != [hooks.get("job")]
                    or not str(hooks.get("attempt", "")).isdecimal()
                    or set(hooks.get("workers", {}))
                    != set(entry.get("slurmResult", {}).get("nodes", []))
                    or any(
                        set(contexts) != {"prolog", "epilog"}
                        for contexts in hooks.get("workers", {}).values()
                    )
                ):
                    raise RuntimeError(
                        "Required readiness lacks exact native prolog/epilog evidence"
                    )
                covered_workers.update(hooks["workers"])
            if covered_workers != set(self.checks.state["acceptance"]["workers"]):
                raise RuntimeError(
                    "Required readiness does not exercise native hooks on every worker"
                )
        if sealed:
            self.verify_restored()
        else:
            if set(self.checks._node_inventory()) != set(
                self.checks.state["acceptance"]["workers"]
            ):
                raise RuntimeError("passive acceptance worker inventory changed")
            self.verify(paused=False, fresh=True)

    def verify_restored(self) -> None:
        """Observe current restoration without rerunning or rewriting accepted diagnostics."""
        self._scheduler()
        expected = (
            self._expected(paused=False)
            if self.checks.policy.passive.get("supported") and not self.state.get("customSource")
            else self._fallback_expected(freeze_source=False)
        )
        inventory = self.checks._node_inventory()
        accepted = self.checks.state.get("acceptance", {})
        if not inventory or set(inventory) != set(accepted.get("workers", [])):
            raise RuntimeError("passive restoration worker inventory changed")
        with ThreadPoolExecutor(max_workers=min(16, len(inventory))) as pool:
            futures = [
                pool.submit(self._observe, worker, expected, "observe") for worker in inventory
            ]
            for future in futures:
                result = future.result()
                if result["hashes"] != expected["hashes"] or result["config"] != expected["config"]:
                    raise RuntimeError("effective passive policy has not been restored")

    def _source_restore(self, cm: Mapping[str, Any]) -> None:
        intent = self.state["sourceIntent"]
        if cm.get("metadata", {}).get("uid") != intent["uid"]:
            raise RuntimeError("source passive configuration ownership changed")
        actual = json.loads(cm.get("data", {}).get("checks.json", "null"))
        if actual not in (intent["before"], intent["after"]):
            raise RuntimeError(
                "source passive configuration independently changed; restoration ownership is unknown"
            )
        self.checks._patch(
            "configmap",
            "slurm-scripts",
            "soperator",
            {"data": {"checks.json": json.dumps(intent["before"])}},
            uid=intent["uid"],
        )
        self.state["fallbackIntent"] = True
        self.state["customSource"] = True
        self.state["reason"] = (
            "passive suppression unavailable; restored diagnostics and continuing enabled"
        )
        self.checks._save()
        self.verify(paused=False, scheduler=False)
        intent["restored"] = True
        self.checks._save()

    def pause_source(self) -> dict[str, Any]:
        if not self.checks.policy.passive.get("supported"):
            self.state["customSource"] = True
            return self.verify(paused=False, scheduler=False)
        self.checks._verify_isolation()
        reservation = self.checks._reservation(self.checks.state["reservation"])
        if reservation["users"] != ["root"]:
            raise RuntimeError("passive pause requires isolated maintenance")
        cm = self.checks._get("configmap", "slurm-scripts")
        uid = cm.get("metadata", {}).get("uid")
        if not uid:
            raise RuntimeError("native passive configuration is unavailable")
        before = self._expected(paused=False)
        after = self._expected(paused=True)
        actual = json.loads(cm.get("data", {}).get("checks.json", "null"))
        actual_hashes = {
            name: hashlib.sha256(cm.get("data", {}).get(name, "").rstrip("\n").encode()).hexdigest()
            for name in before["scripts"]
        }
        intent = self.state.get("sourceIntent")
        if intent and (
            intent.get("uid") != uid
            or intent.get("before") != before["config"]
            or intent.get("after") != after["config"]
        ):
            raise RuntimeError("source passive suppression binding changed")
        if intent and (
            intent.get("restored")
            or self.state.get("status") == "enabled-fallback"
            or self.state.get("fallbackIntent")
        ):
            self._source_restore(cm)
            return self.state
        if actual_hashes != before["hashes"] or actual not in (before["config"], after["config"]):
            if intent:
                self._source_restore(cm)
            else:
                self.state.update(
                    fallbackIntent=True,
                    customSource=True,
                    reason="custom source passive execution; keeping diagnostics enabled",
                )
                self.verify(paused=False, scheduler=False)
            return self.state
        if intent is None:
            if actual != before["config"]:
                raise RuntimeError("unowned passive suppression already exists")
            self.state["sourceIntent"] = {
                "uid": uid,
                "before": before["config"],
                "after": after["config"],
                "hashes": before["hashes"],
            }
            self.checks._save()
        self.checks._patch(
            "configmap",
            "slurm-scripts",
            "soperator",
            {"data": {"checks.json": json.dumps(after["config"])}},
            uid=uid,
        )
        try:
            return self.verify(paused=True, scheduler=False)
        except RuntimeError:
            self._source_restore(self.checks._get("configmap", "slurm-scripts"))
            return self.state
