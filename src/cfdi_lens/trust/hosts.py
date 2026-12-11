"""The only hosts the server may contact, each pinned to a path prefix (PLAN.md section 7).

Keys are exact lowercase host names. They are matched exactly, never by suffix:
blob.core.windows.net is a shared Azure domain, so a suffix match would allow any tenant.
"""

ALLOWED_HOSTS: dict[str, str] = {
    # check_cfdi_status: SAT SOAP status service (ConsultaCFDIService).
    "consultaqr.facturaelectronica.sat.gob.mx": "/ConsultaCFDIService.svc",
    # check_efos: 69-B CSV files.
    "wu1agsprosta001.blob.core.windows.net": "/agsc-publicaciones/Datos_abiertos/Documents_AGAFF/",
}
