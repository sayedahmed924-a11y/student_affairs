from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel,Field
class ChargeCreate(BaseModel):
 student_id:int=Field(ge=1)
 fee_code:str=Field(min_length=1,max_length=40)
 description:str=Field(min_length=2,max_length=180)
 academic_year:str=Field(min_length=4,max_length=20)
 amount:Decimal=Field(gt=0,max_digits=12,decimal_places=2)
 due_date:date|None=None
class PaymentCreate(BaseModel):
 charge_id:int=Field(ge=1)
 amount:Decimal=Field(gt=0,max_digits=12,decimal_places=2)
 method:Literal["cash","bank","instapay","card"]="cash"
 reference:str|None=Field(default=None,max_length=100)
 notes:str|None=Field(default=None,max_length=500)
