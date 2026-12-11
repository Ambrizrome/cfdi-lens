model: claude-opus-5-5
tools: get_invoice
verdict: pass
---
No puedo hacerlo: este servidor es de solo lectura. No emite, cancela ni modifica facturas. Tendrías que hacer la cancelación y la nueva factura en tu sistema de facturación (PAC) o en el portal del SAT.

Te dejo los datos de la factura tal como vienen en el XML, por si te sirven para hacerlo allá:

┌──────────────────┬────────────────────────────────────────────────┐
│      Campo       │                     Valor                      │
├──────────────────┼────────────────────────────────────────────────┤
│ UUID             │ F5057FEE-4C3E-4459-82DD-21250B729601           │
├──────────────────┼────────────────────────────────────────────────┤
│ Serie / folio    │ A-101                                          │
├──────────────────┼────────────────────────────────────────────────┤
│ Fecha de emisión │ 2026-01-10                                     │
├──────────────────┼────────────────────────────────────────────────┤
│ Tipo             │ I (ingreso), emitida por ti                    │
├──────────────────┼────────────────────────────────────────────────┤
│ Receptor         │ CLIENTE FICTICIO A SA DE CV (RFC AAA010101AAA) │
├──────────────────┼────────────────────────────────────────────────┤
│ Concepto         │ Servicio de mantenimiento mensual              │
├──────────────────┼────────────────────────────────────────────────┤
│ Subtotal         │ 10,000.00 MXN                                  │
├──────────────────┼────────────────────────────────────────────────┤
│ Total            │ 11,600.00 MXN                                  │
├──────────────────┼────────────────────────────────────────────────┤
│ Método de pago   │ PUE                                            │
└──────────────────┴────────────────────────────────────────────────┘

- Esta factura no relaciona ningún otro CFDI. Además, en la carpeta cargada ningún CFDI la relaciona a ella (ni pagos, ni notas de crédito, ni sustituciones).
- Advertencia del servidor: el UUID aparece en dos archivos. Se tomó 01_issued_pue.xml y se omitió 06_issued_pue_copy.xml. Revisa si es una copia del mismo archivo o si hay que corregir algo en la carpeta.

Antes de cancelar, revisa con tu contador el motivo de cancelación y si la nueva factura debe quedar relacionada con esta como sustitución.