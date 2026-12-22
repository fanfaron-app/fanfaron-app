# AGENTS.md

Instructions for coding agents that work on fanfaron.app. The [README](README.md) explains how to set up the project. This file lists the rules that the code alone does not show.

## Project

fanfaron.app helps brass bands organise themselves: events, attendance, sheet music, setlists and expenses. The app has been open to the public since 2026-11-06. Every change reaches real bands and their data.

The repository has four parts:

- `backend/`: Python 3.15, FastAPI, SQLModel, Alembic, dramatiq workers. Managed with uv.
- `frontend/`: SvelteKit 2 with Svelte 5 runes, Tailwind 4, Skeleton, Paraglide, TanStack Query, and Capacitor for the Android app. Managed with pnpm on Node 24.
- `e2e/`: Playwright tests written with playwright-bdd. The scenarios live in `features/`.
- `containers/`: the Containerfiles of the backend and frontend images that the CI publishes. The deployment lives in a separate, private repository.

## Commands

The `justfile` at the root runs the common tasks:

| Command | Effect |
|---|---|
| `just install` | Installs the backend, frontend and e2e dependencies. |
| `just db-reset` | Recreates the development database and fills it with sample bands. |
| `just dev` | Starts Redis, the backend, the workers and the frontend. |
| `just format` | Formats the backend, frontend and e2e code. |
| `just check` | Runs the linters, the type checkers and the API compatibility check. |
| `just test` | Runs the backend and frontend unit tests. |
| `just db-reset-e2e` | Recreates the template database of the e2e scenarios. |
| `just test-e2e` | Runs the Playwright scenarios. |
| `just migrate-new "message"` | Creates an Alembic migration from the model changes. |
| `just openapi` | Writes `backend/openapi.json` from the routes. |
| `just i18n` | Updates the server catalogs after a change to a server text. |

The sample accounts of `just db-reset` use addresses such as `eloi@example.com`. In debug mode, the code `000000` signs in to any account.

`just dev` serves the frontend on port 5173 and the backend on port 8000. Check that these ports are free before starting it: a developer often has it running already.

## Rules for a production app

Installed Android apps and cached web apps run older versions of the frontend for weeks. Shared links outlive every release. The following rules keep them working:

- Change the database schema only through an Alembic migration. A new value in a PostgreSQL enum needs a migration too: SQLite accepts the value, production answers 500.
- Keep the API compatible with older clients. To rename or remove a field, add the new field in one release and remove the old one in a later release.
- Make every new request field optional. A missing field must give the safest behaviour, because older clients never send it.
- Ship the backend before a frontend that sends a new field. Request models reject unknown fields (`extra="forbid"`).
- After a change to a route, run `just openapi` and commit `backend/openapi.json`. The `api-compat` CI job fails on a breaking change.
- Keep shared URLs working: invitation links, calendar feeds and links to a page.
- Show API errors through their stable code with `readApiError` (`frontend/src/lib/errors.ts`). Never show the `detail` field to users.

## Code conventions

The project follows these conventions:

- Write code, comments, documentation and user-facing text in English.
- Put imports at the top of the file.
- Give every function a short docstring. Write `#` comments only for behaviour that the code does not make obvious.
- Write tests as plain functions, without test classes.
- Keep the backend test coverage at 100 %. The coverage configuration fails below that.
- Describe each feature in a Gherkin file: implemented features in `features/`, planned ones in `features/planned/`. Write the steps in `e2e/steps/`.
- Read the documentation of a library, for the installed version, before using an API that the project does not use yet.
- Ask in an issue before adding a library.
- TanStack Query saves the queries on the device. A query with no data in memory first shows the saved copy, which can be days old. Never seed a form once from query data: pass `persister: undefined` to its query, as `fetchDetail` does, or wait for a copy from the server. The header of `frontend/src/lib/query.ts` gives the details.

## Translations

The app ships in seven languages: German, English, Spanish, French, Italian, Dutch and European Portuguese. Translations follow these rules:

- Add every frontend message to the seven catalogs in `frontend/messages/`. `frontend/messages/GLOSSARY.md` fixes the terms of each language.
- Put server texts (emails, notifications) in the gettext catalogs of `backend/src/fanfaron/locales/`, then run `just i18n`.
- In French texts, put a narrow no-break space (U+202F) before `!`, `?` and `;`, and a no-break space (U+00A0) before `:` and inside `« »`. Use the typographic apostrophe `’`.

## Interface

Most members use the app on a phone. The interface follows these rules:

- Follow Material Design 3, using Skeleton components and presets before custom styles.
- Make actions list rows or buttons with 48 dp touch targets, not text links.
- Offer standard mechanisms (`webcal:`, the share sheet, `tel:`) rather than buttons that name a provider.
- Use brass (`primary`) for actions and night blue (`secondary`) for statuses.

## Before submitting a change

Install the Git hooks once with `prek install`. Before opening a pull request:

1. Run `just format`.
2. Run `just check`.
3. Run `just test`.
4. Run the e2e scenarios of the features the change touches, for example `cd e2e && pnpm test features/events.feature`. The scenarios start from a template database: run `just db-reset-e2e` before the first run and after each new migration.

Write commit subjects with a type prefix and a short, concrete summary, for example `fix: return 404 when the user does not exist`. The prefixes in use are `feat`, `fix`, `test`, `docs` and `chore`.
