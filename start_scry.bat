@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

set "CLUSTER_NAME=scry-spire"
set "IMAGE_NAME=scry-backend:dev"
set "KAFKA_NS=kafka"
set "KAFKA_TOPIC=spire.runs.logged"
set "KAFKA_YAML=k8s\kafka.yaml"
set "API_PORT=8000"

echo [1/6] Checking kind cluster "%CLUSTER_NAME%"...
kind get clusters | findstr /i "%CLUSTER_NAME%" >nul 2>&1
if errorlevel 1 (
    docker ps -a --filter "name=%CLUSTER_NAME%-control-plane" --format "{{.Names}}" | findstr /i "%CLUSTER_NAME%-control-plane" >nul 2>&1
    if not errorlevel 1 (
        echo Found existing container for "%CLUSTER_NAME%". Starting it...
        docker start "%CLUSTER_NAME%-control-plane" >nul
        kind export kubeconfig --name "%CLUSTER_NAME%" >nul
    ) else (
        echo Cluster "%CLUSTER_NAME%" not found. Creating cluster...
        kind create cluster --name "%CLUSTER_NAME%"
        if errorlevel 1 (
            echo Failed to create kind cluster "%CLUSTER_NAME%".
            exit /b 1
        )
    )
) else (
    echo Cluster "%CLUSTER_NAME%" already exists.
)

echo [2/6] Building Docker image "%IMAGE_NAME%" from .\backend...
docker build -t "%IMAGE_NAME%" .\backend
if errorlevel 1 (
    echo Docker build failed.
    exit /b 1
)

echo [3/6] Loading "%IMAGE_NAME%" into kind cluster "%CLUSTER_NAME%"...
kind load docker-image "%IMAGE_NAME%" --name "%CLUSTER_NAME%"
if errorlevel 1 (
    echo Failed to load Docker image into kind cluster.
    exit /b 1
)

echo [4/6] Ensuring Strimzi and Kafka are ready in namespace "%KAFKA_NS%"...
kubectl create namespace "%KAFKA_NS%" --dry-run=client -o yaml | kubectl apply -f -
if errorlevel 1 (
    echo Failed to create or apply namespace "%KAFKA_NS%".
    exit /b 1
)

kubectl get deployment strimzi-cluster-operator -n "%KAFKA_NS%" >nul 2>&1
if errorlevel 1 (
    echo Installing Strimzi operator into "%KAFKA_NS%"...
    kubectl apply -f "https://strimzi.io/install/latest?namespace=%KAFKA_NS%" -n "%KAFKA_NS%"
    if errorlevel 1 (
        echo Failed to install Strimzi operator.
        exit /b 1
    )
)

echo Waiting for Strimzi cluster operator to become Ready...
kubectl wait --for=condition=Ready pod -l name=strimzi-cluster-operator -n "%KAFKA_NS%" --timeout=180s
if errorlevel 1 (
    echo Strimzi cluster operator did not become Ready in time.
    exit /b 1
)

echo Waiting for Strimzi CRDs to become Established...
kubectl wait --for=condition=Established crd/kafkas.kafka.strimzi.io crd/kafkanodepools.kafka.strimzi.io --timeout=120s
if errorlevel 1 (
    echo Strimzi CRDs did not become Established in time.
    exit /b 1
)

if exist "%KAFKA_YAML%" (
    echo Applying "%KAFKA_YAML%" to namespace "%KAFKA_NS%"...
    kubectl apply -n "%KAFKA_NS%" -f "%KAFKA_YAML%"
    if errorlevel 1 (
        echo Failed to apply "%KAFKA_YAML%".
        exit /b 1
    )
    echo Waiting for Kafka cluster "my-cluster" to become Ready...
    kubectl wait kafka/my-cluster --for=condition=Ready --timeout=300s -n "%KAFKA_NS%"
    if errorlevel 1 (
        echo Kafka cluster "my-cluster" did not become Ready in time.
        exit /b 1
    )
) else (
    echo WARNING: "%KAFKA_YAML%" not found. Skipping Kafka CR apply.
)

kubectl get pod my-cluster-dual-role-0 -n "%KAFKA_NS%" >nul 2>&1
if not errorlevel 1 (
    echo Creating topic "%KAFKA_TOPIC%" if it does not already exist...
    kubectl exec -n "%KAFKA_NS%" my-cluster-dual-role-0 -- bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --if-not-exists --topic "%KAFKA_TOPIC%" --partitions 1 --replication-factor 1
) else (
    echo WARNING: Pod "my-cluster-dual-role-0" not found in "%KAFKA_NS%". Skipping topic creation.
)

echo [5/6] Applying Kubernetes manifests and restarting deployments...
if exist "k8s\configmap.yaml" (
    kubectl apply -f k8s\configmap.yaml
    if errorlevel 1 exit /b 1
)
if exist "k8s\backend.yaml" (
    kubectl apply -f k8s\backend.yaml
    if errorlevel 1 exit /b 1
)
if exist "k8s\worker.yaml" (
    kubectl apply -f k8s\worker.yaml
    if errorlevel 1 exit /b 1
)

kubectl get deployment scry-backend >nul 2>&1
if not errorlevel 1 (
    kubectl rollout restart deployment/scry-backend
    kubectl rollout status deployment/scry-backend --timeout=180s
)

kubectl get deployment scry-worker >nul 2>&1
if not errorlevel 1 (
    kubectl rollout restart deployment/scry-worker
    kubectl rollout status deployment/scry-worker --timeout=180s
)

echo [6/6] Starting port-forward for scry-backend API on http://localhost:%API_PORT% ...
echo Press Ctrl+C to stop port-forwarding.
kubectl port-forward svc/scry-backend %API_PORT%:8000

endlocal