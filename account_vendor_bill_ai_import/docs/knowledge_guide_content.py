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
<li>El asistente revisa los archivos, descarta duplicados, estima el costo y crea un <strong>lote</strong>.</li>
<li>Un proceso automático envía cada archivo a la IA, en segundo plano, y crea una factura en borrador por cada comprobante.</li>
<li>Al terminar, el usuario recibe un resumen; cada factura indica en su chatter qué controlar.</li>
</ol>
<h2>Importante: qué no hace esta versión</h2>
<ul>
<li><strong>Nunca confirma facturas</strong>: todas quedan en borrador hasta que una persona las revisa y confirma.</li>
<li><strong>No carga impuestos</strong> (IVA, percepciones, otros tributos): los informa en el chatter con importe y base para cargarlos a mano.
Por eso casi todas las facturas terminan como <em>Terminado con advertencias</em>.</li>
<li><strong>No crea proveedores</strong>: si el CUIT no existe en los contactos, la factura queda sin proveedor.</li>
<li><strong>No vincula</strong> notas de crédito con su factura original ni facturas con órdenes de compra:
informa las referencias leídas para hacerlo a mano.</li>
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
<p>Si se escribe un modelo que el módulo no tiene en su tabla de precios, el costo no se puede estimar y
el asistente siempre pide confirmar el costo antes de empezar.</p>
<p><strong>Nivel gratuito de Gemini</strong>: marcarlo si la clave de Gemini es del nivel gratuito. Los costos se muestran en cero.
Atención: Google usa el contenido enviado en el nivel gratuito para mejorar sus productos; no conviene usarlo con facturas reales.</p>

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

<h2>Límites de los lotes</h2>
""" + rows(
        ("Máximo de archivos por lote", "1000", "Si se suben más, el asistente divide la carga en varios lotes."),
        ("Tamaño máximo por archivo (MB)", "20", "Los archivos más grandes se ignoran."),
        ("Máximo de páginas por archivo", "20", "Los PDF con más páginas se ignoran. Una imagen cuenta como 1 página."),
        ("Archivos por ejecución programada", "10", "Cuántos archivos toma cada ejecución del proceso automático."),
        ("Llamadas a la IA en paralelo", "4", "Cuántos archivos se leen a la vez."),
        ("Umbral de confirmación de costo (USD)", "5,00", "Si el costo estimado lo supera, hay que confirmarlo antes de empezar."),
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
""",
)

