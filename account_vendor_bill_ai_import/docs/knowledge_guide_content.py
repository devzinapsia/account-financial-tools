# Content of the Knowledge guide of account_vendor_bill_ai_import (Spanish, user-facing).
# Each entry: (icon, title, html body). The first one is the root article, the rest its children.
# Rebuild the ZIP with build_knowledge_guide.py (see README.rst in this folder).

T = '<table class="table table-bordered"><tbody>%s</tbody></table>'


def rows(*items, header=None):
    head = "".join("<th>%s</th>" % h for h in header) if header else ""
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in row) for row in items)
    return T % (("<tr>%s</tr>" % head if head else "") + body)


ROOT = (
    "🧾",
    "Importación de facturas de proveedor con IA",
    """
<p>El módulo <strong>Importación de facturas de proveedor con IA</strong> lee facturas de proveedor
(PDF, fotos o escaneos) con un servicio de inteligencia artificial y crea las facturas de proveedor
en <strong>borrador</strong>, con el archivo original adjunto y la lista de lo que hay que revisar
antes de confirmarlas.</p>
<h2>Cómo funciona, en pocas palabras</h2>
<ol>
<li>Un administrador elige el servicio de IA y carga su clave en los ajustes.</li>
<li>El usuario sube uno o muchos archivos (o un ZIP) con el asistente <strong>Importar con IA</strong>.</li>
<li>El asistente revisa los archivos, descarta duplicados, estima el tiempo y crea un <strong>lote</strong>.</li>
<li>Hasta 3 archivos se leen en el momento; las cargas más grandes las procesa un proceso automático, en segundo plano.
Por cada comprobante se crea una factura en borrador.</li>
<li>Al terminar, el usuario recibe un resumen; cada factura indica en su chatter qué controlar.</li>
</ol>
<h2>Importante</h2>
<ul>
<li>Por defecto <strong>no confirma facturas</strong>: quedan en borrador hasta que una persona las revisa. Se puede configurar para que
confirme solas las que no tienen nada que requiera revisión.</li>
<li>Carga IVA, percepciones y otros tributos; da de alta los proveedores nuevos (con el padrón de ARCA si está el módulo de ADHOC).</li>
<li><strong>Aprende de las facturas anteriores del proveedor</strong> (solo de las de fecha igual o anterior a la del comprobante):
producto, cuenta, tipo de documento, término de pago, posición fiscal y analítica (informativa, o a revisar si así se configura). Nunca da de alta productos. Si el proveedor factura varios servicios por mes
(por ejemplo telefonía e internet), los distingue por los números de cliente, cuenta o contrato impresos en el comprobante.</li>
<li>Con el módulo de Compras, <strong>vincula la factura con la orden de compra</strong> que coincide en artículos y cantidades.
No vincula notas de crédito con su factura original.</li>
</ul>
<h2>Contenido de este instructivo</h2>
<ul>
<li>Configuración y modelos de IA</li>
<li>Asistente de importación y tipos de archivo</li>
<li>Lotes, procesamiento y reintentos</li>
<li>Qué factura se crea</li>
<li>Duplicados y referencias a otros comprobantes</li>
<li>Cuándo revisar la factura</li>
<li>Seguridad y privacidad</li>
</ul>
""",
)

