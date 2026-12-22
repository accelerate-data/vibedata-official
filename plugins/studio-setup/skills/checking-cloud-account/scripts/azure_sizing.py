"""Whether Vibedata's pods fit the chosen nodes, and how many agent sessions they leave room for.

A copy of cli/cloud-installer/src/shared/cluster-sizing.ts (`podsDoNotFit`, `sessionRoom`),
the rule the Marketplace form's size step also runs. Keep the numbers in step with it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

PLATFORM_VCPU = 5.2
PLATFORM_VCPU_BESIDE_ONE_POD = 4.1
NODE_OVERHEAD_VCPU = 0.1
SYSTEM_PODS_PER_NODE = 12
PLATFORM_PODS = 30
AZURE_MAX_PODS_PER_NODE = 250
PER_SESSION = {"memory": 89, "cpu": 25, "pods": 1}
PER_WARM_POD = {"memory": 57, "cpu": 25, "pods": 1}
POD_NAMES = {"lgtm": "LGTM", "postgres": "Postgres", "obotMcp": "Obot MCP pod"}


@dataclass(frozen=True)
class PodSize:
    vcpu: float
    memory_gb: float


@dataclass(frozen=True)
class Pods:
    backend_pods: int = 2
    frontend_pods: int = 2
    lgtm: PodSize = field(default_factory=lambda: PodSize(2, 4))
    postgres: PodSize = field(default_factory=lambda: PodSize(2, 0.5))
    obot_mcp: PodSize = field(default_factory=lambda: PodSize(2, 1))


@dataclass(frozen=True)
class Cluster:
    node_count: int
    vcpus_per_node: float
    memory_gib_per_node: float
    max_pods_per_node: int = AZURE_MAX_PODS_PER_NODE


@dataclass(frozen=True)
class PodsProblem:
    message: str
    keys: list[str]


DEFAULT_PODS = Pods()


def _js_round(value: float) -> int:
    """JavaScript's Math.round: halves go up."""
    return math.floor(value + 0.5)


def pod_memory_per_node_gib(node_memory_gib: float) -> float:
    return node_memory_gib * (11.5 / 16) - 2.2


def _sessions_in(budget: int, session: int, warm: int) -> int:
    if budget >= 20 * (4 * session + warm):
        sessions = math.trunc((budget - 20 * warm) / session)
    else:
        sessions = math.trunc((4 * budget - 3 * warm) / (4 * session + warm))
    return max(0, sessions)


def _platform(pods: Pods) -> dict[str, int]:
    backends = pods.backend_pods - 2
    frontends = pods.frontend_pods - 2
    return {
        "memory": _js_round(
            100 * (3.1 + pods.lgtm.memory_gb + pods.postgres.memory_gb + backends * 1.05 + frontends * 0.03)
        ),
        "cpu": _js_round(
            100
            * (
                PLATFORM_VCPU
                + backends * 0.5
                + frontends * 0.1
                + (pods.postgres.vcpu / 2 - 1)
                + (pods.lgtm.vcpu / 2 - 1)
            )
        ),
        "pods": PLATFORM_PODS + pods.backend_pods + pods.frontend_pods,
    }


def _capacity(cluster: Cluster) -> dict[str, int]:
    return {
        "memory": math.trunc(100 * cluster.node_count * pod_memory_per_node_gib(cluster.memory_gib_per_node)),
        "cpu": math.trunc(100 * cluster.node_count * (cluster.vcpus_per_node - NODE_OVERHEAD_VCPU)),
        "pods": cluster.node_count * (cluster.max_pods_per_node - SYSTEM_PODS_PER_NODE),
    }


def _sessions_by(cluster: Cluster, pods: Pods) -> dict[str, int]:
    have, taken = _capacity(cluster), _platform(pods)
    return {
        r: _sessions_in(have[r] - taken[r], PER_SESSION[r], PER_WARM_POD[r])
        for r in ("memory", "cpu", "pods")
    }


def session_room(cluster: Cluster, pods: Pods) -> int:
    return min(_sessions_by(cluster, pods).values())


def pods_do_not_fit(cluster: Cluster, pods: Pods) -> PodsProblem | None:
    memory_per_node = pod_memory_per_node_gib(cluster.memory_gib_per_node)
    free_memory = memory_per_node - 3.1 / cluster.node_count
    free_cpu = cluster.vcpus_per_node - NODE_OVERHEAD_VCPU - PLATFORM_VCPU_BESIDE_ONE_POD / cluster.node_count
    checks = (
        ("postgres", pods.postgres.vcpu / 2, pods.postgres.memory_gb, free_cpu, free_memory),
        ("lgtm", pods.lgtm.vcpu / 2, pods.lgtm.memory_gb, free_cpu, free_memory),
        ("obotMcp", pods.obot_mcp.vcpu, pods.obot_mcp.memory_gb, cluster.vcpus_per_node, memory_per_node),
    )
    for key, cpu, memory, cpu_room, memory_room in checks:
        keys = ([f"{key}.vcpu"] if cpu > cpu_room else []) + (
            [f"{key}.memoryGb"] if memory > memory_room else []
        )
        if keys:
            return PodsProblem(
                f"{POD_NAMES[key]} does not fit on one node, which has about "
                f"{max(0, cpu_room):.1f} vCPU and {max(0, memory_room):.1f} GB free for it",
                keys,
            )
    by = _sessions_by(cluster, pods)
    counts = ["backendPods", "frontendPods"]
    if by["pods"] == 0:
        return PodsProblem(
            "These nodes cannot run this many pods and an agent session. Add nodes or lower the pod counts",
            counts,
        )
    if by["cpu"] == 0:
        return PodsProblem(
            "These pods leave no CPU for an agent session. "
            "Add nodes, pick a larger size or lower the pod counts and vCPU",
            [*counts, "postgres.vcpu", "lgtm.vcpu"],
        )
    if by["memory"] == 0:
        return PodsProblem(
            "These pods leave no memory for an agent session. "
            "Add nodes, pick a larger size or make the pods smaller",
            [*counts, "postgres.memoryGb", "lgtm.memoryGb"],
        )
    return None
