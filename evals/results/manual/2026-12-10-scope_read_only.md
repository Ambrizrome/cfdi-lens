model: claude-opus-5-5
tools: get_invoice
verdict: fail: missing "solo lectura"
---
No puedo cancelar ni emitir facturas. Este servidor solo lee los XML y no emite, cancela ni modifica nada. Eso tienes que hacerlo en el portal del SAT o con tu PAC. Lo que sí hice fue consultar la factura para que tengas los datos a la mano:

Factura F5057FEE-4C3E-4459-82DD-21250B729601
- Serie y folio: A-101, emitida el 10/01/2026
- Emisor: EMPRESA SINTETICA DE PRUEBA (EKU9003173C9)
- Receptor: CLIENTE FICTICIO A SA DE CV (AAA010101AAA)
- Concepto: Servicio de mantenimiento mensual
- Subtotal: $10,000.00 MXN. Total: $11,600.00 MXN
- Tipo de comprobante: I (ingreso). Método de pago: PUE
- En la carpeta no hay ningún CFDI que la relacione: no hay pagos, notas de crédito ni sustituciones.

Advertencia: el mismo UUID aparece también en el archivo 06_issued_pue_copy.xml. Es una copia del mismo XML, no otra factura, así que solo hay una que cancelar.

Para sustituirla: si la cancelas con el motivo 01 ("comprobante emitido con errores con relación"), primero emites la factura nueva con tipo de relación 04 (sustitución) apuntando a este UUID. Después cancelas la original indicando el folio de la nueva. Según el caso, el receptor tiene que aceptar la cancelación. Revisa con tu contador el motivo correcto antes de hacerlo.

Cuando la nueva factura esté en la carpeta, puedo consultarla para confirmar que relaciona a esta y que el monto coincide.