CONFIG = (
    "⚙️",
    "Configuración y modelos de IA",
    """
<h2>Dónde se configura</h2>
<p><strong>Contabilidad › Configuración › Ajustes</strong> (en bases sin Contabilidad completa:
<strong>Facturación › Configuración › Ajustes</strong>), bloque
<strong>Importación de facturas de proveedor con IA</strong>, debajo de la localización argentina.
La configuración es <strong>por empresa</strong>: en multiempresa, se configura con cada empresa activa.</p>
<p>El bloque solo lo ven los usuarios con el permiso <strong>Administrador</strong> de la importación con IA
(y, como todos los ajustes, hace falta poder entrar a Ajustes).</p>

<h2>Proveedor y modelo de IA</h2>
<p>En <strong>Proveedor de IA</strong> se elige el servicio que lee las facturas. Cada uno tiene su modelo por defecto,
que se puede cambiar escribiendo el nombre de otro modelo del mismo servicio:</p>
""" + rows(
        ("Anthropic (Claude)", "Modelo de Anthropic", "<code>claude-haiku-5-5</code>"),
        ("OpenAI", "Modelo de OpenAI", "<code>gpt-6-luna</code>"),
        ("Google Gemini", "Modelo de Gemini", "<code>gemini-3.5-flash-lite</code>"),
        header=("Proveedor de IA", "Campo", "Modelo por defecto"),
    ) + """
<p>El módulo no calcula costos: registra los <strong>tokens</strong> que usó cada llamada, y el costo es el que figura en la
factura del proveedor de IA.</p>
<p><strong>Gemini</strong>: los ajustes avisan que, en el nivel gratuito, Google usa el contenido enviado para mejorar sus
productos; no conviene usarlo con facturas reales.</p>

<h2>Clave de API</h2>
<ul>
<li>Cada servicio tiene su campo <strong>Nueva clave de API de …</strong>: se escribe la clave y se guardan los ajustes.</li>
<li>La clave <strong>nunca se vuelve a mostrar</strong>. Los ajustes solo indican <em>Hay una clave guardada.</em>
Para cambiarla se escribe una nueva encima; <strong>Quitar clave</strong> la borra.</li>
<li>La clave se guarda <strong>encriptada</strong> en la base. No aparece en registros, mensajes, errores ni exportaciones.</li>
</ul>
<h3>Secreto de encriptación</h3>
<ul>
<li>Si el servidor tiene la opción <code>ai_import_encryption_key</code> en el archivo de configuración de Odoo
(o la variable de entorno <code>ODOO_AI_IMPORT_ENCRYPTION_KEY</code>), se usa ese secreto: un backup de la base
<strong>solo</strong> no alcanza para leer las claves. Es lo recomendado en servidores propios.</li>
<li>Si no (por ejemplo en odoo.sh), se usa el secreto propio de la base de datos. La clave no se puede leer desde la
columna, las exportaciones ni consultas SQL, pero un backup completo contiene lo necesario para desencriptarla.</li>
<li>Si el secreto cambia (base copiada, nueva opción en el servidor), la clave guardada deja de poder leerse:
el asistente avisa <em>No se puede leer la clave de API guardada del proveedor de IA…</em> y hay que volver a escribirla.</li>
</ul>
<h3>Bases neutralizadas (staging / pruebas)</h3>
<p>Cuando una base se neutraliza (por ejemplo, un staging de odoo.sh creado desde producción) las claves de API se
<strong>borran</strong> y los lotes en cola o en proceso quedan <strong>pausados</strong>. Así una copia nunca llama a la IA
con la clave de producción ni gasta su crédito. Para probar en esa copia, cargar una clave de prueba.</p>

<h2>Facturas importadas</h2>
""" + rows(
        ("Facturas importadas", "Dejar en borrador",
         "<em>Dejar en borrador</em>: toda factura espera a que una persona la revise y confirme. "
         "<em>Confirmar cuando nada requiere revisión</em>: se confirman solas las facturas sin avisos de severidad «Requiere revisión»; "
         "las demás, o las que fallan al confirmar, quedan en borrador con el motivo."),
        ("Tolerancia de importes", "1,00",
         "Diferencia máxima aceptada entre la factura cargada y el comprobante (total e IVA). Dentro de ella el IVA se ajusta al impreso; "
         "si se supera, la factura requiere revisión."),
        ("Revisar la analítica aprendida de facturas anteriores", "No",
         "Si se marca, una factura cuya analítica se tomó de las facturas anteriores del proveedor requiere revisión y no se "
         "confirma sola. Si no, solo se informa."),
        header=("Campo", "Por defecto", "Para qué sirve"),
    ) + """
<h2>Límites de los lotes</h2>
""" + rows(
        ("Máximo de archivos por lote", "1000", "Si se suben más, el asistente divide la carga en varios lotes."),
        ("Tamaño máximo por archivo (MB)", "20", "Los archivos más grandes se ignoran."),
        ("Máximo de páginas por archivo", "20", "Los PDF con más páginas se ignoran. Una imagen cuenta como 1 página."),
        ("Archivos por ejecución programada", "10", "Cuántos archivos toma cada ejecución del proceso automático."),
        ("Llamadas a la IA en paralelo", "4", "Cuántos archivos se leen a la vez."),
        header=("Campo", "Por defecto", "Para qué sirve"),
    ) + """
<h3>Parámetros técnicos</h3>
<p>En <strong>Ajustes › Técnico › Parámetros del sistema</strong> (modo desarrollador) se pueden ajustar, con el prefijo
<code>account_vendor_bill_ai_import.</code>:</p>
""" + rows(
        ("<code>cron_time_budget</code>", "300", "Segundos de trabajo de cada ejecución antes de ceder el turno."),
        ("<code>request_timeout</code>", "180", "Segundos máximos de espera de cada llamada a la IA."),
        ("<code>max_attempts</code>", "4", "Intentos ante errores temporales antes de marcar el archivo con error."),
        ("<code>stale_minutes</code>", "20", "Minutos tras los cuales un archivo «En proceso» interrumpido se vuelve a tomar."),
        ("<code>apply_seconds</code>", "10", "Segundos reservados por archivo para armar su factura (padrón, confirmación) al planificar cada ejecución."),
        ("<code>direct_max_files</code>", "3", "Cargas con hasta esta cantidad de archivos a leer se leen en el momento, sin cola (0: siempre en cola)."),
        ("<code>zip_max_total_mb</code>", "1024", "Tamaño total máximo de un ZIP descomprimido."),
        header=("Parámetro", "Por defecto", "Para qué sirve"),
    ) + """
<p>El módulo además respeta el límite de tiempo del servidor para las tareas programadas: acorta las esperas y los
reintentos para no superarlo.</p>

<h2>Permisos</h2>
<p>En el usuario, sección <strong>Importación de facturas de proveedor con IA</strong>:</p>
""" + rows(
        ("Usuario", "Puede usar <strong>Importar con IA</strong> y ve sus propios lotes. "
         "Además necesita permiso para crear facturas de proveedor (Facturación / Contabilidad)."),
        ("Administrador", "Ve todos los lotes de la empresa, el <strong>Registro de llamadas a la IA</strong> y los ajustes de la importación."),
        header=("Permiso", "Qué permite"),
    ) + """
<p>Al instalar el módulo, el administrador de la base recibe el permiso Administrador.</p>
<p>Para que se den de alta proveedores nuevos, el usuario que importa necesita además el permiso <strong>Creación de contactos</strong>.</p>

<h2>Padrón de ARCA (módulos de ADHOC)</h2>
<p>Si la base tiene el módulo <code>l10n_ar_edi_ux</code> de ADHOC, se instala solo el puente
<strong>Importación de facturas de proveedor con IA - padrón de ARCA</strong>: los proveedores nuevos se completan con el padrón
(razón social, domicilio, condición frente al IVA). Necesita un certificado de ARCA válido en la empresa. Si la consulta falla,
el proveedor queda con los datos del comprobante y la factura lo avisa.</p>

<h2>Órdenes de compra</h2>
<p>Si la base tiene el módulo Compras, se instala solo el puente <strong>Importación de facturas de proveedor con IA - órdenes de
compra</strong>, que agrega en estos ajustes la <strong>tolerancia de cantidades con la orden de compra</strong> (5 % por defecto):
cuánto puede superar la cantidad facturada a la pendiente de facturar de una línea de la orden.</p>
<p>Para identificar mejor los productos, cargar en cada producto el <strong>código del proveedor</strong> (pestaña Compra).</p>

<h2>Valores por defecto del contacto</h2>
<p>Si la base tiene el módulo <code>account_partner_defaults</code> (<em>Partner Financial Defaults</em>), se instala solo el puente
<strong>Importación de facturas de proveedor con IA - valores por defecto del contacto</strong>. La cuenta de gastos, los impuestos
de compra y el diario de compras por defecto cargados en el proveedor tienen prioridad sobre lo aprendido de facturas anteriores
y sobre el diario elegido en el asistente.</p>
""",
)

