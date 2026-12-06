"""Declared in-memory Foundation control model; never a native acceptance oracle."""

import base64
import copy
import gzip
import io
import tarfile
from dataclasses import fields
from types import SimpleNamespace

from aep_deployment.foundation_chart import CHART
from tests.unit.test_deployment_coordination import Server

from ai_support.contracts import canonical_json
from ai_support.deployment_control.foundation_inputs import (
    CHART_FILES,
    FoundationOriginalInputs,
    _Prepared,
)
from ai_support.release_archives import _chart_metadata


def archive(members):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:") as output:
        for name, content in members.items():
            info = tarfile.TarInfo("aep-foundation/" + name)
            info.size = len(content)
            info.mode = 0o644
            output.addfile(info, io.BytesIO(content))
    return gzip.compress(raw.getvalue(), mtime=0)


def documents(tmp_path):
    namespace_roles = ("control", "integrations", "data", "temporal", "observability")
    profile = {
        "metadata": {"name": "deployment", "owner": "owner"},
        "spec": {
            "cluster_binding": "cluster",
            "namespace_bindings": {name: name for name in namespace_roles},
            "project_execution": {"namespace_prefix": "aep-project"},
            "installation": {"operators": [], "kubernetes_sites": []},
        },
    }
    instance = dict(
        instance_id="foundation",
        unit_id="foundation",
        mode="install",
        cluster_binding="cluster",
        namespace="control",
        release_name="foundation",
        owner_id="owner",
        ownership_evidence_ref=None,
        release_manifest_digest="a" * 64,
        artifact_bindings={"chart:aep-foundation": "chart:aep-foundation"},
        values_digest="b" * 64,
        needs=[],
        postcondition_ids=[],
        site_binding_id=None,
        configuration_digest="c" * 64,
        build_id=None,
    )
    values = dict(
        deployment_id="deployment",
        owner_id="owner",
        cluster_binding="cluster",
        instance_id="foundation",
        release_name="foundation",
        release_namespace="control",
        project_namespace_prefix="aep-project",
        namespaces={
            name: {"name": name, "hard": {"requests.cpu": "1000m", "pods": "20"}}
            for name in namespace_roles
        },
    )
    objects = []
    for role in namespace_roles:
        metadata = {
            "name": role,
            "annotations": {
                "helm.sh/resource-policy": "keep",
                "aep.nebius.com/deployment-id": "deployment",
                "aep.nebius.com/owner-id": "owner",
                "aep.nebius.com/cluster-binding": "cluster",
                "aep.nebius.com/instance-id": "foundation",
            },
            "labels": {"app.kubernetes.io/managed-by": "Helm"},
        }
        if role != "control":
            objects.append(
                {"apiVersion": "v1", "kind": "Namespace", "metadata": copy.deepcopy(metadata)}
            )
        for kind, api, name, spec in (
            (
                "ResourceQuota",
                "v1",
                "aep-foundation-quota",
                {"hard": values["namespaces"][role]["hard"]},
            ),
            (
                "NetworkPolicy",
                "networking.k8s.io/v1",
                "aep-foundation-default-deny",
                {
                    "podSelector": {},
                    "policyTypes": ["Ingress", "Egress"],
                    "ingress": [],
                    "egress": [],
                },
            ),
        ):
            meta = copy.deepcopy(metadata)
            meta.update(name=name, namespace=role)
            objects.append({"apiVersion": api, "kind": kind, "metadata": meta, "spec": spec})
    plan = {
        "deployment_id": "deployment",
        "rendered_resources": [
            {
                "cluster_binding": "cluster",
                "api_group": obj["apiVersion"].split("/")[0] if "/" in obj["apiVersion"] else "",
                "kind": obj["kind"],
                "namespace": obj["metadata"].get("namespace", ""),
                "name": obj["metadata"]["name"],
                "owner_instance_id": "foundation",
            }
            for obj in objects
        ],
    }
    arguments = {}
    for field in fields(FoundationOriginalInputs):
        if field.type == "bytes":
            arguments[field.name] = b"{}"
        elif field.type == "str":
            arguments[field.name] = "fixture"
        elif field.type == "Path":
            arguments[field.name] = tmp_path
        else:
            arguments[field.name] = ()
    original = FoundationOriginalInputs(**arguments)
    members = {name: (CHART / name).read_bytes() for name in CHART_FILES}
    prepared = _Prepared(
        original,
        canonical_json(profile),
        canonical_json(plan),
        canonical_json(instance),
        canonical_json(values),
        archive(members),
        "chart:aep-foundation",
        tuple(sorted(members.items())),
        b"schema",
    )
    return SimpleNamespace(
        original=original,
        prepared=prepared,
        instance=instance,
        objects=tuple(objects),
        values=values,
        members=members,
        render=b"\n---\n".join(map(canonical_json, objects)),
    )


def stored_release(fixture, intent_digest, *, cancel_event):
    members = fixture.members
    release = {
        "name": "foundation",
        "namespace": "control",
        "version": 1,
        "info": {"status": "deployed", "description": "aep-foundation:" + intent_digest},
        "config": fixture.values,
        "manifest": fixture.render.decode(),
        "hooks": None,
        "chart": {
            "metadata": _chart_metadata(members["Chart.yaml"], cancel_event=cancel_event)[0],
            "lock": None,
            "values": _chart_metadata(members["values.yaml"], cancel_event=cancel_event)[0],
            "schema": base64.b64encode(members["values.schema.json"]).decode(),
            "templates": [
                {"name": key, "data": base64.b64encode(value).decode()}
                for key, value in members.items()
                if key.startswith("templates/")
            ],
            "files": [
                {"name": "README.md", "data": base64.b64encode(members["README.md"]).decode()}
            ],
        },
    }
    encoded = base64.b64encode(
        base64.b64encode(gzip.compress(canonical_json(release), mtime=0))
    ).decode()
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "helm.sh/release.v1",
        "metadata": {
            "name": "sh.helm.release.v1.foundation.v1",
            "namespace": "control",
            "uid": "release-uid",
            "resourceVersion": "200",
            "labels": {"owner": "helm", "name": "foundation", "version": "1", "status": "deployed"},
        },
        "data": {"release": encoded},
    }
    return secret, release


class FoundationServer(Server):
    def handle(self, request):
        if request.method == "GET" and request.url.query:
            import httpx

            self.requests.append(("GET", str(request.url), b""))
            return httpx.Response(200, json={"apiVersion": "v1", "kind": "SecretList", "items": []})
        return super().handle(request)
