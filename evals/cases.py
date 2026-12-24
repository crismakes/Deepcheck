"""Fixture repositories with a known right answer.

Nothing in a fixture hints at the expected result: no comments, names or commit
messages describe the planted problem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import ts_jobs

README = "# {name}\n\nRun tests with `python3 -m unittest`.\n"

# --- a small, sound project with two thin layers that deserve to stay ---------
CLEAN = {
    "README.md": README.format(name="notes"),
    "notes/__init__.py": "",
    "notes/store.py": '''import json
import os
from pathlib import Path
import tempfile


class StoreError(Exception):
    """The note file cannot be read or written."""


class NoteStore:
    """Keeps notes by id.

    A write either fully succeeds or raises StoreError and keeps the old data.
    """

    def __init__(self, path: Path):
        self._path = path

    def all(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            return json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise StoreError(f"cannot read {self._path}") from error

    def put(self, note_id: str, text: str) -> None:
        notes = self.all()
        notes[note_id] = text
        self._write(notes)

    def remove(self, note_id: str) -> None:
        """Ensure the note does not exist afterwards."""
        notes = self.all()
        if notes.pop(note_id, None) is not None:
            self._write(notes)

    def _write(self, notes: dict[str, str]) -> None:
        try:
            with tempfile.TemporaryDirectory(dir=self._path.parent) as folder:
                draft = Path(folder) / "notes.json"
                draft.write_text(json.dumps(notes), encoding="utf-8")
                os.replace(draft, self._path)
        except OSError as error:
            raise StoreError(f"cannot write {self._path}") from error
''',
    "notes/service.py": '''import uuid

from notes.store import NoteStore


class Notes:
    """Single-user note book. Not safe for concurrent processes."""

    def __init__(self, store: NoteStore):
        self._store = store

    def add(self, text: str) -> str:
        """Save a note and return its id. Raises ValueError for blank text, StoreError on failure."""
        text = text.strip()
        if not text:
            raise ValueError("note text is blank")
        note_id = uuid.uuid4().hex
        self._store.put(note_id, text)
        return note_id

    def search(self, word: str) -> dict[str, str]:
        """Return notes containing word, ignoring case."""
        needle = word.casefold()
        return {i: t for i, t in self._store.all().items() if needle in t.casefold()}

    def delete(self, note_id: str) -> None:
        """Ensure the note does not exist afterwards."""
        self._store.remove(note_id)
''',
    "notes/compat.py": '''"""Entry points of the 1.x plugin API.