WIZARD = (
    "📤",
    "Asistente de importación y tipos de archivo",
    """
<h2>Dónde está</h2>
<p><strong>Contabilidad › Proveedores › Importar con IA</strong>
(o <strong>Facturación › Proveedores › Importar con IA</strong>), o el botón <strong>Importar con IA</strong>
arriba de la lista de facturas de proveedor.</p>
<p>Al pasar a la revisión y al iniciar la importación, el asistente controla que haya un proveedor de IA elegido,
una clave que se pueda leer y que el usuario pueda crear facturas de proveedor.</p>

<h2>Paso 1: Carga</h2>
<ul>
<li><strong>Diario de compras</strong>: solo se ofrecen los diarios de tipo <em>Compras</em> de la empresa actual;
por defecto, el primero. Todas las facturas del lote se crean en ese diario.</li>
<li><strong>Archivos</strong>: se suben uno o muchos archivos, o archivos ZIP.</li>
<li>Botón <strong>Siguiente</strong>.</li>
</ul>

<h2>Paso 2: Revisión</h2>
<p>El asistente revisa cada archivo, sin enviar nada todavía a la IA, y muestra:</p>
<ul>
<li>La lista <strong>Archivos a importar</strong>, con un estado por archivo:
<em>A leer</em>, <em>Ya importado</em> (con la factura existente) o <em>Ignorado</em> (con el motivo).</li>
<li>El resumen: <strong>Archivos a leer</strong>, <strong>Ya importado</strong>, <strong>Páginas</strong>,
<strong>Tiempo estimado (minutos)</strong> y cantidad de <strong>Lotes</strong>.</li>
</ul>
<p><strong>Volver</strong> permite cambiar los archivos; <strong>Iniciar importación</strong> crea el lote (o los lotes).</p>
<ul>
<li><strong>Hasta 3 archivos a leer</strong>: se leen en el momento (puede tardar un minuto); mientras tanto, el asistente muestra una barra de progreso estimada. Al terminar, una notificación
muestra el resultado (facturas creadas, comprobantes que ya existían, errores) y se abre la factura, o el lote si eran varios
archivos. Si la IA da un error temporal, ese archivo se reintenta en segundo plano.</li>
<li><strong>Más archivos</strong>: el lote queda en cola y se procesa en segundo plano; al terminar llega una notificación.
Si la carga supera el <em>Máximo de archivos por lote</em>, se crean varios lotes.</li>
<li>Si <strong>todos</strong> los archivos ya existen en Odoo, el asistente lo avisa y no hay nada que importar.</li>
</ul>
<p>El tiempo es una <strong>estimación</strong>. Los tokens que usó cada archivo se ven en el lote al terminar.</p>

<h2>Tipos de archivo</h2>
""" + rows(
        ("PDF", "Facturas electrónicas o escaneadas. Puede tener varias páginas (hasta el máximo configurado)."),
        ("JPG / PNG", "Fotos o escaneos. Cuentan como 1 página. Deben ser legibles y mostrar el comprobante completo."),
        ("ZIP", "Se descomprime y se importa cada PDF, JPG o PNG que contenga, también dentro de carpetas."),
        header=("Tipo", "Detalle"),
    ) + """
<ul>
<li>El tipo se detecta por el <strong>contenido</strong> del archivo, no por su extensión.</li>
<li><strong>Un comprobante por archivo.</strong> Original, duplicado y triplicado del mismo comprobante en un PDF cuentan
como uno solo. Un PDF con varias facturas distintas no se procesa: hay que dividirlo.</li>
<li>Remitos, presupuestos, órdenes de compra, recibos de pago o resúmenes de cuenta no son facturas:
la IA los marca como <em>No es una factura</em> y no se crea nada (el costo de esa lectura igual se paga).</li>
</ul>

<h2>Archivos ignorados y por qué</h2>
<p>Estos archivos no se envían a la IA ni tienen costo:</p>
<ul>
<li><em>Solo se admiten archivos PDF, JPG y PNG.</em></li>
<li><em>Archivo más grande que el tamaño máximo configurado.</em></li>
<li><em>Tiene más páginas que el máximo configurado.</em></li>
<li><em>El mismo archivo aparece más de una vez en esta carga.</em></li>
<li>Dentro de un ZIP: archivos ocultos o de sistema, <em>Ruta insegura dentro del archivo ZIP.</em>,
archivos con contraseña, <em>No se admiten archivos ZIP dentro de un archivo ZIP.</em> y archivos dañados.</li>
<li>Un ZIP entero se rechaza si está dañado, si tiene más de 5000 archivos (<em>El archivo ZIP tiene demasiados archivos.</em>)
o si descomprimido supera 1024 MB (<em>El archivo ZIP descomprimido supera el tamaño total permitido.</em>).</li>
</ul>
""",
)

