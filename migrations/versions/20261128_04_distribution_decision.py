"""Persist formal distribution decision metadata without creating a new student file."""
from alembic import op
import sqlalchemy as sa

revision = "20261128_04"
down_revision = "20261128_03"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("student_department_history", sa.Column("decision_number", sa.String(80), nullable=True))
    op.add_column("student_department_history", sa.Column("decision_date", sa.Date(), nullable=True))
    op.add_column("student_department_history", sa.Column("decision_text", sa.Text(), nullable=True))

def downgrade():
    op.drop_column("student_department_history", "decision_text")
    op.drop_column("student_department_history", "decision_date")
    op.drop_column("student_department_history", "decision_number")
