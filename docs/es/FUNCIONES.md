# Funciones en detalle

El [README](README.md) es la versión corta. Esta página detalla cada función. Versión en inglés: [docs/FEATURES.md](../FEATURES.md).

- [La corrida diaria](#la-corrida-diaria)
- [Encontrar ofertas](#encontrar-ofertas)
- [Ranking y filtros](#ranking-y-filtros)
- [Después de postular](#después-de-postular)
- [Mejorar tu perfil](#mejorar-tu-perfil)
- [Empresas y visitas](#empresas-y-visitas)
- [El panel](#el-panel)
- [Tu IA y su modo](#tu-ia-y-su-modo)
- [Copias, acceso directo y actualizaciones](#copias-acceso-directo-y-actualizaciones)

## La corrida diaria
Todos los días, a la hora que elijas, el harness:
1. **busca** ofertas nuevas a partir de tus búsquedas guardadas en SEEK (JSON de búsqueda), LinkedIn (páginas públicas), WA Government Jobs, ACT Government Jobs (RSS), Careers Vic, Queensland SmartJobs, I WORK FOR SA, NT Government Jobs, APSJobs, EthicalJobs y Gumtree Jobs (opcional, requiere permiso escrito). Lo hace sin navegador, sin iniciar sesión y sin IA.
   Para NT, añade `{"platform":"ntgov","keywords":"officer","location":"Darwin"}` a `searches`. La ubicación es opcional. Se leen el objetivo y la ficha pública, sin descargar adjuntos. Para postular, revisa si el aviso pide una cuenta de eRecruit, un correo a la agencia o visitar la página del programa.
2. **filtra** según tus reglas: títulos objetivo, nivel, años pedidos, requisitos de ciudadanía o habilitación y ubicación. Los títulos calzan con pequeñas variaciones ("web developer" también encuentra "Web/UI Developer"). Si un título es demasiado genérico, lee el aviso y lo deja si nombra tus habilidades principales.
3. **ordena** por **calce** (tus palabras clave en el aviso) más **probabilidad** (nivel del título, años pedidos, áreas que no son la tuya, credenciales o licencias que te faltan, lugares preferidos). Puedes subir o bajar una línea completa o algunos títulos.
4. **prepara** hasta 15 ofertas: un CV y una carta para cada una (docx y PDF), revisados para que no tengan cifras inventadas ni rompan tus reglas.
   **Documentos adaptados (opcional).** Actívalo en el panel (Perfil → Configuración de postulaciones) o con `job state <slug> tailor on`. Un redactor adapta el CV y la carta de cada oferta preparada a su aviso, y un revisor independiente corrige el borrador. No pueden cambiar cargos, fechas, empresas, estudios ni cifras. Todo lo que tiene nombre propio (un programa, una norma, un método) solo se nombra si el aviso lo pide o si es propio de ese tipo de cargo, y un borrador que no pasa las revisiones deja los documentos generales. Solo las ofertas adaptadas se envían solas, con el CV de esa oferta. Usa tu propio plan de Claude o Codex (`JOB_TAILOR_MAX`, 15 ofertas al día por defecto; `JOB_TAILOR_MODEL`). Anota lo que hiciste, usaste o conoces en `candidates/<slug>/experience.json`.
5. escribe una **carpeta del día** (`~/job-packages/<slug>/<fecha>/`, o `JOB_PACKAGE_DIR`). Tiene un resumen por oferta: qué es, por qué calza, la probabilidad, qué mirar y cómo postular ([ver un ejemplo](../sample-package.md), en inglés).

Después la corrida marca como sin respuesta las postulaciones sin noticias, escribe borradores de seguimiento y limpia las carpetas viejas:
- **Limpieza:** pasados 15 días borra los documentos de las ofertas a las que no postulaste.
- **Qué conserva:** los resúmenes, las carpetas de las postulaciones enviadas (o con resultado) y cualquier `interview.md`.

Las ofertas descartadas siguen visibles en el panel, con el motivo. Las que casi calzaron en la semana aparecen en *Maybe worth a look*, y rescatar una le enseña un título nuevo al filtro.

### Diseños del CV

Añade `"layout": "compact"` en el nivel superior de `docs/cv_<track>.json` del candidato o en `tailored/cv.json` para una sola postulación. Vuelve a generar el CV para aplicar el diseño al DOCX y al PDF.

- `classic` conserva el diseño original y se usa por defecto si omites el campo.
- `compact` reduce los márgenes y el espaciado y agrupa las habilidades en un párrafo para intentar que el CV ocupe una o dos páginas.
- `technical` coloca las habilidades antes del resumen y agranda el texto de las viñetas de experiencia y proyectos.

Los tres usan una columna y mantienen el contenido, las verificaciones y el máximo de tres páginas. Cualquier otro valor impide generar el CV. La carta queda igual.

## Encontrar ofertas

### Plan de búsqueda compartido

Añade el objeto opcional `search_plan` al nivel superior de `targets.json` para usar los mismos términos y zonas en varias plataformas.

```json
{
  "search_plan": {
    "window_days": 3,
    "locations": [
      {"id": "wa", "seek": "Western Australia WA", "linkedin": "Western Australia, Australia"},
      {"id": "sa", "seek": "Adelaide SA", "linkedin": "Adelaide, South Australia, Australia"}
    ],
    "terms": [
      {"keywords": "environmental", "track": "environmental", "max_pages": 3},
      {"keywords": "gis", "track": "gis"}
    ],
    "platforms": ["seek", "linkedin", "wagov"]
  }
}
```

Los identificadores de `track` deben existir en `tracks`. Cada zona puede tener una etiqueta `id` y un nombre de ubicación para cada plataforma que deba buscar allí. Un término puede añadir `"locations": ["wa"]` (ids de zona) para buscar solo allí y no gastar una página de resultados en cada ciudad. WA Government Jobs busca una vez por término porque su buscador abarca todo el estado. El plan agrupa las búsquedas con la misma plataforma, término y ubicación y usa el mayor límite de páginas. Las búsquedas de cada línea, configuradas con `searches`, pueden convivir con el plan o quedar sin configurar.

Primero se intenta leer la primera página de cada búsqueda. SEEK y LinkedIn pasan a la siguiente cuando la anterior trajo al menos 20 o 10 avisos distintos, respectivamente, y al menos cinco pasan el filtro de avisos conocidos y no aparecieron en una página anterior de la misma búsqueda. `max_pages` acepta de 1 a 5 y su valor predeterminado es 2. WA Government Jobs usa ese límite y se detiene al encontrar una página incompleta. El método de SEEK con navegador permite 15 páginas de resultados y 40 fichas de avisos por persona y por día. Si el cupo no alcanza para todas las primeras páginas, las búsquedas rotan entre días. Las páginas adicionales que no caben en el cupo quedan aplazadas. El informe diario indica cuántas páginas se leyeron por búsqueda.

`window_days` acepta de 1 a 14 y define el periodo que cubren las búsquedas del plan. SEEK redondea hacia arriba al siguiente periodo admitido y LinkedIn usa el periodo exacto. Si se omite, se usa el valor habitual de `max_age_days`. La vigencia de las ofertas preseleccionadas sigue dependiendo de `max_age_days`.

### Otras formas de encontrar ofertas

- **Lectura de Indeed y Jora Australia en Chrome (opcional).** En `candidates/<slug>/methods.json`, usa `{"indeed":{"read":"browser"},"jora":{"read":"browser"}}` para activar ambos portales, o incluye solo el que elijas. Añade búsquedas con `platform`, `keywords` y `location` en `targets.json`. Las alertas por correo son el método predeterminado y siguen disponibles al activar la lectura en Chrome. Indeed solo sirve para descubrir (título, empresa, lugar y fecha): su texto aparece solo tras un clic, que el ayudante nunca hace, así que abre el aviso de Indeed desde el reporte para leerlo; un aviso que Indeed repite en la misma página se lee una vez. Los avisos de Jora se leen dentro del cupo diario. Revisa las condiciones y el `robots.txt` de cada portal antes de activarlo, porque pueden restringir la lectura automatizada.
- Cada portal usa un perfil temporal de Chrome sin sesión y permite **8 páginas de resultados y 15 de avisos por persona y por día local**, con pausas de 6 a 10 segundos entre lecturas de una misma ejecución. La primera respuesta HTTP 403 o 429, verificación antibots, CAPTCHA o pantalla de inicio de sesión detiene ese portal hasta el siguiente día local para todas las personas que usan la misma carpeta de datos. `job doctor <slug>` comprueba las herramientas locales y muestra los cupos y bloqueos de los portales activados.
- **Búsquedas guardadas y alertas.** `job session <slug> alerts --file <dump.json>` compara una captura local de SEEK o LinkedIn con `targets.json` por palabras clave y ubicación. Con `--json` devuelve los filtros visibles y los cambios listos para la propuesta de objetivos. Revisa las búsquedas propuestas antes de incorporarlas. Si falta una alerta para una búsqueda, el informe sugiere activarla por correo. La persona crea o modifica la alerta en el portal.
- **Fuentes sugeridas.** `job sources-suggest <slug>` propone búsquedas sin guardarlas. Una URL como `https://apply.workable.com/acme/` en `employers` del track identifica una cuenta del ATS público de Workable. Solo se omiten búsquedas con la misma configuración. Indeed, Jora y Jobs by Workable MCP son conectores externos sin entrada de búsqueda.
- **I WORK FOR SA**. Empleo público de Australia Meridional. Filtra las ofertas del portal por palabras clave y, si quieres, por ubicación (`{"platform": "sagov", "keywords": "engineer", "location": "Adelaide"}`).
- **APSJobs (empleo público federal).** Añade `{"platform":"apsjobs","keywords":"data","state":["VIC"],"classification":["APS Level 6"],"max_pages":2}` a tus búsquedas. Cada página trae hasta 15 vacantes y el límite predeterminado es de dos páginas. También puedes filtrar por agencia (`department`) y ordenar con `sortBy`. Usa los valores de APSJobs y listas para estado, clasificación y agencia. La postulación se hace en el portal de la agencia. Del 17 de diciembre de 2026 al 4 de enero de 2027, APSJobs pausa la publicación de vacantes nuevas. Es normal que la búsqueda no devuelva resultados.
- **EthicalJobs** Para uso personal, revisa el §9 de las condiciones antes de activar esta fuente. Restringe la copia y distribución. Los botones llevan al sitio del empleador. Las ofertas por correo usan un formulario manual con reCAPTCHA v3 que puede exigir un CV. `{"platform":"ethicaljobs","keywords":"officer","locations":["Adelaide",10],"max_pages":2}`
- **Gumtree Jobs Australia (opcional).** Las páginas públicas de búsqueda y detalle permiten la lectura según `robots.txt`, pero las condiciones prohíben extraer datos sin permiso escrito. Tú decides si activar la fuente. Con permiso, añade `{"platform":"gumtree","keywords":"kitchen hand","location":"perth","max_pages":2}`. Perth ya tiene ID (3008303). Para otra ciudad, indica su nombre tal como aparece en la URL y añade `location_id` con los dígitos tras la `l` de `c9302l…`, antes de la `r` del radio. Omite ambos campos para buscar en todo el país. Por defecto lee una página, espera tres segundos entre solicitudes y se detiene ante un bloqueo. La lectura no requiere sesión. Envía tú el mensaje o la solicitud desde tu cuenta de Gumtree.

En claude.ai → Settings → Connectors, conecta Indeed, Jora o Jobs by Workable. El asistente busca según tus perfiles objetivo. El arnés nunca llama a estos conectores. Entre `discover` y `triage`, pasa la lista JSON de cada plataforma a `import_jobs(slug, platform, jobs)` o ejecuta `job import ana --platform indeed --file results.json`. Elige `indeed`, `jora` o `workable`. Usa `--file -` para leer de la entrada estándar. Cada oferta necesita identificador, título y enlace web.
- **Alertas de empleo por correo.** El ciclo diario con asistente puede leer dos días de alertas con tu conector de Gmail en modo de solo lectura y pasarlas a `import_alert_email`. Puedes importar exportaciones con `job alerts <slug> ingest --file alertas.mbox` (también `.eml` o `--dir <carpeta>`). El informe diario cuenta los avisos por portal. Si falta la descripción, abre el aviso desde el informe o el panel y guárdala con `job alerts <slug> describe <key> --file aviso.txt` antes de volver a filtrar. `job alerts <slug> suggest` indica en qué portales de tus objetivos aún no has importado alertas.
- **Tu cuenta de Jobs by Workable.** `/job-improve` compara tu perfil del conector con tus CV base mediante `workable_profile_review` o `job workable <slug> profile --file <perfil.json>`. Aprueba el texto exacto antes de que el asistente edite el perfil a través del conector. `/job-inbox` usa `workable_applications_review` o `job workable <slug> applications --file <postulaciones.json> --json` para proponer cambios de estado y nuevas entradas en el registro. Los cambios de estado aprobados pasan por `job inbox apply` y quedan respaldados por el conector de Workable. Cada revisión acepta hasta 200.000 bytes de JSON en UTF-8.
- **Más fuentes, sin scraping.** Sigue a empresas puntuales por sus feeds públicos en Greenhouse, Lever, Ashby, Workable, SmartRecruiters, PageUp o Dayforce, con una entrada como `{"platform": "lever", "company": "acme", "location": "Perth"}` en `targets.json`. Para PageUp, indica el portal del empleador, por ejemplo `{"platform": "pageup", "client": "513", "portal": "cw", "lang": "en", "keywords": "research fellow", "company": "Monash University"}`. También puedes sumar Adzuna con una clave gratuita (`JOB_ADZUNA_APP_ID` / `JOB_ADZUNA_APP_KEY`). `job doctor` muestra las fuentes. Un portal o país nuevo es un módulo chico: [ADDING-A-SOURCE.md](../ADDING-A-SOURCE.md) (en inglés).
- **Empresas que contratan en Australia.** Ejecuta `job ats-boards --niche gis` y pega una búsqueda en `searches` del perfil objetivo en `targets.json`. El [catálogo](../../reference/README.md#ats_boardsjson) recoge ofertas con ubicación australiana detectadas en las API públicas el 16 de diciembre de 2026. Las búsquedas abarcan todas las ubicaciones. En esas cinco API no encontramos portales de grandes consultoras de agua e ingeniería como GHD, Aurecon, Arup, WSP, Jacobs, Stantec y AECOM. La mayoría usa Workday, PageUp o sistemas propios. Consulta esos portales o configura alertas.
- **Feeds de Dayforce.** Agrega `{"platform": "dayforce", "client": "sydneywater", "keywords": "graduate", "company": "Sydney Water"}` a `targets.json`. Dayforce documenta este feed público por empresa. Los hosts www y regionales publican `Disallow: /` en `robots.txt` y los términos permiten el uso personal a ritmo humano. Actívalo por empresa si decides usar la [excepción para API documentadas](../ADDING-A-SOURCE.md#rules-these-are-not-optional).
- **Pega un link.** ¿Encontraste un aviso por tu cuenta? Pega el link en el panel, o el texto si la página no se puede leer, o ejecuta `job addlink <slug> <url>`. Lo puntúa, le prepara CV y carta y lo deja en *To apply*. Si tus reglas lo habrían descartado, te dice por qué.

### Working Holiday en Australia

Sustituye `ana` por el identificador de tu perfil. Revisa los cambios con el primer comando y aplícalos con el segundo si estás de acuerdo.

```sh
job track-preset ana working-holiday --dry-run
job track-preset ana working-holiday --apply
```

Se añade una línea de búsqueda al final de `targets.json`. Si ya existe `working-holiday`, se conserva intacta. Revisa las rutas del CV y de la carta que se copian de la línea principal (o de la primera) y comprueba que los documentos encajen. El cambio invalida los sellos vigentes de `targets` y `go-live`.

SEEK busca en toda Australia trabajo agrícola, recolección y empaque de fruta, cosecha, ayudantes de cocina, baristas, personal de barra y de sala, limpieza de habitaciones y otros espacios, peones, personal de almacén, asistentes de tienda y puestos polivalentes de hostelería. LinkedIn busca guías turísticos y personal de hostales. Se priorizan los empleos ocasionales y temporales sin excluir otros contratos. Puedes acotar la zona con `where` en SEEK o `location` en LinkedIn. Se mantienen las reglas de ubicación y experiencia del perfil.

La nota de preselección recuerda el límite habitual de seis meses por empleador y sus posibles excepciones. Para los 88 días de trabajo regional especificado, verifica por tu cuenta la actividad y el código postal. La plantilla no calcula la elegibilidad ni añade información sobre permisos de trabajo al CV o a la carta.

Puedes activar Gumtree Jobs con permiso escrito e importar ofertas de Indeed y Jora desde sus conectores oficiales o sus alertas por correo. Con tu firma de riesgo, el harness puede preparar una postulación con Indeed Apply hasta la revisión para que tú la envíes en Chrome. Backpacker Job Board se usa solo mediante alertas por correo porque muestra una verificación antibots.

## Indeed Apply

Los avisos con **Apply with Indeed** o **Easily apply** usan la postulación dentro de Indeed. Los botones que llevan al sitio del empleador conservan la ruta externa. En **Perfil → Métodos de acceso**, la persona puede activar Indeed Apply firmando `riesgo-indeed-indeed-apply`. El método viene desactivado porque Indeed restringe el uso automatizado y puede aplicar restricciones a la cuenta.

En una sesión local de MCP con Chrome conectado a Indeed, `browser_prepare_indeed` abre el aviso desde la búsqueda y pasa a la pestaña de Smart Apply. Usa el CV adaptado en PDF y las respuestas aprobadas. Si Indeed pide iniciar sesión, un código por correo o una verificación antibots, la persona toma el control. Las preguntas obligatorias sin respuesta aparecen en el panel. Al llegar a la revisión, el panel muestra **Lista para enviar en Indeed**. Revisa y envía en Chrome mientras la sesión local de MCP sigue abierta.

La captura del navegador cubrió la pantalla del CV. Los pasos de contacto, preguntas y revisión usan etiquetas genéricas y controles HTML estándar probados sin conexión con formularios sintéticos. Queda por verificar su diseño real, la navegación nativa del formulario y la conservación del borrador al cerrar Chrome. Los pasos sin reconocer quedan a cargo de la persona.

## Ranking y filtros
- **Elegibilidad para cargos a plazo fijo.** Si un aviso combina un requisito de ciudadanía o residencia permanente con una apertura explícita a personas con visa temporal para cargos a plazo fijo, puede pasar el filtro. La preselección, el resumen del paquete y el panel muestran una nota privada, y el aviso pierde 10 puntos en el ranking. La nota es solo para tu revisión.
- **Experiencia por encima de tu máximo.** Si el título coincide con una línea, el mínimo pedido resta 3 puntos por cada año sobre tu máximo configurado (hasta 15). El descuento aparece en el desglose. El filtro sigue descartando cargos que piden al menos el doble de tu máximo.
- **Revisar tus filtros.** `job targets check <slug>` revisa `targets.json` y avisa de:
  - frases que una exclusión deja inútiles;
  - frases que un track anterior siempre se lleva;
  - títulos aceptados pero siempre castigados;
  - CVs que faltan;
  - frases que ningún aviso reciente usó.

  `job nearmiss <slug>` lista los avisos que casi pasaron el filtro y las exclusiones que más descartan. Lo principal sale en el reporte de los lunes.
- **Prioridad como lista.** En `targets.json`, `"priority": ["ai", "data", "software"]` (de mayor a menor) da el peso de cada línea en el ranking, en vez de un `rank_adjust` por línea. Cada puesto vale +5 por defecto (`priority_step`). El orden de `tracks` sigue decidiendo qué línea se queda con un aviso. `ranking.level_adjust` (`{"senior": -5, "lead": -15}`) cambia los puntos por nivel para una persona; 0 lo apaga.
- **Límite diario por línea.** En una línea de `targets.json`, `"max_per_day": 2` permite que el harness envíe solo hasta dos postulaciones de esa línea al día. No limita las que `job prepare` prepara: las demás quedan preparadas para que las envíes tú, y lo que envías a mano no gasta ese cupo. Usa un entero mayor o igual que 1.
- **Alertas rojas.** Cada aviso preparado se revisa (`job flags`) en busca de:
  - sueldo bajo tu mínimo o bajo el mínimo legal;
  - pruebas sin pago y trabajo solo a comisión;
  - cobros por adelantado y otras señales de estafa;
  - empleador oculto;
  - avisos que se republican sin parar.

  Solo avisan: no descartan ni reordenan nada.
- **Empresas que no quieres.** `job block <slug> add "Acme" --note "motivo"` descarta sus ofertas en el filtro. Aparecen en la lista de descartadas como `company excluded`. `remove` y `list` administran la lista.
  - Tiene que coincidir el nombre completo, sin importar mayúsculas, "Pty Ltd", "Inc", "The" ni la puntuación.
  - No es una aprobación sellada, así que no hay que volver a firmar.

## Después de postular
- **Seguimientos.** Una postulación sin noticias en 10 días recibe un borrador de email de seguimiento en su carpeta (`job followup`). Nunca se envía por ti.
- **Sin respuesta.** A los 30 días sin noticias, `job track <slug> stale` marca la postulación como sin respuesta. La corrida diaria lo hace sola; `--dry` solo las lista. Una respuesta posterior igual puede pasarla a entrevista u oferta.
- **Respuestas en tu correo.** `/job-inbox <slug>` lee las respuestas de las empresas en tu Gmail, con un conector de solo lectura, y propone cambios de estado. Nada cambia hasta que apruebas.
- **Qué lleva a entrevistas.** Con 10 postulaciones con respuesta, la vista *Funnel* del panel muestra la tasa de entrevistas por rango de puntaje, línea y fuente. Si algo destaca, agrega una sugerencia simple.
- **¿El puntaje predice entrevistas?** `job eval <slug>` lo responde (AUC, en total y por línea). Necesita 5 entrevistas y 20 rechazos o silencios. Tus objetivos nunca cambian solos.
- **Preparar entrevistas.** `/job-interview <slug> <clave>` arma un paquete de preparación: preguntas probables, respuestas STAR con tu historia real y preguntas para hacer. También puede hacer una entrevista de práctica.

## Mejorar tu perfil

`job session <slug> profile --file <dump.json> [--json]` compara una captura local de SEEK o LinkedIn con el CV maestro principal. Indica secciones, cargos, estudios y habilidades que faltan, y diferencias de fechas cuando están visibles. Registra si hay titular o resumen y qué opciones de visibilidad se muestran, sin guardar datos de contacto. En Indeed puede detectar que la sesión está cerrada.

La captura en Chrome viene desactivada. En **Perfil → Métodos de acceso**, las opciones de perfil y alertas de cada portal comparten la aprobación personal `riesgo-<platform>-session`. El acceso automatizado conlleva riesgo para la cuenta en SEEK, LinkedIn e Indeed. Una vez firmada la aprobación, el asistente puede capturar la página en el Chrome de la persona y guardar el JSON depurado en su carpeta privada. El comando compara el archivo sin conexión. Consulta el [procedimiento de captura](../../.claude/skills/job-improve/SKILL.md#optional-profile-and-alert-comparison-in-chrome).
- **Qué pide el mercado.** `job gaps <slug>` revisa los avisos relevantes de los últimos 30 días (preseleccionados, en seguimiento y casi calzados) y suma qué piden que tu CV no muestra.
  - **Tipos:** licencias, certificados, chequeos y habilitaciones, membresías, herramientas y conocimientos.
  - **Have it:** lo tienes, pero el CV no lo dice. Agrégalo donde sea verdad.
  - **Gap:** algo que podrías conseguir, como un curso, una licencia o un proyecto.
  - **Para cada uno:** en cuántos avisos aparece, en cuántos es *obligatorio* y cómo conseguirlo (cómo, duración, costo aproximado, enlace oficial). Los datos salen del catálogo `reference/catalogue.json`.
  - **Chequeos del empleador:** el examen médico previo, el control de drogas y alcohol y las referencias los organiza el empleador al contratar. Salen en una sola línea, no como tarea.
  - **Frases desconocidas:** las que parecen una credencial pero no están en el catálogo aparecen al final.
  - **No es para rellenar palabras clave:** nada entra al CV hasta que sea verdad.
- **Panel y plan.** La pestaña *Improve profile* del panel muestra lo mismo. `/job-improve <slug>` hace que Claude lo convierta en un plan ordenado (`improve.md`), te pregunte por lo que tienes y nunca anotaste y proponga agregar cosas al catálogo. Los lunes el reporte diario muestra las tres principales de cada tipo.

## Rumbo profesional (ikigai)

`job ikigai <slug>` ofrece una entrevista local opcional, una lámina imprimible de
ikigai y antidiagrama, y un informe que compara los roles sugeridos con los veredictos
del filtro. Puedes llevar al panel una propuesta de frases para revisar.
[Guía de rumbo profesional](IKIGAI.md)

## Empresas y visitas
- **Vigencia de los datos.** `job doctor` avisa por separado si las listas de patrocinadores activos o acreditados superan los 18 meses o si los datos de WGEA superan los 24 meses. Comprueba la fecha más reciente de cada lista en el directorio y en las importaciones locales.
- **Patrocinio en anuncios.** `job sponsor-history <slug>` resume por empresa los anuncios con descripción. Las preguntas no cuentan como ofertas. Un empate entre anuncios positivos y negativos da `mixed`. Si `--min-ads` es menor que 3, se ajusta a 3 con un aviso.
- **Contactos publicados.** `job contacts <slug>` vincula nombres y datos de contacto solo si el anuncio los relaciona explícitamente. `job reachout <slug> --job <key>` prepara un borrador sin enviarlo, firma con el nombre del CV maestro y avisa si difiere del registro inicial. Bloquea menciones de visas, residencia y permisos de trabajo. El límite predeterminado es de 5 borradores en los últimos 7 días. Puedes elegir entre 1 y 20 con `job state <slug> limits --reachout-per-week N`.
- **Tu red de LinkedIn.** En LinkedIn, abre *Ajustes → Privacidad de datos → Obtener una copia de tus datos → Contactos*. Importa `Connections.csv` con `job network <slug> import --file Connections.csv`. Cada importación reemplaza la copia local. `job network <slug> employers` muestra tus contactos en empresas del seguimiento y de la preselección. También aparecen en `job contacts <slug>` para empresas preseleccionadas y en la pestaña del aviso del panel local. Usa `job reachout <slug> --job <key> --to-connection "Nombre Apellido"` para preparar un borrador de LinkedIn con las mismas comprobaciones y límites. Los datos importados quedan en el equipo y fuera del CV y la carta de presentación.
- **Empresas favoritas.** Marca una empresa con estrella para armar tu propia lista de empresas a las que postular o seguir de cerca. Puedes hacerlo en una tarjeta del tablero, en la pestaña *Companies* o en *Visits* (en la lista o en la ventana del mapa, donde su pin lleva una ★). También puedes escribir su nombre ahí, aunque no tenga avisos todavía.
  - **Qué muestra cada una:** lo que tienes con ella en el tablero (por postular, postuladas, entrevistas), una nota y un link para buscar un contacto.
  - **Filtro:** *Favourites* limita el tablero, la tabla de empresas y el mapa de Visits a esas empresas.
  - **Terminal:** `job fav <slug> add|remove|list` hace lo mismo.
  - **No afecta la búsqueda:** las favoritas no cambian nada en la búsqueda ni en los puntajes.
- **Directorio de empresas.** Companies y Visits muestran la dotación informada, las contrataciones externas como parte del personal y las coincidencias con listas históricas de patrocinadores de visas. *Probably small* significa que no se encontró coincidencia en WGEA; un nombre comercial o un hueco en la cobertura también pueden explicarlo. Ver [fuentes y atribuciones](../../reference/README.md).
- **Filtros.** Companies y Visits comparten una barra de filtros. Combina filtros como ciudad, tamaño y lista de patrocinadores, y abre **More filters** para opciones como sector, favoritas y etapa de visita.
- **Visitar empresas en persona.** La pestaña *Visits* ordena las empresas cuyos avisos calificaron en una ciudad, por cantidad de avisos y mejor puntaje. Sirve para Perth, Adelaide o cualquier ciudad que nombren tus avisos.
  - **Mapa:** las pone en un mapa de OpenStreetMap (gratis).
  - **Marcar una visita:** *fui*, *me recibieron* o *no me recibieron*, *entrevista*, *oferta*, con una nota y un contacto. Un embudo cuenta hasta dónde llegaron tus visitas.
  - **Direcciones:** `job visits <slug> locate` da direcciones aproximadas de OpenStreetMap. También puedes escribirlas tú o Claude; `/job-visits <slug> <ciudad>` busca las direcciones oficiales y propone una ruta.
  - **Direcciones compartidas:** `job visits <slug> share --city <ciudad>` agrega direcciones verificadas a un archivo compartido, que solo guarda direcciones de empresas.
  - **En el celular:** *Near me* las ordena por distancia.

## El panel
`job panel` abre un tablero local en `http://127.0.0.1:8765`, que solo tu computador puede ver.
- **Estado.** La cabecera indica si el harness está trabajando, comprobando, listo o esperando una decisión. Desde ahí se abren las aprobaciones y preguntas pendientes.
- **Configuración de postulaciones.** En **Profile → Application settings** puedes:
  - iniciar sesión en SEEK;
  - ordenar las líneas;
  - cambiar entre **Prepare only** y **Apply on its own**.

  Guardar el orden de las líneas pide tu frase secreta. Si cambia un archivo sellado por un go-live vigente, puedes renovar y firmar esa aprobación en el mismo paso. **Apply on its own** pide una aprobación go-live vigente y tu frase secreta.
- **Review (`R`).** En esta pestaña decides sobre lo que propone tu IA.
  - **Preguntas:** lo que la corrida diaria no supo responder y lo que tu IA preguntó con `ask_person`. Aparecen como formularios, con una opción o texto libre. Tu respuesta queda como `person via panel` con su fecha, y la pregunta sale de la lista.
  - **Propuestas:** los cambios a tus datos de perfil o a tus líneas objetivo se abren como una comparación campo por campo. Las de CV se abren como una comparación por secciones contra tu CV base.
    - **Approve** en una propuesta de perfil o de líneas escribe el cambio por código y pide la aprobación que corresponde. El panel nunca firma por ti: firmas tú con tu frase en Profile → Approvals. Si un go-live vigente sella ese archivo, se te avisa que los envíos se pausan hasta que lo firmes de nuevo.
    - **Approve** en una propuesta de CV solo la marca como aceptada y le avisa a tu IA. Los documentos los sigue generando el harness.
    - **Ask for changes** exige un comentario.
  - **Documentos:** los CV y cartas (base y a medida) se abren como PDF junto a su texto. Cuando hay copias anteriores aparece un selector de versión, con los cambios respecto de la versión previa. Haz clic en un párrafo, o selecciona palabras, para comentarlo. Los comentarios quedan en `comments.json` y tu IA los lee con `read_comments`.
- **En una red wifi de confianza.** Conecta el celular y la computadora a la misma red. Ejecuta `job panel --lan` en la computadora y abre en el navegador del celular el enlace completo que aparece, incluido `?t=…`. No lo compartas. HTTP va sin cifrar y cualquiera en esa red con el enlace puede ver y editar el tablero. Pulsa Ctrl+C en la computadora para cerrar el acceso.
- **Fuera de casa.** Instala `cloudflared` en la computadora (`brew install cloudflared` en macOS, sin cuenta de Cloudflare). Configura una contraseña una vez en tu propia terminal con `job panel --set-password`. Ejecuta `job panel --remote`, abre en el celular el enlace `https://….trycloudflare.com` que aparece e introduce esa contraseña. Pulsa Ctrl+C para cerrar el túnel. El comando `job mcp http --remote` publica un servicio MCP para clientes de IA y no da acceso al panel.
  - **Límites:** se permiten 5 intentos fallidos cada 15 minutos, y la sesión dura 14 días.
  - **Tu computador** debe quedar prendido, sin dormir y con internet. La dirección cambia cada vez que lo inicias.
  - **Quién puede verlo:** cualquiera con la dirección y la contraseña ve todo tu tablero.
  - **Nada se aloja en otro lado:** los datos solo salen de tu computador hacia tu propio navegador.
  - **Qué funciona desde el celular:** comentar, pedir cambios y responder preguntas. Aprobar una propuesta y cambiar de modo solo se puede en el propio computador.
- **Idioma.** El panel se abre en inglés. **ES/EN** en la cabecera lo cambia y recuerda tu elección.

## Tu IA y su modo
- **Elige tu app.** *Profile → Your AI* te deja elegir la app que usas: Claude Desktop, Claude Code, Codex app o CLI, OpenCode, Gemini CLI, Cursor u otra.
- **Qué muestra:**
  - el nivel de soporte de la app (Full, Compatible, Unguarded) y qué significa para la seguridad, en palabras simples;
  - si `job mcp` está registrado y con sesión iniciada ahí;
  - el comando para registrarlo (`job mcp register --app <app>`). El panel lo muestra; no lo ejecuta;
  - la guía de esa app.
- **Guiado o desarrollador.**
  - **Guiado**, el predeterminado, deja que la IA use solo las herramientas de job-harness.
  - **Desarrollador** también le permite usar una terminal y editar archivos. La firma, los límites y las revisiones de veracidad siguen igual.
  - **Cambiar de modo:** los dos solo se eligen en el propio computador, y desarrollador pide tu frase secreta. Desde tu terminal: `job settings set agent_mode developer`.
- `GET /api/contract` indica el contrato del panel (`job-harness.panel/v1`) y sus capacidades.

## Copias, acceso directo y actualizaciones
- **Copias de seguridad.** La corrida diaria con agente guarda una copia de la carpeta de candidatos antes de escribir su registro.
  - **Comandos:** `job backup` crea una copia cuando quieras, `job backup list` muestra las copias guardadas y `job backup restore NAME --to DIR` restaura una en una carpeta nueva, fuera de la carpeta de candidatos.
  - **Dónde quedan:** se conservan las cinco copias más recientes en `~/.config/job-harness/backups`. Define `JOB_BACKUP_DIR` para guardarlas en otro lugar, fuera del repositorio y de la carpeta de datos.
  - **Qué incluyen:** `jobs.db` sí; los perfiles del navegador y las cachés de Python, no.
- **Perfiles del navegador.** Los perfiles de Playwright se guardan en `~/.config/job-harness/browser/<slug>`. Si un perfil anterior está bloqueado y el traslado queda pendiente, cierra Chrome.
- **Acceso directo.** `job launcher` crea un acceso directo al panel local; `job launcher --remove` lo quita.
- **Actualizaciones.** El panel consulta la última versión pública en GitHub como máximo cada seis horas y muestra el comando para actualizar si hay una más nueva. `JOB_UPDATE_CHECK=0` desactiva la consulta.

## Búsquedas en los gobiernos de Victoria y Queensland

Agrega una búsqueda con `"platform": "jobtools"` y `"board": "vic"` para Careers Vic o `"board": "qld"` para Queensland SmartJobs. `keywords` envía palabras clave al portal, `location` filtra por ubicación y `pages` limita las páginas consultadas (2 por defecto). Los tres campos son opcionales.