BATCHES = (
    "📦",
    "Lotes, procesamiento y reintentos",
    """
<h2>Dónde se ven</h2>
<p><strong>Contabilidad › Proveedores › Lotes de importación con IA</strong>. Cada usuario ve sus lotes;
el Administrador ve todos los de la empresa. Filtros: <em>Mis lotes</em>, por estado y por proveedor de IA; agrupación por estado.</p>
<p>El lote tiene chatter: ahí quedan su creación (con las páginas a leer y a qué servicio se envían los archivos),
las pausas, cancelaciones y el resumen final.</p>

<h2>Estados del lote</h2>
""" + rows(
        ("En cola", "Esperando el proceso automático."),
        ("En proceso", "Leyendo archivos."),
        ("Pausado", "Detenido por el usuario o porque la IA rechazó la clave o no hay crédito."),
        ("Terminado", "Todos los archivos tienen un resultado."),
        ("Cancelado", "Detenido definitivamente; los pendientes no se procesan."),
        header=("Estado", "Significado"),
    ) + """
<h2>Botones</h2>
<ul>
<li><strong>Pausar</strong> / <strong>Reanudar</strong>: detiene o retoma el lote. Lo ya procesado se conserva.</li>
<li><strong>Cancelar</strong>: pide confirmación; los archivos pendientes no se procesarán.</li>
<li><strong>Reintentar archivos con error</strong>: vuelve a poner en cola los archivos con error (se vuelve a pagar su lectura).</li>
<li>Botón inteligente <strong>Facturas de proveedor</strong>: abre las facturas creadas por el lote.</li>
</ul>

<h2>Cómo se procesa</h2>
<ul>
<li>Un proceso automático corre cada 5 minutos y además se dispara al iniciar, reanudar o reintentar un lote.</li>
<li>Cada ejecución toma unos pocos archivos (<em>Archivos por ejecución programada</em>) y los lee en paralelo
(<em>Llamadas a la IA en paralelo</em>). Cada archivo se guarda apenas termina: un corte no hace perder lo ya hecho.</li>
<li>Si una ejecución se interrumpe, los archivos que quedaron <em>En proceso</em> se vuelven a tomar después de unos minutos;
si se interrumpe varias veces, el archivo queda con error <em>El procesamiento se interrumpió varias veces.</em></li>
</ul>

<h2>Errores y reintentos automáticos</h2>
<ul>
<li><strong>Errores temporales</strong> (servicio saturado, límite de velocidad, demoras): el archivo se reintenta solo,
esperando cada vez más (campo <em>Reintentar después de</em>), hasta 4 intentos. Después queda en <em>Error</em>.</li>
<li><strong>Clave inválida o sin crédito</strong>: el lote se <strong>pausa</strong> y el usuario recibe el aviso
<em>Lote pausado: el proveedor de IA rechazó la llamada…</em>. Corregir la clave o el crédito en los ajustes y pulsar <strong>Reanudar</strong>.</li>
<li><strong>Respuesta inválida</strong> o factura que no se pudo crear: el archivo queda en <em>Error</em> con el motivo.</li>
</ul>

<h2>Estados de cada archivo</h2>
""" + rows(
        ("Pendiente", "Todavía no se leyó (o espera un reintento)."),
        ("En proceso", "Se está leyendo."),
        ("Terminado", "Factura creada sin nada que requiera revisión (puede tener avisos informativos)."),
        ("Terminado con advertencias", "Factura creada con puntos que requieren revisión; el chatter de la factura los indica."),
        ("Error", "No se pudo leer o no se pudo crear la factura; ver el motivo."),
        ("No es una factura", "La IA indicó que el documento no es un comprobante fiscal."),
        ("No procesable", "Varias facturas en un archivo, documento ilegible o incompleto."),
        ("Ya existía", "Ya existe la factura; el archivo queda vinculado a ella."),
        header=("Estado", "Significado"),
    ) + """
<p>Cada archivo muestra además el proveedor y modelo de IA usados, los tokens, la duración, los intentos y la
<strong>Respuesta de la IA</strong> (lo que la IA leyó, en formato JSON).</p>
<p><strong>Reprocesar respuesta guardada</strong>: en un archivo con error que tiene la respuesta de la IA guardada y no tiene factura,
vuelve a intentar crear la factura <strong>sin llamar de nuevo a la IA</strong> (sin costo). Útil, por ejemplo, después de
corregir un dato de configuración.</p>

<h2>Al terminar</h2>
<p>El lote publica en su chatter un resumen con el resultado de cada archivo, su factura (con su estado: borrador o publicado),
y notifica al usuario que lo creó.</p>

<h2>Resultados de la importación</h2>
<p><strong>Contabilidad › Reportes › Resultados de la importación con IA</strong>: gráfico y tabla dinámica de los archivos
importados, por mes, estado, proveedor, estado de la factura, usuario y proveedor de IA. Muestra cuántos puntos a revisar
tuvo cada factura, cuáles se <strong>confirmaron automáticamente</strong> (filtro del mismo nombre).
Un archivo duplicado apunta a la factura que ya existía, así que muestra el proveedor y el estado de esa factura; el filtro
<strong>Factura publicada</strong> cuenta solo los archivos que crearon su factura.</p>

<h2>Registro de llamadas a la IA</h2>
<p><strong>Contabilidad › Proveedores › Registro de llamadas a la IA</strong> (solo Administrador): una línea por cada llamada,
con usuario, archivo, proveedor y modelo, tokens, duración y resultado, también como tabla dinámica y gráfico.
Sirve para controlar el consumo (los tokens se comparan con la factura del proveedor de IA) y para medir la duración real por llamada, los errores y los límites de uso de cada
proveedor antes de cambiar los parámetros técnicos de los lotes.</p>

<h2>API por lotes de los proveedores</h2>
<p>Anthropic, OpenAI y Google ofrecen una API por lotes que cuesta la mitad, pero puede tardar hasta 24 horas en
responder. Con los precios del script de comparación de proveedores (unos US$ 2,10 cada 800 facturas con Claude Haiku) el ahorro sería de alrededor de
US$ 1 cada 800 facturas, así que la importación usa llamadas normales en paralelo y las facturas aparecen en minutos.</p>
""",
)

