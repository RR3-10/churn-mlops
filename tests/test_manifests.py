"""Kubernetes manifest tests: the reliability settings can never be deleted by accident."""

from pathlib import Path

import yaml

K8S = Path("k8s")


def load(name: str) -> dict:
    return yaml.safe_load((K8S / name).read_text())


def container() -> dict:
    return load("deployment.yaml")["spec"]["template"]["spec"]["containers"][0]


def test_every_resource_is_in_kustomization():
    """GitOps deploys only what kustomization.yaml lists, so nothing may be forgotten."""
    listed = set(load("kustomization.yaml")["resources"])
    on_disk = {p.name for p in K8S.glob("*.yaml")} - {"kustomization.yaml"}
    assert listed == on_disk


def test_probes_point_at_health():
    """Startup, readiness and liveness probes all check /health on the API port."""
    c = container()
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert c[probe]["httpGet"]["path"] == "/health"


def test_resources_are_set():
    """Requests and limits for CPU and memory, so one pod cannot starve the node."""
    res = container()["resources"]
    for kind in ("requests", "limits"):
        assert {"cpu", "memory"} <= set(res[kind])


def test_survives_a_pod_failure():
    """At least 2 replicas and zero unavailable during rollouts: one pod can die safely."""
    spec = load("deployment.yaml")["spec"]
    assert spec["replicas"] >= 2
    assert spec["strategy"]["rollingUpdate"]["maxUnavailable"] == 0


def test_runs_as_non_root():
    """The pod runs as the image's unprivileged user and cannot escalate."""
    pod = load("deployment.yaml")["spec"]["template"]["spec"]
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert container()["securityContext"]["allowPrivilegeEscalation"] is False


def test_service_targets_the_container_port():
    """The service sends traffic to the named port the container exposes."""
    svc = load("service.yaml")["spec"]
    assert svc["ports"][0]["targetPort"] == container()["ports"][0]["name"]
    assert svc["selector"] == load("deployment.yaml")["spec"]["selector"]["matchLabels"]
