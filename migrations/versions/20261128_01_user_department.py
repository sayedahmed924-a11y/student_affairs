"""Add department assignment to user accounts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261128_01"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    if "users" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "department_id" not in columns:
        op.add_column("users", sa.Column("department_id", sa.Integer(), nullable=True))
    inspector = inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes("users")}
    if "ix_users_department_id" not in indexes:
        op.create_index("ix_users_department_id", "users", ["department_id"], unique=False)
    foreign_keys = inspector.get_foreign_keys("users")
    if not any(fk.get("constrained_columns") == ["department_id"] for fk in foreign_keys):
        with op.batch_alter_table("users") as batch_op:
            batch_op.create_foreign_key("fk_users_department_id_departments", "departments", ["department_id"], ["id"])

def downgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    if "users" not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes("users")}
    if "ix_users_department_id" in indexes:
        op.drop_index("ix_users_department_id", table_name="users")
    for fk in inspect(bind).get_foreign_keys("users"):
        if fk.get("constrained_columns") == ["department_id"] and fk.get("name"):
            op.drop_constraint(fk["name"], "users", type_="foreignkey")
            break
    if "department_id" in {column["name"] for column in inspect(bind).get_columns("users")}:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_column("department_id")