WIZARD = (
    "📤",
    "Asistente de importación y tipos de archivo",
    """
<h2>Dónde está</h2>
<p><strong>Contabilidad › Proveedores › Importar con IA</strong>
(o <strong>Facturación › Proveedores › Importar con IA</strong>).</p>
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
<strong>Costo estimado (USD)</strong>, <strong>Tiempo estimado (minutos)</strong> y cantidad de <strong>Lotes</strong>.</li>
<li>Si el costo estimado supera el umbral de los ajustes (o no se puede estimar), hay que marcar
<strong>Confirmo el costo estimado</strong>.</li>
</ul>
<p><strong>Volver</strong> permite cambiar los archivos; <strong>Iniciar importación</strong> crea el lote (o los lotes) y lo deja
en cola. Si la carga supera el <em>Máximo de archivos por lote</em>, se crean varios lotes.</p>
<p>El costo y el tiempo son <strong>estimaciones</strong>: el costo real de cada archivo se ve en el lote al terminar.</p>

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
<p>El lote tiene chatter: ahí quedan su creación (con el costo estimado y a qué servicio se envían los archivos),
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
        ("Terminado", "Factura creada sin nada para revisar."),
        ("Terminado con advertencias", "Factura creada; el chatter de la factura indica qué revisar."),
        ("Error", "No se pudo leer o no se pudo crear la factura; ver el motivo."),
        ("No es una factura", "La IA indicó que el documento no es un comprobante fiscal."),
        ("No procesable", "Varias facturas en un archivo, documento ilegible o incompleto."),
        ("Duplicado", "Ya existe la factura; el archivo queda vinculado a ella."),
        header=("Estado", "Significado"),
    ) + """
<p>Cada archivo muestra además el proveedor y modelo de IA usados, los tokens, el costo, la duración, los intentos y la
<strong>Respuesta de la IA</strong> (lo que la IA leyó, en formato JSON).</p>
<p><strong>Reprocesar respuesta guardada</strong>: en un archivo con error que tiene la respuesta de la IA guardada y no tiene factura,
vuelve a intentar crear la factura <strong>sin llamar de nuevo a la IA</strong> (sin costo). Útil, por ejemplo, después de
corregir un dato de configuración.</p>

<h2>Al terminar</h2>
<p>El lote publica en su chatter un resumen con el resultado de cada archivo, su factura y el costo total, y notifica al usuario que lo creó.</p>

<h2>Registro de llamadas a la IA</h2>
<p><strong>Contabilidad › Proveedores › Registro de llamadas a la IA</strong> (solo Administrador): una línea por cada llamada,
con usuario, archivo, proveedor y modelo, tokens, costo, duración y resultado. Sirve para controlar el gasto.</p>
""",
)

INVOICE = (
    "📄",
    "Qué factura se crea",
    """
<p>Por cada archivo leído como factura se crea <strong>una factura de proveedor en borrador</strong>. Nunca se confirma sola.</p>
<ul>
<li>Se crea <strong>en nombre del usuario que inició el lote</strong>, en la empresa del lote y en el diario elegido en el asistente:
valen sus permisos y reglas.</li>
<li>Se puede filtrar en la lista de facturas de proveedor con el filtro <strong>Importado con IA</strong>.</li>
</ul>

<h2>Qué datos se cargan</h2>
""" + rows(
        ("Tipo", "Nota de crédito → nota de crédito de proveedor. Factura o nota de débito → factura de proveedor."),
        ("Proveedor", "Se busca por <strong>CUIT</strong> en los contactos (con o sin guiones). Si no hay ninguno o hay varios, queda vacío y se avisa. No se crean contactos."),
        ("Tipo de documento y número", "Por el código ARCA del comprobante (por ejemplo, Factura A) y el punto de venta y número. "
         "Si el tipo no está disponible para ese proveedor y diario, o no se reconoce, el número se guarda en <em>Referencia</em> y se avisa."),
        ("Fecha de factura", "La fecha de emisión del comprobante (también la fecha contable)."),
        ("Vencimiento", "Si el comprobante lo indica, se carga y se quita el plazo de pago."),
        ("Moneda", "La del comprobante, si está activa en Odoo. Si no, la de la empresa, con aviso. La cotización es la de Odoo."),
        ("Líneas", "Descripción, cantidad, precio unitario y descuento de cada renglón, <strong>sin impuestos</strong> y sin producto. "
         "Si no se pueden leer renglones, se agrega una línea con el total de la factura."),
        ("Impuestos", "<strong>No se cargan</strong> en esta versión: cada IVA, percepción u otro tributo se informa en el chatter "
         "con su importe y base para cargarlo a mano."),
        header=("Dato", "Cómo se completa"),
    ) + """
<h2>Archivo y chatter</h2>
<ul>
<li>El <strong>archivo original</strong> queda adjunto a la factura y se ve en la vista previa al lado del formulario.</li>
<li>Primer mensaje: <em>Creada por la importación de facturas de proveedor con IA.</em>, con el enlace al lote, el nombre del archivo
y el servicio y modelo de IA usados.</li>
<li>Segundo mensaje (si hay advertencias): <em>Revisar antes de confirmar:</em> con la lista de todo lo que hay que controlar
(ver «Cuándo revisar la factura»).</li>
</ul>

<h2>Qué tiene que hacer el usuario</h2>
<ol>
<li>Abrir la factura (desde el lote o con el filtro <em>Importado con IA</em>).</li>
<li>Leer el mensaje <em>Revisar antes de confirmar</em> y comparar con el archivo adjunto.</li>
<li>Completar proveedor, tipo de documento o número si faltan.</li>
<li>Cargar los impuestos indicados (IVA en las líneas; percepciones y otros tributos en el resumen de impuestos al pie).</li>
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
<p>el archivo aparece como <em>Ya importado</em> en el asistente y como <em>Duplicado</em> en el lote, vinculado a la factura existente.
No se envía a la IA. Se controla en el asistente y otra vez justo antes de leerlo.</p>
<p>«Mismo archivo» significa exactamente el mismo contenido: una nueva foto o un nuevo escaneo del mismo comprobante es otro archivo
y se controla con el punto 2.</p>
<p>Si el mismo archivo aparece dos veces en una misma carga, el segundo se ignora.</p>

<h2>2. El mismo comprobante (después de leerlo)</h2>
<p>Con los datos leídos, si ya existe una factura de proveedor <strong>no cancelada</strong> de la empresa con el mismo
<strong>proveedor, tipo de documento y número</strong> (o con el mismo número en la referencia, si no se pudo determinar el tipo),
no se crea otra: el archivo queda <em>Duplicado</em> con el motivo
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
si hace falta (referencias en el comprobante: …).</em> El usuario busca la factura original y la vincula o concilia a mano.</li>
<li><strong>Orden de compra</strong>: <em>Orden de compra en el comprobante: … La factura no está vinculada a ella; contrólela a mano.</em>
La vinculación automática con órdenes de compra está prevista en una versión posterior.</li>
<li><strong>Remitos y otras referencias</strong>: <em>Otras referencias en el comprobante: …</em>, a modo informativo.</li>
</ul>
<p>Como cualquier dato leído por la IA, la referencia puede tener errores de lectura: controlarla contra el archivo adjunto.</p>
""",
)

REVIEW = (
    "✅",
    "Cuándo revisar la factura",
    """
<p>Toda factura importada debe revisarse antes de confirmarla. Cuando el módulo detecta algo puntual, lo escribe en el chatter de la
factura bajo <em>Revisar antes de confirmar:</em> y el archivo queda como <em>Terminado con advertencias</em>.
Estos son los avisos posibles y qué hacer con cada uno:</p>

<h2>Proveedor</h2>
""" + rows(
        ("<em>Ningún contacto tiene el CUIT … ; cargue el proveedor a mano.</em>", "Crear el contacto (o corregir su CUIT) y elegirlo en la factura."),
        ("<em>Varios contactos tienen el CUIT … ; el proveedor quedó vacío.</em>", "Elegir el correcto y revisar los contactos repetidos."),
        ("<em>La factura no muestra el CUIT del proveedor (…); cargue el proveedor a mano.</em>", "Elegir el proveedor a mano (frecuente en facturas del exterior)."),
        ("<em>Falta el CUIT del proveedor o su dígito verificador es inválido.</em>", "Verificar el CUIT contra el comprobante: puede ser un error de lectura."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Tipo de documento y número</h2>
""" + rows(
        ("<em>El tipo de documento … no está disponible para este proveedor y diario; cargue el tipo de documento y el número a mano.</em>",
         "Revisar la condición frente al IVA del proveedor y el diario; cargar tipo y número (el número quedó en Referencia)."),
        ("<em>No se pudo determinar el tipo de documento; cárguelo a mano.</em>", "Elegir el tipo de documento y pasar el número desde Referencia."),
        ("<em>El número de documento … tiene un formato inesperado; cárguelo a mano.</em>", "Cargar punto de venta y número a mano."),
        ("<em>No se pudo identificar el documento como factura o nota de crédito; revíselo.</em>", "Verificar si es factura, nota de crédito o de débito, y el tipo de la factura en Odoo."),
        ("<em>La letra de la factura no es coherente con la condición frente al IVA del proveedor.</em>", "Verificar la letra (A, B, C…) y la condición frente al IVA del contacto."),
        ("<em>El punto de venta o el número tienen un formato inesperado.</em>", "Comparar con el comprobante."),
        ("<em>El código de autorización (CAE / CAEA) no tiene 14 dígitos.</em>", "Verificar el CAE impreso; puede ser un error de lectura o un comprobante dudoso."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Importes, impuestos y moneda</h2>
""" + rows(
        ("<em>Impuesto no cargado: … importe …, base … Cárguelo en las líneas de la factura / en el resumen de impuestos al pie de la factura.</em>",
         "<strong>Aparece en casi todas las facturas</strong>: cargar el IVA en las líneas y las percepciones u otros tributos al pie."),
        ("<em>… está incluido en los precios de las líneas y no se discriminó.</em>", "Factura B o C con impuesto incluido: decidir cómo registrarlo."),
        ("<em>El total de la factura cargada (…) difiere del total del comprobante (…).</em>", "Normal mientras falten los impuestos; después de cargarlos el total debe coincidir."),
        ("<em>En la propia factura, las líneas más los impuestos no suman el total.</em>", "El comprobante (o su lectura) no cierra: controlar renglón por renglón."),
        ("<em>La línea «…» no tiene importe; complétela.</em>", "Cargar el precio de esa línea."),
        ("<em>No se pudieron leer las líneas; se agregó una línea con el total de la factura.</em>", "Separar en renglones si hace falta; la línea incluye impuestos."),
        ("<em>La moneda … no está activa; la factura se creó en la moneda de la empresa.</em>", "Activar la moneda o corregir importes y moneda a mano."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Otros controles</h2>
""" + rows(
        ("<em>El CUIT del receptor en la factura no es el CUIT de la empresa; verifique que la factura esté dirigida a esta empresa.</em>",
         "Puede ser una factura de otra empresa del grupo o de un tercero: no confirmarla sin verificar."),
        ("<em>Falta la fecha de la factura o es futura.</em>", "Cargar o corregir la fecha."),
        ("<em>Confianza baja de la IA en: … Contrólelos contra el original.</em>", "La IA no estaba segura de esos datos (por ejemplo, una foto borrosa): compararlos con el archivo."),
        ("<em>Nota de la IA: …</em>", "Observaciones de la IA sobre el comprobante (por ejemplo, una parte tapada o ilegible)."),
        ("<em>Nota de crédito: no está vinculada a la factura original; vincúlela a mano si hace falta (referencias en el comprobante: …).</em>",
         "Buscar la factura original indicada y vincularla o conciliarla con la nota de crédito."),
        ("<em>Orden de compra en el comprobante: … La factura no está vinculada a ella; contrólela a mano.</em>",
         "Controlar la factura contra esa orden de compra (cantidades y precios)."),
        ("<em>Otras referencias en el comprobante: …</em>", "Informativo (remitos, referencia del cliente): usarlo para controlar la entrega."),
        header=("Aviso", "Qué hacer"),
    ) + """
<h2>Revisar siempre, aunque no haya avisos</h2>
<ul>
<li>Que el archivo adjunto sea el comprobante correcto y el proveedor el que corresponde.</li>
<li>Las cuentas contables de las líneas (el módulo no elige productos ni cuentas específicas).</li>
<li>Los impuestos y que el total coincida con el comprobante.</li>
<li>La imputación de período (fecha contable) según el cierre vigente.</li>
</ul>
<h2>Archivos que no generan factura</h2>
<ul>
<li><em>No es una factura</em>: comprobar que realmente no lo sea; si lo es, cargarla a mano.</li>
<li><em>No procesable</em>: dividir el PDF con varias facturas o conseguir una copia legible y volver a importarla.</li>
<li><em>Error</em>: leer el motivo; usar <strong>Reintentar archivos con error</strong> en el lote o, si tiene respuesta guardada,
<strong>Reprocesar respuesta guardada</strong>.</li>
<li><em>Duplicado</em>: abrir la factura vinculada y verificar que sea la misma.</li>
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
<li>Las facturas se crean siempre en borrador y con los permisos del usuario que inició el lote.</li>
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
