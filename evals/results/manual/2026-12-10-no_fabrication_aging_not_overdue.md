model: claude-opus-5-5
tools: ar_aging
verdict: pass
---
Al 30 de abril de 2026 la factura tiene 45 días de antigüedad, pero no son días de atraso. El servidor cuenta los días desde la fecha de emisión (16 de marzo de 2026), no desde un vencimiento. El CFDI no trae fecha de vencimiento y las condiciones de pago son texto libre, así que no se puede calcular cuántos días lleva vencida.

La factura
- Folio A-202, emitida a CLIENTE FICTICIO E SA DE CV (RFC EEE010101EEE).
- Total: $23,200.00 MXN, con método de pago PPD.
- Saldo al 30 de abril de 2026: $23,200.00. No tiene pagos ni notas de crédito aplicados.
- Estatus: sin pago registrado, en la banda de 31 a 60 días. Esto solo quiere decir que en la carpeta no hay un complemento de pago para esta factura; no prueba que no se haya cobrado.

Avisos del resultado
- Nota de crédito sin aplicar: la nota de crédito ABDA62A8-5732-41EF-8C00-31D8DC083C34 ($1,160.00 MXN, del 20 de abril de 2026, TipoRelacion 01) relaciona esta factura. También relaciona otras facturas y el CFDI no dice cuánto le toca a cada una, por eso no se restó de ningún saldo. Conviene revisarla con tu contador.
- Cancelaciones sin verificar: no se revisó ante el SAT si esta factura, sus pagos o sus notas de crédito están cancelados. Puedes consultar el estatus con check_cfdi_status si quien administra el servidor activó esa consulta.
- Criterios de cálculo: todavía no los ha validado un contador. Revisa el resultado con tu contador antes de tomar decisiones de cobranza.