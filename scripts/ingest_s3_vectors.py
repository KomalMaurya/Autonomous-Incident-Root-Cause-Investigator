"""Chunk, embed, and upsert markdown runbooks & post-mortems into Amazon S3 Vectors."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import boto3
import yaml
from botocore.config import Config
from botocore.exceptions import ClientError

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_RUNBOOKS_DIR = ROOT_DIR / "data" / "runbooks"
DEFAULT_INDEX_NAME = "runbooks-v1"
DEFAULT_EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"
EMBEDDING_DIMENSION = 1024

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


@dataclass(frozen=True)
class RunbookDocument:
    """Parsed markdown runbook or post-mortem with YAML frontmatter."""

    doc_id: str
    source_file: str
    service: str
    doc_type: str
    severity: str
    last_verified: str
    body: str


@dataclass(frozen=True)
class RunbookChunk:
    """Single heading-aware chunk ready for embedding and S3 Vectors upsert."""

    key: str
    service: str
    doc_type: str
    source_file: str
    chunk_text: str


def parse_runbook_markdown(path: Path) -> RunbookDocument:
    """Parse a markdown file containing YAML frontmatter metadata."""
    raw = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(raw)
    if not match:
        raise ValueError(f"Runbook '{path.name}' is missing required YAML frontmatter")

    metadata = yaml.safe_load(match.group(1)) or {}
    body = match.group(2).strip()
    required = ("service", "doc_type", "severity", "last_verified")
    missing = [key for key in required if not metadata.get(key)]
    if missing:
        raise ValueError(f"Runbook '{path.name}' missing frontmatter keys: {missing}")

    return RunbookDocument(
        doc_id=path.stem,
        source_file=path.name,
        service=str(metadata["service"]),
        doc_type=str(metadata["doc_type"]),
        severity=str(metadata["severity"]),
        last_verified=str(metadata["last_verified"]),
        body=body,
    )


def _estimate_tokens(text: str) -> int:
    """Approximate token count (~0.75 words per token -> ~1.33x word count)."""
    words = len(text.split())
    return max(1, int(words * 1.35))


def _split_oversized_section(
    header_prefix: str,
    section_text: str,
    max_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    words = section_text.split()
    max_words = max(40, int(max_tokens / 1.35))
    overlap_words = min(max_words // 3, max(10, int(overlap_tokens / 1.35)))

    if len(words) <= max_words:
        return [f"{header_prefix}\n\n{section_text}".strip() if header_prefix else section_text]

    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + max_words)
        slice_text = " ".join(words[start:end])
        full_text = f"{header_prefix}\n\n{slice_text}".strip() if header_prefix else slice_text
        chunks.append(full_text)
        if end >= len(words):
            break
        start = max(start + 1, end - overlap_words)
    return chunks


def chunk_markdown_by_headings(
    doc: RunbookDocument,
    max_tokens: int = 500,
    overlap_tokens: int = 60,
) -> list[RunbookChunk]:
    """Split a markdown runbook by ## / ### headings while keeping steps intact."""
    lines = doc.body.splitlines()
    title_line = ""
    sections: list[tuple[str, str]] = []
    current_heading = ""
    current_lines: list[str] = []

    for line in lines:
        if line.startswith("# ") and not title_line:
            title_line = line.strip()
            continue
        if line.startswith("## ") or line.startswith("### "):
            if current_lines:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = line.strip()
            current_lines = []
        else:
            current_lines.append(line)

    if current_lines or current_heading:
        sections.append((current_heading, "\n".join(current_lines).strip()))

    if not sections:
        sections = [("", doc.body)]

    raw_chunks: list[str] = []
    buffer_parts: list[str] = []
    for heading, content in sections:
        section_block = f"{heading}\n{content}".strip() if heading else content
        if not section_block:
            continue

        candidate = "\n\n".join([*buffer_parts, section_block])
        header_ctx = title_line
        if buffer_parts and _estimate_tokens(f"{header_ctx}\n\n{candidate}") <= max_tokens:
            buffer_parts.append(section_block)
            continue

        if buffer_parts:
            combined = "\n\n".join(buffer_parts)
            raw_chunks.extend(
                _split_oversized_section(header_ctx, combined, max_tokens, overlap_tokens)
            )
            buffer_parts = []

        if _estimate_tokens(f"{header_ctx}\n\n{section_block}") > max_tokens:
            raw_chunks.extend(
                _split_oversized_section(header_ctx, section_block, max_tokens, overlap_tokens)
            )
        else:
            buffer_parts.append(section_block)

    if buffer_parts:
        combined = "\n\n".join(buffer_parts)
        raw_chunks.extend(
            _split_oversized_section(title_line, combined, max_tokens, overlap_tokens)
        )

    return [
        RunbookChunk(
            key=f"{doc.doc_id}#chunk-{idx}",
            service=doc.service,
            doc_type=doc.doc_type,
            source_file=doc.source_file,
            chunk_text=text,
        )
        for idx, text in enumerate(raw_chunks)
    ]


