import unittest
from pathlib import Path

import duckdb


class LoanFixtures(unittest.TestCase):
    def test_portfolio(self):
        root = Path(__file__).resolve().parents[1] / "fixtures"
        with duckdb.connect() as db:
            db.read_parquet(str(root / "loan_origination.parquet")).create_view("loans")
            db.read_parquet(str(root / "loan_performance.parquet")).create_view("history")
            self.assertEqual(db.sql("""
                SELECT count(*), count(DISTINCT loan_id) FROM loans
            """).fetchall()[0], (1500, 1500))
            self.assertEqual(db.sql("""
                SELECT count(*) FROM loans FULL JOIN history USING (loan_id)
                WHERE origination_date IS NULL OR reporting_date IS NULL
            """).fetchall()[0][0], 0)
            self.assertEqual(db.sql("""
                WITH timeline AS (
                    SELECT *, row_number() OVER w AS age,
                           lag(ending_balance, 1, original_principal) OVER w AS expected
                    FROM history JOIN loans USING (loan_id)
                    WINDOW w AS (PARTITION BY loan_id ORDER BY reporting_date)
                )
                SELECT count(*) FROM timeline
                WHERE month_on_book <> age
                   OR reporting_date <> last_day(origination_date + age * INTERVAL '1 month')
                   OR opening_balance <> expected OR opening_balance <= 0
                   OR payment_received <> principal_paid + interest_paid
                   OR opening_balance <> principal_paid + charge_off_amount + ending_balance
                   OR least(principal_paid, interest_paid, charge_off_amount, ending_balance) < 0
                   OR (ending_balance = 0) <> (status IN ('charged_off', 'paid_off'))
                   OR reporting_date > DATE '2025-12-31'
            """).fetchall()[0][0], 0)
            latest = db.sql("""
                SELECT status, reporting_date, ending_balance FROM history
                QUALIFY row_number() OVER (PARTITION BY loan_id ORDER BY reporting_date DESC) = 1
            """)
            self.assertEqual(set(latest.project("status").distinct().fetchall()),
                             {("current",), ("delinquent",), ("charged_off",), ("paid_off",)})
            self.assertEqual(latest.filter(
                "ending_balance > 0 AND reporting_date < DATE '2025-12-31'"
            ).count("*").fetchall()[0][0], 0)
