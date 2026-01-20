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
| **AI Workers** | Python 3.9, LangChain | PDF Text Extraction, OpenAI Embeddings |
| **Database** | PostgreSQL 15 | Relational Data (Users/Files) |
| **Vector Search** | pgvector | Storing and querying high-dimensional vectors |
| **DevOps** | Docker Compose | Orchestration of 6+ containers |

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

```

### 3. Run with Docker

```bash
docker compose up --build -d

```

*Wait ~30 seconds for all containers to initialize.*

### 4. Access the App

* **Frontend:** [http://localhost:3000](http://localhost:3000)
* **RabbitMQ Dashboard:** [http://localhost:15672](http://localhost:15672) (User/Pass: from `.env`)

---

## Screenshots

### 1. The Dashboard

![Homepage screenshot](./more/dashboard.png)

### 2. Real-time Logs

![Worker Logs](./more/logs.png)

---

## Contact

**Name:** Prabhat Babu

**LinkedIn:** linkedin.com/in/prabhat-babu

---

*This project is licensed under the MIT License.*
