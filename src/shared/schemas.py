"""Strict Pydantic data contracts shared across tools, agent, and orchestration."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ServiceTier = Literal["edge", "core", "data"]
SLATier = Literal["P0", "P1", "P2"]
EdgeRelationship = Literal[
    "CALLS_SYNC_HTTP",
    "READS_WRITES_DB",
    "PUBLISHES_ASYNC",
    "CACHES_IN",
]
EdgeCriticality = Literal["HARD", "SOFT"]
SeverityLevel = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
RemediationActionType = Literal[
    "OPEN_PR_CONFIG_FIX",
    "OPEN_PR_ROLLBACK",
    "ESCALATE_MANUAL_TRIAGE",
]


class ServiceNode(BaseModel):
    """Represents a microservice or infrastructure component in the dependency graph."""

    id: str = Field(..., min_length=1)
    tier: ServiceTier
    owner_team: str = Field(..., min_length=1)
    slack_channel: str = Field(..., pattern=r"^#.+")
    repo_path: str = Field(..., min_length=1)
    sla_tier: SLATier = "P1"


class ServiceEdge(BaseModel):
    """Directed dependency edge from caller/producer (source) to dependency (target)."""

    source: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    type: EdgeRelationship
    criticality: EdgeCriticality = "HARD"


class ServiceGraphData(BaseModel):
    """Validated service dependency graph payload."""

    nodes: list[ServiceNode]
    edges: list[ServiceEdge]


class OutageWebhookPayload(BaseModel):
    """Incoming monitoring alert payload accepted by the webhook API."""

    alert_id: str = Field(..., min_length=1)
    service: str = Field(..., min_length=1)
    severity: SeverityLevel
    error_signature: str = Field(..., min_length=1)
    timestamp: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(),
    )
    environment: str = "prod"
    metadata: dict[str, Any] = Field(default_factory=dict)


class TraversalPath(BaseModel):
    """Single directed dependency hop discovered during graph traversal."""

    direction: Literal["upstream", "downstream"]
    source: str
    target: str
    relationship: EdgeRelationship
    criticality: EdgeCriticality
    depth: int = Field(..., ge=1)


class AffectedOwner(BaseModel):
    """Deduplicated engineering team and Slack channel responsible for affected services."""

    owner_team: str
    slack_channel: str
    services: list[str] = Field(default_factory=list)


class BlastRadiusResult(BaseModel):
    """Structured structural context returned by GraphRAG traversal."""

    service_id: str
    upstream_dependencies: list[str] = Field(default_factory=list)
    downstream_impacted: list[str] = Field(default_factory=list)
    affected_owners: list[AffectedOwner] = Field(default_factory=list)
    traversal_paths: list[TraversalPath] = Field(default_factory=list)


class DiagnosticEvidence(BaseModel):
    """Atomic verifiable observation gathered from a read-only diagnostic tool."""

    tool_name: str = Field(..., min_length=1)
    service_id: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    raw_reference: str = Field(..., min_length=1)


class RemediationAction(BaseModel):
    """Proposed state-changing fix gated behind deterministic checks and HITL approval."""

    action_type: RemediationActionType
    target_repo: str = Field(..., min_length=1)
    target_file: str = Field(..., min_length=1)
    proposed_diff: str = Field(..., min_length=1)
    risk_score: float = Field(..., ge=0.0, le=1.0)


class InvestigationReport(BaseModel):
    """Final structured output returned by the diagnostic agent."""

    incident_id: str = Field(..., min_length=1)
    alerted_service: str = Field(..., min_length=1)
    root_cause_service: str = Field(..., min_length=1)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    root_cause_summary: str = Field(..., min_length=1)
    evidence_chain: list[DiagnosticEvidence] = Field(default_factory=list)
    blast_radius: BlastRadiusResult
    cited_runbooks: list[str] = Field(default_factory=list)
    proposed_remediation: RemediationAction | None = None
    risk_level: RiskLevel
