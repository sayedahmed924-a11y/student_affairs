# MVC architecture — Student Affairs Pro

The application is organized around MVC while retaining FastAPI, SQLAlchemy, PostgreSQL, and the existing API paths.

## Layers
- Models: `app/models.py` — SQLAlchemy entities.
- Views: `app/views/` and `app/static/` — Arabic RTL user interface.
- Controllers: `app/controllers/` — HTTP routing, authentication dependencies, and response translation.
- Services: `app/services/` — business rules and use cases independent of HTTP.
- Repositories: `app/repositories/` — database access and query logic for students, departments, users, audit logs, and bulk imports.
- Schemas: `app/schemas/` — validated API input contracts.

## Request flow
`Browser → Controller → Service → Repository → Model → PostgreSQL`

## Migration status
- Root web page is served by `controllers/pages.py`.
- Student list/create/read/update endpoints are routed through `students_controller.py`, `student_service.py`, and `student_repository.py`.
- Department list/create/update endpoints are routed through `departments_controller.py`, `department_service.py`, and `department_repository.py`.
- Login and user administration use `users_controller.py`, `user_service.py`, and `user_repository.py`.
- Audit-log browsing uses `audit_controller.py` and `audit_service.py`; audit writing is centralized in `services/audit_writer.py`.
- Excel preview and atomic commit use `import_controller.py`, `import_service.py`, and `schemas/import_student.py`.
- `main.py` now acts as the composition root: application startup, initial admin/department seeding, health endpoint, and router registration.
- All current feature groups (students, departments, users/login, audit, Excel import) have dedicated controllers and services; student, department, and user persistence use repositories.
- User accounts now support an optional department assignment. Registrar accounts must be assigned to an active department; their student list, detail, create, update, and Excel-import operations are limited to that department.
- Viewer accounts are read-only. System administrators retain cross-department access.
- Run `alembic upgrade head` before starting the upgraded application on an existing database. Back up the database first. The migration adds the nullable user department field and index without deleting existing users.

## Compatibility policy
Keep API URLs and response shapes stable. Move one feature group at a time. Do not remove legacy handlers until the replacement has been verified by automated tests. Database changes require explicit migrations.
