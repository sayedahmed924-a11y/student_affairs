# MVC architecture — Student Affairs Pro

The application is organized around MVC while retaining FastAPI, SQLAlchemy, PostgreSQL, and the existing API paths.

## Layers
- Models: `app/models.py` — SQLAlchemy entities.
- Views: `app/views/` and `app/static/` — Arabic RTL user interface.
- Controllers: `app/controllers/` — HTTP routing, authentication dependencies, and response translation.
- Services: `app/services/` — business rules and use cases independent of HTTP.
- Repositories: `app/repositories/` — database access and query logic.
- Schemas: `app/schemas/` — validated API input contracts.

## Request flow
`Browser → Controller → Service → Repository → Model → PostgreSQL`

## Migration status
- Root web page is served by `controllers/pages.py`.
- Student list/create/read/update endpoints are routed through `students_controller.py`, `student_service.py`, and `student_repository.py`.
- Department list/create/update endpoints are routed through `departments_controller.py`, `department_service.py`, and `department_repository.py`.
- Authentication and audit dependencies are shared through `controllers/dependencies.py`.
- Other existing endpoint groups remain in `app/main.py` until their own migration, with their URLs and authorization unchanged.
- Existing database schema and records are not modified by this refactor.

## Compatibility policy
Keep API URLs and response shapes stable. Move one feature group at a time. Do not remove legacy handlers until the replacement has been verified by automated tests. Database changes require explicit migrations.