INVOICE = (
    "📄",
    "Qué factura se crea",
    """
<p>Por cada archivo leído como factura se crea <strong>una factura de proveedor</strong>. Según el ajuste
<strong>Facturas importadas</strong> queda siempre en borrador, o se confirma sola cuando no tiene nada que requiera revisión
(ver «Cuándo revisar la factura»).</p>
<ul>
<li>Se crea <strong>en nombre del usuario que inició el lote</strong>, en la empresa del lote y en el diario elegido en el asistente:
valen sus permisos y reglas.</li>
<li>Se puede filtrar en la lista de facturas de proveedor con el filtro <strong>Importado con IA</strong>.</li>
</ul>

<h2>Proveedor</h2>
<ol>
<li>Se busca por <strong>CUIT</strong> (con o sin guiones, con dígito verificador válido).</li>
<li>Si el CUIT no se encuentra o no se pudo leer, se busca por <strong>razón social</strong>, sin tener en cuenta mayúsculas,
acentos, puntuación ni la forma societaria («ACME S.A.» = «Acme SA»). Un contacto con otro CUIT nunca se toma por el nombre.
Encontrado por nombre siempre requiere revisión.</li>
<li>Si hay más de un contacto posible, <strong>no se asigna ninguno</strong> y se avisa.</li>
<li>Si no existe, <strong>se da de alta</strong> antes de crear la factura: razón social, CUIT, condición frente al IVA y domicilio
impresos en el comprobante. Con el módulo puente de ADHOC instalado (<em>padrón de ARCA</em>) se completa además con el padrón de ARCA.
Solo se da de alta con un CUIT válido, o si es un proveedor del exterior con nombre. Hace falta que el usuario tenga el permiso
<em>Creación de contactos</em>; si no lo tiene, la factura queda sin proveedor y se avisa.</li>
</ol>

<h2>Datos de la factura</h2>
""" + rows(
        ("Tipo", "Nota de crédito → nota de crédito de proveedor. Factura o nota de débito → factura de proveedor."),
        ("Tipo de documento y número", "Por el código ARCA del comprobante (por ejemplo, Factura A) y el punto de venta y número. "
         "Si el comprobante no trae código ARCA (por ejemplo, una factura del exterior), el tipo con el que se cargaron las "
         "facturas anteriores del proveedor: informativo si siempre fue el mismo, a revisar si se toma el más usado de varios. "
         "Si el tipo no está disponible para ese proveedor y diario (por ejemplo, el proveedor no tiene condición frente al IVA), "
         "el número se guarda en <em>Referencia</em> y se avisa."),
        ("Fechas", "Fecha de factura y contable = fecha de emisión. Vencimiento si el comprobante lo indica (se quita el plazo de pago). "
         "Fechas de servicio si figuran."),
        ("CAE / CAEA / CAI", "Modo, código y vencimiento de la autorización."),
        ("Moneda y cotización", "La moneda del comprobante, si está activa. La cotización impresa en el comprobante; si no tiene, "
         "la de Odoo a la fecha, con aviso."),
        ("Líneas", "Descripción, cantidad, precio unitario y descuento de cada renglón. El descuento se toma solo de una "
         "columna de descuento de los renglones: una bonificación nombrada en una descripción o impresa en un renglón aparte "
         "se carga como una línea con importe negativo. "
         "Si la cantidad por el precio no da el subtotal impreso (un ticket de combustible imprime el precio con impuestos; "
         "algunas facturas redondean el subtotal), se carga el <strong>subtotal impreso</strong> cuando es el que cuadra con los "
         "totales del comprobante (una unidad al subtotal si el precio no se puede redondear para darlo). "
         "Si no se pueden leer renglones, se agrega una línea con el total. "
         "Si el comprobante muestra varias alícuotas de IVA con su neto gravado pero los renglones (y las bonificaciones) no dicen "
         "qué alícuota llevan, como en las facturas de telefonía, se carga <strong>una línea por alícuota</strong> con su neto "
         "gravado, con el nombre de la línea de esa alícuota en la factura anterior del mismo servicio."),
        ("Mismo servicio", "La IA lee los números que identifican al cliente o al servicio (cliente, cuenta, contrato, suministro, "
         "línea). Las facturas anteriores del proveedor que comparten más de esos números son las del <strong>mismo servicio</strong>: "
         "se buscan en la respuesta guardada de las facturas importadas antes y en el texto del PDF adjunto a sus últimas 24 "
         "facturas. Si se encuentran, producto, cuenta, analítica e impuestos se aprenden solo de ellas. Si los números son "
         "los mismos en todas las facturas (por ejemplo, solo el número de cliente) y el proveedor carga sus facturas de "
         "distintas formas, se aprende como antes: es el caso de un servicio nuevo."),
        ("Producto", "Por el <strong>código de producto del proveedor</strong> (pestaña Compra del producto, proveedores) o por una línea "
         "<strong>idéntica</strong> de una factura anterior del proveedor. Si no se identifica, la línea queda solo con la descripción: "
         "<strong>nunca se crean productos</strong>."),
        ("Cuenta contable", "Si la línea no tiene producto, en este orden: la <strong>cuenta de gastos por defecto del proveedor</strong> "
         "(módulo de valores por defecto del contacto), la cuenta de las facturas anteriores del mismo servicio (si se "
         "identificó), la predicción de Odoo (con la app Contabilidad), la cuenta de una "
         "línea similar de facturas anteriores del proveedor, la única cuenta que usó el proveedor y, si no hay nada, la cuenta por defecto "
         "del diario (<strong>requiere revisión</strong>). Para un proveedor sin facturas anteriores, la predicción de Odoo solo compara con "
         "los nombres de las cuentas y también <strong>requiere revisión</strong>."),
        ("Término de pago y posición fiscal", "Si el comprobante no trae vencimiento y el proveedor no tiene término de pago propio, el de su "
         "última factura. Si no le corresponde una posición fiscal propia, la de su última factura."),
        ("Analítica, vehículo y proyecto", "Si esos campos existen en la base: los que tuvo la <strong>mayoría</strong> de las facturas "
         "anteriores en las líneas con el mismo producto, descripción o cuenta (no tener analítica también cuenta; si empatan, la "
         "factura más reciente). La analítica es <strong>informativa</strong>, salvo que en los ajustes se marque <em>Revisar la "
         "analítica aprendida de facturas anteriores</em>; vehículo y proyecto siempre <strong>requieren revisión</strong>. "
         "Así, una factura cargada sin analítica no "
         "cambia lo que enseñan las demás. Nunca se copian cuentas analíticas ni vehículos archivados."),
        ("Orden de compra", "Con el módulo puente de Compras: ver «Duplicados y referencias a otros comprobantes»."),
        ("Valores por defecto del proveedor", "Con el módulo <em>Partner Financial Defaults</em> (<code>account_partner_defaults</code>): "
         "su cuenta de gastos va primero; sus impuestos de compra se prefieren cuando el comprobante trae un impuesto de ese tipo "
         "(y su IVA se usa si no se pudo leer la alícuota); su diario de compras reemplaza al elegido en el asistente. "
         "Nunca se agrega un impuesto por defecto que el comprobante no muestra."),
        ("IVA", "Uno por línea, según su alícuota (21, 10,5, 27…) o tratamiento (exento, no gravado). En facturas B y C, "
         "<em>IVA no corresponde</em> en todas las líneas, como exige la localización; lo mismo en los tipos de documento sin IVA "
         "(por ejemplo, el de facturas del exterior), donde el IVA impreso aparte se suma a los renglones si así cuadra el total. Si el IVA calculado difiere del impreso "
         "dentro de la tolerancia, se ajusta al impreso."),
        ("Percepciones y otros tributos", "Percepciones de IVA, de IIBB por provincia, de Ganancias, municipales e impuestos internos: "
         "se agregan a <strong>todas las líneas</strong> y su importe se fija en el <strong>resumen de impuestos al pie</strong>, "
         "igual al impreso. Se prefiere el impuesto que usó el proveedor en las facturas anteriores del mismo servicio, y si no, "
         "en cualquier factura anterior. La provincia de cada percepción de IIBB se lee de su nombre o código de Convenio "
         "Multilateral (\"CF\", \"Capital Federal\" y \"AGIP\" son CABA), con el importe impreso para cada una."),
        header=("Dato", "Cómo se completa"),
    ) + """
<h2>Archivo y chatter</h2>
<ul>
<li>El <strong>archivo original</strong> queda adjunto a la factura y se ve en la vista previa al lado del formulario.</li>
<li>Primer mensaje: <em>Creada por la importación de facturas de proveedor con IA.</em>, con el enlace al lote, el nombre del archivo
y el servicio y modelo de IA usados.</li>
<li>Segundo mensaje (si hay avisos): <em>Revisar antes de confirmar:</em>, primero lo que <strong>Requiere revisión</strong> y
después lo que es <strong>Para su información</strong>.</li>
<li>En modo confirmar: <em>No se confirmó automáticamente: N puntos requieren revisión.</em>, o el motivo si la confirmación falló.</li>
</ul>

<h2>Qué tiene que hacer el usuario</h2>
<ol>
<li>Abrir las facturas en borrador (desde el lote o con el filtro <em>Importado con IA</em>).</li>
<li>Leer el mensaje <em>Revisar antes de confirmar</em> y comparar con el archivo adjunto.</li>
<li>Corregir lo que se indica (proveedor, tipo de documento, impuestos, importes).</li>
<li>Asignar cuentas o productos si corresponde, verificar que el total coincida con el comprobante y confirmar.</li>
</ol>
""",
)

