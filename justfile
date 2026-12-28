set dotenv-load

default:
    @just --list

dev: i18n-compile
    uvx honcho start

pre-commit: format check test test-e2e

# Expects the fakeredis server from the Procfile to be running on 6380.
dev-backend: i18n-compile
    cd backend && REDIS_URL=redis://localhost:6380/0 uv run granian --interface asgi --host 0.0.0.0 --port 8000 --reload --reload-paths src fanfaron.main:app

dev-frontend:
    cd frontend && pnpm dev --host

test: test-backend test-frontend

# 12 workers run the suite as fast as one per thread (22 here), and start ten
# fewer copies of the app.
test-backend:
    cd backend && uv run pytest -n 12

# The backend tests on SQLite and on PostgreSQL, as the CI runs them. Needs
# PostgreSQL's server binaries (pg_ctl) on this machine.
test-backend-postgresql:
    cd backend && uv run pytest -n 12 --db sqlite --db postgresql

test-frontend:
    cd frontend && pnpm test --run

test-e2e:
    cd e2e && pnpm test

test-e2e-ui:
    cd e2e && pnpm test:ui

check: check-backend check-frontend check-e2e api-compat

# Breaking API changes since the version in production, as the CI checks them.
# Compares the backend/openapi.json of the working copy: run `just openapi`
# first after changing a route. Runs the oasdiff image of the CI with podman,
# or docker if podman is missing.
api-compat:
    #!/usr/bin/env bash
    set -euo pipefail
    base=$(curl -fsS --max-time 20 https://fanfaron.app/api/health | jq -r '.version // empty') || base=""
    if [ -z "$base" ]; then
        echo "warning: cannot read the version in production, nothing to compare." >&2
        exit 0
    fi
    if ! git cat-file -e "$base^{commit}" 2>/dev/null; then
        echo "error: $base, the version in production, is not here. Run 'jj git fetch'." >&2
        exit 1
    fi
    if ! git cat-file -e "$base:backend/openapi.json" 2>/dev/null; then
        echo "No API description at $base: nothing to compare."
        exit 0
    fi
    image=$(grep -o 'docker://tufin/oasdiff:[^ ]*' .github/workflows/ci.yml | sed 's|^docker://|docker.io/|')
    runtime=$(command -v podman || command -v docker)
    # Outside the repository: jj would track a new file in the working copy.
    base_file=$(mktemp --suffix=.json)
    trap 'rm -f "$base_file"' EXIT
    git show "$base:backend/openapi.json" > "$base_file"
    echo "Comparing with $base, the version in production."
    "$runtime" run --rm -v "$PWD:/w:ro,Z" -v "$base_file:/base-openapi.json:ro,Z" -w /w "$image" \
        breaking --config backend/.oasdiff.yaml /base-openapi.json backend/openapi.json

# The API description the CI compares between versions. Run after changing a
# route, then commit backend/openapi.json.
openapi:
    cd backend && uv run python scripts/export_openapi.py

# After changing a server text: find the texts in the code and update the
# catalogs, then translate the new entries.
i18n:
    cd backend && uv run pybabel extract && uv run pybabel update
    # The backoffice texts. Run where no pyproject.toml is, whose babel
    # settings would add the app's texts to them.
    cd backend/src/fanfaron && uv run pybabel extract -F ../../babel-admin.cfg --no-default-keywords -k gettext -k ngettext:1,2 -k lazy_gettext -k _ -k backoffice_text --no-location --sort-output --no-wrap -o locales/admin.pot . && uv run pybabel update -D admin -l fr -i locales/admin.pot -d locales --no-wrap --no-fuzzy-matching --ignore-obsolete --ignore-pot-creation-date

# The .mo files the server reads, from the catalogs. The build and the tests
# do it too.
i18n-compile:
    cd backend && uv run pybabel -q compile

check-backend:
    cd backend && uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy src scripts

check-frontend:
    cd frontend && pnpm check && pnpm lint

# Playwright transpiles with esbuild and never checks a type, so the suite
# passing says nothing about these files compiling.
check-e2e:
    cd e2e && pnpm check && pnpm lint

format: format-backend format-frontend format-e2e

format-backend:
    cd backend && uv run ruff format src tests && uv run ruff check --fix src tests

format-frontend:
    cd frontend && pnpm format

format-e2e:
    cd e2e && pnpm format

build-frontend:
    cd frontend && pnpm build

install: install-backend install-frontend install-e2e

install-backend:
    cd backend && uv sync --all-extras

install-frontend:
    cd frontend && pnpm install

install-e2e:
    cd e2e && pnpm install

prek:
    prek

migrate:
    cd backend && uv run alembic upgrade head

migrate-new message:
    cd backend && uv run alembic revision --autogenerate -m "{{message}}"

populate:
    cd backend && uv run python scripts/seed.py

# Delete local SQLite databases (recreated from the models on next startup)
clean:
    rm -f backend/fanfaron.db backend/fanfaron.db-wal backend/fanfaron.db-shm
    rm -f backend/fanfaron_e2e.db backend/fanfaron_e2e.db-wal backend/fanfaron_e2e.db-shm

db-reset:
    rm -f backend/fanfaron.db
    just migrate
    just populate

# The demo band of the store screenshots, in its own database, in one language
seed-demo locale="fr":
    rm -f backend/fanfaron_demo.db
    cd backend && DATABASE_URL=sqlite+aiosqlite:///fanfaron_demo.db uv run python scripts/seed_demo.py --locale {{locale}}

# The store screenshots of the demo band, in store/screenshots/. Builds the
# app first. Example: just store-screenshots --locales fr,en
store-screenshots *args:
    node e2e/store-screenshots.ts {{args}}

# The home page's screenshots, from the store ones (needs ImageMagick). They
# come in AVIF, which weighs about half as much, and in WebP for browsers
# without AVIF (Safari before 16, or on macOS before 13). The dark ones serve
# visitors in the dark theme. The first four light ones also come in JPEG, for
# the web app manifests: Chrome only shows JPEG and PNG screenshots in its
# install dialog.
home-screenshots:
    #!/usr/bin/env bash
    set -euo pipefail
    shopt -s nullglob
    devices=(phone laptop phone-dark laptop-dark)
    # Check every language first: a missing set must not leave the home page
    # with some languages done and others not.
    for dir in store/screenshots/*/; do
        [[ "$(basename "$dir")" == *.partial ]] && continue
        for device in "${devices[@]}"; do
            pngs=("$dir$device"/[1-6]-*.png)
            if [ "${#pngs[@]}" -lt 6 ]; then
                echo "$dir$device: missing screenshots, run just store-screenshots" >&2
                exit 1
            fi
        done
    done
    for dir in store/screenshots/*/; do
        locale=$(basename "$dir")
        # A failed run leaves its language in a .partial folder.
        [[ "$locale" == *.partial ]] && continue
        for device in "${devices[@]}"; do
            out="frontend/static/screenshots/$locale/$device"
            pngs=("$dir$device"/[1-6]-*.png)
            rm -rf "$out"
            mkdir -p "$out"
            kind=${device%-dark}
            width=$([ "$kind" = phone ] && echo 540 || echo 1280)
            # The size the manifests declare. A screenshot of another shape
            # is cropped from the top to fit it.
            size=$([ "$kind" = phone ] && echo 540x960 || echo 1280x800)
            for png in "${pngs[@]}"; do
                name=$(basename "$png" .png)
                [ "$name" = 2-event-conflict ] && continue
                magick "$png" -resize "${width}x" -quality 80 "$out/$name.webp"
                magick "$png" -resize "${width}x" -quality 55 "$out/$name.avif"
                # Full size, for the lightbox.
                magick "$png" -quality 80 "$out/$name-large.webp"
                magick "$png" -quality 55 "$out/$name-large.avif"
                if [[ "$name" == [1-4]-* && "$device" != *-dark ]]; then
                    magick "$png" -resize "${size}^" -gravity north -extent "$size" -quality 80 "$out/$name.jpg"
                fi
            done
        done
    done

# Engrave the demo band's sheet music (needs LilyPond); the PDFs are committed
demo-scores:
    python3 backend/scripts/demo/scores/build.py

# Seeded at the date the e2e clock starts from, less an hour (e2e/helpers/clock.ts).
db-reset-e2e:
    rm -f backend/fanfaron_e2e.db
    cd backend && TZ=UTC DATABASE_URL=sqlite+aiosqlite:///fanfaron_e2e.db uv run ../e2e/faketime.sh '@2027-03-01 09:00:00' python scripts/seed_e2e.py

# Android (Capacitor)
#
# Two flavors, `prod` and `staging`. They differ by the API origin baked into
# the bundle and by an applicationId suffix, which is what lets both sit on one
# phone at once.
#
# Everything here is debug-signed. The release-signed APKs are CI's business,
# because CI is the only place the keystores exist. A debug build has a
# `.debug` suffix on its applicationId, so it installs beside the APK from CI
# instead of replacing it. A phone that holds a debug build from before the
# suffix still blocks the CI APK: uninstall it once with
# `adb uninstall app.fanfaron.staging` (or `app.fanfaron`).

# Build a debug-signed APK. flavor is `prod` or `staging`.
android-apk flavor="staging":
    #!/usr/bin/env bash
    set -euo pipefail
    flavor="{{flavor}}"
    case "$flavor" in
        prod|staging) ;;
        *) echo "usage: just android-apk <prod|staging>" >&2; exit 1 ;;
    esac
    eval "$(scripts/apk-version.sh "$flavor")"
    # A packaged APK serves its own bundle, always. CAP_SERVER_URL is the
    # live-reload escape hatch in capacitor.config.ts, and `set dotenv-load` at
    # the top of this file puts .env into every recipe's environment — so a
    # forgotten line there has cap sync bake a laptop's dev server into
    # capacitor.config.json, and the app shows error.html on any phone that
    # cannot reach it. It looks exactly like the API being unreachable.
    if [ -n "${CAP_SERVER_URL:-}" ]; then
        echo "note: ignoring CAP_SERVER_URL=$CAP_SERVER_URL — a packaged APK uses its own bundle"
        unset CAP_SERVER_URL
    fi
    cd frontend
    pnpm "build:mobile:$flavor"
    # Sync, not copy: only sync writes the Gradle files that git ignores,
    # capacitor.settings.gradle among them.
    pnpm cap:sync
    cd android
    ./gradlew ":app:assemble${flavor^}Debug" \
        -PfanfaronVersionCode="$versionCode" \
        -PfanfaronVersionName="$versionName"
    echo
    echo "APK  frontend/android/app/build/outputs/apk/$flavor/debug/app-$flavor-debug.apk"
    echo "     versionCode=$versionCode versionName=$versionName, debug-signed"

