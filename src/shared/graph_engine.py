"""GraphRAG traversal engine for microservice dependency & blast-radius analysis."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Literal, Self

import networkx as nx

from shared.schemas import (
    AffectedOwner,
    BlastRadiusResult,
    ServiceEdge,
    ServiceGraphData,
    ServiceNode,
    TraversalPath,
)


class ServiceNotFoundError(KeyError):
    """Raised when a requested service ID is absent from the dependency graph."""


class ServiceGraphEngine:
    """In-memory directed graph traversal engine backed by NetworkX."""

    def __init__(self, graph_data: ServiceGraphData) -> None:
        self._graph = nx.DiGraph()
        self._nodes: dict[str, ServiceNode] = {}

        for node in graph_data.nodes:
            self._nodes[node.id] = node
            self._graph.add_node(node.id, **node.model_dump())

        for edge in graph_data.edges:
            if edge.source not in self._nodes or edge.target not in self._nodes:
                raise ValueError(
                    f"Edge {edge.source} -> {edge.target} references unknown service node"
                )
            self._graph.add_edge(
                edge.source,
                edge.target,
                type=edge.type,
                criticality=edge.criticality,
            )

    @classmethod
    def from_json_file(cls, path: str | Path) -> Self:
        """Load and validate a dependency graph from a JSON file."""
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(ServiceGraphData.model_validate(raw))

    @classmethod
    def from_adjacency_items(cls, items: list[dict[str, Any]]) -> Self:
        """Reconstruct the graph from DynamoDB adjacency-list items."""
        nodes: list[ServiceNode] = []
        edges: list[ServiceEdge] = []

        for item in items:
            sk = item.get("sk", "")
            if sk == "METADATA":
                nodes.append(
                    ServiceNode(
                        id=item["service_id"],
                        tier=item["tier"],
                        owner_team=item["owner_team"],
                        slack_channel=item["slack_channel"],
                        repo_path=item["repo_path"],
                        sla_tier=item.get("sla_tier", "P1"),
                    )
                )
            elif sk.startswith("EDGE_OUT#"):
                edges.append(
                    ServiceEdge(
                        source=item["source"],
                        target=item["target"],
                        type=item["type"],
                        criticality=item.get("criticality", "HARD"),
                    )
                )

        return cls(ServiceGraphData(nodes=nodes, edges=edges))

    def get_node(self, service_id: str) -> ServiceNode:
        """Return metadata for a service node."""
        if service_id not in self._nodes:
            raise ServiceNotFoundError(f"Service '{service_id}' not found in dependency graph")
        return self._nodes[service_id]

    def _bfs(
        self,
        service_id: str,
        direction: Literal["upstream", "downstream"],
        max_depth: int,
    ) -> tuple[list[str], list[TraversalPath]]:
        if service_id not in self._nodes:
            raise ServiceNotFoundError(f"Service '{service_id}' not found in dependency graph")
        if max_depth < 1:
            return [], []

        visited_nodes: set[str] = {service_id}
        ordered_nodes: list[str] = []
        paths: list[TraversalPath] = []
        seen_edges: set[tuple[str, str]] = set()
        queue: deque[tuple[str, int]] = deque([(service_id, 0)])

        while queue:
            current, depth = queue.popleft()
            if depth >= max_depth:
                continue

            neighbors = (
                sorted(self._graph.successors(current))
                if direction == "upstream"
                else sorted(self._graph.predecessors(current))
            )

            for neighbor in neighbors:
                edge_key = (
                    (current, neighbor) if direction == "upstream" else (neighbor, current)
                )
                edge_attrs = self._graph.edges[edge_key]
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    paths.append(
                        TraversalPath(
                            direction=direction,
                            source=edge_key[0],
                            target=edge_key[1],
                            relationship=edge_attrs["type"],
                            criticality=edge_attrs["criticality"],
                            depth=depth + 1,
                        )
                    )
                if neighbor not in visited_nodes:
                    visited_nodes.add(neighbor)
                    ordered_nodes.append(neighbor)
                    queue.append((neighbor, depth + 1))

        return ordered_nodes, paths

    def get_upstream_dependencies(self, service_id: str, max_depth: int = 3) -> list[str]:
        """Find services and data stores that `service_id` depends on (potential root causes)."""
        nodes, _ = self._bfs(service_id, direction="upstream", max_depth=max_depth)
        return nodes

    def get_downstream_blast_radius(self, service_id: str, max_depth: int = 3) -> list[str]:
        """Find callers and user-facing surfaces impacted when `service_id` degrades."""
        nodes, _ = self._bfs(service_id, direction="downstream", max_depth=max_depth)
        return nodes

    def compute_impacted_owners(self, service_ids: list[str]) -> list[AffectedOwner]:
        """Deduplicate Slack channels and owning teams across a set of services."""
        grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
        seen_services: set[str] = set()

        for sid in service_ids:
            if sid in seen_services or sid not in self._nodes:
                continue
            seen_services.add(sid)
            node = self._nodes[sid]
            grouped[(node.owner_team, node.slack_channel)].append(sid)

        return [
            AffectedOwner(owner_team=team, slack_channel=channel, services=services)
            for (team, channel), services in sorted(grouped.items())
        ]

    def analyze_blast_radius(self, service_id: str, max_depth: int = 3) -> BlastRadiusResult:
        """Compute full upstream dependencies, downstream callers, owners, and paths."""
        upstream, up_paths = self._bfs(service_id, direction="upstream", max_depth=max_depth)
        downstream, down_paths = self._bfs(service_id, direction="downstream", max_depth=max_depth)
        all_involved = [service_id, *upstream, *downstream]
        owners = self.compute_impacted_owners(all_involved)

        return BlastRadiusResult(
            service_id=service_id,
            upstream_dependencies=upstream,
            downstream_impacted=downstream,
            affected_owners=owners,
            traversal_paths=[*up_paths, *down_paths],
        )
