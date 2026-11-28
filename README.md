# Autonomous Incident & Root-Cause Investigator

Production-grade, event-driven serverless AI incident response system combining **Semantic RAG (Amazon S3 Vectors)** with **Structural GraphRAG (Service Dependency Graph)**, read-only diagnostics via **Amazon Bedrock AgentCore Gateway (MCP)**, and a **Human-in-the-Loop (HITL) Approval Circuit Breaker** in **AWS Step Functions**.

## Local Setup (Phase 0)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
```

Configure environment variables by copying `.env.example` to `.env`:

```bash
cp .env.example .env
```

## Verification

```bash
ruff check .
pytest
```
