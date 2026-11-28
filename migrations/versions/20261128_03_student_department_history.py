"""Track the student's formal distribution from the shared preparatory year."""
from alembic import op
import sqlalchemy as sa
revision = "20261128_03"
down_revision = "20261128_02"
branch_labels = None
depends_on = None
def upgrade():
    op.create_table("student_department_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id"), nullable=False),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("academic_year", sa.String(20), nullable=False, server_default=""),
        sa.Column("assignment_type", sa.String(30), nullable=False, server_default="initial_distribution"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(), nullable=False))
    op.create_index("ix_student_department_history_student_id", "student_department_history", ["student_id"])
    op.create_index("ix_student_department_history_department_id", "student_department_history", ["department_id"])
def downgrade():
    op.drop_index("ix_student_department_history_department_id", table_name="student_department_history")
    op.drop_index("ix_student_department_history_student_id", table_name="student_department_history")
    op.drop_table("student_department_history")
