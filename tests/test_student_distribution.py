import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.models import User, Department, Student, StudentDepartmentHistory
from app.schemas.student import StudentCreate, StudentUpdate
from app.services.student_service import create_student, assign_preparatory_student, update_student, StudentServiceError
@pytest.fixture
def distribution_db():
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine); db=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)()
    dep=Department(name="مدني",code="CIV",is_active=True); db.add(dep); db.flush()
    admin=User(username="dist-admin",password_hash="x",display_name="Admin",role="super_admin")
    registrar=User(username="dist-reg",password_hash="x",display_name="Registrar",role="registrar",department_id=dep.id)
    db.add_all([admin,registrar]); db.commit()
    yield db,admin,registrar,dep
    db.close(); Base.metadata.drop_all(engine); engine.dispose()
def test_preparatory_student_is_not_a_department(distribution_db):
    db,admin,registrar,dep=distribution_db
    student=create_student(db,StudentCreate(university_number="P-1",full_name="طالب إعدادي",academic_stage="preparatory"),admin)
    entity=db.get(Student,student["id"])
    assert entity.academic_stage=="preparatory" and entity.department_id is None
    with pytest.raises(StudentServiceError):
        update_student(db,entity.id,StudentUpdate(academic_stage="department",department_id=dep.id),admin)
def test_distribution_moves_student_and_keeps_history(distribution_db):
    db,admin,registrar,dep=distribution_db
    student=create_student(db,StudentCreate(university_number="P-2",full_name="طالب ناجح",academic_stage="preparatory"),admin)
    from datetime import date\n    result=assign_preparatory_student(db,student["id"],dep.id,"2026-2027","توزيع بعد النجاح",admin,\n        decision_number="ت/125",decision_date=date(2026,7,1),decision_text="قرار توزيع بعد اجتياز الإعدادي")
    entity=db.get(Student,student["id"])
    history=db.query(StudentDepartmentHistory).filter_by(student_id=entity.id).all()
    assert result["academic_stage"]=="department" and entity.department_id==dep.id
    assert len(history)==1 and history[0].assignment_type=="initial_distribution"\n    assert history[0].academic_year=="2026-2027"\n    assert history[0].decision_number=="ت/125"\n    assert history[0].decision_date==date(2026,7,1)\n    assert history[0].decision_text=="قرار توزيع بعد اجتياز الإعدادي"
    with pytest.raises(StudentServiceError):
        assign_preparatory_student(db,student["id"],dep.id,"2026-2027",None,admin)
def test_distribution_requires_active_student(distribution_db):
    db,admin,registrar,dep=distribution_db
    student=create_student(db,StudentCreate(university_number="P-3",full_name="طالب موقوف",academic_stage="preparatory",student_status="suspended"),admin)
    with pytest.raises(StudentServiceError):
        assign_preparatory_student(db,student["id"],dep.id,"",None,admin)