def build_vector_record(chunk: RunbookChunk, embedding: list[float]) -> dict[str, Any]:
    """Format a chunk and embedding into the S3 Vectors PutVectors item schema."""
    return {
        "key": chunk.key,
        "data": {"float32": embedding},
        "metadata": {
            "service": chunk.service,
            "doc_type": chunk.doc_type,
            "source_file": chunk.source_file,
            "chunk_text": chunk.chunk_text,
        },
    }


def embed_text(
    bedrock_client: Any,
    text: str,
    model_id: str = DEFAULT_EMBEDDING_MODEL,
    max_retries: int = 6,
) -> list[float]:
    """Generate a 1024-dim normalized vector via Amazon Bedrock Titan Embeddings v2."""
    body = json.dumps(
        {
            "inputText": text,
            "dimensions": EMBEDDING_DIMENSION,
            "normalize": True,
        }
    )
    for attempt in range(max_retries):
        try:
            response = bedrock_client.invoke_model(
                modelId=model_id,
                contentType="application/json",
                accept="application/json",
                body=body,
            )
            payload = json.loads(response["body"].read())
            return [float(x) for x in payload["embedding"]]
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code != "ThrottlingException" or attempt == max_retries - 1:
                raise
            time.sleep(min(2.0 * (2**attempt), 30.0))
    raise RuntimeError("Unreachable retry loop exit")


def ensure_vector_bucket_and_index(
    s3vectors_client: Any,
    bucket_name: str,
    index_name: str,
) -> None:
    """Idempotently create the S3 Vector bucket and cosine float32 index."""
    try:
        s3vectors_client.get_vector_bucket(vectorBucketName=bucket_name)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NotFoundException":
            raise
        s3vectors_client.create_vector_bucket(vectorBucketName=bucket_name)

    try:
        s3vectors_client.get_index(vectorBucketName=bucket_name, indexName=index_name)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NotFoundException":
            raise
        s3vectors_client.create_index(
            vectorBucketName=bucket_name,
            indexName=index_name,
            dataType="float32",
            dimension=EMBEDDING_DIMENSION,
            distanceMetric="cosine",
            metadataConfiguration={"nonFilterableMetadataKeys": ["chunk_text"]},
        )


def load_all_chunks(runbooks_dir: Path) -> list[RunbookChunk]:
    """Parse and chunk all markdown runbooks in the target directory."""
    chunks: list[RunbookChunk] = []
    for path in sorted(runbooks_dir.glob("*.md")):
        doc = parse_runbook_markdown(path)
        chunks.extend(chunk_markdown_by_headings(doc))
    return chunks


def ingest_runbooks(
    runbooks_dir: Path,
    bucket_name: str,
    index_name: str,
    region: str,
    embedding_model_id: str = DEFAULT_EMBEDDING_MODEL,
    ensure_index: bool = True,
) -> int:
    """Embed and upsert all runbook chunks to Amazon S3 Vectors."""
    chunks = load_all_chunks(runbooks_dir)
    s3vectors = boto3.client("s3vectors", region_name=region)
    bedrock = boto3.client(
        "bedrock-runtime",
        region_name=region,
        config=Config(retries={"max_attempts": 10, "mode": "adaptive"}),
    )

    if ensure_index:
        ensure_vector_bucket_and_index(s3vectors, bucket_name=bucket_name, index_name=index_name)

    vectors: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks):
        if idx > 0:
            time.sleep(0.35)
        vectors.append(
            build_vector_record(
                chunk=chunk,
                embedding=embed_text(bedrock, chunk.chunk_text, model_id=embedding_model_id),
            )
        )

    batch_size = 50
    for i in range(0, len(vectors), batch_size):
        s3vectors.put_vectors(
            vectorBucketName=bucket_name,
            indexName=index_name,
            vectors=vectors[i : i + batch_size],
        )
    return len(vectors)


