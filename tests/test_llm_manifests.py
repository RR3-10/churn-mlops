"""Manifest tests for Part 2: the LLM server and the agent keep their reliability and security settings."""

from pathlib import Path

import yaml

K8S = Path("k8s")


def docs(name: str) -> dict:
    return {d["kind"]: d for d in yaml.safe_load_all((K8S / name).read_text())}


def agent_config() -> dict:
    lines = (K8S / "agent-config.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_agent_points_at_ollama_and_the_part1_api():
    config = agent_config()
    assert config["OLLAMA_URL"] == "http://ollama:11434"
    assert config["CHURN_API_URL"] == "http://churn-api"  # the Part 1 Service name
    assert config["LLM_MODEL"]


def test_agent_is_hardened_and_highly_available():
    dep = docs("agent.yaml")["Deployment"]["spec"]
    c = dep["template"]["spec"]["containers"][0]
    assert dep["replicas"] >= 2 and dep["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
    assert dep["template"]["spec"]["securityContext"]["runAsNonRoot"] is True
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert {"cpu", "memory"} <= set(c["resources"]["limits"])
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert c[probe]["httpGet"]["path"] == "/health"


def test_ollama_keeps_the_model_and_runs_as_non_root():
    d = docs("ollama.yaml")
    pod = d["Deployment"]["spec"]["template"]["spec"]
    assert d["Deployment"]["spec"]["strategy"]["type"] == "Recreate"  # one pod owns the volume
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["volumes"][0]["persistentVolumeClaim"]["claimName"] == d["PersistentVolumeClaim"]["metadata"]["name"]
    assert pod["initContainers"][0]["name"] == "pull-model"
    image = pod["containers"][0]["image"]
    assert ":" in image and not image.endswith(":latest")  # pinned version
    assert d["Service"]["spec"]["ports"][0]["port"] == 11434


def test_both_images_are_managed_by_gitops():
    names = {i["name"] for i in yaml.safe_load((K8S / "kustomization.yaml").read_text())["images"]}
    assert names == {"churn-api", "churn-agent"}


def test_settings_change_restarts_the_agent():
    """agent-config comes from a generator (hashed name), and both pods read it."""
    kust = yaml.safe_load((K8S / "kustomization.yaml").read_text())
    assert kust["configMapGenerator"][0]["name"] == "agent-config"
    agent = docs("agent.yaml")["Deployment"]["spec"]["template"]["spec"]["containers"][0]
    assert agent["envFrom"][0]["configMapRef"]["name"] == "agent-config"