DUPLICATES = (
    "🔁",
    "Duplicados y referencias a otros comprobantes",
    """
<p>El módulo mira <strong>hacia atrás</strong> (lo ya cargado en Odoo) para no crear la misma factura dos veces,
y además lee las referencias que el comprobante hace a otros documentos.</p>

<h2>1. El mismo archivo (antes de llamar a la IA, sin costo)</h2>
<ul>
<li>Si el <strong>mismo archivo</strong> ya se importó antes con este módulo (en la misma empresa y con una factura no cancelada), o</li>
<li>si el mismo archivo ya está <strong>adjunto a una factura de proveedor</strong> existente (por ejemplo, cargada a mano antes de usar el módulo),</li>
</ul>
<p>el archivo aparece como <em>Ya importado</em> en el asistente y como <em>Ya existía</em> en el lote, vinculado a la factura existente.
No se envía a la IA. Se controla en el asistente y otra vez justo antes de leerlo.</p>
<p>«Mismo archivo» significa exactamente el mismo contenido: una nueva foto o un nuevo escaneo del mismo comprobante es otro archivo
y se controla con el punto 2.</p>
<p>Si el mismo archivo aparece dos veces en una misma carga, el segundo se ignora.</p>

<h2>2. El mismo comprobante (después de leerlo)</h2>
<p>Con los datos leídos, si ya existe una factura de proveedor <strong>no cancelada</strong> de la empresa con el mismo
<strong>proveedor, tipo de documento y número</strong> (o con el mismo número en la referencia, si no se pudo determinar el tipo),
no se crea otra: el archivo queda <em>Ya existía</em> con el motivo
<em>Ya existe una factura de proveedor con el mismo proveedor, tipo y número.</em> y vinculado a ella.</p>
<ul>
<li>Este control necesita que el proveedor se haya encontrado por CUIT. Si el proveedor queda vacío, no se puede comparar: revisar a mano.</li>
<li>Las facturas <strong>canceladas</strong> no cuentan como duplicado: se puede volver a importar un comprobante cuya factura se canceló.</li>
</ul>

<h2>3. Referencias que el comprobante hace a otros documentos</h2>
<p>La IA también lee las referencias impresas en el comprobante:</p>
<ul>
<li>números de <strong>orden de compra</strong> («OC», «Orden de compra», «PO»);</li>
<li>números de <strong>remito</strong>, referencia del cliente;</li>
<li>en una <strong>nota de crédito</strong>, la factura original a la que se refiere.</li>
</ul>
<p>En esta versión estas referencias <strong>se informan pero no se vinculan</strong>: aparecen en el mensaje
<em>Revisar antes de confirmar:</em> de la factura (y completas en la <em>Respuesta de la IA</em> del archivo):</p>
<ul>
<li><strong>Nota de crédito</strong>: siempre se avisa <em>Nota de crédito: no está vinculada a la factura original; vincúlela a mano
si hace falta (referencias en el comprobante: …).</em> (Para su información.) El usuario busca la factura original y la vincula o
concilia a mano.</li>
<li><strong>Orden de compra</strong>: sin el módulo de Compras, <em>Orden de compra en el comprobante: … La factura no está vinculada a
ella; contrólela a mano.</em> (Requiere revisión.) Con Compras se instala solo el puente
<strong>Importación de facturas de proveedor con IA - órdenes de compra</strong>, que busca entre las órdenes confirmadas del
proveedor con cantidades pendientes de facturar (si el número de orden figura en el comprobante, primero entre esas):
<ul>
<li>una orden coincide si <strong>cada línea</strong> de la factura encuentra su línea en la orden, por producto, código de producto del
proveedor o descripción, con una cantidad que no supere la pendiente más la <strong>tolerancia</strong> (ajuste, 5 % por defecto);</li>
<li><strong>exactamente una</strong> orden: la factura se vincula (origen y líneas) y la orden cuenta esas cantidades como facturadas.
Para su información si todo coincidió por producto o código; requiere revisión si alguna línea coincidió solo por descripción
o si la orden vinculada no es la impresa en el comprobante;</li>
<li><strong>ninguna o varias</strong>: no se vincula y requiere revisión, con las órdenes revisadas y el motivo;</li>
<li>si el proveedor no tiene órdenes pendientes y el comprobante no muestra ninguna, no se avisa nada.</li>
</ul></li>
<li><strong>Remitos y otras referencias</strong>: <em>Otras referencias en el comprobante: …</em> (Para su información).</li>
</ul>
<p>Como cualquier dato leído por la IA, la referencia puede tener errores de lectura: controlarla contra el archivo adjunto.</p>
""",
)