def run_retrieval_smoke_test(
    s3vectors_client: Any,
    bedrock_client: Any,
    bucket_name: str,
    index_name: str,
    embedding_model_id: str = DEFAULT_EMBEDDING_MODEL,
) -> list[dict[str, Any]]:
    """Verify graph-constrained metadata filtering ranks pm_2025_payment_db_pool.md #1."""
    query = (
        "payment-service postgres connection pool exhaustion "
        "QueuePool limit reached after deploy"
    )
    query_vec = embed_text(bedrock_client, query, model_id=embedding_model_id)
    service_filter = {
        "service": {
            "$in": ["checkout-api", "payment-service", "postgres-payments-primary"]
        }
    }
    response = s3vectors_client.query_vectors(
        vectorBucketName=bucket_name,
        indexName=index_name,
        topK=5,
        queryVector={"float32": query_vec},
        filter=service_filter,
        returnMetadata=True,
        returnDistance=True,
    )
    results = response.get("vectors", [])
    if not results:
        raise AssertionError("Smoke test returned 0 vectors")

    top_file = results[0].get("metadata", {}).get("source_file")
    if top_file != "pm_2025_payment_db_pool.md":
        raise AssertionError(
            f"Expected pm_2025_payment_db_pool.md at rank #1, got '{top_file}'"
        )

    for item in results:
        svc = item.get("metadata", {}).get("service")
        if svc == "auth-service":
            raise AssertionError("Distractor service 'auth-service' leaked past metadata filter")

    return results


def _resolve_bucket_name(explicit: str | None, region: str) -> str:
    if explicit and "<account-id>" not in explicit:
        return explicit
    account_id = boto3.client("sts", region_name=region).get_caller_identity()["Account"]
    return f"incident-runbooks-vectors-{account_id}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest markdown runbooks into Amazon S3 Vectors.")
    parser.add_argument("--runbooks-dir", default=str(DEFAULT_RUNBOOKS_DIR))
    parser.add_argument("--bucket-name", default=os.getenv("S3_VECTOR_BUCKET"))
    parser.add_argument("--index-name", default=os.getenv("S3_VECTOR_INDEX", DEFAULT_INDEX_NAME))
    parser.add_argument(
        "--region",
        default=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-southeast-2",
    )
    parser.add_argument(
        "--embedding-model",
        default=os.getenv("EMBEDDING_MODEL_ID", DEFAULT_EMBEDDING_MODEL),
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()

    runbooks_dir = Path(args.runbooks_dir)
    if args.dry_run:
        chunks = load_all_chunks(runbooks_dir)
        print(
            f"[DRY RUN] Parsed {len(list(runbooks_dir.glob('*.md')))} runbooks -> "
            f"{len(chunks)} chunks for index '{args.index_name}' ({args.region})."
        )
        return

    bucket_name = _resolve_bucket_name(args.bucket_name, args.region)
    count = ingest_runbooks(
        runbooks_dir=runbooks_dir,
        bucket_name=bucket_name,
        index_name=args.index_name,
        region=args.region,
        embedding_model_id=args.embedding_model,
        ensure_index=True,
    )
    print(
        f"Upserted {count} vectors into "
        f"s3vectors://{bucket_name}/{args.index_name} ({args.region})."
    )

    if args.smoke_test:
        s3vectors = boto3.client("s3vectors", region_name=args.region)
        bedrock = boto3.client("bedrock-runtime", region_name=args.region)
        results = run_retrieval_smoke_test(
            s3vectors_client=s3vectors,
            bedrock_client=bedrock,
            bucket_name=bucket_name,
            index_name=args.index_name,
            embedding_model_id=args.embedding_model,
        )
        print(f"Smoke test passed! Returned {len(results)} filtered hits:")
        for rank, item in enumerate(results, start=1):
            meta = item.get("metadata", {})
            print(
                f"  #{rank}: key={item.get('key')} service={meta.get('service')} "
                f"source={meta.get('source_file')} distance={item.get('distance'):.4f}"
            )


if __name__ == "__main__":
    main()
