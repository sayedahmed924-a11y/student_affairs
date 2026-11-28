"""Create a clearly synthetic, repeatable demonstration dataset.

Run only on a development database:
    python -m app.seed_demo
Optional reset of only DEMO-* records:
    python -m app.seed_demo --reset
"""
import argparse
import hashlib
import json
from datetime import datetime, timedelta
from sqlalchemy import select, delete

from .database import Base, engine, SessionLocal
from .models import (
    Department, Student, StudentProfile, AcademicEvent,
    StudentFinancialRecord, AuditLog, User,
)

DEMO_PREFIX = "DEMO-2026-"
NAMES = [
    "أحمد محمد علي", "مريم محمود حسن", "يوسف إبراهيم السيد", "سارة أحمد مصطفى",
    "عمر خالد عبد الرحمن", "نورهان علي محمود", "مصطفى محمد إبراهيم",
    "منة الله سامي", "عبد الرحمن عادل", "ملك أحمد عبد الله",
    "زياد حسام الدين", "آية محمد حسن", "كريم أشرف", "جنى محمود",
    "محمود ربيع", "بسملة خالد", "إسلام فتحي", "ياسمين طارق",
]
YEARS = ["2024/2025", "2025/2026", "2026/2027"]
STATUSES = ["active", "active", "active", "suspended", "withdrawn", "graduated"]

def event_key(student_id, event_type, event_date, year, title, details):
    raw = json.dumps({
        "student": student_id, "type": event_type, "date": event_date.isoformat(),
        "year": year, "semester": "", "title": title, "details": details, "decision": ""
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="remove existing DEMO-* data before reseeding")
    args = parser.parse_args()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.role == "super_admin", User.is_active.is_(True)))
        if not admin:
            raise SystemExit("Create/activate a super_admin account first.")
        departments = db.scalars(select(Department).where(Department.is_active).order_by(Department.sort_order)).all()
        if not departments:
            raise SystemExit("No active departments found. Start the application once first.")

        if args.reset:
            demo_students = db.scalars(select(Student).where(Student.university_number.like(DEMO_PREFIX + "%"))).all()
            ids = [s.id for s in demo_students]
            if ids:
                db.execute(delete(AcademicEvent).where(AcademicEvent.student_id.in_(ids)))
                db.execute(delete(StudentProfile).where(StudentProfile.student_id.in_(ids)))
                db.execute(delete(StudentFinancialRecord).where(StudentFinancialRecord.student_id.in_(ids)))
                db.execute(delete(AuditLog).where(AuditLog.entity_type == "student", AuditLog.entity_id.in_([str(i) for i in ids])))
                db.execute(delete(Student).where(Student.id.in_(ids)))
                db.commit()

        existing = set(db.scalars(select(Student.university_number).where(
            Student.university_number.like(DEMO_PREFIX + "%")
        )).all())
        created = 0
        event_count = 0
        for index in range(1, 57):
            number = f"{DEMO_PREFIX}{index:04d}"
            if number in existing:
                continue
            preparatory = index <= 12
            department = None if preparatory else departments[(index - 13) % len(departments)]
            stage = "preparatory" if preparatory else "department"
            year = YEARS[(index - 1) % len(YEARS)]
            status = STATUSES[(index - 1) % len(STATUSES)]
            name = NAMES[(index - 1) % len(NAMES)]
            student = Student(
                university_number=number,
                full_name=f"{name} (تجريبي {index:02d})",
                academic_stage=stage,
                department_id=department.id if department else None,
                academic_year=year,
                student_status=status,
            )
            db.add(student)
            db.flush()
            db.add(StudentProfile(
                student_id=student.id,
                nationality="مصري",
                national_id=f"9990000000{index:04d}",
                address=f"عنوان تجريبي رقم {index} - مصر",
                phone=f"0100000{index:04d}",
                email=f"demo{index:04d}@example.invalid",
            ))
            events = [
                ("enrollment", "قيد الطالب", {"note": "بيانات تجريبية للتدريب"}),
                ("annual_result", "نتيجة عام دراسي تجريبية", {
                    "grade": ["جيد", "جيد جداً", "مقبول", "امتياز"][(index - 1) % 4],
                    "gpa": round(2.0 + ((index - 1) % 20) / 10, 2),
                    "earned_hours": 30 + (index % 5) * 3,
                }),
            ]
            if not preparatory:
                events.append(("department_transfer", "توزيع تجريبي على القسم", {
                    "department": department.name, "note": "ليس قراراً رسمياً"
                }))
            for offset, (event_type, title, details) in enumerate(events):
                event_date = datetime(2026, 9, 1) + timedelta(days=index + offset)
                db.add(AcademicEvent(
                    student_id=student.id,
                    event_type=event_type,
                    event_date=event_date,
                    academic_year=year,
                    title=title,
                    details_json=json.dumps(details, ensure_ascii=False),
                    source_type="manual",
                    source_reference="DEMO-SEED",
                    source_file="synthetic-demo-data",
                    approval_status="unverified",
                    dedup_key=event_key(student.id, event_type, event_date, year, title, details),
                    created_by=admin.id,
                ))
                event_count += 1
            db.add(StudentFinancialRecord(
                student_id=student.id, record_type="fee", amount="1500.00",
                academic_year=year, reference_number=f"DEMO-FEE-{index:04d}",
                note="قيمة افتراضية للتجربة فقط - ليست مطالبة مالية حقيقية",
                status="demo",
                created_by=admin.id,
            ))
            db.add(AuditLog(
                user_id=admin.id, action="demo_seed", entity_type="student",
                entity_id=str(student.id), old_value=None,
                new_value=json.dumps({"university_number": number, "demo": True}, ensure_ascii=False),
                reason="إنشاء سجل افتراضي للاختبار فقط",
            ))
            created += 1
        db.commit()
        print(f"Demo seed complete. New students: {created}; academic events: {event_count}.")
        print("All generated student numbers start with DEMO-2026-. No employee accounts or passwords were created.")

if __name__ == "__main__":
    main()
