from alembic import op
import sqlalchemy as sa
revision="20261128_02"
down_revision="20261128_01"
branch_labels=None
depends_on=None
def upgrade():
 op.create_table("fee_charges",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("student_id",sa.Integer(),sa.ForeignKey("students.id"),nullable=False),sa.Column("fee_code",sa.String(40),nullable=False),sa.Column("description",sa.String(180),nullable=False),sa.Column("academic_year",sa.String(20),nullable=False),sa.Column("amount",sa.Numeric(12,2),nullable=False),sa.Column("due_date",sa.Date(),nullable=True),sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("created_at",sa.DateTime(),nullable=False),sa.UniqueConstraint("student_id","academic_year","fee_code",name="uq_student_year_fee"))
 op.create_index("ix_fee_charges_student_id","fee_charges",["student_id"]);op.create_index("ix_fee_charges_academic_year","fee_charges",["academic_year"])
 op.create_table("fee_payments",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("charge_id",sa.Integer(),sa.ForeignKey("fee_charges.id"),nullable=False),sa.Column("receipt_number",sa.String(40),nullable=False),sa.Column("amount",sa.Numeric(12,2),nullable=False),sa.Column("method",sa.String(20),nullable=False),sa.Column("reference",sa.String(100),nullable=True),sa.Column("notes",sa.Text(),nullable=True),sa.Column("received_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("received_at",sa.DateTime(),nullable=False),sa.UniqueConstraint("receipt_number",name="uq_fee_payments_receipt_number"))
 op.create_index("ix_fee_payments_charge_id","fee_payments",["charge_id"]);op.create_index("ix_fee_payments_receipt_number","fee_payments",["receipt_number"])
def downgrade():
 op.drop_index("ix_fee_payments_receipt_number",table_name="fee_payments");op.drop_index("ix_fee_payments_charge_id",table_name="fee_payments");op.drop_table("fee_payments");op.drop_index("ix_fee_charges_academic_year",table_name="fee_charges");op.drop_index("ix_fee_charges_student_id",table_name="fee_charges");op.drop_table("fee_charges")
