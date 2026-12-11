# Fanfaron Backend

FastAPI backend for the Fanfaron brass band management application.

## Development

```bash
# Install dependencies
uv sync --dev

# Run development server
uv run granian --interface asgi --reload --reload-paths src fanfaron.main:app

# Run tests
uv run pytest

# Run linting
uv run ruff check src tests
uv run mypy src
```
