"""Convert student ORM entities into stable API response dictionaries."""
from ..models import Student

def student_dict(s: Student):
    return {"id": s.id, "university_number": s.university_number, "full_name": s.full_name,
            "academic_stage": s.academic_stage, "department_id": s.department_id,
            "academic_year": s.academic_year, "student_status": s.student_status,
            "created_at": s.created_at, "updated_at": s.updated_at}
