"""
Finance Agent - upgraded version.

Purpose
-------
A read-only-by-design finance/ledger agent for the AI development team.

The agent records manual income/expense transactions in ctx.db and provides
basic financial summaries. It deliberately does NOT connect to payment rails,
move money, approve payments, or expose banking credentials.

Expected database API
---------------------
ctx.db.add_txn(description, amount, category)
ctx.db.txns(limit)

Transaction convention
-----------------------
amount > 0  : income
amount < 0  : expense
amount == 0 : zero-value entry (allowed, but reported separately)

This module is designed to work with the existing BaseAgent interface.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from core.agent import BaseAgent


class FinanceAgent(BaseAgent):
    name = "finance"
    description = (
        "Finance and ledger agent; records transactions and produces "
        "read-only summaries. No payment rails."
    )

    DEFAULT_LIMIT = 50
    MAX_DESCRIPTION_LENGTH = 200
    MAX_CATEGORY_LENGTH = 80

    @staticmethod
    def _clean_text(value: Any, default: str) -> str:
        text = str(value or "").strip()
        return text or default

    @classmethod
    def _validate_amount(cls, amount: Any) -> float:
        try:
            value = float(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError("amount must be a valid number") from exc

        if value != value:  # NaN
            raise ValueError("amount cannot be NaN")
        if value in (float("inf"), float("-inf")):
            raise ValueError("amount must be finite")
        return value

    @classmethod
    def _normalize_txn(cls, description: Any, amount: Any, category: Any) -> tuple[str, float, str]:
        desc = cls._clean_text(description, "Unspecified transaction")[:cls.MAX_DESCRIPTION_LENGTH]
        cat = cls._clean_text(category, "general")[:cls.MAX_CATEGORY_LENGTH]
        value = cls._validate_amount(amount)
        return desc, value, cat

    @staticmethod
    def _money(value: float) -> str:
        return f"{value:,.2f}"

    @staticmethod
    def _kind(amount: float) -> str:
        if amount > 0:
            return "income"
        if amount < 0:
            return "expense"
        return "zero"

    async def add(
        self,
        description: str,
        amount: float,
        category: str = "general",
    ):
        """
        Add one manual ledger entry.

        Amounts are signed:
          positive = income
          negative = expense
          zero     = zero-value transaction

        This method writes only to the configured application database.
        It never sends money or calls an external payment service.
        """
        desc, value, cat = self._normalize_txn(description, amount, category)

        self.ctx.db.add_txn(desc, value, cat)
        self.remember("manual_txn", f"{desc}: {value:,.2f} [{cat}]")

        kind = self._kind(value)
        await self.say(f"logged {kind}: {desc}: {self._money(value)} [{cat}]")

        return {
            "ok": True,
            "description": desc,
            "amount": value,
            "category": cat,
            "type": kind,
        }

    def _get_rows(self, limit: int | None = None):
        """Read transactions without modifying the database."""
        requested = self.DEFAULT_LIMIT if limit is None else int(limit)
        requested = max(1, min(requested, 500))
        return self.ctx.db.txns(requested)

    @staticmethod
    def _summary(rows):
        income = sum(float(r["amount"]) for r in rows if float(r["amount"]) > 0)
        expenses = -sum(float(r["amount"]) for r in rows if float(r["amount"]) < 0)
        net = income - expenses
        return income, expenses, net

    async def ledger(self, limit: int = DEFAULT_LIMIT):
        """Display a category summary and the most recent transactions."""
        rows = self._get_rows(limit)

        if not rows:
            await self.say("ledger is empty.")
            return {"ok": True, "count": 0, "rows": []}

        by_cat = defaultdict(float)
        for row in rows:
            by_cat[str(row.get("category", "general"))] += float(row["amount"])

        totals = "\n".join(
            f"  {cat:<20} {self._money(amount):>12}"
            for cat, amount in sorted(by_cat.items())
        )

        recent_rows = rows[:10]
        recent = "\n".join(
            f"  {str(r.get('description', ''))[:28]:<28} "
            f"{self._money(float(r['amount'])):>12}  "
            f"[{r.get('category', 'general')}]"
            for r in recent_rows
        )

        income, expenses, net = self._summary(rows)
        report = (
            f"LEDGER (last {len(rows)} entries)\n"
            f"  Income:   {self._money(income):>12}\n"
            f"  Expenses: {self._money(expenses):>12}\n"
            f"  Net:      {self._money(net):>12}\n\n"
            f"BY CATEGORY\n{totals}\n\n"
            f"RECENT TRANSACTIONS\n{recent}"
        )

        await self.say(report)
        return {
            "ok": True,
            "count": len(rows),
            "income": income,
            "expenses": expenses,
            "net": net,
            "by_category": dict(by_cat),
            "rows": rows,
        }

    async def summary(self, limit: int = DEFAULT_LIMIT):
        """Produce a compact financial summary without changing the ledger."""
        rows = self._get_rows(limit)

        if not rows:
            await self.say("No transactions available for summary.")
            return {"ok": True, "count": 0, "income": 0.0, "expenses": 0.0, "net": 0.0}

        income, expenses, net = self._summary(rows)
        category_totals = defaultdict(float)

        for row in rows:
            category_totals[str(row.get("category", "general"))] += float(row["amount"])

        largest_expense = min(rows, key=lambda r: float(r["amount"]))
        largest_income = max(rows, key=lambda r: float(r["amount"]))

        report = (
            "FINANCE SUMMARY\n"
            f"Transactions: {len(rows)}\n"
            f"Income:       {self._money(income)}\n"
            f"Expenses:     {self._money(expenses)}\n"
            f"Net:          {self._money(net)}\n"
            f"Largest income:  {largest_income.get('description', '')} "
            f"({self._money(float(largest_income['amount']))})\n"
            f"Largest expense: {largest_expense.get('description', '')} "
            f"({self._money(float(largest_expense['amount']))})"
        )

        await self.say(report)
        return {
            "ok": True,
            "count": len(rows),
            "income": income,
            "expenses": expenses,
            "net": net,
            "by_category": dict(category_totals),
            "largest_income": largest_income,
            "largest_expense": largest_expense,
        }

    async def category_report(self, category: str, limit: int = DEFAULT_LIMIT):
        """Show transactions belonging to one category."""
        wanted = self._clean_text(category, "general").lower()
        rows = [
            r for r in self._get_rows(limit)
            if str(r.get("category", "general")).lower() == wanted
        ]

        if not rows:
            await self.say(f"No transactions found in category: {wanted}")
            return {"ok": True, "count": 0, "category": wanted}

        total = sum(float(r["amount"]) for r in rows)
        lines = "\n".join(
            f"  {str(r.get('description', ''))[:35]:<35} "
            f"{self._money(float(r['amount'])):>12}"
            for r in rows[:20]
        )

        await self.say(
            f"CATEGORY: {wanted}\n"
            f"Total: {self._money(total)}\n"
            f"Entries: {len(rows)}\n\n{lines}"
        )
        return {"ok": True, "count": len(rows), "category": wanted, "total": total, "rows": rows}

    async def health_check(self):
        """
        Check whether the finance database interface is available.

        This does not write anything to the database.
        """
        try:
            rows = self.ctx.db.txns(1)
            await self.say(f"finance database: OK ({len(rows)} recent row available)")
            return {"ok": True}
        except Exception as exc:
            await self.say(f"finance database: ERROR - {exc!r}")
            return {"ok": False, "error": repr(exc)}
