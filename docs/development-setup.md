# Development Setup — NIFTY Options AI (Phase 1)

## 1. Prerequisites

- **Docker Desktop** (Docker Engine + Docker Compose v2)
- **Git**
- Optional (for running without Docker): Python 3.12+, Node.js 20+, PostgreSQL 16+

---

## 2. Quick Start with Docker Compose

1. Review environment templates:
   - [backend/.env.example](../backend/.env.example)
   - [frontend/.env.example](../frontend/.env.example)
   *(Copy to `.env` when customizing locally; never commit `.env` files.)*

2. Start PostgreSQL, FastAPI backend, and React frontend:
   ```bash
   docker compose up --build -d
   ```

3. Run Alembic migrations:
   ```bash
   docker compose exec backend alembic upgrade head
   ```

4. Verify endpoints (default Docker host ports `5433` for PostgreSQL, `8001` for Backend, `5173` for Frontend to avoid colliding with local services on `5432`/`8000`; override via `POSTGRES_PORT`, `BACKEND_PORT`, `FRONTEND_PORT`):
   - **Frontend Dashboard:** http://localhost:5173
   - **Backend Root:** http://localhost:8001/
   - **Health Check:** http://localhost:8001/api/v1/health
   - **Swagger / ReDoc:** http://localhost:8001/docs and http://localhost:8001/redoc

---

## 3. Running Tests

### Backend (Pytest + HTTPX)
```bash
docker compose exec backend pytest -v
```

### Frontend (Vitest + React Testing Library)
```bash
docker compose exec frontend npm test -- --run
```

### Frontend Production Build Check
```bash
docker compose exec frontend npm run build
```

---

## 4. Stopping Services
```bash
docker compose down
```
*(Use `docker compose down -v` only if you want to wipe the local PostgreSQL volume.)*
