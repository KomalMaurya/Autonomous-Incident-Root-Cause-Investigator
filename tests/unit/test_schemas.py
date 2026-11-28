"""Unit tests for shared Pydantic schemas."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.schemas import (
    AffectedOwner,
    BlastRadiusResult,
    DiagnosticEvidence,
    InvestigationReport,
    OutageWebhookPayload,
    RemediationAction,
    ServiceGraphData,
)

ROOT_DIR = Path(__file__).resolve().parents[2]


def test_outage_webhook_payload_defaults() -> None:
    payload = OutageWebhookPayload(
        alert_id="ALT-001",
        service="checkout-api",
        severity="SEV-1",
        error_signature="504 Gateway Timeout",
    )
    assert payload.environment == "prod"
    assert payload.timestamp
    assert payload.metadata == {}


def test_investigation_report_round_trip() -> None:
    report = InvestigationReport(
        incident_id="INC-001",
        alerted_service="checkout-api",
        root_cause_service="payment-service",
        confidence_score=0.94,
        root_cause_summary="v2.14.8 reduced DB_MAX_POOL_SIZE from 50 to 5",
        evidence_chain=[
            DiagnosticEvidence(
                tool_name="traverse_blast_radius",
                service_id="checkout-api",
                summary="checkout-api depends on payment-service (HARD)",
                raw_reference="ServiceDependencyGraph:checkout-api",
            ),
            DiagnosticEvidence(
                tool_name="get_recent_deployments",
                service_id="payment-service",
                summary="Deployed v2.14.8 12m ago modifying config/prod.yaml",
                raw_reference="commit:8f31d2c",
            ),
        ],
        blast_radius=BlastRadiusResult(
            service_id="checkout-api",
            upstream_dependencies=["payment-service", "postgres-payments-primary"],
            downstream_impacted=["api-gateway-edge", "web-storefront", "mobile-bff"],
            affected_owners=[
                AffectedOwner(
                    owner_team="team-payments",
                    slack_channel="#oncall-payments",
                    services=["payment-service"],
                )
            ],
        ),
        cited_runbooks=["pm_2025_payment_db_pool.md"],
        proposed_remediation=RemediationAction(
            action_type="OPEN_PR_CONFIG_FIX",
            target_repo="org/sample-ecommerce-microservices",
            target_file="services/payment-service/config/prod.yaml",
            proposed_diff="-DB_MAX_POOL_SIZE: 5\n+DB_MAX_POOL_SIZE: 50",
            risk_score=0.15,
        ),
        risk_level="LOW",
    )

    serialized = report.model_dump_json()
    restored = InvestigationReport.model_validate_json(serialized)
    assert restored.root_cause_service == "payment-service"
    assert restored.proposed_remediation is not None
    assert restored.proposed_remediation.target_file == "services/payment-service/config/prod.yaml"


def test_confidence_score_bounds_enforced() -> None:
    with pytest.raises(ValidationError):
        InvestigationReport(
            incident_id="INC-002",
            alerted_service="checkout-api",
            root_cause_service="payment-service",
            confidence_score=1.5,
            root_cause_summary="Invalid confidence",
            blast_radius=BlastRadiusResult(service_id="checkout-api"),
            risk_level="HIGH",
        )


def test_service_graph_json_validates_cleanly() -> None:
    graph_path = ROOT_DIR / "data" / "service_graph.json"
    data = ServiceGraphData.model_validate(json.loads(graph_path.read_text(encoding="utf-8")))
    assert 10 <= len(data.nodes) <= 12
    assert len(data.edges) >= 12


def test_scenario_01_telemetry_matches_expected_schema() -> None:
    telemetry_path = ROOT_DIR / "data" / "mock_telemetry" / "scenario_01_db_pool_exhaustion.json"
    raw = json.loads(telemetry_path.read_text(encoding="utf-8"))
    alert = OutageWebhookPayload.model_validate(raw["trigger_alert"])
    assert alert.service == "checkout-api"
    assert raw["expected_ground_truth"]["root_cause_service"] == "payment-service"
