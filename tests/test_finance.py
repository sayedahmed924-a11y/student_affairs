import pytest
from decimal import Decimal
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.models import User,Department,Student
from app.schemas.finance import ChargeCreate,PaymentCreate
from app.services.finance_service import create_charge,create_payment,list_charges,list_payments,receipt,summary,FinanceError
@pytest.fixture
def dbx():
 engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool);Base.metadata.create_all(engine);S=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False);db=S()
 a=Department(name="مدني",code="CIV",is_active=True);b=Department(name="حاسبات",code="CMP",is_active=True);db.add_all([a,b]);db.flush()
 admin=User(username="fa",password_hash="x",display_name="Admin",role="super_admin");ra=User(username="fr",password_hash="x",display_name="Registrar",role="registrar",department_id=a.id);rb=User(username="fb",password_hash="x",display_name="Other",role="registrar",department_id=b.id);db.add_all([admin,ra,rb]);db.flush()
 sa=Student(university_number="C-100",full_name="طالب مدني",academic_stage="department",department_id=a.id,student_status="active");sb=Student(university_number="M-100",full_name="طالب حاسبات",academic_stage="department",department_id=b.id,student_status="active");db.add_all([sa,sb]);db.commit();yield db,admin,ra,rb,sa,sb;db.close();Base.metadata.drop_all(engine);engine.dispose()
def test_partial_payments_and_receipt(dbx):
 db,admin,ra,rb,s,_=dbx;c=create_charge(db,ChargeCreate(student_id=s.id,fee_code="TUITION",description="مصروفات دراسية",academic_year="2026-2027",amount=Decimal("1000")),ra)
 p=create_payment(db,PaymentCreate(charge_id=c["id"],amount=Decimal("400")),ra);create_payment(db,PaymentCreate(charge_id=c["id"],amount=Decimal("600"),method="instapay"),ra)
 assert list_charges(db,ra)[0]["status"]=="paid";assert list_charges(db,ra)[0]["remaining"]==Decimal("0.00");assert receipt(db,p["receipt_number"],ra)["remaining"]==Decimal("0.00");assert len(list_payments(db,ra))==2
def test_overpayment_and_duplicate_fee_rejected(dbx):
 db,admin,ra,rb,s,_=dbx;c=create_charge(db,ChargeCreate(student_id=s.id,fee_code="BOOK",description="رسوم كتب",academic_year="2026-2027",amount=Decimal("100")),ra)
 with pytest.raises(FinanceError):create_payment(db,PaymentCreate(charge_id=c["id"],amount=Decimal("101")),ra)
 with pytest.raises(FinanceError):create_charge(db,ChargeCreate(student_id=s.id,fee_code="BOOK",description="رسوم كتب",academic_year="2026-2027",amount=Decimal("100")),ra)
def test_department_isolation_and_totals(dbx):
 db,admin,ra,rb,s,other=dbx;c=create_charge(db,ChargeCreate(student_id=s.id,fee_code="LAB",description="رسوم معمل",academic_year="2026-2027",amount=Decimal("250")),ra)
 with pytest.raises(FinanceError):create_charge(db,ChargeCreate(student_id=other.id,fee_code="LAB",description="رسوم",academic_year="2026-2027",amount=Decimal("250")),ra)
 with pytest.raises(FinanceError):create_payment(db,PaymentCreate(charge_id=c["id"],amount=Decimal("50")),rb)
 create_payment(db,PaymentCreate(charge_id=c["id"],amount=Decimal("50")),ra)
 assert summary(db,ra)["remaining"]==Decimal("200.00");assert summary(db,admin)["charged"]==Decimal("250.00")
