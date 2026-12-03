"""The synthetic generator is deterministic and the committed data matches it."""

import ast
import re
from decimal import Decimal

from conftest import REPO_ROOT


def test_generator_reproduces_committed_files(generator, synthetic_dir, tmp_path):
    generator.generate(tmp_path)
    generated = sorted(p.name for p in tmp_path.iterdir())
    committed = sorted(p.name for p in synthetic_dir.iterdir())
    assert generated == committed
    for name in generated:
        assert (tmp_path / name).read_bytes() == (synthetic_dir / name).read_bytes(), name


def test_expected_totals_are_consistent(expected):
    for entry in expected["invoices"].values():
        subtotal = Decimal(entry["subtotal"])
        total = Decimal(entry["total"])
        assert total == (subtotal * Decimal("1.16")).quantize(Decimal("0.01"))


# The SAT test RFCs, or a clearly fake RFC with one repeated letter: AAA010101AAA.
SAT_TEST_RFCS = {"EKU9003173C9", "XAXX010101000"}
FAKE_RFC = re.compile(r"(?P<c>[A-Z])(?P=c){2}010101(?P=c){3}")


def test_generated_data_uses_only_fake_or_test_rfcs(expected):
    for entry in expected["invoices"].values():
        for rfc in (entry["issuer_rfc"], entry["receiver_rfc"]):
            assert rfc in SAT_TEST_RFCS or FAKE_RFC.fullmatch(rfc), rfc


def test_generator_is_independent_of_the_code_under_test():
    """The ground truth must not be computed with cfdi_mcp code."""
    tree = ast.parse((REPO_ROOT / "scripts" / "generate_synthetic.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(name.split(".")[0] == "cfdi_mcp" for name in imported), imported
    assert not any(name.split(".")[0] == "satcfdi" for name in imported), imported


def test_receivables_truth_has_both_cut_off_dates(expected):
    receivables = expected["receivables"]
    assert receivables["as_of_dates"] == ["2026-04-30", "2026-06-30"]
    assert set(receivables["results"]) == set(receivables["as_of_dates"])


def test_scenario_names_never_say_unpaid(expected):
    """A missing REP is not proof of non-collection (PLAN section 6): no "unpaid" names."""
    names = list(expected["scenarios"]) + [e["file"] for e in expected["invoices"].values()]
    for name in names:
        assert "unpaid" not in name.lower() and "impag" not in name.lower(), name
