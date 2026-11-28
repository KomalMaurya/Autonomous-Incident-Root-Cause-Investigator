"""Idempotently seed data/service_graph.json into the ServiceDependencyGraph DynamoDB table."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from shared.schemas import ServiceGraphData  # noqa: E402


def build_adjacency_items(graph_data: ServiceGraphData) -> list[dict[str, Any]]:
    """Convert nodes and edges into DynamoDB adjacency-list items."""
    items: list[dict[str, Any]] = []

    for node in graph_data.nodes:
        items.append(
            {
                "pk": f"NODE#{node.id}",
                "sk": "METADATA",
                "entity_type": "NODE",
                "service_id": node.id,
                "tier": node.tier,
                "owner_team": node.owner_team,
                "slack_channel": node.slack_channel,
                "repo_path": node.repo_path,
                "sla_tier": node.sla_tier,
            }
        )

    for edge in graph_data.edges:
        items.append(
            {
                "pk": f"NODE#{edge.source}",
                "sk": f"EDGE_OUT#{edge.target}",
                "entity_type": "EDGE_OUT",
                "source": edge.source,
                "target": edge.target,
                "type": edge.type,
                "criticality": edge.criticality,
            }
        )
        items.append(
            {
                "pk": f"NODE#{edge.target}",
                "sk": f"EDGE_IN#{edge.source}",
                "entity_type": "EDGE_IN",
                "source": edge.source,
                "target": edge.target,
                "type": edge.type,
                "criticality": edge.criticality,
            }
        )

    return items


def seed_dynamodb(
    items: list[dict[str, Any]],
    table_name: str,
    region: str,
) -> int:
    """Write adjacency-list items idempotently using DynamoDB batch_writer."""
    dynamodb = boto3.resource("dynamodb", region_name=region)
    table = dynamodb.Table(table_name)
    with table.batch_writer(overwrite_by_pkeys=["pk", "sk"]) as batch:
        for item in items:
            batch.put_item(Item=item)
    return len(items)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed ServiceDependencyGraph DynamoDB table.")
    parser.add_argument(
        "--graph-file",
        default=str(ROOT_DIR / "data" / "service_graph.json"),
        help="Path to service_graph.json",
    )
    parser.add_argument(
        "--table-name",
        default=os.getenv("SERVICE_GRAPH_TABLE", "ServiceDependencyGraph"),
        help="DynamoDB table name",
    )
    parser.add_argument(
        "--region",
        default=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-southeast-2",
        help="AWS region",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print item count without writing to DynamoDB",
    )
    args = parser.parse_args()

    raw = json.loads(Path(args.graph_file).read_text(encoding="utf-8"))
    graph_data = ServiceGraphData.model_validate(raw)
    items = build_adjacency_items(graph_data)

    if args.dry_run:
        print(
            f"[DRY RUN] Validated {len(graph_data.nodes)} nodes and "
            f"{len(graph_data.edges)} edges -> {len(items)} DynamoDB items "
            f"for table '{args.table_name}' ({args.region})."
        )
        return

    written = seed_dynamodb(items=items, table_name=args.table_name, region=args.region)
    print(f"Seeded {written} items into DynamoDB table '{args.table_name}' ({args.region}).")


if __name__ == "__main__":
    main()
