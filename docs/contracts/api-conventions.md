# API conventions

**Source of truth:** `main.md` Sections 8.1–8.3 (headers, pagination, idempotency, error body, error codes, auth).
**Enforced in code:** `shared/stayshare_common/errors.py` (`ApiError`, `ERROR_CODES`, handlers),
`auth.py` (`get_current_actor`, `require_role`), `idempotency.py` (`HttpIdempotency`, `MongoHttpIdempotency`),
`tracing.py` (`X-Trace-Id`), `app.py` (`create_service_app`).

Every service is created with `create_service_app(name, [router])`, which installs `/health`, trace propagation
and the standard error handlers. Raise `ApiError(status, code, message, details)`; never return ad-hoc error JSON.
