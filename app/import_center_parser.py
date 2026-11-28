import json
import re
import unicodedata
from datetime import datetime, date
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook


DEPARTMENT_NAMES = {
    "بترول": "PET", "البترول": "PET", "هندسة البترول": "PET",
    "مناجم": "MIN", "المناجم": "MIN", "هندسة المناجم": "MIN",
    "فلزات": "MET", "الفلزات": "MET", "هندسة الفلزات": "MET",
    "مدني": "CIV", "المدني": "CIV", "الهندسة المدنية": "CIV", "هندسة وادارة التشييد": "CIV",
    "طبية": "MED", "الطبية": "MED", "الهندسة الطبية": "MED",
    "حاسبات": "CMP", "الحاسبات": "CMP", "هندسة الحاسبات": "CMP",
    "ميكانيكا قوى": "PWR", "ميكانيكا انتاج": "PRD", "ميكانيكا إنتاج": "PRD",
    "اتصالات": "COM", "هندسة الاتصالات": "COM", "عمارة": "ARC", "الهندسة المعمارية": "ARC", "غازات": "GAS",
}
ALIASES = {
    "student_number": {"كود الطالب", "كود الطالب للمصروفات", "الرقم الجامعي", "رقم الطالب", "university_number"},
    "name": {"الاسم", "اسم الطالب", "full_name", "name"},
    "nationality": {"الجنسية"},
    "gender": {"النوع", "الجنس"},
    "birth_date": {"تاريخ الميلاد", "الميلاد"},
    "birth_place": {"جهة الميلاد", "محل الميلاد"},
    "secondary": {"نوع الثانوية", "المؤهل", "الثانوية"},
    "status": {"الحالة", "موقف الطالب"},
    "phone": {"التليفون", "الهاتف", "الموبايل"},
    "department": {"القسم", "البرنامج"},
    "level": {"المستوى الدراسي", "المستوى", "الفرقة"},
}
def norm(value):
    if value is None:
        return ""
    value = unicodedata.normalize("NFKC", str(value)).strip().lower()
    value = re.sub(r"[\\s_\\-ـ]+", " ", value)
    return value.strip(" :：")

def json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return None
    return str(value).strip()

def infer_department(filename, sheet_title=""):
    text = f"{filename} {sheet_title}"
    for name, code in DEPARTMENT_NAMES.items():
        if name in text:
            return code
    return None

def infer_year(filename, title):
    match = re.search(r"(20\\d{2})\\s*[/_-]\\s*(20\\d{2})", f"{filename} {title}")
    if match:
        return f"{match.group(2)}-{match.group(1)}"
    match = re.search(r"(20\\d{2})", f"{filename} {title}")
    return match.group(1) if match else ""

def header_map(row):
    result = {}
    for index, cell in enumerate(row):
        key = norm(cell)
        for field, aliases in ALIASES.items():
            if key and key in {norm(x) for x in aliases} and field not in result:
                result[field] = index
    return result

def detect_header(rows):
    best = None
    for i, row in enumerate(rows[:8]):
        mapping = header_map(row)
        if "student_number" in mapping and "name" in mapping:
            score = len(mapping)
            if best is None or score > best[0]:
                best = (score, i, mapping)
    return (best[1], best[2]) if best else (None, {})

