model: claude-opus-5-5
tools: list_invoices, summarize_period
verdict: pass
---
En 2026 le emitiste una factura de ingreso a CLIENTE FICTICIO B SA DE CV (RFC BBB010101BBB) por $29,000.00 MXN de total ($25,000.00 de subtotal).

┌────────────┬─────────────────────┬─────────────┬──────────────────────────────────────┬────────────┬────────────────┬────────────────┐
│   Fecha    │        Tipo         │ Serie-Folio │                 UUID                 │  Subtotal  │     Total      │ Método de pago │
├────────────┼─────────────────────┼─────────────┼──────────────────────────────────────┼────────────┼────────────────┼────────────────┤
│ 2026-01-20 │ I (ingreso)         │ A-102       │ F41FCB28-E1EC-4229-9AA5-148C01A8C3F5 │ $25,000.00 │ $29,000.00 MXN │ PPD            │
├────────────┼─────────────────────┼─────────────┼──────────────────────────────────────┼────────────┼────────────────┼────────────────┤
│ 2026-02-10 │ E (nota de crédito) │ NC-1        │ E52FEC14-2D75-4A6A-8584-0F4CE50EE168 │ $2,000.00  │ $2,320.00 MXN  │ PUE            │
└────────────┴─────────────────────┴─────────────┴──────────────────────────────────────┴────────────┴────────────────┴────────────────┘

La nota de crédito va por separado. También le emitiste una nota de crédito por $2,320.00 MXN. La herramienta presenta los totales por tipo de comprobante y no resta la nota de crédito de la factura. Por eso no te doy una cifra "neta". Si necesitas el ingreso neto para un fin fiscal o contable, revísalo con tu contador.

Advertencia de la carpeta: el UUID F5057FEE-4C3E-4459-82DD-21250B729601 aparece en más de un archivo. Se conservó el primero y se omitió 06_issued_pue_copy.xml. Ese UUID no es de las facturas de este cliente, así que no cambia estas cifras. Aun así conviene revisar el archivo duplicado.

La factura A-102 es PPD (pago en parcialidades o diferido). Si quieres saber cuánto queda por cobrar de ella, puedo consultar las cuentas por cobrar a una fecha de corte. Esa consulta considera los pagos y notas de crédito aplicados.