# Not `cap run`, which cannot handle flavors: it builds `assemble<flavor>Debug`
# from the name as given and then looks under outputs/apk/<flavor>/ with that
# same string, so no casing satisfies both — Gradle needs `Staging` for the task
# and writes to `staging/`. Its own --flavor help admits "flavor dimensions not
# yet supported".

# Build and install on the connected device.
android-install flavor="staging": (android-apk flavor)
    adb install -r frontend/android/app/build/outputs/apk/{{flavor}}/debug/app-{{flavor}}-debug.apk

# Takes a flavor because cap sync always writes to src/main/assets/public: left
# with a `--mode web` bundle in there, the next APK build refuses to package it.

# Prepare the native project for Android Studio, after a clone or an upgrade.
android-sync flavor="staging":
    cd frontend && pnpm "build:mobile:{{flavor}}" && pnpm cap:sync

# Open Android Studio on a project ready to build.
android-open flavor="staging": (android-sync flavor)
    cd frontend && pnpm cap:open

# Derived from the package name AND the signing certificate, so there is one per
# flavor — and the release-signed APKs built by CI have different hashes again,
# since this reads the local debug keystore.

# The SMS Retriever app hash the backend appends to the OTP message.
android-sms-hash flavor="staging":
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{flavor}}" in
        prod) PKG=app.fanfaron.debug ;;
        staging) PKG=app.fanfaron.staging.debug ;;
        *) echo "usage: just android-sms-hash <prod|staging>" >&2; exit 1 ;;
    esac
    CERT_HEX=$(keytool -exportcert -alias androiddebugkey -keystore ~/.android/debug.keystore -storepass android | xxd -p | tr -d '\n')
    HASH=$(printf '%s %s' "$PKG" "$CERT_HEX" | sha256sum | cut -c1-18 | xxd -r -p | base64 | cut -c1-11)
    echo "SMS_APP_HASH=$HASH  # {{flavor}}, debug keystore, $PKG"
