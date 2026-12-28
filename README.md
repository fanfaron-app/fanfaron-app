<p align="center">
  <img src="frontend/static/logo.svg" alt="fanfaron.app" width="480">
</p>

fanfaron.app helps brass bands organise themselves: events and attendance, sheet music and setlists, expenses, and calendar feeds. The app runs at [fanfaron.app](https://fanfaron.app), on the web and as an Android app.

This README is for developers who want to run the app on their machine and contribute.

## Requirements

The development setup needs the following tools:

- [uv](https://docs.astral.sh/uv/), which also installs Python 3.15.
- Node.js 24 and [pnpm](https://pnpm.io/) 11.
- [just](https://just.systems/), which runs the project tasks.
- [prek](https://prek.j178.dev/), which runs the Git hooks.
- [libfaketime](https://github.com/wolfcw/libfaketime) 0.9.11 or later, for the Playwright scenarios. With older versions, `time.sleep()` fails in Python.

The development setup needs no Redis server and no PostgreSQL server. `just dev` starts an in-memory Redis, and the backend uses SQLite in development.

## Run the app

1. Clone the repository:

   ```sh
   git clone https://github.com/fanfaron-app/fanfaron-app.git
   cd fanfaron-app
   ```

2. Copy the example settings:

   ```sh
   cp example.env .env
   ```

3. Install the dependencies and the Git hooks:

   ```sh
   just install
   prek install
   ```

4. Create the database with sample bands:

   ```sh
   just db-reset
   ```

5. Start the app:

   ```sh
   just dev
   ```

6. Open <http://localhost:5173> and sign in as `eloi@example.com` with the code `000000`.

In debug mode, the code `000000` signs in to any account, and emails are written to `backend/.mail-preview/` instead of being sent.

## Test a change

The `justfile` runs the checks that the CI runs:

| Command | Checks |
|---|---|
| `just check` | Linters and type checkers of the backend, frontend and e2e code. Breaking API changes since the version in production, with podman or docker. |
| `just test` | Backend and frontend unit tests. |
| `just db-reset-e2e` then `just test-e2e` | Playwright scenarios, written in Gherkin in `features/`. |

The Playwright scenarios run on 2027-03-01 at 10:00 UTC, whatever the real date, so a date written in a feature stays valid. The servers and the seed get that date from libfaketime, the pages from Playwright's clock, and the steps from `testNow()` in `e2e/helpers/clock.ts`. A step reads the time through `testNow()`, never through `new Date()`.

`just --list` shows every task.

To build the Android app, put the `google-services.json` of a Firebase project in `frontend/android/app/src/prod/` and `frontend/android/app/src/staging/`, then run `just android-apk staging`. A local build is a debug build, and its package name ends in `.debug`. Each Firebase project must declare both Android apps: `app.fanfaron` and `app.fanfaron.debug` for prod, `app.fanfaron.staging` and `app.fanfaron.staging.debug` for staging. The files of the project's own Firebase apps are not in the repository.

## Contribute

The source code, the issues and the pull requests live on GitHub: <https://github.com/fanfaron-app/fanfaron-app>. Open an issue to discuss a feature or a new library before starting the work. [AGENTS.md](AGENTS.md) lists the rules that a change has to follow.

## License

fanfaron.app is released under the [MIT license](LICENSE).
