"""Workbook adapters for the college's real student registers.

The parser preserves original values and source provenance. It never treats a
fee note or a bank-order line as a confirmed payment.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import re
import unicodedata
from io import BytesIO

from openpyxl import load_workbook

DEPARTMENT_BY_FILE = {
    "بترول": ("بترول", "PET"),
    "مناجم": ("مناجم", "MIN"),
    "فلزات": ("فلزات", "MET"),
    "petrol": ("بترول", "PET"),
    "mines": ("مناجم", "MIN"),
    "metals": ("فلزات", "MET"),
}

HEADER_ALIASES = {
    "university_number": {"كود الطالب", "الرقم الجامعي", "رقم الطالب", "student code"},
    "fee_code": {"كود الطالب للمصروفات", "كود المصروفات", "fee student code"},
    "full_name": {"الاسم", "اسم الطالب", "اسم الطالب بالكامل", "student name"},
    "student_status_raw": {"الحالة", "حالة الطالب", "الموقف"},
    "gender": {"النوع", "الجنس"},
    "birth_date": {"تاريخ الميلاد", "الميلاد"},
    "birth_place": {"جهة الميلاد", "محل الميلاد"},
    "nationality": {"الجنسية"},
    "high_school": {"نوع الثانوية", "المؤهل"},
    "phone": {"التليفون", "الهاتف", "رقم الهاتف", "الموبايل"},
    "late_fees_note": {"مصاريف متأخرة", "مصاريف متاخرة", "المتأخرات"},
    "fees_note": {"المصاريف", "الرسوم"},
    "receipt_number": {"رقم القسيمة", "رقم القسيمه", "رقم الإيصال", "رقم الايصال"},
    "receipt_date": {"التاريخ", "تاريخ السداد"},
    "current_result": {"النتيجة الحالية", "النتيجة"},
    "exam_number": {"رقم الجلوس"},
    "address": {"العنوان"},
    "national_id": {"رقم البطاقة وجهة الصدور", "الرقم القومي", "رقم البطاقة"},
    "military_number": {"الرقم الثلاثى", "الرقم الثلاثي"},
    "military_status": {"الموقف من التجنيد"},
    "recruitment_area": {"منطقة التجنيد"},
    "military_result": {"نتيجة العسكرية"},
    "notes": {"ملاحظات", "ملحوظات"},
}
NORMALIZED_ALIASES = {
    key: {_norm(alias) for alias in aliases}
    for key, aliases in HEADER_ALIASES.items()
}

def _norm(value) -> str:
    text = "" if value is None else str(value).strip().lower()
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[\u064B-\u065F\u0670]", "", text)
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    text = text.replace("ة", "ه").replace("ى", "ي")
    text = re.sub(r"[\s_\-:/()（）]+", " ", text)
    return text.strip()

def _cell(row, index):
    if index is None or index >= len(row):
        return None
    value = row[index]
    return value.strip() if isinstance(value, str) else value

def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value).strip()

def _department(filename: str, sheet_title: str):
    haystack = _norm(Path(filename).stem + " " + sheet_title)
    for token, result in DEPARTMENT_BY_FILE.items():
        if _norm(token) in haystack:
            return {"department_name": result[0], "department_code": result[1]}
    return {"department_name": "", "department_code": ""}

def _find_header(rows):
    best = None
    for index, row in enumerate(rows[:10]):
        labels = [_norm(v) for v in row]
        mapping = {}
        for col, label in enumerate(labels):
            for field, aliases in NORMALIZED_ALIASES.items():
                if label in aliases:
                    mapping.setdefault(field, col)
        if "university_number" in mapping and "full_name" in mapping:
            if best is None or len(mapping) > len(best[1]):
                best = (index, mapping)
    return best

def inspect_student_register(file_bytes: bytes, filename: str, max_rows: int = 10000):
    """Return normalized rows from student-register sheets; performs no writes."""
    workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    output, ignored_sheets, sheet_names = [], [], [s.title for s in workbook.worksheets]
    try:
        for sheet in workbook.worksheets:
            # Some supplied workbooks have formatting applied to 16k+ columns.
            rows = list(sheet.iter_rows(max_col=min(sheet.max_column or 1, 60),
                                        max_row=min(sheet.max_row or 1, max_rows + 10),
                                        values_only=True))
            header = _find_header(rows)
            if not header:
                ignored_sheets.append({"sheet": sheet.title, "reason": "لم يتم العثور على عناوين كود الطالب والاسم"})
                continue
            header_index, mapping = header
            dept = _department(filename, sheet.title)
            title = " ".join(_as_text(v) for v in rows[0][:8] if v is not None)
            year_match = re.search(r"(20\d{2})\s*[/\-]\s*(20\d{2})", title + " " + filename)
            if year_match:
                y1, y2 = int(year_match.group(1)), int(year_match.group(2))
                academic_year = f"{min(y1, y2)}-{max(y1, y2)}"
            else:
                academic_year = "2026-2027"
            count_before = len(output)
            for row_index, row in enumerate(rows[header_index + 1:], start=header_index + 2):
                number = _as_text(_cell(row, mapping.get("university_number")))
                name = _as_text(_cell(row, mapping.get("full_name")))
                if not number and not name:
                    continue
                if not number or not name:
                    output.append({
                        "source_file": filename, "source_sheet": sheet.title,
                        "source_row": row_index, "university_number": number,
                        "full_name": name, "department_code": dept["department_code"],
                        "academic_year": academic_year, "errors": ["كود الطالب أو الاسم غير مكتمل"],
                        "warnings": [], "profile": {}, "academic_data": {}, "raw_values": {}
                    })
                    continue
                raw = {key: _as_text(_cell(row, col)) for key, col in mapping.items()}
                profile = {
                    "nationality": raw.get("nationality", ""),
                    "gender": raw.get("gender", ""),
                    "birth_date": raw.get("birth_date", ""),
                    "birth_place": raw.get("birth_place", ""),
                    "high_school": raw.get("high_school", ""),
                    "phone": raw.get("phone", ""),
                    "address": raw.get("address", ""),
                    "national_id": raw.get("national_id", ""),
                    "military_number": raw.get("military_number", ""),
                    "military_status": raw.get("military_status", ""),
                    "recruitment_area": raw.get("recruitment_area", ""),
                    "military_result": raw.get("military_result", ""),
                    "exam_number": raw.get("exam_number", ""),
                    "notes": raw.get("notes", ""),
                }
                warnings = []
                if not dept["department_code"]:
                    warnings.append("تعذر تحديد القسم من اسم الملف أو الورقة")
                if not raw.get("student_status_raw"):
                    warnings.append("حالة الطالب غير محددة صراحة في هذا الصف")
                output.append({
                    "source_file": filename, "source_sheet": sheet.title,
                    "source_row": row_index, "university_number": number,
                    "fee_code": raw.get("fee_code", ""), "full_name": name,
                    "department_code": dept["department_code"],
                    "department_name": dept["department_name"],
                    "academic_stage": "department", "academic_year": academic_year,
                    "student_status_raw": raw.get("student_status_raw", ""),
                    "profile": profile,
                    "academic_data": {
                        "result": raw.get("current_result", ""),
                        "fees_note": raw.get("fees_note", ""),
                        "late_fees_note": raw.get("late_fees_note", ""),
                    },
                    "raw_values": raw, "errors": [], "warnings": warnings
                })
            if len(output) == count_before:
                ignored_sheets.append({"sheet": sheet.title, "reason": "لا توجد صفوف طلاب بعد العناوين"})
    finally:
        workbook.close()
    return {
        "filename": filename, "total_rows": len(output),
        "valid_rows": sum(not row["errors"] for row in output),
        "error_rows": sum(bool(row["errors"]) for row in output),
        "warning_rows": sum(bool(row["warnings"]) for row in output),
        "sheets": sheet_names, "ignored_sheets": ignored_sheets, "rows": output,
        "note": "معاينة فقط. لم يتم حفظ أي بيانات أو تسجيل أي سداد مالي."
    }