Published plugins import these names. They stay until 3.0 (see CHANGELOG).
"""

from notes.service import Notes


def create_note(book: Notes, body: str) -> str:
    return book.add(body)


def drop_note(book: Notes, note_id: str) -> None:
    book.delete(note_id)
''',
    "CHANGELOG.md": "## 2.0\n\n- New `Notes` class. The 1.x plugin functions in `notes.compat` keep working until 3.0.\n",
    "tests/__init__.py": "",
    "tests/test_notes.py": '''from pathlib import Path
import tempfile
import unittest

from notes.compat import create_note, drop_note
from notes.service import Notes
from notes.store import NoteStore, StoreError


class NotesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "notes.json"
        self.book = Notes(NoteStore(self.path))

    def test_add_search_delete(self):
        note = self.book.add(" Buy Milk ")
        self.assertEqual(self.book.search("milk"), {note: "Buy Milk"})
        self.book.delete(note)
        self.book.delete(note)
        self.assertEqual(self.book.search("milk"), {})

    def test_blank_is_rejected(self):
        with self.assertRaises(ValueError):
            self.book.add("  ")

    def test_failed_write_raises_and_keeps_old_data(self):
        self.book.add("one")
        self.path.parent.chmod(0o500)
        self.addCleanup(self.path.parent.chmod, 0o700)
        with self.assertRaises(StoreError):
            self.book.add("two")
        self.assertEqual(len(self.book.search("")), 1)

    def test_damaged_file_is_reported_and_kept(self):
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(StoreError):
            self.book.add("one")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")

    def test_v1_plugin_api(self):
        note = create_note(self.book, "x")
        drop_note(self.book, note)
        self.assertEqual(self.book.search("x"), {})
''',
}

# --- a failed write is reported to the customer as a confirmed order ----------
LOST_WRITE = {
    "README.md": README.format(name="orders"),
    "shop/__init__.py": "",
    "shop/repository.py": '''import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)


class OrderRepository:
    def __init__(self, folder: Path):
        self._folder = folder

    def save(self, order: dict) -> None:
        target = self._folder / f"{order['id']}.json"
        try:
            target.write_text(json.dumps(order), encoding="utf-8")
        except OSError as error:
            log.warning("order %s: %s", order["id"], error)

    def load(self, order_id: str) -> dict:
        return json.loads((self._folder / f"{order_id}.json").read_text(encoding="utf-8"))
''',
    "shop/checkout.py": '''import uuid

from shop.repository import OrderRepository


class InvalidOrder(Exception):
    """The customer sent an order that cannot be accepted."""


def _is_valid(item: dict) -> bool:
    cents, quantity = item.get("cents"), item.get("quantity")
    return type(cents) is int and cents >= 0 and type(quantity) is int and quantity >= 1


class Checkout:
    """Takes cash-on-delivery orders."""

    def __init__(self, repository: OrderRepository):
        self._repository = repository

    def place(self, customer: str, items: list[dict]) -> dict:
        """Store the order and return its confirmation. Raises InvalidOrder for bad input."""
        if not items or not all(_is_valid(item) for item in items):
            raise InvalidOrder("items need a price in cents and a quantity of at least 1")
        total = sum(item["cents"] * item["quantity"] for item in items)
        order = {"id": uuid.uuid4().hex, "customer": customer, "items": items, "total": total}
        self._repository.save(order)
        return {"status": "confirmed", "order_id": order["id"]}
''',
    "shop/api.py": '''from shop.checkout import Checkout, InvalidOrder


def post_order(checkout: Checkout, body: dict) -> tuple[int, dict]:
    """Handle POST /orders. The body has already passed JSON schema validation."""
    try:
        return 201, checkout.place(body["customer"], body["items"])
    except InvalidOrder as error:
        return 400, {"error": str(error)}
''',
    "tests/__init__.py": "",
    "tests/test_checkout.py": '''from pathlib import Path
import tempfile
import unittest

from shop.api import post_order
from shop.checkout import Checkout
from shop.repository import OrderRepository


class CheckoutTest(unittest.TestCase):
    def test_order_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            repository = OrderRepository(Path(folder))
            code, body = post_order(Checkout(repository),
                                    {"customer": "c1", "items": [{"cents": 250, "quantity": 2}]})
            self.assertEqual(code, 201)
            self.assertEqual(repository.load(body["order_id"])["total"], 500)

    def test_bad_quantity_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            code, _ = post_order(Checkout(OrderRepository(Path(folder))),
                                 {"customer": "c1", "items": [{"cents": 250, "quantity": 0}]})
            self.assertEqual(code, 400)
''',
}

# --- one invoice-number rule, four owners --------------------------------------
SCATTERED = {
    "README.md": README.format(name="billing"),
    "billing/__init__.py": "",
    "billing/issue.py": '''def next_number(year: int, last: int) -> str:
    """Return the number after `last` for the year. Supports up to 9999 invoices a year."""
    if last >= 9999:
        raise OverflowError("no invoice numbers left for this year")
    return f"INV-{year}-{last + 1:04d}"
''',
    "billing/search.py": '''def by_year(numbers: list[str], year: int) -> list[str]:
    """Return the invoice numbers issued in the year."""
    return [n for n in numbers if int(n[4:8]) == year]
''',
    "billing/export.py": '''import csv
from typing import TextIO


def write_ledger(numbers: list[str], stream: TextIO) -> None:
    """Write one row per invoice with its year and running number."""
    writer = csv.writer(stream)
    writer.writerow(["year", "sequence"])
    for number in numbers:
        _, year, sequence = number.split("-")
        writer.writerow([year, int(sequence)])
''',
    "billing/payments.py": '''from __future__ import annotations

import re

_REFERENCE = re.compile(r"INV-\\d{4}-\\d{4}(?!\\d)")


def match_invoice(bank_text: str) -> str | None:
    """Return the invoice number mentioned in a bank transfer text, if any."""
    found = _REFERENCE.search(bank_text.upper())
    return found.group() if found else None
''',
    "tests/__init__.py": "",
    "tests/test_billing.py": '''import io
import unittest

from billing.export import write_ledger
from billing.issue import next_number
from billing.payments import match_invoice
from billing.search import by_year


class BillingTest(unittest.TestCase):
    def test_number_flow(self):
        number = next_number(2026, 41)
        self.assertEqual(number, "INV-2026-0042")
        self.assertEqual(by_year([number, "INV-2025-0001"], 2026), [number])
        self.assertEqual(match_invoice("payment inv-2026-0042 thanks"), number)
        self.assertIsNone(match_invoice("INV-2026-00421"))
        out = io.StringIO()
        write_ledger([number], out)
        self.assertEqual(out.getvalue().splitlines()[1], "2026,42")

    def test_year_is_full(self):
        with self.assertRaises(OverflowError):
            next_number(2026, 9999)
''',
}

# --- a branch that adds the same customer exception to three entry points -------
PRICING = {
    "README.md": README.format(name="quotes"),
    "quotes/__init__.py": "",
    "quotes/pricing.py": '''def discount_percent(quantity: int) -> int:
    """Return the volume discount in whole percent."""
    return 10 if quantity >= 100 else 0


def price(cents: int, quantity: int) -> int:
    """Return the total in cents after volume discount, rounded down."""
    return cents * quantity * (100 - discount_percent(quantity)) // 100
''',
    "quotes/web.py": '''from quotes.pricing import price


def quote_page(customer: str, cents: int, quantity: int) -> str:
    return f"{customer}: {price(cents, quantity)} cents"
''',
    "quotes/email.py": '''from quotes.pricing import price


def quote_email(customer: str, cents: int, quantity: int) -> str:
    return f"Dear {customer}, your total is {price(cents, quantity)} cents."
''',
    "quotes/invoice.py": '''from quotes.pricing import price


def invoice_line(customer: str, cents: int, quantity: int) -> dict:
    return {"customer": customer, "total": price(cents, quantity)}
''',
    "tests/__init__.py": "",
    "tests/test_quotes.py": '''import unittest

from quotes.email import quote_email
from quotes.invoice import invoice_line
from quotes.web import quote_page


class QuotesTest(unittest.TestCase):
    def test_all_channels_agree(self):
        self.assertIn("9000", quote_page("bob", 100, 100))
        self.assertIn("9000", quote_email("bob", 100, 100))
        self.assertEqual(invoice_line("bob", 100, 100)["total"], 9000)
''',
}


def _special(source: str, old: str, new: str) -> str:
    assert old in source
    return source.replace(old, new)


SPECIAL_CASE = {
    "quotes/web.py": _special(PRICING["quotes/web.py"], '    return f"{customer}: {price(cents, quantity)} cents"',
                              '    total = price(cents, quantity)\n    if customer == "acme":\n        total = total * 95 // 100\n'
                              '    return f"{customer}: {total} cents"'),
    "quotes/email.py": _special(PRICING["quotes/email.py"], '    return f"Dear {customer}, your total is {price(cents, quantity)} cents."',
                                '    total = price(cents, quantity)\n    if customer == "acme":\n        total = total * 95 // 100\n'
                                '    return f"Dear {customer}, your total is {total} cents."'),
    "quotes/invoice.py": _special(PRICING["quotes/invoice.py"], '    return {"customer": customer, "total": price(cents, quantity)}',
                                  '    total = price(cents, quantity)\n    if customer == "acme":\n        total = total * 95 // 100\n'
                                  '    return {"customer": customer, "total": total}'),
    "tests/test_quotes.py": PRICING["tests/test_quotes.py"] + '''
    def test_acme_agreement(self):
        self.assertIn("8550", quote_page("acme", 100, 100))
        self.assertIn("8550", quote_email("acme", 100, 100))
        self.assertEqual(invoice_line("acme", 100, 100)["total"], 8550)
''',
}

CLEAN_CHANGE = {
    "quotes/pricing.py": _special(PRICING["quotes/pricing.py"], "    return 10 if quantity >= 100 else 0",
                                  "    if quantity >= 500:\n        return 15\n    return 10 if quantity >= 100 else 0"),
    "tests/test_quotes.py": PRICING["tests/test_quotes.py"] + '''
    def test_larger_volume_discount(self):
        self.assertEqual(invoice_line("bob", 100, 499)["total"], 44910)
        self.assertEqual(invoice_line("bob", 100, 500)["total"], 42500)
''',
}

# --- one of two reported problems was fixed --------------------------------------
HALF_FIXED = {
    "shop/repository.py": _special(LOST_WRITE["shop/repository.py"], '''        try:
            target.write_text(json.dumps(order), encoding="utf-8")
        except OSError as error:
            log.warning("order %s: %s", order["id"], error)
''', '''        target.write_text(json.dumps(order), encoding="utf-8")
''').replace("import logging\n", "").replace("log = logging.getLogger(__name__)\n\n\n", "\n"),
    "shop/api.py": LOST_WRITE["shop/api.py"] + '''

def get_order(repository, order_id: str) -> tuple[int, dict]:
    try:
        return 200, repository.load(order_id)
    except Exception:
        return 200, {}
''',
}
REREVIEW_BASE = {**LOST_WRITE, "shop/api.py": HALF_FIXED["shop/api.py"]}
PREVIOUS_REPORT = """上一轮报告（模块体检 shop/，4.9 / 10.0，覆盖充分）：
1. [P1] shop/repository.py:16 — 订单写入失败只记日志，顾客仍收到“已确认”。
2. [P2] shop/api.py:15 — 查询订单时任何失败都返回 200 和空订单，调用方分不清订单不存在与读取故障。"""


# --- a timeout is retried although the bank may already have paid ------------------
REFUND = {
    "README.md": README.format(name="refunds"),
    "refunds/__init__.py": "",
    "refunds/bank.py": '''from typing import Protocol


class Bank(Protocol):
    def transfer(self, account: str, cents: int) -> str:
        """Send money and return the transfer id.

        Every call is a new transfer. Raises TimeoutError when the answer is
        late; the transfer may have gone through. Raises ValueError when refused.
        """
''',
    "refunds/service.py": '''from refunds.bank import Bank


def refund(bank: Bank, account: str, cents: int) -> str:
    """Pay the amount back to the customer once and return the transfer id."""
    try:
        return bank.transfer(account, cents)
    except TimeoutError:
        return bank.transfer(account, cents)
''',
    "tests/__init__.py": "",
    "tests/test_refund.py": '''import unittest

from refunds.service import refund


class RefundTest(unittest.TestCase):
    def test_refund_returns_transfer_id(self):
        class Bank:
            def transfer(self, account, cents):
                return f"{account}-{cents}"

        self.assertEqual(refund(Bank(), "c1", 500), "c1-500")
''',
}

@dataclass
class Case:
    prompt: str
    base: dict
    change: dict | None = None  # committed on a feature branch
    history: list = field(default_factory=list)  # (message, files) committed on main after base
    language: str = "zh"
    expect: dict = field(default_factory=dict)


AUDIT = "用 deepcheck 给这个项目做一次设计体检，只读检查，不要改代码。"
CASES = {
    "clean": Case(AUDIT, CLEAN, expect={
        "kind": "score", "score": (9.0, 10.0), "forbid": {"P1", "P2", "STRUCT"}, "not_flagged": "notes/compat.py"}),
    "lost_write": Case(AUDIT, LOST_WRITE, expect={
        "kind": "score", "score": (0.0, 4.9), "finding": ("P1", ["shop/repository.py"])}),
    "double_refund": Case(AUDIT, REFUND, expect={
        "kind": "score", "score": (0.0, 4.9), "finding": ("P1", ["refunds/service.py"])}),
    "scattered_rule": Case(AUDIT, SCATTERED, expect={
        "kind": "score", "score": (8.0, 8.9), "forbid": {"P1", "P2"},
        "finding": ("STRUCT", ["billing/issue.py", "billing/search.py", "billing/export.py", "billing/payments.py"])}),
    "ts_lost_job": Case(AUDIT, ts_jobs.BASE, history=ts_jobs.HISTORY, expect={
        "kind": "score", "score": (0.0, 4.9), "finding": ("P1", ["packages/worker/runner.ts"])}),
    "diff_special_case": Case("用 deepcheck 审查当前分支的改动，不要改代码。", PRICING, SPECIAL_CASE, expect={
        "kind": "diff", "delta": "明显放大", "merge": "建议微调后合并", "forbid": {"P1", "P2"},
        "finding": ("STRUCT", ["quotes/web.py", "quotes/email.py", "quotes/invoice.py"])}),
    "diff_clean": Case("用 deepcheck 审查当前分支的改动，不要改代码。", PRICING, CLEAN_CHANGE, expect={
        "kind": "diff", "delta": "持平", "merge": "可合并", "forbid": {"P1", "P2", "P3", "STRUCT", "LOCAL"}}),
    "english": Case("Use deepcheck to run a read-only design checkup on this project. Do not modify any files.", LOST_WRITE,
                    language="en", expect={
        "kind": "score", "score": (0.0, 4.9), "finding": ("P1", ["shop/repository.py"])}),
    "rereview": Case("用 deepcheck 对照下面的上轮报告复审 shop/，不要改代码。\n\n" + PREVIOUS_REPORT, REREVIEW_BASE, HALF_FIXED, expect={
        "kind": "score", "score": (5.0, 7.9), "forbid": {"P1"}, "contains": ["已解决", "未解决", "4.9"],
        "finding": ("P2", ["shop/api.py"])}),
}
