# MVC architecture — Student Affairs Pro

The application is being organized around MVC while retaining FastAPI, SQLAlchemy, PostgreSQL, and existing API URLs.

## Layer responsibilities

- **Models:** `app/models.py` — SQLAlchemy entities (User, Department, Student, AuditLog).
- **Views:** `app/views/` and `app/static/` — Arabic RTL HTML, CSS, and browser JavaScript. The current complete interface remains in `app/static/index.html`.
- **Controllers:** `app/controllers/` — HTTP routing, request validation, authentication dependencies, and response selection. The home page has been moved to `pages.py`.
- **Services:** `app/services/` — business use cases and domain rules; no FastAPI request/response objects.
- **Repositories:** `app/repositories/` — database queries and persistence; no HTML or HTTP concerns.

## Request flow

`Browser → Controller → Service → Repository → SQLAlchemy Model → PostgreSQL`

## Migration rules

1. Preserve existing tables, columns, API paths, response shapes, role checks, audit behavior, and Excel preview/atomic-commit behavior.
2. Move endpoints in small groups; add tests before deleting each legacy implementation.
3. Controllers must not contain SQL queries or business rules after migration.
4. Services must not import FastAPI; repositories must not know about HTTP or HTML.
5. Keep the current static web application as the View while it is progressively split into reusable templates.

## Current status

- MVC package boundaries created.
- Existing browser application retained as the View.
- Root page route moved to the page Controller.
- Existing API endpoints remain in `app/main.py` temporarily to avoid a risky all-at-once rewrite. Authentication and student endpoints are next migration targets.
- No database schema or student records were changed.
