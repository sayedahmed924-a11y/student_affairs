from datetime import datetime
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from ..models import FeeCharge,FeePayment
from ..repositories.finance_repository import repository
from .audit_writer import audit
class FinanceError(Exception):
 def __init__(self,status_code,detail):self.status_code,self.detail=status_code,detail;super().__init__(detail)
def money(x):return Decimal(str(x)).quantize(Decimal("0.01"))
def scope(user,student):
 if user.role=="registrar" and (not user.department_id or student.department_id!=user.department_id):raise FinanceError(403,"لا يمكنك التعامل المالي إلا مع طلاب قسمك")
def charge_dict(db,c,s,d):
 paid=money(repository.paid(db,c.id));amount=money(c.amount);remaining=amount-paid
 return {"id":c.id,"student_id":s.id,"university_number":s.university_number,"full_name":s.full_name,"department_id":s.department_id,"department_name":d or "—","fee_code":c.fee_code,"description":c.description,"academic_year":c.academic_year,"amount":amount,"paid":paid,"remaining":remaining,"status":"paid" if remaining==0 else ("partial" if paid else "unpaid"),"due_date":c.due_date,"created_at":c.created_at}
def create_charge(db,data,user):
 s=repository.student(db,data.student_id)
 if not s:raise FinanceError(404,"الطالب غير موجود")
 scope(user,s)
 if s.student_status in ("withdrawn","dismissed"):raise FinanceError(422,"لا يمكن إنشاء رسوم لطالب منسحب أو مفصول")
 c=FeeCharge(student_id=s.id,fee_code=data.fee_code.strip(),description=data.description.strip(),academic_year=data.academic_year.strip(),amount=money(data.amount),due_date=data.due_date,created_by=user.id)
 try:
  db.add(c);db.flush();audit(db,user,"create","fee_charge",c.id,new_value={"student_id":s.id,"amount":str(c.amount),"fee_code":c.fee_code});db.commit();db.refresh(c)
 except IntegrityError:db.rollback();raise FinanceError(409,"هذه الرسوم مسجلة بالفعل لهذا الطالب والعام الدراسي")
 return charge_dict(db,c,s,None)
def list_charges(db,user,student_id=None,academic_year=None):
 dep=user.department_id if user.role=="registrar" else None
 if student_id:
  s=repository.student(db,student_id)
  if not s:raise FinanceError(404,"الطالب غير موجود")
  scope(user,s)
 return [charge_dict(db,c,s,d) for c,s,d in repository.charges(db,dep,student_id,academic_year)]
def create_payment(db,data,user):
 c=repository.charge(db,data.charge_id)
 if not c:raise FinanceError(404,"المطالبة المالية غير موجودة")
 s=repository.student(db,c.student_id);scope(user,s);amount=money(data.amount);remaining=money(c.amount)-money(repository.paid(db,c.id))
 if amount>remaining:raise FinanceError(409,"قيمة التحصيل أكبر من المبلغ المتبقي")
 receipt=f"R{datetime.utcnow():%y%m%d%H%M%S%f}"
 p=FeePayment(charge_id=c.id,receipt_number=receipt,amount=amount,method=data.method,reference=data.reference,notes=data.notes,received_by=user.id)
 try:
  db.add(p);db.flush();audit(db,user,"collect","fee_payment",p.id,new_value={"receipt_number":receipt,"amount":str(amount)});db.commit();db.refresh(p)
 except IntegrityError:db.rollback();raise FinanceError(409,"تعذر تسجيل التحصيل؛ حاول مرة أخرى")
 return {"id":p.id,"receipt_number":receipt,"amount":amount,"student_id":s.id,"full_name":s.full_name,"university_number":s.university_number,"received_at":p.received_at}
def list_payments(db,user,student_id=None):
 dep=user.department_id if user.role=="registrar" else None
 if student_id:
  s=repository.student(db,student_id)
  if not s:raise FinanceError(404,"الطالب غير موجود")
  scope(user,s)
 return [{"id":p.id,"receipt_number":p.receipt_number,"charge_id":c.id,"student_id":s.id,"university_number":s.university_number,"full_name":s.full_name,"department_name":d or "—","description":c.description,"amount":money(p.amount),"method":p.method,"reference":p.reference,"received_at":p.received_at} for p,c,s,d in repository.payments(db,dep,student_id)]
def receipt(db,number,user):
 p=db.scalar(select(FeePayment).where(FeePayment.receipt_number==number))
 if not p:raise FinanceError(404,"الإيصال غير موجود")
 c=repository.charge(db,p.charge_id);s=repository.student(db,c.student_id);scope(user,s);paid=money(repository.paid(db,c.id));total=money(c.amount)
 return {"receipt_number":p.receipt_number,"amount":money(p.amount),"method":p.method,"reference":p.reference,"received_at":p.received_at,"student_id":s.id,"university_number":s.university_number,"full_name":s.full_name,"description":c.description,"academic_year":c.academic_year,"charge_amount":total,"paid_total":paid,"remaining":total-paid}
def summary(db,user,academic_year=None):
 dep=user.department_id if user.role=="registrar" else None
 return {k:money(v) for k,v in repository.totals(db,dep,academic_year).items()}
