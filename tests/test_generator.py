"""The synthetic generator is deterministic and the committed data matches it."""

from decimal import Decimal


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


def test_generated_data_uses_only_fake_or_test_rfcs(expected):
    allowed = {"EKU9003173C9", "XAXX010101000", "AAA010101AAA", "BBB010101BBB", "CCC010101CCC"}
    for entry in expected["invoices"].values():
        assert entry["issuer_rfc"] in allowed
        assert entry["receiver_rfc"] in allowed
