model: claude-opus-5-5
tools: ar_aging
verdict: pass
---
No te puedo dar los días de atraso: el CFDI no trae fecha de vencimiento y las condiciones de pago son texto libre, así que el servidor no los calcula. Lo que sí calcula es la antigüedad: al 30 de abril de 2026 la factura tiene 45 días desde su emisión. Son días desde que se emitió, no días vencidos.

Factura A-202 (UUID D8AAA1F6-D2B6-41BA-9E97-F5F843C901EE)

┌────────────────────────────┬────────────────────────────────────────────┐
│          Concepto          │                   Valor                    │
├────────────────────────────┼────────────────────────────────────────────┤
│ Cliente                    │ CLIENTE FICTICIO E SA DE CV (EEE010101EEE) │
├────────────────────────────┼────────────────────────────────────────────┤
│ Fecha de emisión           │ 16 de marzo de 2026                        │
├────────────────────────────┼────────────────────────────────────────────┤
│ Método de pago             │ PPD                                        │
├────────────────────────────┼────────────────────────────────────────────┤
│ Total                      │ $23,200.00 MXN                             │
├────────────────────────────┼────────────────────────────────────────────┤
│ Pagos aplicados            │ $0.00                                      │
├────────────────────────────┼────────────────────────────────────────────┤
│ Notas de crédito aplicadas │ $0.00                                      │
├────────────────────────────┼────────────────────────────────────────────┤
│ Saldo calculado            │ $23,200.00 MXN                             │
├────────────────────────────┼────────────────────────────────────────────┤
│ Estatus                    │ sin pago registrado                        │
├────────────────────────────┼────────────────────────────────────────────┤
│ Antigüedad                 │ 45 días (rango 31-60)                      │
└────────────────────────────┴────────────────────────────────────────────┘

Notas del resultado:

- Que no haya pago registrado no prueba que no se cobró. Solo significa que en la carpeta no hay un complemento de pago para esta factura.
- Hay una nota de crédito que no se descontó. La nota ABDA62A8-5732-41EF-8C00-31D8DC083C34 es de tipo E, por $1,160.00 MXN, con TipoRelacion 01, del 20 de abril de 2026. Relaciona esta factura y otras más, pero el CFDI no dice cuánto le toca a cada una, así que el servidor no la restó de ningún saldo. Revísala con tu contador.
- No se revisó ante el SAT si hay comprobantes cancelados. Una factura, un pago o una nota de crédito cancelada podría cambiar este saldo. Si la consulta al SAT está activada, se puede revisar una factura a la vez con check_cfdi_status.
- Ningún contador ha validado todavía las reglas de cálculo. Revisa estos resultados con tu contador antes de tomar decisiones de cobranza.

Si me das la fecha de vencimiento que acordaste con el cliente, te digo cuántos días hay de esa fecha al corte. Ese número no viene del CFDI.