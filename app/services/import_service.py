"""Excel student import use cases, independent of HTTP request objects."""
from io import BytesIO
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..models import Student, User
from ..repositories.import_repository import repository
from .student_mapper import student_dict
from .audit_writer import audit

class ImportServiceError(Exception):
    def __init__(self, status_code: int, detail):
        self.status_code, self.detail = status_code, detail
        super().__init__(str(detail))

ALIASES = {
    "university_number": {"university_number", "student_number", "الرقم الجامعي", "رقم الطالب", "الكود"},
    "full_name": {"full_name", "name", "اسم الطالب", "الاسم"},
    "academic_stage": {"academic_stage", "stage", "المرحلة", "الفرقة", "الفرقة الإعدادية", "المرحلة الدراسية"},
    "department_code": {"department_code", "department", "القسم", "القسم العلمي", "رمز القسم"},
    "academic_year": {"academic_year", "year", "العام الدراسي", "العام"},
    "student_status": {"student_status", "status", "الحالة"},
}

def preview_student_import(filename: str | None, raw: bytes):
    if not filename or not filename.lower().endswith(".xlsx"):
        raise ImportServiceError(415, "ارفع ملف Excel بصيغة .xlsx")
    if len(raw) > 10 * 1024 * 1024:
        raise ImportServiceError(413, "الحد الأقصى لحجم الملف 10 ميجابايت")
    try:
        from openpyxl import load_workbook
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        values = list(workbook.active.iter_rows(values_only=True))
        workbook.close()
    except Exception as exc:
        raise ImportServiceError(400, "تعذر قراءة ملف Excel؛ تأكد من سلامة الملف") from exc
    if not values: raise ImportServiceError(400, "الملف فارغ")
    headers = [str(v).strip().lower() if v is not None else "" for v in values[0]]
    mapping = {}
    for index, header in enumerate(headers):
        for key, names in ALIASES.items():
            if header in names: mapping[key] = index
    if "university_number" not in mapping or "full_name" not in mapping:
        raise ImportServiceError(422, "يجب أن يحتوي الصف الأول على عمود الرقم الجامعي وعمود اسم الطالب")
    rows, errors, seen = [], [], set()
    for line_no, row in enumerate(values[1:], start=2):
        if not any(v is not None and str(v).strip() for v in row): continue
        def cell(key, default=""):
            idx = mapping.get(key)
            value = row[idx] if idx is not None and idx < len(row) else default
            return str(value).strip() if value is not None else default
        item = {"university_number": cell("university_number"), "full_name": cell("full_name"),
            "academic_stage": cell("academic_stage", "preparatory") or "preparatory",
            "department_code": cell("department_code") or None, "academic_year": cell("academic_year"),
            "student_status": cell("student_status", "active") or "active"}
        stage_aliases = {"إعدادي": "preparatory", "اعدادي": "preparatory", "الفرقة الإعدادية": "preparatory", "الفرقة الاعدادية": "preparatory", "عام": "preparatory", "مشترك": "preparatory", "قسم": "department", "قسم علمي": "department"}
        item["academic_stage"] = stage_aliases.get(item["academic_stage"].strip(), item["academic_stage"].strip().lower())
        row_errors = []
        if not item["university_number"]: row_errors.append("الرقم الجامعي فارغ")
        if not item["full_name"]: row_errors.append("اسم الطالب فارغ")
        if item["university_number"] in seen: row_errors.append("الرقم الجامعي مكرر داخل الملف")
        seen.add(item["university_number"])
        if item["academic_stage"] not in ("preparatory", "department"): row_errors.append("المرحلة يجب أن تكون preparatory أو department")
        if item["student_status"] not in ("active", "suspended", "withdrawn", "graduated", "dismissed"): row_errors.append("حالة الطالب غير معروفة")
        if item["academic_stage"] == "preparatory" and item["department_code"]: row_errors.append("طالب الإعدادي لا يرتبط بقسم")
        if item["academic_stage"] == "department" and not item["department_code"]: row_errors.append("يجب تحديد رمز القسم لطالب مرحلة القسم")
        rows.append({"row_number": line_no, **item, "errors": row_errors})
        if row_errors: errors.append({"row_number": line_no, "errors": row_errors})
    return {"total_rows": len(rows), "valid_rows": len(rows)-len(errors), "error_rows": len(errors),
            "rows": rows, "errors": errors, "note": "هذه معاينة فقط؛ لم يتم حفظ أي بيانات"}

def commit_student_import(batch, db: Session, user: User):
    numbers = [r.university_number.strip() for r in batch.rows]
    if any(not n for n in numbers): raise ImportServiceError(422, "يوجد رقم جامعي فارغ")
    if len(numbers) != len(set(numbers)): raise ImportServiceError(409, "يوجد رقم جامعي مكرر داخل ملف الاستيراد")
    existing = repository.existing_numbers(db, numbers)
    if existing: raise ImportServiceError(409, {"message": "بعض الأرقام الجامعية مسجلة مسبقًا", "numbers": sorted(existing)[:50]})
    departments = repository.active_departments_by_code(db)
    prepared = []
    for index, row in enumerate(batch.rows, start=1):
        number, name = row.university_number.strip(), row.full_name.strip()
        if not name: raise ImportServiceError(422, f"اسم الطالب فارغ في السطر {index}")
        code = row.department_code.strip().upper() if row.department_code else None
        if row.academic_stage == "preparatory" and code: raise ImportServiceError(422, f"طالب الإعدادي لا يرتبط بقسم في السطر {index}")
        if row.academic_stage == "department" and (not code or code not in departments): raise ImportServiceError(422, f"رمز القسم غير صحيح في السطر {index}: {code or ''}")
        if user.role == "registrar" and (code is None or departments[code].id != user.department_id):
            raise ImportServiceError(403, f"لا يمكنك استيراد طلاب خارج قسمك (السطر {index})")
        prepared.append(Student(university_number=number, full_name=name, academic_stage=row.academic_stage,
            department_id=departments[code].id if code else None, academic_year=row.academic_year.strip(), student_status=row.student_status))
    try:
        db.add_all(prepared); db.flush()
        for student in prepared: audit(db, user, "import", "student", student.id, new_value=student_dict(student), reason="استيراد جماعي من Excel")
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ImportServiceError(409, "فشل الاستيراد بالكامل بسبب تعارض في البيانات؛ لم يتم حفظ أي صف") from exc
    return {"inserted": len(prepared), "message": "تم اعتماد الاستيراد بالكامل"}
