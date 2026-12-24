# CYNAPSE: Intelligent Document Knowledge Base

![Status](https://img.shields.io/badge/Status-Completed-success)
![Docker](https://img.shields.io/badge/Docker-Containerized-blue)
![License](https://img.shields.io/badge/License-MIT-yellow)
![Tech](https://img.shields.io/badge/Stack-Spring%20Boot%20%7C%20Next.js%20%7C%20Python-blueviolet)

> **A scalable, event-driven microservices system for asynchronous document processing and Retrieval-Augmented Generation (RAG).**
> **[WATCH DEMO VIDEO](https://www.youtube.com/watch?v=zrpC1sIJ0F4)**

---

## The Problem & Solution

**The Challenge:** Processing large PDF documents (OCR, chunking, embedding) is computationally expensive. Doing this synchronously in a standard web request leads to browser timeouts and poor user experience.

**The Solution:** This platform decouples **ingestion** from **processing**.

1. **Frontend** uploads the file -> **API** accepts it instantly (`202 Accepted`).

2. **RabbitMQ** queues the task.

3. **Python Workers** pick up the job in the background, generating vector embeddings using OpenAI.

4. **pgvector** stores the data for real-time semantic search.

5. **OpenAI API** helps in generating embeddings and generating responses.

---

## Architecture

![UML](./frontend-nextjs/public/uml_dockerized.png)

---

## Tech Stack

| Domain | Technology | Usage |
| --- | --- | --- |
| **Frontend** | Next.js, Tailwind CSS | Responsive Dashboard, File Uploads, Chat Interface |
| **Backend API** | Java (Spring Boot 3) | REST Controller, File Handling, RabbitTemplate |
| **Async Queue** | RabbitMQ | Task distribution and load leveling |
| **AI Workers** | Python 3.14, LangChain | PDF Text Extraction, OpenAI Embeddings |
| **Database** | PostgreSQL 15 | Relational Data (Users/Files) |
| **Vector Search** | pgvector | Storing and querying high-dimensional vectors |
| **DevOps** | Docker Compose | Orchestration of 6+ containers |
| **Observability** | OpenTelemetry, Grafana, Prometheus, Loki, Tempo | Traces, logs, metrics, dashboards and alerts |

---

## Getting Started

### Prerequisites

* Docker Desktop installed
* OpenAI API Key

### 1. Clone the Repository

```bash
git clone [https://github.com/PrabhatBabu/distributed-doc-platform.git](https://github.com/PrabhatBabu/distributed-doc-platform.git)
cd distributed-doc-platform

```

### 2. Configure Environment

Create a `.env` file in the root directory:

```ini
# Database & Queue Defaults
POSTGRES_USER=mysecureuser
POSTGRES_PASSWORD=mysecurepassword
POSTGRES_DB=docdb
RABBITMQ_USER=myrabbituser
RABBITMQ_PASS=myrabbitpassword

# Your API Key (Required)
OPENAI_API_KEY=sk-proj-xxxxxxxxxxxxxxxxxxxx

# Optional: chat model (default: gpt-4o-mini)
OPENAI_CHAT_MODEL=gpt-4o-mini

# Grafana login (user: admin)
GRAFANA_ADMIN_PASSWORD=choose-a-password

```

### 3. Run with Docker

```bash
docker compose up --build -d

```

*Wait ~30 seconds for all containers to initialize.*

### 4. Access the App

* **Frontend:** [http://localhost:3000](http://localhost:3000)
* **RabbitMQ Dashboard:** [http://localhost:15672](http://localhost:15672) (User/Pass: from `.env`)
* **Grafana:** [http://127.0.0.1:3001](http://127.0.0.1:3001) (User: `admin`, Pass: from `.env`)

---

## Observability

Every service sends its telemetry over OpenTelemetry, and [Grafana](http://127.0.0.1:3001) shows all of it:

| Signal | Stored in | What it covers |
| --- | --- | --- |
| **Traces** | Tempo | A request's full path, such as upload → RabbitMQ → worker → OpenAI → database |
| **Logs** | Loki | Logs from the backend, worker and chat service, linked to their traces |
| **Metrics** | Prometheus | Request rates and latency, JVM, RabbitMQ, Postgres, document outcomes, OpenAI tokens |

Question text and document contents are kept out of all three.

* **Dashboard:** Dashboards → Cynapse → **Cynapse Overview**
* **Alerts:** Alerting → Alert rules. They show in Grafana only, because no notification channel is set up.

| Alert | Fires when |
| --- | --- |
| Queue backlog | More than 10 documents have been waiting for 5 minutes |
| Dead letter queue not empty | A message is in `doc_queue.dlq` (see [Reliability](#reliability)) |
| Document processing failures | A document failed in the last 15 minutes |
| Slow chat responses | Chat p95 has been above 15 seconds for 5 minutes |
| OpenAI errors | An OpenAI call failed in the last 15 minutes |

Useful queries in Explore:

| Data source | Query | Shows |
| --- | --- | --- |
| Tempo | `{ status = error }` | Traces that failed |
| Tempo | `{ resource.service.name = "worker-file-processor" }` | Traces that reached the worker |
| Loki | `{service_name=~".+"} \| severity_text="ERROR"` | Errors from every service |
| Prometheus | `up` | Whether each scrape target is reachable |

Latency panels need more than one request since a service started, because the first request only creates the metric.

---

## Reliability

The pipeline is built so that documents don't get stuck, lost or indexed twice, and every failure ends with a status and reason the user can act on. [`more/reliability-architecture.html`](./more/reliability-architecture.html) shows the pipeline before and after these changes.

**Upload (backend)**

* Files are stored as `uploads/<uuid>.<ext>`, so uploads with the same name can't overwrite each other. The original name is kept for display only.
* Uploads are identified by the SHA-256 of their content. Uploading the same content again, under any name, returns the existing document instead of indexing it twice. If that document had failed, it is queued again.
* The backend waits for RabbitMQ to confirm each message. If RabbitMQ is down, the upload still succeeds and the document waits as `PENDING`.
* A sweeper re-sends documents stuck in `PENDING` for 10 minutes or `PROCESSING` for 30 minutes, e.g. because RabbitMQ was down.

**Processing (worker)**

| Error | Examples | What happens |
| --- | --- | --- |
| Temporary | OpenAI rate limit, timeout or 5xx, database error, unknown error | Retried with exponential backoff and jitter (about 5s, 10s, 20s, 40s), up to 5 attempts, then `FAILED` |
| Permanent | No readable text (scanned or handwritten), unreadable file, file missing, OpenAI rejects the input | `FAILED` straight away |
| Configuration | Invalid OpenAI API key, no credit left | `FAILED` straight away, logged as an error. Fix the setup, then retry. |

* The reason is saved in `last_error` in words meant for the user, and the UI shows it with a **Retry** button (`POST /api/documents/{id}/retry`).
* Each document is locked in Postgres while it is processed, so several worker replicas never process the same one at once. Documents that are already `COMPLETED` are skipped.
* An attempt is counted when it starts, so a document that keeps crashing the worker ends as `FAILED` after 5 tries instead of looping.
* The worker reconnects when RabbitMQ or Postgres are unavailable, and Docker restarts it if it exits.

**Queue (RabbitMQ)**

* `doc_queue` is a quorum queue. A message redelivered more than 10 times, or one that can't be read, moves to `doc_queue.dlq`, and the *Dead letter queue not empty* alert fires.
* To handle it, open the RabbitMQ console → Queues → `doc_queue.dlq` → *Get messages* to see the document ids, then *Purge Messages*. The sweeper re-sends documents that are still unfinished, and any `FAILED` document can be retried from the UI.
* The queues are declared by the backend only. **Upgrading from an older version:** the old `doc_queue` was a classic queue and must be deleted first. `docker compose down` followed by `docker compose up -d` does this, because RabbitMQ keeps no data between containers.

The sweeper timings can be changed in `backend-java/src/main/resources/application.properties` (`docs.sweeper.*`).

---

## Docker Commands

Run these from the project root. `<service>` is one of: `frontend`, `backend`, `worker-file-processor`, `worker-chat-service`, `postgres`, `rabbitmq`, `prometheus`, `loki`, `tempo`, `postgres-exporter`, `grafana`.

### Start and stop everything

| Task | Command |
| --- | --- |
| Start all containers | `docker compose up -d` |
| Rebuild images and start | `docker compose up --build -d` |
| Stop all, keep containers | `docker compose stop` |
| Stop and remove containers, keep data | `docker compose down` |
| Stop and remove containers **and delete all data** (database, uploads, metrics, logs, traces) | `docker compose down -v` |

### Manage one container

| Task | Command |
| --- | --- |
| Stop | `docker compose stop <service>` |
| Start | `docker compose start <service>` |
| Restart | `docker compose restart <service>` |
| Rebuild and restart after a code change | `docker compose up --build -d <service>` |
| Rebuild with no cache | `docker compose build --no-cache <service>` |
| Open a shell (if the image has one) | `docker compose exec <service> sh` |

### Logs

| Task | Command |
| --- | --- |
| All containers, live | `docker compose logs -f` |
| One container, live | `docker compose logs -f <service>` |
| Last 100 lines | `docker compose logs --tail=100 <service>` |
| Last 10 minutes | `docker compose logs --since=10m <service>` |

### Check status

| Task | Command |
| --- | --- |
| List containers, including stopped ones | `docker compose ps -a` |
| Live CPU and memory use | `docker stats` |
| Check the final Compose config (shows secrets from `.env`) | `docker compose config` |
| See why a container stopped | `docker inspect <container_name> --format "{{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}"` |

`<container_name>` is the name from `docker compose ps -a`, such as `doc_platform_grafana`.

---

## Screenshots

### 1. The Dashboard

![Homepage screenshot](./more/dashboard.png)

### 2. Real-time Logs

![Worker Logs](./more/logs.png)

### 3. Grafana Dashboard
![Grafana Dashboard](./more/grafana-dashboard.png)
---

## Contact

**Name:** Prabhat Babu

**LinkedIn:** linkedin.com/in/prabhat-babu

---

*This project is licensed under the MIT License.*
