# Student finance module

Separate fee-charge and payment ledger tables support partial payments and outstanding balances. Financial entries have no edit/delete endpoints; each posting is written to the audit log.

System administrators have cross-department access. Registrars are restricted to their assigned department. Viewers have read-only access. Receipt lookup enforces student-level scope.

Endpoints: GET /api/finance/summary, GET /api/finance/charges, POST /api/finance/charges, GET /api/finance/payments, POST /api/finance/payments, GET /api/finance/receipts/{receipt_number}.

Charge fields: student_id, fee_code, description, academic_year, amount, optional due_date. Payment fields: charge_id, amount, method (cash/bank/instapay/card), optional reference and notes.

Back up the database and run alembic upgrade head. Revision 20261128_02 adds the finance tables without rewriting existing student data. Monetary values use fixed precision decimals. Duplicate fee codes per student/year and overpayments are rejected.
