import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.models import User, Department, Student
from app.services.report_service import report_summary, report_students, report_export_rows, ReportServiceError

@pytest.fixture
def report_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    civil = Department(name="مدني", code="CIV", is_active=True)
    computers = Department(name="حاسبات", code="CMP", is_active=True)
    db.add_all([civil, computers]); db.flush()
    admin = User(username="admin-report", password_hash="x", display_name="Admin", role="super_admin")
    registrar = User(username="civil-report", password_hash="x", display_name="Registrar", role="registrar", department_id=civil.id)
    db.add_all([admin, registrar])
    db.add_all([
        Student(university_number="C-001", full_name="طالب مدني", academic_stage="department", department_id=civil.id, academic_year="2026-2027", student_status="active"),
        Student(university_number="C-002", full_name="طالب آخر", academic_stage="department", department_id=civil.id, academic_year="2026-2027", student_status="graduated"),
        Student(university_number="P-001", full_name="طالب إعدادي", academic_stage="preparatory", department_id=None, academic_year="2026-2027", student_status="active"),
        Student(university_number="M-001", full_name="طالب حاسبات", academic_stage="department", department_id=computers.id, academic_year="2025-2026", student_status="active"),
    ])
    db.commit()
    yield db, admin, registrar, civil, computers
    db.close(); Base.metadata.drop_all(engine); engine.dispose()

def test_admin_summary_counts_all_departments(report_db):
    db, admin, registrar, civil, computers = report_db
    result = report_summary(db, admin)
    assert result["total"] == 4
    assert sum(x["count"] for x in result["by_department"]) == 4  # includes students without a department
    assert sum(x["count"] for x in result["by_status"]) == 4

def test_registrar_reports_are_locked_to_assigned_department(report_db):
    db, admin, registrar, civil, computers = report_db
    result = report_students(db, registrar)
    assert result["total"] == 2
    assert all(x["department_id"] == civil.id for x in result["items"])
    with pytest.raises(ReportServiceError) as error:
        report_summary(db, registrar, department_id=computers.id)
    assert error.value.status_code == 403

def test_report_filters_and_export_rows(report_db):
    db, admin, registrar, civil, computers = report_db
    result = report_students(db, admin, academic_year="2026-2027", status="active", page=1, page_size=10)
    assert result["total"] == 2
    exported = report_export_rows(db, registrar, academic_year="2026-2027")
    assert len(exported) == 2
    assert all(row["department_id"] == civil.id for row in exported)
