# Azure Blob Storage Setup

## 1. Create a Storage Account

```bash
# Set variables
RESOURCE_GROUP="rg-prometheus-pii"
STORAGE_ACCOUNT="pm5racebucket"      # must be globally unique, lowercase, 3-24 chars
LOCATION="westeurope"                # choose your region

# Create resource group (skip if it already exists)
az group create --name $RESOURCE_GROUP --location $LOCATION

# Create the storage account
az storage account create \
  --name $STORAGE_ACCOUNT \
  --resource-group $RESOURCE_GROUP \
  --location $LOCATION \
  --sku Standard_LRS \
  --kind StorageV2
```

## 2. Create the Blob Container

```bash
az storage container create \
  --name metrics-pii-reports \
  --account-name $STORAGE_ACCOUNT
```

## 3. Get the Connection String

The scanner authenticates using a connection string passed via the
`AZURE_STORAGE_CONNECTION_STRING` environment variable.

```bash
az storage account show-connection-string \
  --name $STORAGE_ACCOUNT \
  --resource-group $RESOURCE_GROUP \
  --output tsv
```

This returns a value like:

```
DefaultEndpointsProtocol=https;AccountName=pm5racebucket;AccountKey=<key>;EndpointSuffix=core.windows.net
```

Save it — you will need it when creating the Kubernetes Secret.

## 4. Create a Kubernetes Secret

Store the connection string in a Kubernetes secret so the CronJob can use it:

```bash
kubectl create secret generic azure-storage \
  --from-literal=connection-string='<paste-connection-string-here>'
```

## 5. Information Required by the Scanner

| Variable | Description | Example |
|---|---|---|
| `AZURE_STORAGE_CONNECTION_STRING` | Full connection string from step 3 | `DefaultEndpointsProtocol=https;...` |
| `BLOB_CONTAINER` | Container name (default: `metrics-pii-reports`) | `metrics-pii-reports` |
| `METRICS_PORT` | Port of the actuator endpoint (default: `8080`) | `8080` |
| `METRICS_PATH` | Path to Prometheus metrics (default: `/actuator/prometheus`) | `/actuator/prometheus` |
| `LOG_LEVEL` | Python log level (default: `INFO`) | `DEBUG` |

## 6. Blob Path Structure

Reports are stored with date-partitioned paths:

```
metrics-pii-reports/
  year=2026/
    month=02/
      day=12/
        pii_report_20260212_143022.csv
```

This makes it easy to query with tools like Azure Data Explorer or Synapse.
