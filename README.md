# Prometheus Metrics PII Scanner

A dockerized Python batch script that scrapes Prometheus metrics from Spring Boot microservices, detects personally identifiable information (PII) in metric label values using Microsoft Presidio, and uploads a CSV report to Azure Blob Storage.

## How It Works

1. Scrapes `/actuator/prometheus` from each configured microservice
2. Parses every metric line and extracts label values
3. Runs each label value through Presidio's PII analyzer (emails, phone numbers, credit cards, SSNs, etc.)
4. Writes all PII findings to a CSV report
5. Uploads the report to Azure Blob Storage under a date-partitioned path (`year=YYYY/month=MM/day=DD/`)

## Prerequisites

- Docker
- Access to an Azure Storage Account (see [AZURE_SETUP.md](AZURE_SETUP.md))
- A Kubernetes cluster (AKS) with `kubectl` configured
- The target Spring Boot microservices must expose `/actuator/prometheus`

## Configuration

All configuration is via environment variables:

| Variable | Required | Default | Description |
|---|---|---|---|
| `AZURE_STORAGE_CONNECTION_STRING` | Yes | — | Azure Storage connection string |
| `BLOB_CONTAINER` | No | `metrics-pii-reports` | Blob container name |
| `METRICS_PORT` | No | `8080` | Actuator port |
| `METRICS_PATH` | No | `/actuator/prometheus` | Metrics endpoint path |
| `LOG_LEVEL` | No | `INFO` | Logging level |

To change the list of microservices to scan, edit the `MICROSERVICES` list in `scanner.py`.

## Build the Docker Image

```bash
docker build -t prometheus-pii-scanner:latest .
```

## Run Locally (for testing)

```bash
docker run --rm \
  -e AZURE_STORAGE_CONNECTION_STRING='DefaultEndpointsProtocol=https;AccountName=pm5racebucket;AccountKey=<key>;EndpointSuffix=core.windows.net' \
  prometheus-pii-scanner:latest
```

## Push to a Container Registry

Push the image to Azure Container Registry (ACR) or any registry your AKS cluster can pull from:

```bash
# Tag for ACR
ACR_NAME="myregistry"
docker tag prometheus-pii-scanner:latest ${ACR_NAME}.azurecr.io/prometheus-pii-scanner:latest

# Log in and push
az acr login --name $ACR_NAME
docker push ${ACR_NAME}.azurecr.io/prometheus-pii-scanner:latest
```

## Deploy to AKS

### 1. Create the Azure Storage Secret

```bash
kubectl create secret generic azure-storage \
  --from-literal=connection-string='<your-connection-string>'
```

### 2. Apply the CronJob

Create a file called `cronjob.yaml`:

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: prometheus-pii-scanner
spec:
  schedule: "0 2 * * *"          # runs daily at 02:00 UTC
  concurrencyPolicy: Forbid
  successfulJobsHistoryLimit: 3
  failedJobsHistoryLimit: 3
  jobTemplate:
    spec:
      backoffLimit: 2
      template:
        spec:
          restartPolicy: OnFailure
          containers:
            - name: scanner
              image: <your-acr>.azurecr.io/prometheus-pii-scanner:latest
              env:
                - name: AZURE_STORAGE_CONNECTION_STRING
                  valueFrom:
                    secretKeyRef:
                      name: azure-storage
                      key: connection-string
              resources:
                requests:
                  memory: "512Mi"
                  cpu: "250m"
                limits:
                  memory: "1Gi"
                  cpu: "500m"
```

Apply it:

```bash
kubectl apply -f cronjob.yaml
```

### 3. Trigger a Manual Run (optional)

```bash
kubectl create job --from=cronjob/prometheus-pii-scanner pii-scan-manual
```

### 4. Check Logs

```bash
# List jobs
kubectl get jobs

# View logs of the latest pod
kubectl logs -l job-name=pii-scan-manual
```

## Output

The CSV report contains these columns:

| Column | Description |
|---|---|
| `microservice` | Hostname of the scraped service |
| `metric_name` | Prometheus metric name |
| `metric_value` | The numeric value of the metric |
| `label_name` | The label key where PII was found |
| `label_value` | The full label value |
| `entity_type` | Presidio entity type (e.g. `EMAIL_ADDRESS`, `PHONE_NUMBER`) |
| `score` | Presidio confidence score (0–1) |
| `start` | Start index of the PII in the label value |
| `end` | End index of the PII in the label value |
| `recognized_text` | The actual PII text detected |
