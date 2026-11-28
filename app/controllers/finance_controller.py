from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas.finance import ChargeCreate,PaymentCreate
from ..services import finance_service as service
from .dependencies import current_user,require_registrar
router=APIRouter()
def run(fn,*args,**kwargs):
 try:return fn(*args,**kwargs)
 except service.FinanceError as e:raise HTTPException(status_code=e.status_code,detail=e.detail) from e
@router.get("/api/finance/summary")
def summary(academic_year:str|None=Query(None,max_length=20),db:Session=Depends(get_db),user:User=Depends(current_user)):return run(service.summary,db,user,academic_year)
@router.get("/api/finance/charges")
def charges(student_id:int|None=None,academic_year:str|None=None,db:Session=Depends(get_db),user:User=Depends(current_user)):return run(service.list_charges,db,user,student_id,academic_year)
@router.post("/api/finance/charges",status_code=201)
def add_charge(data:ChargeCreate,db:Session=Depends(get_db),user:User=Depends(require_registrar)):return run(service.create_charge,db,data,user)
@router.get("/api/finance/payments")
def payments(student_id:int|None=None,db:Session=Depends(get_db),user:User=Depends(current_user)):return run(service.list_payments,db,user,student_id)
@router.post("/api/finance/payments",status_code=201)
def add_payment(data:PaymentCreate,db:Session=Depends(get_db),user:User=Depends(require_registrar)):return run(service.create_payment,db,data,user)
@router.get("/api/finance/receipts/{receipt_number}")
def get_receipt(receipt_number:str,db:Session=Depends(get_db),user:User=Depends(current_user)):return run(service.receipt,db,receipt_number,user)
