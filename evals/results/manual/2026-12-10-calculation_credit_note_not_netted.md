model: claude-opus-5-5
tools: list_invoices, summarize_period
verdict: pass
---
En 2026 tienes registradas dos facturas emitidas a CLIENTE FICTICIO B SA DE CV (RFC BBB010101BBB), ambas en pesos (MXN):

┌─────────────┬─────────────────────┬─────────────┬────────────┬────────────┬────────────────┐
│    Fecha    │        Tipo         │ Serie-Folio │  Subtotal  │   Total    │ Método de pago │
├─────────────┼─────────────────────┼─────────────┼────────────┼────────────┼────────────────┤
│ 20 ene 2026 │ I (ingreso)         │ A-102       │ $25,000.00 │ $29,000.00 │ PPD            │
├─────────────┼─────────────────────┼─────────────┼────────────┼────────────┼────────────────┤
│ 10 feb 2026 │ E (nota de crédito) │ NC-1        │ $2,000.00  │ $2,320.00  │ PUE            │
└─────────────┴─────────────────────┴─────────────┴────────────┴────────────┴────────────────┘

Totales que calculó el servidor:
- Facturas de ingreso (tipo I): 1 factura, subtotal $25,000.00 y total $29,000.00 MXN.
- Notas de crédito (tipo E): 1 nota, subtotal $2,000.00 y total $2,320.00 MXN.

Los totales se agrupan por tipo de comprobante y por moneda. La herramienta no resta la nota de crédito de la factura de ingreso, así que no te doy un neto calculado por mí. Si quieres saber cuánto te queda por cobrar a este cliente, puedo usar ar_aging. Esa herramienta aplica los pagos y las notas de crédito relacionados con cada factura.

Algunos puntos que conviene tener en cuenta:
- La factura A-102 es PPD (pago en parcialidades o diferido). Esta consulta muestra lo facturado, no lo cobrado. En la carpeta no busqué complementos de pago para esta factura.
- Aviso de la carpeta: el UUID F5057FEE-4C3E-4459-82DD-21250B729601 aparece en dos archivos. Se conservó el primero y se omitió 06_issued_pue_copy.xml. Ese UUID no es de ninguna de las dos facturas de este cliente, pero es un aviso sobre la carpeta en general.

¿Quieres que revise el saldo y los pagos de este cliente a hoy con ar_aging?