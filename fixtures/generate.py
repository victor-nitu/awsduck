"""Rebuild the synthetic US installment loan fixtures with uv run python fixtures/generate.py."""

from calendar import monthrange
from datetime import date
from decimal import Decimal
from pathlib import Path
from random import Random

import duckdb

ROOT = Path(__file__).parent
CUTOFF = date(2025, 12, 31)


def month_end(start, offset):
    year, month = divmod(start.year * 12 + start.month - 1 + offset, 12)
    return date(year, month + 1, monthrange(year, month + 1)[1])


def cents(value):
    return round(value, 2)


def generate():
    rng = Random(73192)
    loans, history = [], []
    for i in range(1, 1501):
        loan_id = f"SYN-{i:06d}"
        month = rng.randrange(47)
        start = date(2022 + month // 12, month % 12 + 1, rng.randint(1, 28))
        state = rng.choices("CA TX FL NY IL PA OH GA NC AZ".split(),
                            [18, 15, 12, 10, 8, 8, 8, 7, 7, 7])[0]
        purpose = rng.choices(["debt_consolidation", "home_improvement", "medical", "other"],
                              [55, 20, 10, 15])[0]
        score = min(845, max(580, round(rng.gauss(705, 56))))
        income = min(250000, max(26000, round(rng.lognormvariate(11.15, .44), -2)))
        dti = round(rng.triangular(6, 48, 23), 2)
        term = rng.choice([24, 36, 36, 48, 60])
        amount = 500 * round(min(income * .32, rng.triangular(2000, 40000, 9500)) / 500)
        rate = round(max(6.5, 13 + (700 - score) * .069 + term * .04 + rng.uniform(-2, 2)), 2)
        monthly = rate / 1200
        payment = cents(amount * monthly / (1 - (1 + monthly) ** -term))
        loans.append((loan_id, start, state, purpose, score, income, dti, amount, term, rate, payment))

        balance, arrears = amount, 0
        risk = .009 + max(0, 720 - score) * .00032 + max(0, dti - 30) * .001
        for age in range(1, term + 4):
            report = month_end(start, age)
            if report > CUTOFF:
                break
            opening = balance
            due = min(age, term)
            paid_before = min(age - 1, term) - arrears
            # Apply cash to oldest unpaid installments first. No penalties.
            outstanding = due - paid_before
            draw = rng.random()
            if not arrears:
                installments = int(draw >= risk)
            elif draw < .36:
                installments = 0
            elif draw < .62:
                installments = 1
            else:
                installments = outstanding
            arrears = outstanding - installments
            interest = 0
            for n in range(1, installments + 1):
                charge = cents(balance * monthly)
                interest = cents(interest + charge)
                balance = 0 if paid_before + n == term else cents(balance - payment + charge)
            if balance and not arrears and rng.random() < .008:
                balance = 0
            principal = cents(opening - balance)
            missed_months = age - paid_before - installments if arrears else 0
            loss = balance if missed_months >= 4 else 0
            balance = cents(balance - loss)
            status = ("charged_off" if loss else "paid_off" if not balance else
                      "delinquent" if arrears else "current")
            history.append((loan_id, report, age, opening, cents(principal + interest),
                            principal, interest, loss, balance, missed_months * 30, status))
            if not balance:
                break
    return loans, history


def export(con, name, columns, rows):
    fields = []
    values = []
    for (field, kind), column in zip(columns.items(), zip(*rows), strict=True):
        if kind.startswith("DECIMAL"):
            column = [Decimal(str(x)) for x in column]
        fields.append(f"unnest(?::{kind}[]) AS {field}")
        values.append(list(column))
    con.execute("CREATE TEMP TABLE records AS SELECT " + ", ".join(fields), values)
    con.table("records").write_parquet(str(ROOT / f"{name}.parquet"), compression="snappy")
    con.execute("DROP TABLE records")
    print(name, len(rows))


if __name__ == "__main__":
    loans, history = generate()
    money = "DECIMAL(12,2)"
    with duckdb.connect() as con:
        export(con, "loan_origination", {
            "loan_id": "VARCHAR", "origination_date": "DATE", "state": "VARCHAR",
            "purpose": "VARCHAR", "credit_score": "INTEGER", "annual_income": money,
            "dti_pct": "DECIMAL(5,2)", "original_principal": money, "term_months": "INTEGER",
            "interest_rate_pct": "DECIMAL(5,2)", "monthly_payment": money,
        }, loans)
        export(con, "loan_performance", {
            "loan_id": "VARCHAR", "reporting_date": "DATE", "month_on_book": "INTEGER",
            "opening_balance": money, "payment_received": money, "principal_paid": money,
            "interest_paid": money, "charge_off_amount": money, "ending_balance": money,
            "days_past_due": "INTEGER", "status": "VARCHAR",
        }, history)
