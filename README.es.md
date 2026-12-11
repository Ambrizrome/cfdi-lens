# cfdi-lens

[![License: MIT](https://img.shields.io/github/license/Ambrizrome/cfdi-lens)](LICENSE) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml) [![Release](https://img.shields.io/github/v/release/Ambrizrome/cfdi-lens)](https://github.com/Ambrizrome/cfdi-lens/releases) [![MCP server](https://img.shields.io/badge/MCP-server-6E56CF)](https://modelcontextprotocol.io)

Versión en inglés: [README.md](README.md)

## Qué es

Un servidor MCP de solo lectura para las facturas CFDI 4.0 (archivos XML) de una PYME
mexicana. Lee los XML desde una carpeta local, calcula en código (con `Decimal`) los
totales, los saldos de cuentas por cobrar y su antigüedad, y consulta datos públicos del SAT
sobre tus clientes y proveedores (la lista del artículo 69-B y el servicio de estatus de
CFDI); el modelo de IA solo explica los resultados.
Es un proyecto de portafolio, no asesoría fiscal: los resultados son informativos y deben
revisarse con tu contador.

## Estado

Versión 0.1.0; los cambios están en [CHANGELOG.md](CHANGELOG.md). La prueba piloto con
contadores (etapa M4) sigue abierta. Las etapas del proyecto y sus criterios de aceptación
están en [docs/PLAN.md](docs/PLAN.md) §14.

## Herramientas

Las siete herramientas son de solo lectura. Sus descripciones técnicas están en inglés, con
los términos fiscales en español; las advertencias y notas de los resultados vienen en
español.

| Herramienta | Para qué sirve |
|-------------|----------------|
| `list_invoices(date_from, date_to, cfdi_type?, counterparty_rfc?, role?, limit?)` | Lista de facturas filtrada, con totales |
| `get_invoice(uuid)` | Detalle completo de una factura, con sus documentos relacionados (relates_to, related_by) |
| `summarize_period(date_from, date_to, role)` | Totales por mes y por contraparte, separados por tipo de comprobante y moneda |
| `find_duplicates()` | El mismo UUID dos veces, o facturas con UUID distinto y mismo emisor, receptor, fecha y total |
| `ar_aging(as_of_date)` | Antigüedad de saldos de cuentas por cobrar en rangos de 0-30, 31-60, 61-90 y más de 90 días |
| `check_efos(rfc)` | Buscar un RFC en la copia local de la lista 69-B |
| `check_cfdi_status(uuid)` | Consultar en el servicio del SAT el estatus de una factura (hay que activarla; usa internet) |

## Requisitos e instalación

- Python 3.10 o posterior (`requires-python` en `pyproject.toml`). Hasta ahora solo se ha
  probado con Python 3.14.
- Un entorno virtual en `.venv`. El paquete no está publicado en PyPI; se instala desde este
  repositorio. El entorno del propio repositorio se creó así, con `venv` y uv:

      python3 -m venv .venv
      uv pip install --python .venv/bin/python -e ".[dev]"

  El extra `dev` agrega pytest, pytest-asyncio y ruff. El servidor se inicia con
  `.venv/bin/cfdi-lens` y se comunica por stdio.

## Configuración

El servidor lee estas variables de entorno, y ninguna otra:

| Variable | Valor por omisión | Qué hace |
|----------|-------------------|----------|
| `CFDI_DATA_DIR` | obligatoria | Carpeta con los XML de las facturas. Se lee todo archivo `*.xml` dentro de ella, también en subcarpetas; los accesos directos (enlaces) a carpetas no se siguen. Un `~` al inicio se reemplaza por tu carpeta personal. |
| `CFDI_OWN_RFC` | sin valor | RFC de tu propia empresa. Sirve para distinguir facturas emitidas de recibidas. `list_invoices` lo usa solo con su filtro opcional `role`. En `summarize_period`, `role` es obligatorio y se resuelve contra `CFDI_OWN_RFC`, así que la herramienta devuelve un error sin esta variable. `ar_aging` no tiene filtro `role`: siempre usa `CFDI_OWN_RFC` y, sin esta variable, devuelve un error. |
| `CFDI_CACHE_DIR` | `~/.cache/cfdi-lens` | Carpeta para los datos públicos descargados: la copia de la lista 69-B, en `69b/`. Debe quedar fuera de este repositorio y fuera de `CFDI_DATA_DIR`, porque la copia contiene datos reales de contribuyentes; si no, el comando de actualización y `check_efos` la rechazan. Un `~` al inicio se reemplaza por tu carpeta personal. |
| `CFDI_ENABLE_STATUS_CHECK` | desactivada | `1` o `true` activa `check_cfdi_status`. Cuando está activada, cada consulta envía al SAT el RFC emisor, el RFC receptor, el total y el UUID de la factura. |
| `CFDI_MAX_FILE_BYTES` | 5242880 (5 MiB) | Los XML más grandes se omiten, con una advertencia. |
| `CFDI_MAX_FILES` | 10000 | Los XML que pasen de esta cantidad no se leen, con una advertencia. |

La carpeta de facturas se carga una sola vez, en la primera consulta; si cambias los archivos,
reinicia el servidor.

## Lista 69-B

`check_efos` consulta una copia local de la lista del artículo 69-B del SAT y nunca la
descarga. Para descargar o reemplazar la copia, ejecuta tú mismo el comando de actualización:

    .venv/bin/python -m cfdi_lens.trust.efos refresh

- Hace una sola descarga por HTTPS (GET) del archivo `Listado_completo_69-B.csv` desde
  `wu1agsprosta001.blob.core.windows.net`, en la ruta
  `/agsc-publicaciones/Datos_abiertos/Documents_AGAFF/`. No envía ningún dato tuyo. No
  reintenta, tiene un plazo total de 120 segundos y un tope de 25,000,000 bytes para el archivo
  ya descomprimido. Aún no está confirmado que ese servidor sea el punto oficial de
  publicación del SAT (docs/PLAN.md §7).
- Antes de escribir nada revisa que el archivo sea una lista 69-B (encabezado exacto); después
  guarda `<CFDI_CACHE_DIR>/69b/listado_completo.csv` y `meta.json` (fecha de descarga, URL de
  origen, SHA-256 y tamaño). Si falla la descarga, la revisión o la escritura, la copia
  anterior queda como estaba.
- Si no hay copia, `check_efos` responde que la lista no está disponible e indica el comando.
  Avisa cuando la copia tiene más de 30 días o cuando no se sabe su fecha de descarga.

## Registrar el servidor

Claude Code: el archivo [.mcp.json](.mcp.json) del repositorio registra el servidor al abrir
el proyecto. Ejecuta `.venv/bin/cfdi-lens` con los datos sintéticos de `data/synthetic` y el
RFC de prueba del SAT `EKU9003173C9`.

Cualquier cliente MCP que inicie un comando local por stdio: apúntalo al programa de tu copia
del repositorio y define las variables. Cambia los marcadores por tus propias rutas, y no
guardes rutas ni RFC reales en el repositorio:

    {
      "mcpServers": {
        "cfdi-lens": {
          "command": "/ruta/a/cfdi-lens/.venv/bin/cfdi-lens",
          "args": [],
          "env": {
            "CFDI_DATA_DIR": "/ruta/a/tus/facturas",
            "CFDI_OWN_RFC": "EKU9003173C9"
          }
        }
      }
    }

## Modelo de seguridad

- Solo lectura: ninguna herramienta emite, cancela, modifica, borra ni envía facturas. Todas
  llevan la marca de solo lectura; `check_cfdi_status` además lleva la marca de servicio
  externo, porque consulta al SAT.
- Archivos: el servidor solo lee dentro de `CFDI_DATA_DIR`, más los dos archivos de la copia
  69-B. Un archivo cuya ruta real queda fuera de la carpeta se omite, y los archivos de la
  copia deben ser archivos normales (nunca se sigue un enlace).
- Los XML se tratan como datos no confiables. Un archivo con una declaración DTD o de
  entidades se rechaza con `defusedxml` antes de que `satcfdi` lo lea, y las respuestas del
  SAT se leen con `defusedxml`.
- Internet: solo lo usan `check_cfdi_status` (desactivada por omisión) y el comando de
  actualización, y solo hacia los dos servidores de `ALLOWED_HOSTS`: HTTPS, nombre de
  servidor exacto (sin distinguir mayúsculas y nunca por sufijo), una ruta fija, sin
  redirecciones, sin reintentos, sin proxy tomado del entorno, con tiempos límite y plazo
  total, y con topes de tamaño en la respuesta ya descomprimida.
- Topes: tamaño y cantidad de archivos de la carpeta; cada respuesta limita sus listas,
  advertencias y textos, e indica cuántos elementos quedaron fuera.
- El texto copiado del XML, de nombres de archivo, del archivo 69-B o de la respuesta del SAT
  va solo en campos cuyo nombre empieza con `untrusted_`, con una nota de que es un dato y no
  una instrucción.
- El proyecto nunca usa la e.firma, el CSD, llaves privadas ni contraseñas, y nunca descarga
  facturas de forma masiva desde el SAT.
- Las pruebas nunca usan internet.

Detalles: [docs/PLAN.md](docs/PLAN.md) §7 y §8.

## Limitaciones

- Fuera del alcance de v0.1: descarga masiva desde el SAT (requiere e.firma); emitir, cancelar
  o modificar facturas; conciliación bancaria; CFDI de nómina (N) y de traslado (T); importes
  en monedas distintas de MXN (las cuentas por cobrar se calculan solo en MXN: una factura PPD
  en otra moneda queda fuera, con una advertencia); conexión remota por HTTP u OAuth;
  interfaces web o de WhatsApp.
- Una factura sustituida (TipoRelacion 04) se detecta y se señala, pero no se rastrea.
- La antigüedad se cuenta en días desde la fecha de emisión. No son días vencidos: el CFDI no
  trae fecha de vencimiento.
- Una nota de crédito que relaciona varias facturas no se aplica a ninguna de ellas.
- Los criterios de cuentas por cobrar (notas de crédito, anticipos, sustitución, manejo de
  PUE, antigüedad desde la emisión) todavía no los valida un contador (docs/PLAN.md §13,
  punto 5). Cada resultado de `ar_aging` lo indica.
- `list_invoices` devuelve como máximo 200 facturas por consulta; todavía no hay paginación.

## Desarrollo

- Pruebas: `.venv/bin/pytest -q`. Un bloqueo en las pruebas impide cualquier conexión a
  internet.
- Revisión y formato del código: `.venv/bin/ruff check .` y `.venv/bin/ruff format .`.
- Datos sintéticos: `.venv/bin/python scripts/generate_synthetic.py` vuelve a generar
  `data/synthetic` idéntico, byte por byte, con `expected.json` como resultado esperado. En el
  repositorio solo hay datos sintéticos.
- Evaluaciones: la capa 1, `.venv/bin/python evals/run_tool_evals.py`, revisa los resultados
  de las herramientas para preguntas en español, sin modelo ni internet (ver
  [evals/README.md](evals/README.md)). La capa 2, `.venv/bin/python -m evals.layer2`, califica
  las respuestas de un modelo real a través de la API de Claude; cuesta dinero, nunca corre en
  las pruebas y se ejecuta a mano.
- Plan y auditorías: [docs/PLAN.md](docs/PLAN.md) y las auditorías de cada etapa en
  [docs/audits/](docs/audits/).

## Licencia

MIT. Ver [LICENSE](LICENSE).
