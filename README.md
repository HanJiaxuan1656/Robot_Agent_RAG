# Robot Agent: RAG + Agent Customer Service System

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688)
![Vue](https://img.shields.io/badge/Frontend-Vue%203-42b883)
![LangChain](https://img.shields.io/badge/LLM-LangChain%20%2B%20LangGraph-orange)
![RAG](https://img.shields.io/badge/Feature-RAG-brightgreen)

A full-stack intelligent customer service project for robot vacuum and mop products.

This repository combines:

- FastAPI backend APIs
- LangChain + LangGraph agent orchestration
- Chroma-based local vector store for RAG
- Vue 3 + Element Plus frontend
- MySQL-based user, session, and conversation persistence

## Features

- Product usage Q&A for robot vacuum and mop devices
- Fault diagnosis and maintenance guidance
- Weather and location-aware cleaning suggestions
- Multi-turn conversation memory and summary compression
- REST API and browser UI in the same project
- Deployment-ready examples for Nginx and systemd

## Repository Layout

```text
.
├── api_server.py            # FastAPI backend entry
├── app.py                   # Streamlit demo entry
├── agent/                   # Agent assembly, tools, middleware
├── rag/                     # Retrieval and summarization pipeline
├── services/                # Persistence layer (MySQL)
├── config/                  # YAML configuration files
├── prompts/                 # Prompt templates
├── frontend/                # Vue 3 frontend
├── deploy/                  # Nginx / systemd deployment examples
├── data/                    # Sample knowledge-base documents
└── sql/                     # Database initialization SQL
```

## Tech Stack

- Backend: FastAPI, Uvicorn
- LLM orchestration: LangChain, LangGraph
- Vector store: Chroma
- Embeddings / chat model: DashScope-compatible models
- Frontend: Vue 3, Vite, Element Plus
- Database: MySQL

## Quick Start

### 1. Install backend dependencies

```bash
pip install -r requirements.txt
```

### 2. Install frontend dependencies

```bash
cd frontend
npm install
cd ..
```

### 3. Configure environment variables

Use the deployment example as a template:

```bash
cp deploy/robot-agent.env.example .env.example.local
```

At minimum, review these values in your local environment:

- `DASHSCOPE_API_KEY`
- `MYSQL_HOST`
- `MYSQL_PORT`
- `MYSQL_USER`
- `MYSQL_PASSWORD`
- `MYSQL_DATABASE`

The application also supports direct environment variable overrides without an `.env` loader.

### 4. Build the vector store

Run this once before the first chat, or whenever the knowledge-base files in `data/` change:

```bash
python rag/vector_store.py
```

### 5. Start the backend

```bash
python api_server.py
```

Default local URLs:

- API health: `http://127.0.0.1:8000/api/health`
- Swagger docs: `http://127.0.0.1:8000/docs`
- Web UI: `http://127.0.0.1:8000/web/`

### 6. Start frontend development mode

```bash
cd frontend
npm run dev
```

### 7. Optional Streamlit demo

```bash
python app.py
```

## Configuration

Core configuration files:

- `config/api.yml`
- `config/agent.yml`
- `config/chroma.yml`
- `config/rag.yml`
- `config/prompts.yml`

Production deployment environment variables are documented in:

- `deploy/robot-agent.env.example`
- `DEPLOYMENT.md`

## API Overview

Common endpoints include:

- `GET /api/health`
- `POST /api/auth/login`
- `POST /api/auth/register`
- `GET /api/conversations`
- `GET /api/conversations/{conversation_id}/messages`
- `POST /api/chat`
- `POST /api/chat/stream`

## Deployment

This repository already includes deployment templates for:

- `systemd`
- `Nginx`
- environment variable files

See:

- `DEPLOYMENT.md`
- `deploy/robot-agent.service`
- `deploy/nginx.robot-agent.conf`

## GitHub Notes

The following local/generated assets are ignored by default:

- `frontend/node_modules/`
- `frontend/dist/`
- `logs/`
- `chroma_db/`
- `md5.txt`
- `__pycache__/`
- `.idea/`

The sample documents under `data/` are kept so the repository remains runnable as a demo project.

## Verification

Backend syntax check:

```bash
python -m compileall api_server.py app.py agent rag services utils model
```

Frontend production build:

```bash
cd frontend
npm run build
```

## License

Released under the MIT License. See [LICENSE](LICENSE).
