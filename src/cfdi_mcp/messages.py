"""User-facing warnings and notes returned by tools (product layer, Spanish).

Do not translate this text to English. See CLAUDE.md, Localization.
Keys are stable English codes; values are Spanish (Mexico) templates for str.format.
"""

LOAD_MESSAGES = {
    "outside_data_dir": (
        "Se omitió el archivo {path}: su ruta real queda fuera de la carpeta de facturas."
    ),
    "unreadable": "Se omitió el archivo {path}: no se pudo leer.",
    "unreadable_dir": "Se omitió la carpeta {path}: no se pudo leer su contenido.",
    "too_large": (
        "Se omitió el archivo {path}: pesa más del límite permitido de {max_bytes} bytes."
    ),
    "dtd_forbidden": (
        "Se omitió el archivo {path}: contiene una declaración DTD o de entidades, que no se "
        "acepta por seguridad."
    ),
    "invalid_xml": "Se omitió el archivo {path}: no es un XML válido o está dañado.",
    "not_cfdi_40": "Se omitió el archivo {path}: no es un CFDI versión 4.0.",
    "invalid_cfdi": (
        "Se omitió el archivo {path}: le faltan datos obligatorios del CFDI o no se pudo "
        "interpretar."
    ),
    "too_many_files": (
        "Se alcanzó el límite de {max_files} archivos XML; no se leyeron los archivos restantes."
    ),
    "duplicate_uuid": (
        "El UUID {uuid} aparece en más de un archivo. Se conservó {kept} y se omitió {path}."
    ),
}


def load_message(code: str, **values: object) -> str:
    """Return the Spanish message for a loader issue code."""
    return LOAD_MESSAGES[code].format(**values)
