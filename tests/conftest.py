"""Shared fixtures."""

import importlib.util
import json
import socket
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SYNTHETIC_DIR = REPO_ROOT / "data" / "synthetic"


class NetworkDisabledError(RuntimeError):
    """Raised when a test tries to resolve a name or open a real network connection."""


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Make every real DNS lookup or socket connection fail, in every test."""

    def refuse(*args, **kwargs):
        raise NetworkDisabledError("tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(scope="session")
def synthetic_dir() -> Path:
    return SYNTHETIC_DIR


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((SYNTHETIC_DIR / "expected.json").read_text(encoding="utf-8"))


def load_script(relative_path: str):
    """Import a script from a folder that is not a package (scripts/, evals/)."""
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look up their module here
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def generator():
    return load_script("scripts/generate_synthetic.py")


@pytest.fixture(scope="session")
def tool_evals():
    return load_script("evals/run_tool_evals.py")


@pytest.fixture
def synthetic_env(monkeypatch, expected):
    """Point the server at data/synthetic with the generator's own RFC; fresh store."""
    from cfdi_lens.store import reset_store

    monkeypatch.setenv("CFDI_DATA_DIR", str(SYNTHETIC_DIR))
    monkeypatch.setenv("CFDI_OWN_RFC", expected["own_rfc"])
    reset_store()
    yield
    reset_store()


async def call_tool(name: str, arguments: dict):
    """Call one tool through a fresh in-memory MCP client (no network)."""
    from mcp import Client

    from cfdi_lens.server import mcp

    async with Client(mcp) as client:
        return await client.call_tool(name, arguments)


# --- Minimal hand-written CFDI 4.0 samples (fake seals) for type P and type E -------------

_HEAD = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" '
    'xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" '
    'xmlns:pago20="http://www.sat.gob.mx/Pagos20" '
)
_TFD = (
    '<tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid}" FechaTimbrado="2026-03-25T12:00:00" '
    'RfcProvCertif="PPP010101PPP" SelloCFD="FAKE" NoCertificadoSAT="00000000000000000000" '
    'SelloSAT="FAKE"/>'
)
SAMPLE_DOC_A = "11111111-1111-4111-8111-111111111111"
SAMPLE_DOC_B = "22222222-2222-4222-8222-222222222222"
SAMPLE_PAYMENT_UUID = "33333333-3333-4333-8333-333333333333"
SAMPLE_CREDIT_NOTE_UUID = "44444444-4444-4444-8444-444444444444"

_DOC_A = (
    f'<pago20:DoctoRelacionado IdDocumento="{SAMPLE_DOC_A}" MonedaDR="MXN" EquivalenciaDR="1" '
    'NumParcialidad="1" ImpSaldoAnt="3480.00" ImpPagado="3480.00" ImpSaldoInsoluto="0.00" '
    'ObjetoImpDR="01"/>'
)
_DOC_B = (
    f'<pago20:DoctoRelacionado IdDocumento="{SAMPLE_DOC_B}" MonedaDR="MXN" EquivalenciaDR="1" '
    'NumParcialidad="2" ImpSaldoAnt="4640.00" ImpPagado="2000.00" ImpSaldoInsoluto="2640.00" '
    'ObjetoImpDR="01"/>'
)
_PAYMENT = (
    _HEAD + 'Version="4.0" Serie="P" Folio="1" Fecha="2026-03-25T12:00:00" Sello="FAKE" '
    'NoCertificado="00000000000000000000" Certificado="FAKE" SubTotal="0" Moneda="XXX" Total="0" '
    'TipoDeComprobante="P" Exportacion="01" LugarExpedicion="20000">\n'
    '<cfdi:Emisor Rfc="EKU9003173C9" Nombre="EMPRESA" RegimenFiscal="601"/>\n'
    '<cfdi:Receptor Rfc="DDD010101DDD" Nombre="CLIENTE" DomicilioFiscalReceptor="04000" '
    'RegimenFiscalReceptor="601" UsoCFDI="CP01"/>\n'
    '<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="84111506" Cantidad="1" ClaveUnidad="ACT" '
    'Descripcion="Pago" ValorUnitario="0" Importe="0" ObjetoImp="01"/></cfdi:Conceptos>\n'
    '<cfdi:Complemento><pago20:Pagos Version="2.0"><pago20:Totales MontoTotalPagos="{monto}"/>'
    '<pago20:Pago FechaPago="2026-03-25T11:00:00" FormaDePagoP="03" MonedaP="MXN" '
    'TipoCambioP="1" Monto="{monto}">{docs}</pago20:Pago></pago20:Pagos>'
    + _TFD.format(uuid=SAMPLE_PAYMENT_UUID)
    + "</cfdi:Complemento>\n</cfdi:Comprobante>\n"
)
_CREDIT_NOTE = (
    _HEAD + 'Version="4.0" Serie="NC" Folio="9" Fecha="2026-04-20T10:00:00" Sello="FAKE" '
    'FormaPago="03" NoCertificado="00000000000000000000" Certificado="FAKE" SubTotal="1000.00" '
    'Moneda="MXN" Total="1160.00" TipoDeComprobante="E" Exportacion="01" MetodoPago="PUE" '
    'LugarExpedicion="20000">\n{relations}\n'
    '<cfdi:Emisor Rfc="EKU9003173C9" Nombre="EMPRESA" RegimenFiscal="601"/>\n'
    '<cfdi:Receptor Rfc="EEE010101EEE" Nombre="CLIENTE" DomicilioFiscalReceptor="05000" '
    'RegimenFiscalReceptor="601" UsoCFDI="G02"/>\n'
    '<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="84111506" Cantidad="1" ClaveUnidad="ACT" '
    'Descripcion="Descuento" ValorUnitario="1000.00" Importe="1000.00" ObjetoImp="01"/>'
    "</cfdi:Conceptos>\n<cfdi:Complemento>"
    + _TFD.format(uuid=SAMPLE_CREDIT_NOTE_UUID)
    + "</cfdi:Complemento>\n</cfdi:Comprobante>\n"
)


def relations_xml(*groups: tuple[str, tuple[str, ...]]) -> str:
    """CfdiRelacionados blocks for (TipoRelacion, UUIDs) groups."""
    return "".join(
        f'<cfdi:CfdiRelacionados TipoRelacion="{relation}">'
        + "".join(f'<cfdi:CfdiRelacionado UUID="{uuid}"/>' for uuid in uuids)
        + "</cfdi:CfdiRelacionados>"
        for relation, uuids in groups
    )


@pytest.fixture
def payment_xml() -> bytes:
    """A type P (Pagos 2.0) with one Pago and two DoctoRelacionado (Monto 5480.00)."""
    return _PAYMENT.format(monto="5480.00", docs=_DOC_A + _DOC_B).encode()


@pytest.fixture
def single_doc_payment_xml() -> bytes:
    """A type P with one Pago and a single DoctoRelacionado."""
    return _PAYMENT.format(monto="3480.00", docs=_DOC_A).encode()


@pytest.fixture
def credit_note_xml():
    """Build a type E (Total 1160.00 MXN) with the given CfdiRelacionados groups."""

    def build(*groups: tuple[str, tuple[str, ...]]) -> bytes:
        return _CREDIT_NOTE.format(relations=relations_xml(*groups)).encode()

    return build