REVIEW = (
    "✅",
    "Cuándo revisar la factura",
    """
<p>Cada aviso tiene una <strong>severidad</strong>:</p>
<ul>
<li><strong>Requiere revisión</strong>: una persona tiene que controlarlo. La factura <strong>nunca se confirma sola</strong> y el
archivo queda <em>Terminado con advertencias</em>.</li>
<li><strong>Para su información</strong>: no impide confirmar. El archivo queda <em>Terminado</em>.</li>
</ul>

<h2>Requiere revisión: proveedor</h2>
""" + rows(
        ("<em>Ningún contacto…</em> / <em>El CUIT del proveedor … no es válido y ningún contacto coincide con su nombre</em>", "Elegir o crear el proveedor."),
        ("<em>Varios contactos tienen el CUIT …</em> / <em>Varios contactos coinciden con el nombre del proveedor …</em>", "Elegir el correcto y revisar los contactos repetidos."),
        ("<em>El proveedor … se encontró por su nombre (…), no por su CUIT; contrólelo.</em>", "Confirmar que sea el proveedor correcto."),
        ("<em>Proveedor nuevo … creado con los datos impresos en el comprobante…</em>", "Revisar razón social, domicilio y condición frente al IVA del contacto nuevo."),
        ("<em>… no tiene permiso para crear contactos…</em>", "Crear el contacto y asignarlo en la factura."),
        ("<em>Falló la consulta al padrón de ARCA: …</em>", "El contacto quedó con los datos del comprobante; revisar o reintentar la consulta desde el contacto."),
        ("<em>Falta el CUIT del proveedor o su dígito verificador es inválido.</em>", "Verificar el CUIT contra el comprobante."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Requiere revisión: comprobante</h2>
""" + rows(
        ("<em>El tipo de documento … no está disponible…</em> / <em>El proveedor … no tiene tipo de responsabilidad AFIP…</em>",
         "Completar la condición frente al IVA del proveedor y cargar tipo y número (el número quedó en Referencia)."),
        ("<em>No se pudo determinar el tipo de documento…</em> / <em>El número de documento … tiene un formato inesperado…</em>", "Cargar tipo, punto de venta y número a mano."),
        ("<em>No se pudo identificar el documento como factura o nota de crédito; revíselo.</em>", "Verificar el tipo de comprobante."),
        ("<em>El CUIT del receptor en la factura no es el CUIT de la empresa…</em>", "Puede ser de otra empresa: no confirmar sin verificar."),
        ("<em>Falta la fecha de la factura o es futura.</em>", "Cargar o corregir la fecha."),
        ("<em>El código de autorización (CAE / CAEA) no tiene 14 dígitos.</em>", "Verificar el CAE impreso."),
        ("<em>Confianza baja de la IA en: …</em>", "Comparar esos datos con el archivo (por ejemplo, una foto borrosa)."),
        ("<em>Orden de compra en el comprobante: … La factura no está vinculada a ella…</em>", "Controlar la factura contra esa orden de compra."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Requiere revisión: importes e impuestos</h2>
""" + rows(
        ("<em>Impuesto no cargado: …, importe …, base … Cárguelo …</em>", "No se encontró un impuesto de compras para ese tributo o provincia: cargarlo a mano donde indica."),
        ("<em>No se pudo leer la provincia de …; se usó …, como en las facturas anteriores del proveedor.</em>", "Confirmar la provincia de la percepción."),
        ("<em>… la factura calcula … y el comprobante muestra …; revise las líneas y su IVA.</em>", "El IVA difiere más que la tolerancia: revisar alícuotas y precios."),
        ("<em>No se pudo leer la alícuota de IVA de: …</em> / <em>No hay un impuesto de IVA de compras con código ARCA …</em>", "Cargar el IVA en esas líneas."),
        ("<em>Tipo de documento …: el más usado en las facturas anteriores del proveedor; contrólelo.</em>", "Verificar el tipo de documento."),
        ("<em>El total de la factura cargada (…) difiere del total del comprobante (…).</em>", "Buscar la diferencia antes de confirmar."),
        ("<em>En la propia factura, las líneas más los impuestos no suman el total.</em>", "El comprobante (o su lectura) no cierra: controlar renglón por renglón."),
        ("<em>La línea «…» no tiene importe…</em> / <em>No se pudieron leer las líneas…</em>", "Completar o separar las líneas."),
        ("<em>La moneda … no está activa…</em> / <em>El comprobante no muestra cotización; se usó la cotización de Odoo…</em>", "Verificar moneda y cotización."),
        ("<em>No se pudo confirmar: …</em>", "La confirmación automática falló (por ejemplo, período bloqueado): corregir y confirmar a mano."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Requiere revisión: historial y órdenes de compra</h2>
""" + rows(
        ("<em>No se pudo aprender la cuenta de: …. Se usó la cuenta por defecto del diario…</em>", "Elegir la cuenta (o el producto) de esas líneas."),
        ("<em>Cuenta … sugerida por Odoo a partir de los nombres de las cuentas, porque el proveedor no tiene facturas anteriores…</em>", "Confirmar la cuenta: solo se comparó la descripción con los nombres de las cuentas."),
        ("<em>… Se usó el IVA de una línea similar de una factura anterior…</em>", "Verificar la alícuota contra el comprobante."),
        ("<em>Sugerido a partir de las facturas anteriores del proveedor para la línea …: vehículo … / proyecto …</em>", "Confirmar o cambiar el vehículo o proyecto."),
        ("<em>Analítica … para la línea …: como en la mayoría de las facturas anteriores del proveedor.</em> (si se marcó "
         "<em>Revisar la analítica aprendida</em>)", "Confirmar o cambiar la analítica."),
        ("<em>Ninguna orden de compra del proveedor coincide…</em> / <em>Varias órdenes de compra del proveedor coinciden…</em>", "Vincular a mano desde el campo de orden de compra de la factura, si corresponde."),
        ("<em>Vinculada a la orden de compra …, pero algunas líneas coincidieron solo por su descripción…</em>", "Controlar las líneas contra la orden."),
        ("<em>Vinculada a la orden de compra …, que no es la orden de compra impresa en el comprobante…</em>", "Verificar cuál es la orden correcta."),
        ("<em>… no tiene permiso para ver órdenes de compra…</em>", "Pedir el permiso o que otra persona la vincule."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Para su información</h2>
""" + rows(
        ("<em>Proveedor nuevo … creado y completado con el padrón de ARCA.</em>", "Nada; conviene darle un vistazo al contacto nuevo."),
        ("<em>Producto … identificado por …</em>", "Nada."),
        ("<em>Cuenta … para la línea …: predicha por Odoo / tomada de una línea similar / la única cuenta usada…</em>", "Nada; corregir si no corresponde."),
        ("<em>Aprendido de las facturas anteriores del proveedor del mismo servicio (…); la última es ….</em>", "Nada; si la "
         "factura de referencia no es del mismo servicio, corregir cuentas e impuestos."),
        ("<em>… se cargó una línea por alícuota en lugar de las líneas impresas (…).</em>", "Nada: el detalle de los renglones "
         "queda en el PDF adjunto."),
        ("<em>Término de pago … / Posición fiscal … tomado de la última factura del proveedor.</em>", "Nada."),
        ("<em>Tipo de documento … tomado de las facturas anteriores del proveedor.</em>", "Nada; corregir si no corresponde."),
        ("<em>Analítica … para la línea …: como en la mayoría de las facturas anteriores del proveedor.</em>", "Nada; corregir si "
         "no corresponde."),
        ("<em>La cantidad por el precio unitario no da el subtotal impreso de: …</em>", "Nada: se cargó el subtotal impreso, "
         "que es el que cuadra con los totales."),
        ("<em>El tipo de documento no discrimina IVA: el IVA impreso en el comprobante (…) se sumó a los importes de las líneas.</em>",
         "Nada: ese IVA no se computa como crédito fiscal y forma parte del costo."),
        ("<em>Vinculada a la orden de compra … (n líneas).</em>", "Nada."),
        ("<em>Cuenta … la cuenta de gastos por defecto del proveedor.</em> / <em>Diario …: el diario de compras por defecto del proveedor…</em> / "
         "<em>Se usó el IVA por defecto del proveedor…</em>", "Nada: es la configuración del contacto."),
        ("<em>Cotización tomada del comprobante: …</em>", "Nada."),
        ("<em>… está incluido en los precios de las líneas y no se discriminó.</em> (facturas B y C)", "Nada: el IVA de una factura B o C no se discrimina."),
        ("<em>Nota de la IA: …</em>", "Leerla: observaciones de la IA sobre el comprobante, en el idioma del usuario que importó (los datos leídos del comprobante quedan como están impresos)."),
        ("<em>Nota de crédito: no está vinculada a la factura original…</em>", "Vincular o conciliar con la factura original si hace falta."),
        ("<em>Otras referencias en el comprobante: …</em>", "Informativo (remitos, referencia del cliente)."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Revisar siempre, aunque no haya avisos</h2>
<ul>
<li>Que el archivo adjunto sea el comprobante correcto y el proveedor el que corresponde.</li>
<li>Las cuentas contables de las líneas, aunque se hayan aprendido del historial.</li>
<li>La imputación de período (fecha contable) según el cierre vigente.</li>
</ul>
<h2>Archivos que no generan factura</h2>
<ul>
<li><em>No es una factura</em>: comprobar que realmente no lo sea; si lo es, cargarla a mano.</li>
<li><em>No procesable</em>: dividir el PDF con varias facturas o conseguir una copia legible y volver a importarla.</li>
<li><em>Error</em>: leer el motivo; usar <strong>Reintentar archivos con error</strong> en el lote o, si tiene respuesta guardada,
<strong>Reprocesar respuesta guardada</strong>.</li>
<li><em>Ya existía</em>: abrir la factura vinculada y verificar que sea la misma.</li>
</ul>
""",
)

SECURITY = (
    "🔒",
    "Seguridad y privacidad",
    """
<h2>Los archivos se envían a un servicio externo</h2>
<p>Para leer las facturas, cada archivo se envía al servicio de IA elegido en los ajustes (Anthropic, OpenAI o Google),
un <strong>tercero</strong> fuera de Odoo. Antes de usar el módulo con datos reales, la empresa debe revisar las condiciones de uso y
retención de datos de ese servicio. El nivel gratuito de Gemini usa el contenido para mejorar los productos de Google.</p>
<p>El asistente y el chatter del lote indican a qué servicio se envían los archivos.</p>

<h2>La IA solo lee</h2>
<ul>
<li>La IA <strong>no tiene acceso a Odoo</strong>: solo recibe el archivo y devuelve los datos leídos en un formato fijo.</li>
<li>El contenido de una factura se trata como dato no confiable: un texto escrito en la factura no puede darle instrucciones al sistema.</li>
<li>Las facturas y los proveedores nuevos se crean con los permisos del usuario que inició el lote; una factura solo se confirma sola si el ajuste lo permite y no tiene nada que requiera revisión.</li>
</ul>

<h2>Claves y registros</h2>
<ul>
<li>Las claves de API se guardan encriptadas, nunca se muestran y no aparecen en registros, mensajes ni errores.</li>
<li>Las bases neutralizadas (copias de prueba) pierden las claves y pausan los lotes.</li>
<li>Cada usuario ve solo sus lotes; el Administrador ve los de su empresa y el registro de llamadas.</li>
</ul>
""",
)

ARTICLES = [ROOT, CONFIG, WIZARD, BATCHES, INVOICE, DUPLICATES, REVIEW, SECURITY]
