from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(160))
    role: Mapped[str] = mapped_column(String(40), default="staff")
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    department_group: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

class Student(Base):
    __tablename__ = "students"
    __table_args__ = (UniqueConstraint("university_number", name="uq_student_university_number"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    university_number: Mapped[str] = mapped_column(String(50), index=True)
    full_name: Mapped[str] = mapped_column(String(220), index=True)
    academic_stage: Mapped[str] = mapped_column(String(40), default="preparatory")
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    academic_year: Mapped[str] = mapped_column(String(20), default="")
    student_status: Mapped[str] = mapped_column(String(40), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AcademicEvent(Base):
    """Immutable, source-traceable event in a student's academic history."""
    __tablename__ = "academic_events"
    __table_args__ = (UniqueConstraint("student_id", "dedup_key", name="uq_student_academic_event_dedup"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    event_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    academic_year: Mapped[str] = mapped_column(String(20), default="")
    semester: Mapped[str] = mapped_column(String(40), default="")
    title: Mapped[str] = mapped_column(String(240), default="")
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    source_type: Mapped[str] = mapped_column(String(40), default="manual")
    source_reference: Mapped[str] = mapped_column(String(240), default="")
    source_file: Mapped[str] = mapped_column(String(240), default="")
    source_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_number: Mapped[str] = mapped_column(String(100), default="")
    decision_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approval_status: Mapped[str] = mapped_column(String(30), default="unverified")
    dedup_key: Mapped[str] = mapped_column(String(64), default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DocumentRequest(Base):
    """Workflow request; issued content is frozen in IssuedDocument."""
    __tablename__ = "document_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_type: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(240))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"), nullable=True, index=True)
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class DocumentApproval(Base):
    __tablename__ = "document_approvals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("document_requests.id"), index=True)
    action: Mapped[str] = mapped_column(String(30))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class DocumentSequence(Base):
    __tablename__ = "document_sequences"
    __table_args__ = (UniqueConstraint("document_type", "sequence_year", name="uq_document_sequence_scope"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_type: Mapped[str] = mapped_column(String(60))
    sequence_year: Mapped[int] = mapped_column(Integer)
    next_value: Mapped[int] = mapped_column(Integer, default=1)

class IssuedDocument(Base):
    __tablename__ = "issued_documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("document_requests.id"), unique=True, index=True)
    serial_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    document_type: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(240))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"), nullable=True)
    snapshot_json: Mapped[str] = mapped_column(Text)
    issued_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StudentProfile(Base):
    __tablename__ = "student_profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), unique=True, index=True)
    nationality: Mapped[str] = mapped_column(String(100), default="")
    national_id: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    email: Mapped[str] = mapped_column(String(180), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class StudentFinancialRecord(Base):
    __tablename__ = "student_financial_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    record_type: Mapped[str] = mapped_column(String(40), index=True)
    amount: Mapped[str] = mapped_column(String(40), default="0")
    academic_year: Mapped[str] = mapped_column(String(20), default="")
    reference_number: Mapped[str] = mapped_column(String(100), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    attachment_name: Mapped[str] = mapped_column(String(240), default="")
    status: Mapped[str] = mapped_column(String(30), default="recorded")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StudentArchive(Base):
    __tablename__ = "student_archives"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), unique=True, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str] = mapped_column(Text)
    archived_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


from sqlalchemy import LargeBinary

class StudentDocument(Base):
    __tablename__ = "student_documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    filename: Mapped[str] = mapped_column(String(240))
    content_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream")
    file_data: Mapped[bytes] = mapped_column(LargeBinary)
    description: Mapped[str] = mapped_column(Text, default="")
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ExcelImportBatch(Base):
    __tablename__ = "excel_import_batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_filename: Mapped[str] = mapped_column(String(240))
    source_kind: Mapped[str] = mapped_column(String(40), default="auto")
    department_code: Mapped[str] = mapped_column(String(30), default="")
    academic_year: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(30), default="preview")
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ExcelImportRow(Base):
    __tablename__ = "excel_import_rows"
    __table_args__ = (UniqueConstraint("batch_id", "sheet_name", "row_number", name="uq_excel_import_source_row"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("excel_import_batches.id"), index=True)
    sheet_name: Mapped[str] = mapped_column(String(160), default="")
    row_number: Mapped[int] = mapped_column(Integer)
    record_kind: Mapped[str] = mapped_column(String(40), default="source_template")
    student_number: Mapped[str] = mapped_column(String(50), default="", index=True)
    student_name: Mapped[str] = mapped_column(String(220), default="")
    parsed_json: Mapped[str] = mapped_column(Text, default="{}")
    raw_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(30), default="pending")
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"), nullable=True)


class FeeCatalogItem(Base):
    __tablename__ = "fee_catalog_items"
    __table_args__ = (UniqueConstraint("source_batch_id", "source_sheet", "source_row", name="uq_fee_catalog_source"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service_name: Mapped[str] = mapped_column(String(300))
    amount_text: Mapped[str] = mapped_column(String(80), default="")
    amount_words: Mapped[str] = mapped_column(Text, default="")
    currency: Mapped[str] = mapped_column(String(20), default="unspecified")
    bank_name: Mapped[str] = mapped_column(String(200), default="")
    source_batch_id: Mapped[int] = mapped_column(ForeignKey("excel_import_batches.id"), index=True)
    source_sheet: Mapped[str] = mapped_column(String(160), default="")
    source_row: Mapped[int] = mapped_column(Integer)
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
