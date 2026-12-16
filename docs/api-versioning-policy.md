# API Versioning and Deprecation Policy

This document defines the lifecycle, versioning, backward-compatibility, and deprecation policy for the Rooman Trust HTTP API.

## 1. Current Versioning Strategy

Rooman Trust uses **URI path versioning** with a major-version prefix:

- Base prefix: `/api/v1` (for example, `/api/v1/auth`, `/api/v1/vendors`, `/api/v1/contracts`, `/api/v1/forms`, `/api/v1/vault`, `/api/v1/documents`, `/api/v1/workflow`, `/api/v1/notifications`, `/api/v1/ueba`, `/api/v1/integrations`).
- OpenAPI specification: exported at `docs/openapi/openapi.json` and used to generate TypeScript types (`apps/web/src/services/api-schema.d.ts`).
- Minor and patch changes are additive and backward-compatible within `/api/v1`.

## 2. Backward Compatibility Expectations

Within an active major version (`/api/v1`), the following changes are **non-breaking** and allowed without incrementing the major version:

- Adding new endpoints or new optional query parameters.
- Adding new optional fields to request payloads.
- Adding new fields to JSON response payloads (clients must ignore unknown fields).
- Adding new enum values where clients handle unknown/default values gracefully.

The following changes are **breaking** and require either a new major version (`/api/v2`) or a formal deprecation window:

- Removing or renaming an endpoint, path parameter, or response field.
- Changing the type or format of an existing request or response field.
- Making a previously optional request field or query parameter required.
- Tightening validation rules in a way that rejects previously valid requests.
- Changing authentication, authorization, or error response envelope semantics.

## 3. Introducing a New Major Version (`/api/v2`)

A new major version is introduced only when breaking changes cannot be avoided through additive evolution:

1. Mount new routes under `/api/v2/...` while keeping `/api/v1/...` operational.
2. Regenerate `docs/openapi/openapi.json` and frontend/SDK clients.
3. Publish migration notes in `CHANGELOG.md` and `docs/`.

## 4. Deprecation and Sunset Procedure

When an endpoint, parameter, or API version is scheduled for removal:

1. **Mark OpenAPI metadata**: Set `deprecated=True` on the FastAPI route decorator and document the replacement endpoint in the route description.
2. **Emit standard HTTP headers** on deprecated responses:
   - `Deprecation`: RFC 8594 timestamp or boolean (for example, `Deprecation: true` or `Deprecation: @1798761600`).
   - `Sunset`: RFC 8594 HTTP-date when the endpoint will stop serving traffic (for example, `Sunset: Wed, 30 Jun 2027 23:59:59 GMT`).
   - `Link`: Pointer to migration documentation (`Link: <https://docs.rooman.com/api/migration>; rel="deprecation"`).
3. **Minimum notice window**:
   - Individual endpoints or fields: at least **90 days** between deprecation announcement and removal.
   - Major API versions (`/api/v1` → `/api/v2`): at least **180 days** of parallel support.
4. **Telemetry before removal**: Monitor request counts and API-key consumers on deprecated routes before deactivating them.
5. **Removal**: Return `410 Gone` (with a clear JSON error message pointing to the replacement) for a transition period before final route removal.

## 5. Client & SDK Migration Guidance

- Pin generated types using `npm run generate:api` in `apps/web`.
- Watch for `Deprecation` and `Sunset` response headers in integration tests and monitoring.
- Never hardcode undocumented internal endpoints; rely on `/api/v1` (or `/api/v2`) contracts published in OpenAPI.
