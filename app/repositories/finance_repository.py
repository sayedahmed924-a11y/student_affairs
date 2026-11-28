from sqlalchemy import select,func
from ..models import FeeCharge,FeePayment,Student,Department
class FinanceRepository:
 def student(self,db,id): return db.get(Student,id)
 def charge(self,db,id): return db.get(FeeCharge,id)
 def paid(self,db,id): return db.scalar(select(func.coalesce(func.sum(FeePayment.amount),0)).where(FeePayment.charge_id==id)) or 0
 def charges(self,db,department_id=None,student_id=None,academic_year=None):
  q=select(FeeCharge,Student,Department.name).join(Student,Student.id==FeeCharge.student_id).outerjoin(Department,Department.id==Student.department_id)
  if department_id is not None:q=q.where(Student.department_id==department_id)
  if student_id is not None:q=q.where(Student.id==student_id)
  if academic_year:q=q.where(FeeCharge.academic_year==academic_year)
  return db.execute(q.order_by(FeeCharge.id.desc()).limit(500)).all()
 def payments(self,db,department_id=None,student_id=None):
  q=select(FeePayment,FeeCharge,Student,Department.name).join(FeeCharge,FeeCharge.id==FeePayment.charge_id).join(Student,Student.id==FeeCharge.student_id).outerjoin(Department,Department.id==Student.department_id)
  if department_id is not None:q=q.where(Student.department_id==department_id)
  if student_id is not None:q=q.where(Student.id==student_id)
  return db.execute(q.order_by(FeePayment.id.desc()).limit(500)).all()
 def totals(self,db,department_id=None,academic_year=None):
  a=select(func.coalesce(func.sum(FeeCharge.amount),0)).join(Student,Student.id==FeeCharge.student_id)
  b=select(func.coalesce(func.sum(FeePayment.amount),0)).join(FeeCharge,FeeCharge.id==FeePayment.charge_id).join(Student,Student.id==FeeCharge.student_id)
  if department_id is not None:a=a.where(Student.department_id==department_id);b=b.where(Student.department_id==department_id)
  if academic_year:a=a.where(FeeCharge.academic_year==academic_year);b=b.where(FeeCharge.academic_year==academic_year)
  charged=db.scalar(a) or 0;paid=db.scalar(b) or 0
  return {"charged":charged,"paid":paid,"remaining":charged-paid}
repository=FinanceRepository()
