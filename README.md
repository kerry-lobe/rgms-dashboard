# RGMS — Rural Grid Management System
## IUC · B.Tech Cloud Computing
### Authors: DAHEU TCHAMO PAOLA DANIELLE & STEVE KERRY LOBE

---

## Architecture (8 Microservices — No IoT Hardware Required)

| Service              | Port | Technology          | Database   |
|----------------------|------|---------------------|------------|
| api-gateway          | 8080 | Python/FastAPI      | —          |
| energy-metering      | 5001 | Python/FastAPI      | InfluxDB   |
| load-management      | 5002 | Python/FastAPI      | In-memory  |
| fault-detection      | 5003 | Python/FastAPI      | In-memory  |
| consumer-management  | 5004 | Python/FastAPI      | MySQL      |
| billing-service      | 5005 | Python/FastAPI      | MySQL      |
| notification-service | 5006 | Python/FastAPI      | In-memory  |
| grid-analytics       | 5007 | Python/FastAPI      | InfluxDB   |

**Databases:** InfluxDB 2.7 (time-series) + MySQL 8.0 (relational)
**Visualisation:** Grafana 10.4 with Infinity datasource → /analytics/dashboard
**Frontend:** React/Vite dashboard

---

## Quick Start (Docker Compose — no Kubernetes needed)

```bash
# 1. Unzip and open in VS Code
unzip rgms.zip -d ~/rgms && cd ~/rgms && code .

# 2. Start everything (Ctrl+` to open terminal in VS Code)
docker compose up --build

# 3. Wait ~3 minutes for all services to start, then open:
# Dashboard:  http://localhost:8081
# Grafana:    http://localhost:3000   (admin / rgms2024)
# API Docs:   http://localhost:8080/docs
# InfluxDB:   http://localhost:8086   (admin / rgmsadmin123)
```

---

## API Login (get JWT token)

```bash
curl -X POST http://localhost:8080/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "admin123"}'
```

Copy the `access_token` from the response. Use it as:
`Authorization: Bearer <token>` in all other requests.

**Default users:**
| Username | Password     | Role     |
|----------|--------------|----------|
| admin    | admin123     | admin    |
| operator | operator123  | operator |
| consumer | consumer123  | consumer |

---

## Test Commands (with TOKEN set)

```bash
TOKEN="paste-your-token-here"

# Get live energy readings
curl -H "Authorization: Bearer $TOKEN" http://localhost:5001/readings

# Get grid summary
curl -H "Authorization: Bearer $TOKEN" http://localhost:5002/summary

# Get active faults
curl -H "Authorization: Bearer $TOKEN" http://localhost:5003/faults/active

# Trigger auto load-balance
curl -X POST -H "Authorization: Bearer $TOKEN" http://localhost:5002/auto-balance

# Create a consumer
curl -X POST http://localhost:5004/consumers \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Jean Mbarga","phone":"+237670000001","location":"Village A","meter_id":"MTR-001","tariff_tier":"standard"}'

# Generate an invoice
curl -X POST http://localhost:5005/invoices \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"consumer_id":"<id>","meter_id":"MTR-001","units_consumed":45.5,"tariff_tier":"standard"}'

# Master dashboard endpoint (used by Grafana)
curl -H "Authorization: Bearer $TOKEN" http://localhost:5007/dashboard
```

---

## Kubernetes Deployment

```bash
# 1. Start Minikube
minikube start --cpus=4 --memory=6144
minikube addons enable ingress
eval $(minikube docker-env)

# 2. Build all images
docker build -t rural-solar/api-gateway:latest           ./services/api-gateway
docker build -t rural-solar/energy-metering:latest       ./services/energy-metering
docker build -t rural-solar/load-management:latest       ./services/load-management
docker build -t rural-solar/fault-detection:latest       ./services/fault-detection
docker build -t rural-solar/consumer-management:latest   ./services/consumer-management
docker build -t rural-solar/billing-service:latest       ./services/billing-service
docker build -t rural-solar/notification-service:latest  ./services/notification-service
docker build -t rural-solar/grid-analytics:latest        ./services/grid-analytics
docker build -t rural-solar/rgms-frontend:latest         ./frontend/rgms-app

# 3. Deploy
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/deployments/
kubectl apply -f k8s/hpa.yaml
kubectl apply -f k8s/cronjob.yaml
kubectl apply -f k8s/ingress.yaml

# 4. Check pods
kubectl get pods -n solar-grid

# 5. Access dashboard
kubectl port-forward -n solar-grid svc/rgms-frontend 8081:80
# Open http://localhost:8081
```

---

## Grafana Dashboard Setup

1. Open http://localhost:3000 → login: admin / rgms2024
2. Go to Connections → Data Sources → InfluxDB-RGMS (auto-provisioned)
3. Create panels pointing to the `energy` bucket
4. Or use the Infinity datasource pointing to: `http://grid-analytics:5007/dashboard`

---

*No IoT hardware required. All energy data is simulated in software.*
*System validated for academic demonstration per IUC B.Tech Cloud Computing requirements.*
