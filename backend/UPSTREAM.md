# Upstream needs

Changes we would like in the libraries and services we depend on, with the
workaround we carry meanwhile. Each entry links the related issues and pull
requests.

Next steps follow one rule. If no issue exists, we open one. If the change is a
quick win, or an issue is already open, we consider a pull request.

Last checked: 2026-12-08.

## To act on

### sqladmin: a hook for how search matches a field

- **Need**: change the match of the list search without copying the body of
  `ModelView.search_query`: ignore accents, and match a phone typed as
  "06 12 34 56 78" against the stored "+33612345678". Searched relations in
  forms (`form_ajax_refs`) need the same hook.
- **Workaround**: `BackofficeView.search_query` in `backend/src/fanfaron/admin.py`
  copies sqladmin's method. It calls the private `_search_fields` and
  `_join_relationship_paths`.
- **Upstream**:
  - [#788](https://github.com/smithyhq/sqladmin/issues/788) (open, no maintainer
    reply) asks to choose the searched columns. It is related but not the same.
  - [#1162](https://github.com/smithyhq/sqladmin/pull/1162) (open, changes
    requested) moves the search to outer joins. It will break our copy when it
    lands.
  - [#1180](https://github.com/smithyhq/sqladmin/issues/1180), opened on
    2026-12-03, proposes a `search_expression(field, term)` method that
    `search_query` calls for each field.
- **Next**: wait for an answer on #1180, then a pull request, after #1162 lands
  or on top of it.

### sqladmin: translations from the app, and lazy labels

- **Need**:
  - The backoffice should translate our view names and column labels.
  - sqladmin's `gettext` only reads its own `admin` domain.
  - A `lazy_gettext` label cannot be used in `column_labels`. Babel's
    `LazyProxy` is not hashable, and sqladmin uses the labels as dict keys
    (`_column_labels_value_by_key`).
- **Workaround**:
  - `add_backoffice_translations` in `backend/src/fanfaron/admin.py` merges our
    `admin` catalog into sqladmin's at start-up. It reads the private
    `sqladmin.i18n.translations`.
  - Column labels stay in English (see `backend/src/fanfaron/admin_labels.py`).
- **Upstream**:
  - [#1179](https://github.com/smithyhq/sqladmin/issues/1179), opened on
    2026-12-03, asks for both: an app catalog merged into sqladmin's, and lazy
    labels in `column_labels`. No reply yet.
  - Our pull request [#1185](https://github.com/smithyhq/sqladmin/pull/1185),
    opened on 2026-12-07, accepts lazy strings in `column_labels`. It is open,
    with no review yet.
- **Next**:
  - When #1185 is released, translate `COLUMN_LABELS` with `lazy_gettext`.
  - Wait for an answer on #1179 about the app catalog, then a pull request.

### sqladmin: loader options for searched relations

- **Need**: a form searches a relation through `form_ajax_refs`, and shows
  each row by its `str()`. The loader runs a bare `select(model)`, so a label
  that reads a related row, such as a musician's name on the account, falls
  back to the row's own columns. The search is also a plain `ilike`, so it
  does not ignore accents.
- **Workaround**: forms leave out the musician, instrument and expense category
  relations. So the backoffice cannot change a musician's main instrument, an
  answer's other instrument or an expense's category. Pupitres, attendances,
  expenses and announcements cannot be created from the backoffice for now
  (`can_create = False` on `PupitreAdmin`, `AttendanceAdmin`, `ExpenseAdmin`
  and `AnnouncementAdmin` in `backend/src/fanfaron/admin.py`). Restore it once
  a musician, an instrument and an expense category can be searched.
- **Upstream**:
  - [#1181](https://github.com/smithyhq/sqladmin/issues/1181), opened on
    2026-12-03, proposes an `options` entry in `form_ajax_refs`.
  - Discussion [#639](https://github.com/smithyhq/sqladmin/discussions/639)
    had the same problem in 2023. The maintainer answered that it should be
    fixed.
  - The `where` option of
    [#1101](https://github.com/smithyhq/sqladmin/pull/1101), merged in 2026-08,
    filters the query, but cannot load relations.
- **Next**: wait for an answer on #1181, then a pull request. The options must
  also reach the query of the edit page (`get_form_data_for_edit`, since
  #1059), which the issue does not mention. The search hook of #1180 can serve
  the match.

### fastapi-storages: S3 backend gaps

- **Need**: we use the file system in development and tests, and S3 in
  production, so both backends must behave the same way.
  - `S3Storage.open` is not implemented.
  - `get_size` raises botocore's `ClientError` instead of `FileNotFoundError`.
  - `FileSystemStorage.write` returns an absolute path, while S3 returns the key.
  - `FileSystemStorage.delete` raises `FileNotFoundError` for a missing file,
    while S3 succeeds.
  - `get_path` takes the URL scheme from `AWS_S3_USE_SSL`, even with a custom
    domain.
  - There is no way to pass a botocore `Config`.
  - The package has no `py.typed`.
- **Workaround**: `backend/src/fanfaron/services/storage.py` overrides these
  methods and reaches into the private `_s3` client. The `Storage` facade
  returns the key from `save` and ignores a missing file in `delete`.
- **Upstream**:
  - [#73](https://github.com/smithyhq/fastapi-storages/issues/73), opened on
    2026-12-03, lists every point with a suggested behavior, and asks whether a
    minor release is fine for the changes of behavior.
  - On [#61](https://github.com/smithyhq/fastapi-storages/issues/61), a member
    suggested a `TypedDict` for the client arguments. The issue was closed as
    done, but only `AWS_S3_SIGNATURE_VERSION` landed (#71).
- **Next**:
  - Wait for an answer on #73, then one pull request per point.
  - We may drop the library for plain boto3 instead. A comparison is pending.

### dramatiq: typed `RedisBroker`

- **Need**: `RedisBroker(...)` is an untyped call under mypy strict.
- **Workaround**: `# type: ignore[no-untyped-call]` in
  `backend/src/fanfaron/tasks.py`.
- **Upstream**:
  - `py.typed` ships, but the concrete brokers are not annotated.
  - Maintainers merged typing pull requests for the base `Broker` and
    `Worker` (#731, #744).
  - On [#727](https://github.com/Bogdanp/dramatiq/issues/727), a collaborator said
    they are happy to review more.
- **Next**: quick-win pull request. Annotate the `__init__` of `RedisBroker`,
  `RabbitmqBroker` and `StubBroker`.

### pywebpush: `py.typed`

- **Need**: the package has no `py.typed`.
- **Workaround**: `ignore_missing_imports` in `backend/pyproject.toml`.
- **Upstream**:
  - No issue on `py.typed`.
  - Partial annotations were merged in 2026 (#193, #194).
  - [#27](https://github.com/web-push-libs/pywebpush/issues/27) (open since
    2016) asks for typed parameters.
- **Next**: quick-win pull request. Add `py.typed` and complete the public
  annotations.

### SQLModel: relationship attributes in type checking

- **Need**: `selectinload(Model.relationship)` fails type checking. SQLModel
  types the class attribute as the related model.
- **Workaround**: `sqlmodel-mypy-plugin`, a third-party plugin. It is configured
  in `backend/pyproject.toml`.
- **Upstream**:
  - Discussion [#1853](https://github.com/fastapi/sqlmodel/discussions/1853) is
    open with no maintainer reply. Its author notes that
    `Mapped[list[X]] = Relationship(...)` already works, and asks whether that is
    supported.
  - On 2026-12-03, we commented on #1853. The comment mentions the plugin, and
    asks whether `Mapped[...]` is a supported way to declare a relationship.
- **Next**: wait for a maintainer reply. If `Mapped[...]` is supported, check
  whether it is enough to drop the plugin.

## Waiting

### sqladmin: `lang` attribute of the page

- **Need**: the `<html>` element should give the language of the page. sqladmin
  always writes `lang="en"`.
- **Workaround**: a copy of sqladmin's `base.html` in
  `backend/src/fanfaron/admin_templates/sqladmin/base.html`, with
  `lang="{{ get_locale() }}"`. `test_admin_layout.py` compares it with
  sqladmin's, so an upgrade that changes the original fails until the copy
  follows.
- **Upstream**: our pull request
  [#1186](https://github.com/smithyhq/sqladmin/pull/1186), opened on
  2026-12-07, sets `lang` from the active locale. It is open, with no review
  yet.
- **Next**: when it is released, delete the copy and
  `test_the_base_follows_sqladmin_but_for_the_language`.

### mollie-api-py: httpx2 instead of httpx

- **Need**: the Mollie SDK depends on `httpx` and `httpcore`. The backend uses
  `httpx2` everywhere else, so the SDK brings a second HTTP stack back.
- **Workaround**: the SDK is only used in `services/mollie.py`, with its own
  `httpx` client. No `mollie` type leaves that module. Its tests and the fake
  Mollie's tests are the only other places that import `httpx`.
- **Why not pass an `httpx2` client**: the SDK takes a client of our own, but
  Mollie's hook (`mollie/_hooks/mollie_hooks.py`) rebuilds each request as an
  `httpx.Request`. With an `httpx2` client, the call fails with
  `TypeError: Invalid type for url`. Worth adding to #23.
- **Upstream**:
  - [#23](https://github.com/mollie/mollie-api-py/issues/23), opened on
    2026-12-03, asks to move to `httpx2`.
  - The SDK is generated by Speakeasy (`.speakeasy/gen.yaml`). The change
    probably depends on the generator. No Speakeasy issue mentions `httpx2`
    yet.
- **Next**: wait for an answer on #23. If Mollie points to Speakeasy, open an
  issue there.

### Rolldown: chunk hash ignores import order

- **Need**: an importer keeps its `[hash]` when an imported chunk only reorders
  its imports. Stale bundles then survive a deploy.
- **Upstream**:
  - [#11853](https://github.com/rolldown/rolldown/issues/11853) is fixed by
    [#11947](https://github.com/rolldown/rolldown/pull/11947), merged on
    2026-12-03 and not released yet.
  - We get rolldown 1.2.x through Vite (`~1.2.4`). The fix reaches us through a
    backport, a Vite release on 1.4 or later, or a pnpm override.
- **Next**: once it is released, ask for a backport to 1.3.x if Vite is still
  behind.

## Fixed upstream: upgrade

### Garage: composite checksums without the `-N` suffix

- **Need**: for a multipart object, Garage returned the composite checksum
  without the part count. botocore then rejected every read of a file over
  8 MiB.
- **Workaround**: `response_checksum_validation = "when_required"` in
  `backend/src/fanfaron/services/storage.py`.
- **Upstream**:
  - [#1228](https://git.deuxfleurs.fr/Deuxfleurs/garage/issues/1228) is fixed by
    [#1555](https://git.deuxfleurs.fr/Deuxfleurs/garage/pulls/1555), released in
    v2.5.0.
  - We run v2.3.0 in production.
- **Next**:
  - Upgrade Garage to 2.5.0 or later.
  - Check that objects stored before the upgrade also get the suffix.
  - Then restore the default validation.

### icalendar: untyped constructors

- **Need**: `Event()` and `Calendar()` are untyped calls under mypy strict.
- **Workaround**: a `no-untyped-call` override for
  `fanfaron.services.calendar`.
- **Upstream**: fixed by
  [#1631](https://github.com/collective/icalendar/pull/1631), released in 7.3.0.
  We are on 7.2.2.
- **Next**: upgrade to 7.3 and remove the override.

## Nothing to do

- **sqladmin, parentheses around related rows.** The list and details pages
  wrap each row of a to-many relation in parentheses, with no separator. This
  is the default `show_compact_lists = True`. With `False`, each row shows on
  its own line. We have not chosen yet.

- **botocore, presigned URLs at a fixed time.**
  [boto/botocore#2647](https://github.com/boto/botocore/issues/2647) moved to
  [aws/aws-sdk#218](https://github.com/aws/aws-sdk/issues/218), which was closed
  in 2022 with no roadmap commitment. We keep the override of the private
  `_modify_request_before_signing` in `services/storage.py`, covered by tests.
- **redis-py, `get` typed `bytes | str` whatever `decode_responses` says.**
  [#4725](https://github.com/redis/redis-py/issues/4725) was closed as not
  planned. Per-call options are planned instead. We keep the two
  `type: ignore` in `services/session.py`.
- **google-auth, untyped `from_service_account_info`.** The repository moved to
  googleapis/google-cloud-python. Large typing pull requests were closed
  unmerged. We keep the `type: ignore`.
- **pypdfium2, `py.typed`.**
  [#367](https://github.com/pypdfium2-team/pypdfium2/issues/367) was closed as
  not planned.
- **boto3, `py.typed`.**
  [#1055](https://github.com/boto/boto3/issues/1055) is not under consideration.
  The third-party `types-boto3` stubs exist.
- **periodiq and python_avatars, `py.typed`.** Both projects are barely
  maintained. We keep `ignore_missing_imports`.
