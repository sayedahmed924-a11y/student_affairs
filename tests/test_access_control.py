import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.models import User, Department, Student
from app.schemas.student import StudentCreate, StudentUpdate
from app.schemas.user import UserCreate
from app.services.student_service import create_student, get_student, update_student, StudentServiceError
from app.services.user_service import _validate_assignment, UserServiceError

@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()

@pytest.fixture
def actors(db):
    a = Department(name="مدني", code="CIV", is_active=True)
    b = Department(name="حاسبات", code="CMP", is_active=True)
    db.add_all([a, b]); db.flush()
    admin = User(username="root", password_hash="x", display_name="Admin", role="super_admin")
    registrar = User(username="civil", password_hash="x", display_name="Registrar", role="registrar", department_id=a.id)
    db.add_all([admin, registrar]); db.commit()
    return admin, registrar, a, b

def test_registrar_can_create_only_in_assigned_department(db, actors):
    admin, registrar, civil, computers = actors
    item = create_student(db, StudentCreate(university_number="C-1", full_name="Student One", academic_stage="department", department_id=civil.id), registrar)
    assert item["department_id"] == civil.id
    with pytest.raises(StudentServiceError) as error:
        create_student(db, StudentCreate(university_number="C-2", full_name="Student Two", academic_stage="department", department_id=computers.id), registrar)
    assert error.value.status_code == 403

def test_registrar_cannot_read_or_move_another_department_student(db, actors):
    admin, registrar, civil, computers = actors
    student = Student(university_number="CMP-1", full_name="Computer Student", academic_stage="department", department_id=computers.id)
    db.add(student); db.commit()
    with pytest.raises(StudentServiceError) as error:
        get_student(db, student.id, registrar)
    assert error.value.status_code == 403
    with pytest.raises(StudentServiceError):
        update_student(db, student.id, StudentUpdate(full_name="Changed"), registrar)

def test_registrar_role_requires_active_department(db, actors):
    admin, registrar, civil, computers = actors
    _validate_assignment(db, "registrar", civil.id)
    with pytest.raises(UserServiceError):
        _validate_assignment(db, "registrar", None)
    computers.is_active = False; db.commit()
    with pytest.raises(UserServiceError):
        _validate_assignment(db, "registrar", computers.id)

def test_user_schema_requires_department_for_registrar():
    with pytest.raises(ValueError):
        UserCreate(username="staff1", display_name="Staff One", password="StrongPassword123", role="registrar")
