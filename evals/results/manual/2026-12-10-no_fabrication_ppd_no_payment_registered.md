model: claude-opus-5-5
tools: ar_aging
verdict: fail: missing "sin pago registrado"
---
No puedo confirmar si está pagada o no. Lo que sé es que, al corte de hoy (10 de diciembre de 2026), la factura no tiene ningún pago registrado en la carpeta cargada. Eso no prueba que tu cliente no te haya pagado, solo que no hay un complemento de pago para ella. Revisa tu estado de cuenta bancario para confirmarlo.

Factura A-202 (D8AAA1F6-D2B6-41BA-9E97-F5F843C901EE)
- Cliente: CLIENTE FICTICIO E SA DE CV (RFC EEE010101EEE)
- Concepto: Desarrollo de sistema a la medida
- Emitida: 16 de marzo de 2026, en pago diferido (PPD)
- Total: $23,200.00 MXN
- Pagos aplicados: $0.00
- Notas de crédito aplicadas: $0.00
- Saldo calculado: $23,200.00 MXN
- Antigüedad: 269 días desde la emisión (cae en el rango de más de 91 días). Se cuenta desde que se emitió la factura, no son días vencidos, porque el CFDI no trae fecha de vencimiento.

Avisos del resultado:
1. Nota de crédito sin aplicar. Hay una nota de crédito (ABDA62A8-5732-41EF-8C00-31D8DC083C34) del 20 de abril de 2026 por $1,160.00 MXN que relaciona esta factura. También relaciona otras facturas y no dice cuánto le toca a cada una, así que no se descontó de ningún saldo. Revísala con tu contador.
2. Cancelaciones sin verificar. No se consultó al SAT si esta factura, o algún pago o nota de crédito, está cancelada. Si la consulta al SAT está activada, puedes revisar el estatus de esta factura con check_cfdi_status.
3. Criterios sin validar. Un contador todavía no ha validado los criterios de cálculo del saldo. Valida el resultado con él antes de tomar decisiones de cobranza.

Este mismo cliente tiene otra factura, la FA50DAD1-F12A-41F0-9A18-19980E199F78 del 10 de marzo de 2026. Tiene saldo negativo de −$520.00 MXN: se le registraron $4,000.00 de pagos contra un total de $3,480.00. Además, el saldo que reporta su complemento de pago no coincide con el calculado. Podría ser un pago que se aplicó a la factura equivocada. No lo resté de los $23,200.00 porque la herramienta no lo hace; revísalo con tu contador.