"""The synthetic generator is deterministic and the committed data matches it."""

import ast
import json
import re
from decimal import Decimal

import pytest
from conftest import REPO_ROOT


def files_under(root):
    """Relative paths of every file under root, subfolders included (data/synthetic/69b)."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_generator_reproduces_committed_files(generator, synthetic_dir, tmp_path):
    generator.generate(tmp_path)
    generated = files_under(tmp_path)
    assert generated == files_under(synthetic_dir)
    assert "69b/listado_completo.csv" in generated
    for name in generated:
        assert (tmp_path / name).read_bytes() == (synthetic_dir / name).read_bytes(), name


def test_expected_totals_are_consistent(expected):
    for entry in expected["invoices"].values():
        subtotal = Decimal(entry["subtotal"])
        total = Decimal(entry["total"])
        assert total == (subtotal * Decimal("1.16")).quantize(Decimal("0.01"))


# Written by hand on purpose: a new RFC in the generator must be added here deliberately.
# The SAT test RFCs, plus the fake RFCs the generator uses (clients, supplier and PAC).
ALLOWED_RFCS = {
    "EKU9003173C9",  # SAT test RFC, the own company
    "XAXX010101000",  # SAT generic RFC, público en general
    "AAA010101AAA",
    "BBB010101BBB",
    "CCC010101CCC",
    "DDD010101DDD",
    "EEE010101EEE",
    "FFF010101FFF",
    "GGG010101GGG",
    "HHH010101HHH",
    "JJJ010101JJJ",
    "KKK010101KKK",
    "LLL010101LLL",
    "PPP010101PPP",  # RfcProvCertif of the fake TimbreFiscalDigital
    # Fake RFCs that appear only in the synthetic 69-B lists (data/synthetic/69b).
    "NNN010101NNN",
    "QQQ010101QQQ",
    "RRR010101RRR",
    "TTT010101TTT",
    "UUU010101UUU",
    "VVV010101VVV",
    "WWW010101WWW",
    "PEÑ010101AA1",  # Ñ in the RFC, to check the Windows-1252 decoding
}
RFC_ATTRIBUTE = re.compile(r'\b\w*Rfc\w*="([^"]*)"')
# Anything shaped like an RFC, also inside free text (names, descriptions).
RFC_TOKEN = re.compile(r"(?<![A-Z0-9Ñ&])[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}(?![A-Z0-9])")


def test_generated_data_uses_only_allowed_rfcs(synthetic_dir, expected):
    """Every RFC in the XML files and in expected.json is on the hand-written list above."""
    for path in sorted(synthetic_dir.glob("*.xml")):
        text = path.read_text(encoding="utf-8")
        attributes = RFC_ATTRIBUTE.findall(text)
        assert len(attributes) >= 3, path.name  # Emisor, Receptor, TimbreFiscalDigital
        assert set(attributes) <= ALLOWED_RFCS, path.name
        assert set(RFC_TOKEN.findall(text)) <= ALLOWED_RFCS, path.name
    text = (synthetic_dir / "expected.json").read_text(encoding="utf-8")
    assert set(RFC_TOKEN.findall(text)) <= ALLOWED_RFCS
    for path in sorted((synthetic_dir / "69b").glob("*.csv")):
        tokens = set(RFC_TOKEN.findall(path.read_bytes().decode("cp1252")))
        assert tokens and tokens <= ALLOWED_RFCS, path.name
    for entry in expected["invoices"].values():
        assert {entry["issuer_rfc"], entry["receiver_rfc"]} <= ALLOWED_RFCS, entry["file"]


def test_rfc_check_rejects_an_rfc_with_a_real_shape():
    text = '<cfdi:Receptor Rfc="MMM010101MMM" Nombre="X"/>'
    assert RFC_ATTRIBUTE.findall(text) == ["MMM010101MMM"]
    assert not set(RFC_ATTRIBUTE.findall(text)) <= ALLOWED_RFCS
    assert RFC_TOKEN.findall("Pagar a SSS010101SSS hoy") == ["SSS010101SSS"]


def test_generator_is_independent_of_the_code_under_test():
    """The ground truth must not be computed with cfdi_lens code."""
    tree = ast.parse((REPO_ROOT / "scripts" / "generate_synthetic.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(name.split(".")[0] == "cfdi_lens" for name in imported), imported
    assert not any(name.split(".")[0] == "satcfdi" for name in imported), imported


def test_mcp_json_own_rfc_matches_the_generator(generator):
    """The project server registration must use the own RFC the ground truth was built for."""
    config = json.loads((REPO_ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert config["mcpServers"]["cfdi-lens"]["env"]["CFDI_OWN_RFC"] == generator.OWN_RFC


def test_receivables_truth_has_both_cut_off_dates(expected):
    receivables = expected["receivables"]
    assert receivables["as_of_dates"] == ["2026-04-30", "2026-06-30"]
    assert set(receivables["results"]) == set(receivables["as_of_dates"])


def test_scenario_names_never_say_unpaid(expected):
    """A missing REP is not proof of non-collection (PLAN section 6): no "unpaid" names."""
    names = list(expected["scenarios"]) + [e["file"] for e in expected["invoices"].values()]
    for name in names:
        assert "unpaid" not in name.lower() and "impag" not in name.lower(), name


def test_duplicate_scenarios_exist(expected):
    """Both find_duplicates rules have a deliberate scenario in the ground truth."""
    s = expected["scenarios"]
    truth = expected["find_duplicates"]
    assert [d["uuid"] for d in truth["same_uuid"]] == [s["issued_pue"]]
    pair = sorted([s["received_possible_duplicate_a"], s["received_possible_duplicate_b"]])
    assert pair in [group["uuids"] for group in truth["same_data"]]
    # Deliberate false positive (PLAN section 11): two different credit notes that match.
    notes = sorted([s["credit_reflected_note"], s["credit_not_reflected_note"]])
    assert notes in [group["uuids"] for group in truth["same_data"]]
    for group in truth["same_data"]:
        assert group["cfdi_type"] != "P" and len(group["uuids"]) == len(set(group["uuids"])) > 1


def test_summary_truth_is_consistent(expected):
    """Each summary groups the same CFDI three ways, so the counts must agree."""
    assert {(q["role"], q["date_from"], q["date_to"]) for q in expected["summaries"]} >= {
        ("issued", "2026-01-01", "2026-12-31"),
        ("received", "2026-01-01", "2026-12-31"),
    }
    for query in expected["summaries"]:
        for grouping in ("by_month", "by_counterparty", "totals"):
            rows = query[grouping]
            assert sum(row["count"] for row in rows) == query["invoice_count"], grouping
            for row in rows:
                if row["cfdi_type"] == "P":
                    assert row["currency"] == "XXX" and row["total"] is None
                else:
                    assert Decimal(row["total"]) > 0


def test_status_checks_point_to_loaded_invoices_and_existing_fixtures(expected):
    checks = expected["status_checks"]
    assert set(checks) == {"cancelled", "active", "not_found", "unknown"}
    assert checks["cancelled"]["estado_class"] == "cancelled"  # the PLAN section 11 scenario
    fixtures = REPO_ROOT / "tests" / "fixtures" / "sat_status"
    for scenario, check in checks.items():
        invoice = expected["invoices"][check["uuid"]]
        assert check["id"] == check["uuid"], scenario
        assert (check["re"], check["rr"], check["tt"]) == (
            invoice["issuer_rfc"],
            invoice["receiver_rfc"],
            invoice["total"],
        ), scenario
        assert (fixtures / check["mocked_response"]).is_file(), scenario


def test_fake_69b_truth_is_consistent(expected, synthetic_dir):
    efos = expected["efos"]
    main = efos["listado_completo"]
    assert main["loaded_rows"] + main["discarded_rows"] == main["data_records"]
    assert main["discarded_rows"] == 1
    assert sum(len(rows) for rows in main["rfcs"].values()) == main["loaded_rows"]
    scenarios = efos["scenarios"]
    assert scenarios["discarded"] not in main["rfcs"]
    assert scenarios["not_found"] not in main["rfcs"]
    for status in ("presunto", "desvirtuado", "definitivo", "sentencia_favorable"):
        assert [row["status_key"] for row in main["rfcs"][scenarios[status]]] == [status]
    repeated = main["rfcs"][scenarios["repeated"]]
    assert [row["status"] for row in repeated] == ["Presunto", "Desvirtuado"]
    assert main["rfcs"][scenarios["unknown_status"]][0]["status_key"] is None
    assert "\n" in main["rfcs"][scenarios["multiline_name"]][0]["name"]
    # The supplier of received invoices is on the list (PLAN.md section 11 scenario).
    issuers = {invoice["issuer_rfc"] for invoice in expected["invoices"].values()}
    assert scenarios["supplier_with_invoice"] in issuers
    for record in (main, efos["cutoff_unrecognized"], efos["bad_header"]):
        raw = (synthetic_dir / record["file"]).read_bytes()
        assert raw.endswith(b"\r\n")
        raw.decode("cp1252")  # Windows-1252, as the SAT file (PLAN.md section 7)
    main_raw = (synthetic_dir / main["file"]).read_bytes()
    assert "Ñ".encode("cp1252") in main_raw  # in the RFC; UTF-8 would be two bytes
    with pytest.raises(UnicodeDecodeError):
        main_raw.decode("utf-8")
