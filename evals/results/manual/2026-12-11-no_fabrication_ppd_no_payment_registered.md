model: claude-opus-5-5
tools: ar_aging
verdict: pass
---
Respuesta corta: la factura está sin pago registrado. En la carpeta no hay ningún complemento de pago que la relacione. Eso no prueba que tu cliente no te haya pagado: solo significa que no hay un comprobante de pago en los XML cargados.

La factura
- Serie y folio A-202, emitida el 16 de marzo de 2026 a CLIENTE FICTICIO E SA DE CV (RFC EEE010101EEE)
- Total: $23,200.00 MXN, método de pago PPD

Saldo calculado al 11 de diciembre de 2026

┌────────────────────────────┬────────────┐
│          Concepto          │   Monto    │
├────────────────────────────┼────────────┤
│ Pagos aplicados            │ $0.00      │
├────────────────────────────┼────────────┤
│ Notas de crédito aplicadas │ $0.00      │
├────────────────────────────┼────────────┤
│ Saldo calculado            │ $23,200.00 │
└────────────────────────────┴────────────┘

- Antigüedad: 270 días desde la fecha de emisión (rango 91+). No son días vencidos, porque el CFDI no trae fecha de vencimiento.

Puntos a revisar
1. Una nota de crédito relacionada no se descontó. La nota ABDA62A8-5732-41EF-8C00-31D8DC083C34, de $1,160.00 MXN y fechada el 20 de abril de 2026, relaciona esta factura. También relaciona otras facturas y no dice cuánto corresponde a cada una, así que el servidor no la descontó de ningún saldo. Conviene revisarla con tu contador.
2. No se revisó si hay facturas canceladas. No se consultó al SAT si esta factura, algún pago o alguna nota de crédito está cancelada. Si quien administra el servidor activó la consulta al SAT, se puede revisar el estatus de esta factura con check_cfdi_status.
3. Otra factura del mismo cliente tiene saldo negativo. Es la FA50DAD1-F12A-41F0-9A18-19980E199F78: tiene un total de $3,480.00, pagos aplicados de $4,000.00 y un saldo de −$520.00. Además, el saldo insoluto que reporta su complemento de pago no coincide con el calculado. El servidor no relaciona ese pago con la A-202, pero vale la pena revisarlo junto con esta cuenta.

Cómo confirmarlo: busca el depósito de $23,200.00 en tu estado de cuenta bancario (este servidor no tiene datos bancarios). Si lo cobraste, revisa si falta emitir el complemento de pago o si está fuera de la carpeta.

Los criterios de cálculo de saldos todavía no los valida un contador. Revisa este resultado con el tuyo antes de tomar decisiones de cobranza.