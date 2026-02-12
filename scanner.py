"""Prometheus Metrics PII Scanner.

Scrapes Prometheus metrics from Spring Boot microservices,
analyzes label values for PII using Microsoft Presidio,
and uploads findings to Azure Blob Storage.
"""

import csv
import io
import logging
import os
import re
from datetime import datetime, timezone

import requests
from azure.storage.blob import BlobServiceClient
from presidio_analyzer import AnalyzerEngine

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MICROSERVICES = [
    "service-a",
    "service-b",
    "service-c",
]

METRICS_PORT = int(os.getenv("METRICS_PORT", "8080"))
METRICS_PATH = os.getenv("METRICS_PATH", "/actuator/prometheus")

AZURE_CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
BLOB_CONTAINER = os.getenv("BLOB_CONTAINER", "metrics-pii-reports")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Prometheus text format parser (lightweight, no extra dependency)
# ---------------------------------------------------------------------------

# Matches lines like:  metric_name{label1="val1",label2="val2"} 123.0
_METRIC_RE = re.compile(
    r'^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)'
    r'(?:\{(?P<labels>[^}]*)\})?\s+'
    r'(?P<value>\S+)'
)

# Matches individual label pairs inside braces: key="value"
_LABEL_RE = re.compile(r'(?P<key>[a-zA-Z_][a-zA-Z0-9_]*)="(?P<val>(?:[^"\\]|\\.)*)"')


def parse_prometheus_text(text: str):
    """Yield (metric_name, {label_dict}, value_str) for each sample line."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _METRIC_RE.match(line)
        if not m:
            continue
        name = m.group("name")
        value = m.group("value")
        labels = {}
        if m.group("labels"):
            for lm in _LABEL_RE.finditer(m.group("labels")):
                labels[lm.group("key")] = lm.group("val")
        yield name, labels, value


# ---------------------------------------------------------------------------
# Scraping
# ---------------------------------------------------------------------------


def scrape_metrics(host: str) -> str:
    """Fetch the Prometheus metrics endpoint for a microservice."""
    url = f"http://{host}:{METRICS_PORT}{METRICS_PATH}"
    log.info("Scraping %s", url)
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.text


# ---------------------------------------------------------------------------
# PII analysis
# ---------------------------------------------------------------------------


def analyze_labels(analyzer: AnalyzerEngine, labels: dict) -> list:
    """Return a list of PII findings for the label *values*."""
    findings = []
    for label_name, label_value in labels.items():
        results = analyzer.analyze(text=label_value, language="en")
        for r in results:
            findings.append(
                {
                    "label_name": label_name,
                    "label_value": label_value,
                    "entity_type": r.entity_type,
                    "score": round(r.score, 4),
                    "start": r.start,
                    "end": r.end,
                    "recognized_text": label_value[r.start : r.end],
                }
            )
    return findings


# ---------------------------------------------------------------------------
# CSV report
# ---------------------------------------------------------------------------

CSV_COLUMNS = [
    "microservice",
    "metric_name",
    "metric_value",
    "label_name",
    "label_value",
    "entity_type",
    "score",
    "start",
    "end",
    "recognized_text",
]


def build_csv(rows: list[dict]) -> str:
    """Build a CSV string from a list of row dicts."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Azure Blob upload
# ---------------------------------------------------------------------------


def upload_to_blob(csv_content: str, run_time: datetime) -> str:
    """Upload the CSV report to Azure Blob Storage with date partitioning."""
    blob_path = (
        f"year={run_time.year}/"
        f"month={run_time.month:02d}/"
        f"day={run_time.day:02d}/"
        f"pii_report_{run_time.strftime('%Y%m%d_%H%M%S')}.csv"
    )

    blob_service = BlobServiceClient.from_connection_string(AZURE_CONNECTION_STRING)
    container_client = blob_service.get_container_client(BLOB_CONTAINER)

    # Create the container if it doesn't exist
    try:
        container_client.create_container()
        log.info("Created container '%s'", BLOB_CONTAINER)
    except Exception:
        # Container already exists – that's fine
        pass

    blob_client = container_client.get_blob_client(blob_path)
    blob_client.upload_blob(csv_content, overwrite=True)
    log.info("Uploaded report to %s/%s", BLOB_CONTAINER, blob_path)
    return blob_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    run_time = datetime.now(timezone.utc)
    log.info("PII scan started at %s", run_time.isoformat())

    analyzer = AnalyzerEngine()
    all_rows: list[dict] = []

    for host in MICROSERVICES:
        try:
            raw = scrape_metrics(host)
        except requests.RequestException as exc:
            log.error("Failed to scrape %s: %s", host, exc)
            continue

        for metric_name, labels, metric_value in parse_prometheus_text(raw):
            if not labels:
                continue
            findings = analyze_labels(analyzer, labels)
            for f in findings:
                all_rows.append(
                    {
                        "microservice": host,
                        "metric_name": metric_name,
                        "metric_value": metric_value,
                        **f,
                    }
                )

    if not all_rows:
        log.info("No PII detected in any metrics. Nothing to upload.")
        return

    log.info("Found %d PII occurrence(s) across all services.", len(all_rows))
    csv_content = build_csv(all_rows)

    # Write local copy for debugging / container log inspection
    local_path = "/tmp/pii_report.csv"
    with open(local_path, "w") as fh:
        fh.write(csv_content)
    log.info("Local report written to %s", local_path)

    if not AZURE_CONNECTION_STRING:
        log.warning(
            "AZURE_STORAGE_CONNECTION_STRING not set – skipping blob upload."
        )
        return

    blob_path = upload_to_blob(csv_content, run_time)
    log.info("Done. Report at %s/%s", BLOB_CONTAINER, blob_path)


if __name__ == "__main__":
    main()
