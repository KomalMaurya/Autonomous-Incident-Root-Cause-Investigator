"""Unit tests for GraphRAG ServiceGraphEngine traversal and DynamoDB adjacency seeding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared.graph_engine import ServiceGraphEngine, ServiceNotFoundError
from shared.schemas import ServiceGraphData

ROOT_DIR = Path(__file__).resolve().parents[2]
GRAPH_FILE = ROOT_DIR / "data" / "service_graph.json"


@pytest.fixture
def engine() -> ServiceGraphEngine:
    return ServiceGraphEngine.from_json_file(GRAPH_FILE)


def test_checkout_upstream_discovers_payment_and_postgres(engine: ServiceGraphEngine) -> None:
    upstream = engine.get_upstream_dependencies("checkout-api", max_depth=3)
    assert "payment-service" in upstream
    assert "postgres-payments-primary" in upstream
    assert "inventory-service" in upstream
    assert upstream.index("payment-service") < upstream.index("postgres-payments-primary")


def test_checkout_downstream_discovers_storefront_and_mobile_bff(
    engine: ServiceGraphEngine,
) -> None:
    downstream = engine.get_downstream_blast_radius("checkout-api", max_depth=3)
    assert "api-gateway-edge" in downstream
    assert "web-storefront" in downstream
    assert "mobile-bff" in downstream


def test_depth_limit_stops_transitive_hops(engine: ServiceGraphEngine) -> None:
    depth_one_upstream = engine.get_upstream_dependencies("checkout-api", max_depth=1)
    assert "payment-service" in depth_one_upstream
    assert "postgres-payments-primary" not in depth_one_upstream

    depth_one_downstream = engine.get_downstream_blast_radius("checkout-api", max_depth=1)
    assert depth_one_downstream == ["api-gateway-edge"]


def test_analyze_blast_radius_deduplicates_owners(engine: ServiceGraphEngine) -> None:
    result = engine.analyze_blast_radius("checkout-api", max_depth=3)
    assert result.service_id == "checkout-api"
    channels = [owner.slack_channel for owner in result.affected_owners]
    assert "#oncall-payments" in channels
    assert "#oncall-checkout" in channels
    assert "#oncall-storefront" in channels

    # Ensure each (owner_team, slack_channel) pair appears at most once
    keys = [(owner.owner_team, owner.slack_channel) for owner in result.affected_owners]
    assert len(keys) == len(set(keys))
    assert any(path.target == "postgres-payments-primary" for path in result.traversal_paths)


def test_unknown_service_raises_service_not_found(engine: ServiceGraphEngine) -> None:
    with pytest.raises(ServiceNotFoundError):
        engine.get_upstream_dependencies("non-existent-service")


def test_adjacency_items_round_trip(engine: ServiceGraphEngine) -> None:
    from scripts.seed_service_graph import build_adjacency_items

    raw = json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
    graph_data = ServiceGraphData.model_validate(raw)
    items = build_adjacency_items(graph_data)

    rebuilt = ServiceGraphEngine.from_adjacency_items(items)
    assert rebuilt.get_upstream_dependencies("checkout-api", max_depth=3) == (
        engine.get_upstream_dependencies("checkout-api", max_depth=3)
    )
    assert rebuilt.get_downstream_blast_radius("checkout-api", max_depth=3) == (
        engine.get_downstream_blast_radius("checkout-api", max_depth=3)
    )
