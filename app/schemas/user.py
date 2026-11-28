"""User administration request schemas."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator

class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)
    role: Literal["super_admin", "registrar", "viewer"] = "viewer"
    department_id: int | None = None

    @model_validator(mode="after")
    def validate_department_assignment(self):
        if self.role == "registrar" and self.department_id is None:
            raise ValueError("يجب ربط موظف شؤون الطلاب بقسم")
        if self.role != "registrar" and self.department_id is not None:
            raise ValueError("ربط القسم متاح لموظف شؤون الطلاب فقط")
        return self

class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    password: str | None = Field(default=None, min_length=10, max_length=128)
    role: Literal["super_admin", "registrar", "viewer"] | None = None
    department_id: int | None = None
    is_active: bool | None = None
