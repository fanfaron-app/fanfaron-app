# Backend image — shared by the api (Granian), worker (Dramatiq) and scheduler
# (periodiq) containers; they differ only by their Exec command in the Quadlets.
# Build context is the repository's backend/ directory:
#   podman build -f containers/backend.Containerfile -t fanfaron-backend backend
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d

# Pinned, not :latest — CI reuses the layer cache across builds, and a tag that
# moves upstream invalidates every layer below it on a random day.
COPY --from=ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

# Install deps first (cached), then the project.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY alembic ./alembic
COPY alembic.ini ./
COPY README.md ./
# The scripts an operator runs against a deployed environment, named one by one
# rather than copying the directory: the others seed a database with invented
# people, and an image that carries them to production is an image where a
# mistyped command does that. `generate_thumbnails` backfills what the upload
# path draws by itself; `backfill_part_sizes` and `backfill_attachment_sizes`
# do the same for the size columns on rows that predate them;
# `move_uploads_to_private` is a one-off. All are meant to be run with
# `podman run --rm ... python scripts/<name>.py`.
COPY scripts/generate_thumbnails.py scripts/backfill_part_sizes.py \
     scripts/backfill_attachment_sizes.py scripts/move_uploads_to_private.py \
     ./scripts/
RUN uv sync --frozen --no-dev
# The translations the server reads, compiled from the catalogs in src.
RUN pybabel -q compile
# The commit this image is built from, which /api/health and the Sentry
# release report. Last, so the image of a new commit reuses every layer above.
# `RUN true` is a workaround for buildah: it reuses a cached `ENV X=$ARG` step
# when only the value of the ARG changes, but it rebuilds a RUN step
# (https://github.com/containers/buildah/issues/5501). The ENV step after a
# rebuilt step is rebuilt too.
ARG FANFARON_VERSION=""
RUN true
ENV FANFARON_VERSION=$FANFARON_VERSION

EXPOSE 8000

# Default command is the API server; worker/scheduler override Exec in their unit.
# Behind nginx, the real client IP comes from X-Real-IP (see TRUSTED_PROXIES).
# Without --respawn-failed-workers, a worker that dies (out of memory, for
# example) makes Granian stop the other one and exit: the whole API goes down
# until systemd starts the container again. With it, only that worker restarts.
CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "2", "--respawn-failed-workers", "fanfaron.main:app"]