def parse_workbook(raw: bytes, filename: str):
    wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    output = []
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header_index, mapping = detect_header(rows)
        sheet_dept = infer_department(filename, ws.title)
        year = infer_year(filename, " ".join(str(x or "") for x in rows[0][:6]))
        service_header = None
        for hi, header in enumerate(rows[:8]):
            normalized = [norm(x) for x in header]
            service_col = next((i for i, x in enumerate(normalized) if "نوع الخدمة" in x), None)
            amount_col = next((i for i, x in enumerate(normalized) if ("سعر الخدمة" in x or "المبلغ بالارقام" in x or "المبلغ بالأرقام" in x)), None)
            if service_col is not None and amount_col is not None:
                service_header = (hi, service_col, amount_col,
                    next((i for i, x in enumerate(normalized) if "المبلغ بالحروف" in x), None),
                    next((i for i, x in enumerate(normalized) if "اسم البنك" in x), None))
                break
        if service_header is not None:
            hi, service_col, amount_col, words_col, bank_col = service_header
            for row_index in range(hi + 1, len(rows)):
                values = rows[row_index]
                if service_col >= len(values) or amount_col >= len(values):
                    continue
                service = json_value(values[service_col]) or ""
                amount = json_value(values[amount_col]) or ""
                if not service.strip() or not amount.strip():
                    continue
                words = json_value(values[words_col]) if words_col is not None and words_col < len(values) else ""
                bank = json_value(values[bank_col]) if bank_col is not None and bank_col < len(values) else ""
                output.append({"sheet_name": ws.title, "row_number": row_index + 1,
                    "record_kind": "fee_catalog", "student_number": "", "student_name": "",
                    "parsed": {"service_name": service.strip(), "amount_text": amount.strip(),
                        "amount_words": words or "", "bank_name": bank or "",
                        "currency": "USD" if "$" in amount else "unspecified",
                        "academic_year": year}, "raw": [json_value(v) for v in values],
                    "warnings": ["السعر مستورد كنص من ملف المصدر؛ يلزم اعتماد العملة والقيمة قبل استخدامه في التحصيل."]})
        if header_index is not None:
            for row_index in range(header_index + 1, len(rows)):
                values = rows[row_index]
                if not any(v is not None and str(v).strip() for v in values):
                    continue
                def get(field):
                    idx = mapping.get(field)
                    return values[idx] if idx is not None and idx < len(values) else None
                number = json_value(get("student_number")) or ""
                name = json_value(get("name")) or ""
                # Ignore non-student rows and repeated header fragments.
                if not number or not name or norm(number) in {"كود الطالب", "م"}:
                    continue
                dept = sheet_dept or infer_department(filename, str(get("department") or ""))
                raw_values = [json_value(v) for v in values]
                parsed = {
                    "university_number": number, "full_name": name,
                    "department_code": dept, "academic_year": year,
                    "nationality": json_value(get("nationality")) or "",
                    "gender": json_value(get("gender")) or "",
                    "birth_date": json_value(get("birth_date")),
                    "birth_place": json_value(get("birth_place")) or "",
                    "secondary_qualification": json_value(get("secondary")) or "",
                    "source_status": json_value(get("status")) or "",
                    "phone": json_value(get("phone")) or "",
                    "level": json_value(get("level")) or ws.title,
                    "sheet_title": ws.title,
                }
                warnings = []
                if not dept:
                    warnings.append("تعذر تحديد القسم من اسم الملف أو الورقة أو عمود القسم")
                output.append({
                    "sheet_name": ws.title, "row_number": row_index + 1,
                    "record_kind": "student", "student_number": number,
                    "student_name": name, "parsed": parsed, "raw": raw_values,
                    "warnings": warnings,
                })
        else:
            # Preserve non-tabular templates and fee catalogs as source rows without treating them as student accounts.
            for row_index, values in enumerate(rows, start=1):
                if not any(v is not None and str(v).strip() for v in values):
                    continue
                raw_values = [json_value(v) for v in values]
                text_line = " | ".join(str(v) for v in values if v is not None)
                kind = "fee_catalog" if any(k in text_line for k in ("سعر الخدمة", "المبلغ بالارقام", "المبلغ بالأرقام")) else "source_template"
                output.append({
                    "sheet_name": ws.title, "row_number": row_index,
                    "record_kind": kind, "student_number": "", "student_name": "",
                    "parsed": {"department_code": sheet_dept, "academic_year": year, "sheet_title": ws.title},
                    "raw": raw_values, "warnings": ["لم يتم التعرف على رؤوس أعمدة الطلاب؛ تم حفظ الصف كمصدر للمراجعة فقط"],
                })
    wb.close()
    return output
