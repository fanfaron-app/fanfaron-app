# REDIS_URL is repeated on every process that talks to Redis: the port is
# decided here, on the redis line, so the address that reaches it belongs here
# too. The default in config.py is the canonical 6379, which nothing in
# development listens on.
redis: cd backend && uv run python scripts/fake_redis_server.py --port 6380
backend: cd backend && REDIS_URL=redis://localhost:6380/0 uv run granian --interface asgi --host 0.0.0.0 --port 8000 --reload --reload-paths src fanfaron.main:app
worker: cd backend && REDIS_URL=redis://localhost:6380/0 uv run dramatiq --processes 2 --threads 4 fanfaron.tasks
scheduler: cd backend && REDIS_URL=redis://localhost:6380/0 uv run periodiq fanfaron.tasks
frontend: cd frontend && pnpm dev --host
