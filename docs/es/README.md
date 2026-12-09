# job-harness: guía rápida en español

Esta es una guía corta. La documentación completa está en inglés: [README](../../README.md), [paso a paso sin terminal](../GETTING-STARTED.md), [glosario](../GLOSSARY.md) y [solución de problemas](../TROUBLESHOOTING.md).

## Qué es
job-harness es una herramienta para **Claude Code** que te ayuda a buscar trabajo en **Australia**. Le das una carpeta con tu CV y tus certificados. Te ayuda a armar un perfil honesto y, todos los días, busca ofertas nuevas en SEEK, LinkedIn y WA Government Jobs, las ordena y prepara un CV y una carta de presentación para las mejores. Tú abres el aviso, haces clic en Aplicar y subes los archivos.

<p align="center"><img src="../assets/demo.gif" alt="Recorrido de 20 segundos por el panel con datos de ejemplo: detalle del aviso, descartar con Deshacer, qué lleva a entrevistas y lo descartado." width="900"><br><sub>20 segundos en el panel, con datos de ejemplo (la interfaz está en inglés).</sub></p>

Además:
- La ejecución diaria con agente guarda una copia de la carpeta de candidatos antes de escribir el registro. Usa `job backup` para crear una copia, `job backup list` para ver las copias y `job backup restore NAME --to DIR` para restaurar en una carpeta nueva fuera de la carpeta de candidatos. Se conservan las cinco copias más recientes en `~/.config/job-harness/backups` por defecto. Puedes definir `JOB_BACKUP_DIR` fuera del repositorio y de la carpeta de datos. Las copias incluyen `jobs.db` y excluyen los perfiles del navegador y las cachés de Python. Los perfiles de Playwright se guardan en `~/.config/job-harness/browser/<slug>`. Si el perfil anterior está bloqueado, cierra Chrome para permitir el traslado.

- **Más fuentes, sin scraping.** Puedes seguir a empresas puntuales por sus feeds públicos de empleo en Greenhouse, Lever, Ashby, Workable o SmartRecruiters, y sumar Adzuna con una clave gratuita. `job doctor` muestra las fuentes disponibles. Para agregar un portal o un país: [docs/ADDING-A-SOURCE.md](../ADDING-A-SOURCE.md) (en inglés).
- **Pega un link.** ¿Encontraste un aviso por tu cuenta? Pega el link (o el texto, si la página no se puede leer) en el panel. Lo puntúa, le prepara CV y carta y lo deja en *To apply*.
- **Mejorar tu perfil.** `job gaps <nombre>` suma, en los avisos relevantes de los últimos 30 días (preseleccionados, en seguimiento y casi calzados), qué piden que tu CV no muestra, agrupado por tipo: licencias, certificados, chequeos y habilitaciones, membresías, herramientas y conocimientos. En cada grupo, *have it* (lo tienes pero el CV no lo dice: agrégalo donde sea verdad) y *gap* (un curso, licencia o proyecto por considerar) muestran en cuántos avisos aparece, en cuántos es *obligatorio* y cómo conseguirlo (cómo, duración, costo aproximado, enlace oficial) según el catálogo `reference/catalogue.json`. El examen médico previo, el control de drogas y alcohol y las referencias los organiza el empleador al contratar: salen en una sola línea, no como tarea. Las frases que parecen una credencial pero el catálogo no conoce aparecen al final. Nunca para rellenar palabras clave: nada entra al CV hasta que sea verdad. La pestaña *Mejorar perfil* del panel muestra lo mismo, y `/job-improve <nombre>` hace que Claude lo convierta en un plan ordenado (`improve.md`), te pregunte por lo que tienes y nunca anotaste y proponga agregar cosas al catálogo. Los lunes el reporte diario muestra las tres principales de cada tipo.
- **Revisar tus filtros.** `job targets check <nombre>` revisa `targets.json`: frases que una exclusión deja inútiles, frases que un track anterior siempre se lleva, títulos aceptados pero siempre castigados, CVs que faltan y frases que ningún aviso reciente usó. `job nearmiss <nombre>` lista los avisos que el filtro descartó por poco (un año sobre el límite, parte de una frase, las exclusiones que más descartan); lo principal sale en el reporte de los lunes.
- **Prioridad como lista.** En `targets.json`, `"priority": ["ai", "data", "software"]` (de mayor a menor) da el peso de cada track en el ranking (+5 por puesto por defecto, `priority_step`) en vez de un `rank_adjust` por track; el orden de `tracks` sigue decidiendo qué track se queda con un aviso. `ranking.level_adjust` (`{"senior": -5, "lead": -15}`) cambia los puntos por nivel para una persona; 0 lo apaga.
- **Alertas rojas.** Marca sueldo bajo tu mínimo o bajo el mínimo legal, pruebas sin pago, trabajo solo a comisión, cobros por adelantado y otras señales de estafa, empleador oculto y avisos que se republican sin parar. Solo avisan: no descartan nada.
- **Seguimientos.** A las postulaciones sin noticias en 10 días les prepara un borrador de email de seguimiento en su carpeta. Nunca lo envía por ti. A los 30 días sin noticias, `job track <nombre> stale` marca la postulación como sin respuesta (la corrida diaria lo hace; `--dry` solo las lista).
- **Qué lleva a entrevistas.** Con 10 postulaciones con respuesta, la vista *Funnel* muestra la tasa de entrevistas por rango de puntaje, línea y fuente. `job eval <nombre>` comprueba si el puntaje predice entrevistas (AUC, por línea; necesita 5 entrevistas y 20 rechazos o silencios).
- **Empresas para visitar en persona.** La pestaña *Visits* del panel ordena las empresas cuyos avisos calificaron en una ciudad (Perth, Adelaide o cualquiera que nombren tus avisos) por cantidad de avisos y mejor puntaje, las pone en un mapa (OpenStreetMap, gratis) y te deja marcar cada una: *fui*, *me recibieron* o *no me recibieron*, *entrevista*, *oferta*, con una nota y un contacto. Un embudo cuenta hasta dónde llegaron tus visitas. Las direcciones salen de `job visits <slug> locate` (aproximadas) o las escribes tú o Claude (`/job-visits <slug> <ciudad>` busca las direcciones oficiales y propone una ruta). En el celular, *Near me* las ordena por distancia.
- **Estado y configuración local.** La cabecera indica si el sistema está trabajando, comprobando, listo o esperando una decisión. Desde ahí puedes abrir las aprobaciones y preguntas pendientes. En **Perfil → Configuración de postulaciones** puedes iniciar sesión en SEEK, ordenar las líneas y cambiar entre **Solo preparar** y **Postular automáticamente**. Para guardar el orden necesitas tu frase secreta. Si el cambio rompe el sello de go-live, puedes renovarlo y firmarlo al guardar. Para activar los envíos automáticos necesitas una aprobación go-live válida y tu frase secreta.
- **Revisar.** La pestaña *Review* del panel (tecla `R`) es donde decides sobre lo que propone tu IA. *Preguntas*: lo que la corrida diaria no supo responder y lo que tu IA preguntó con `ask_person`, como formularios (una opción o texto libre); tu respuesta queda como `person via panel` con su fecha y la pregunta sale de la lista. *Propuestas*: los cambios a tus datos de perfil o a tus líneas objetivo se abren como una comparación campo por campo, y las de CV como una comparación por secciones contra tu CV base. **Approve** en una propuesta de perfil o de líneas escribe el cambio por código y pide la aprobación que corresponde: el panel nunca firma por ti, la firmas tú con tu frase en Perfil → Aprobaciones (si un go-live vigente sella ese archivo, se te avisa que los envíos se pausan hasta que lo firmes de nuevo). Aprobar una propuesta de CV solo la marca como aceptada y se lo avisa a tu IA; los documentos los genera el harness. **Ask for changes** exige un comentario. *Documentos*: los CV y cartas (base y a medida) se abren como PDF junto a su texto, con selector de versión cuando hay copias anteriores y los cambios respecto de la versión previa. Haz clic en un párrafo (o selecciona palabras) para comentarlo: los comentarios quedan en `comments.json` y tu IA los lee con `read_comments`. Comentar, pedir cambios y responder preguntas también funciona desde el celular (`--lan`, `--remote`); aprobar una propuesta y cambiar el modo solo se puede en el propio computador.
- **Tu IA y su modo.** *Perfil → Tu IA* te deja elegir la app que usas (Claude Desktop, Claude Code, Codex app o CLI, OpenCode, Gemini CLI, Cursor, otra) y muestra su nivel de soporte (Completo, Compatible, Sin protección), qué significa para la seguridad en palabras simples, si `job mcp` está registrado y con sesión iniciada ahí, el comando para registrarlo (`job mcp register --app <app>`; el panel lo muestra, no lo ejecuta) y la guía de esa app. Debajo, **Guiado o desarrollador**: en guiado la IA usa solo las herramientas de job-harness; en desarrollador también puede usar una terminal y editar archivos, como antes (la firma, los límites y las revisiones de veracidad siguen igual). Desarrollador pide tu frase y, como guiado, solo se cambia en el propio computador. El modo guiado es el predeterminado; para pasar a desarrollador desde tu terminal: `job settings set agent_mode developer`.
- **Acceso directo y actualizaciones.** Ejecuta `job launcher` para crear un acceso directo al panel local y `job launcher --remove` para retirarlo. El panel consulta la última versión pública en GitHub como máximo cada seis horas. Puedes desactivar la consulta con `JOB_UPDATE_CHECK=0`.

- **En el celular.** En casa, `job panel --lan` abre el tablero en tu wifi con un link con token. Quien tenga el link en esa red puede verlo, así que úsalo en casa y no lo compartas.
- **Fuera de casa.** `job panel --set-password` (una vez, en tu propia terminal) y luego `job panel --remote` abre el panel por un túnel gratis de Cloudflare (`brew install cloudflared`, sin cuenta) en una dirección `https://….trycloudflare.com` que pide esa contraseña. Los intentos están limitados (5 fallos cada 15 minutos) y la sesión dura 14 días. Tu computador debe quedar prendido, sin dormir y con internet; la dirección cambia cada vez que lo inicias; quien tenga la dirección y la contraseña ve todo tu tablero. Nada se aloja en otro lado: los datos solo salen de tu computador hacia tu propio navegador.

Lo que **nunca** hace:
- Claude no resuelve captchas, no crea cuentas ni escribe contraseñas. Es un límite de Claude, no un ajuste de este harness: si un empleo necesita uno de esos pasos, queda como `manual-review` para que lo termines tú.
- No envía postulaciones sin tu propia firma en la aprobación **go-live**. Por defecto, tú postulas.
- No inventa experiencia, fechas ni cifras: cada número de un CV o carta sale de tus propios datos.
- No usa servicios ni APIs de pago.
- Tus archivos quedan en una carpeta de tu computador. Lo que Claude lee durante una sesión (tu CV, los avisos) lo procesa Claude bajo tu propio plan.

La herramienta funciona hoy solo para Australia. El soporte de Windows y Linux es nuevo: pasa las pruebas automáticas, pero casi no se ha usado todavía en computadores reales.

## Qué necesitas
**Obligatorio**
- Un computador con macOS, Windows o Linux.
- Una suscripción de pago a Claude (Pro, Max, Ultra, Team o Enterprise) con Claude Code: la aplicación de escritorio de Claude (pestaña **Code**) o la línea de comandos.
- Python 3.9 o superior y Node.js 20 o superior. Si faltan, Claude te lo dice y te muestra el comando para instalarlos.
- Una carpeta con tus CV, certificados y otros documentos.

**Opcional**
- La extensión **Claude in Chrome**: solo para revisar tus perfiles de SEEK y LinkedIn y crear las alertas.
- Playwright (`job setup --apply-tools`): para postulaciones automáticas en SEEK Quick Apply o para usar las herramientas de navegador por MCP.

## Instalación
**A. Aplicación de escritorio (sin terminal).** Instala la aplicación ([descargas](https://code.claude.com/docs/en/desktop-quickstart)), inicia sesión y abre la pestaña **Code**. Crea en tu carpeta personal una carpeta vacía llamada `job-harness-data` y ábrela con **Open folder...**. Escribe:
```
/plugin marketplace add 100FOUNTS/job-harness
/plugin install job-harness@100founts
```
*(La documentación oficial describe el botón **+**, luego **Add plugins**, para instalar plugins en la aplicación de escritorio; no confirma que los comandos `/plugin` funcionen en la pestaña Code. Si no funcionan, ejecuta esos dos comandos una vez en una terminal con `claude plugin marketplace add ...` y `claude plugin install ...`: la terminal y la aplicación comparten la misma configuración de plugins.)*

**B. Terminal, como plugin.**
```bash
claude plugin marketplace add 100FOUNTS/job-harness
claude plugin install job-harness@100founts
```
Abre Claude Code dentro de la carpeta `~/job-harness-data` (tus datos viven ahí, fuera del plugin, así que las actualizaciones no los tocan).

**C. Clonar el repositorio (para desarrolladores).**
```bash
git clone https://github.com/100FOUNTS/job-harness.git
cd job-harness
bin/job setup          # en Windows: bin\job.cmd setup
claude
```

## Primeros pasos
1. Escribe **`/job-harness:job-start`** (si clonaste el repositorio: `/job-start`). Claude revisa tu computador, te explica qué hace la herramienta y te pregunta tu nombre y dónde están tus documentos.
2. Sigue las etapas de la configuración inicial, una por una: 0 lectura de tus documentos, 1 perfil y vacíos, 2 trayectorias objetivo, 3 CV y carta maestros, 4 perfiles de SEEK/LinkedIn, 5 alertas. `job status <nombre>` siempre muestra el siguiente paso.
3. Cuando Claude te pida aprobar algo (tus trayectorias, tus documentos maestros, cambios de perfil), responde "OK" en el chat. Claude firma esa aprobación y deja tus palabras registradas; no tienes que escribir ningún comando. La única aprobación que firmas tú mismo es **go-live**, y solo hace falta si quieres que la herramienta envíe postulaciones por ti. Configura tu frase secreta una vez con `job passphrase set` en tu propia terminal. Úsala en **Perfil → Aprobaciones** en el panel local, o ejecuta `job sign <nombre> <id>` en tu terminal. Los cambios en los archivos sellados o en el código de envío requieren otra aprobación. Para enviar con `job apply`, usa tu terminal o la ejecución programada. De forma predeterminada, la terminal de un agente solo puede hacer una simulación.
4. Pide a Claude: "instala la ejecución diaria a las 9" (corre `job schedule install <nombre> --hour 9`). A esa hora tu computador prepara tus ofertas solo, sin usar Claude y sin costo. Funciona en macOS (LaunchAgent), Windows (Programador de tareas) y Linux (temporizador de systemd, o una línea de crontab si no hay systemd). Solo corre si el computador está encendido. `job schedule run-now <nombre>` hace una prueba ahora.

## Dónde ver los resultados
- **El panel:** `job panel` abre un tablero en tu navegador (normalmente `http://127.0.0.1:8765`; solo tu computador puede verlo). Ahí ves cada oferta, por qué calza o por qué se descartó, y botones para marcar "postulé", "entrevista", etc.
- **Empresas que no quieres:** `job block <nombre> add "Acme" --note "motivo"` descarta sus ofertas en el filtro (aparecen como descartadas con el motivo `company excluded`); `remove` y `list` la administran. Coincide el nombre completo, sin importar mayúsculas ni "Pty Ltd"/"Inc"/"The". No es una aprobación sellada: no hay que volver a firmar.
- **La carpeta del día:** `~/job-packages/<nombre>/<fecha>/`, con `SUMMARY.md`, `index.html` y una subcarpeta por oferta con el CV y la carta en PDF. Pasados 15 días, la corrida diaria borra los documentos de las ofertas a las que no postulaste; los resúmenes, las carpetas de postulaciones enviadas y cualquier `interview.md` se conservan.
- Para parar todo: crea un archivo vacío llamado `STOP` en `candidates/<nombre>/`.

### Empresas y Visitas

En **Empresas** puedes ver el tamaño, las contrataciones externas y las coincidencias con listas históricas de patrocinadores de visas. *Probablemente pequeña* indica que no se encontró una coincidencia en WGEA y que el tamaño es una estimación. Consulta las [fuentes y atribuciones](../../reference/README.md).

Combina filtros como ciudad y tamaño. Abre **Más filtros** para ver opciones como sector o favoritas. **Empresas** y **Visitas** comparten la misma barra, y los filtros también se aplican al mapa.

**Visitas** puede usar direcciones de oficinas compartidas. Usa `job visits <slug> share --city <city>` para añadir direcciones verificadas al archivo compartido. El archivo solo guarda direcciones de empresas.

El panel se abre en inglés por defecto. Usa **ES/EN** en la cabecera para cambiar el idioma. El panel recuerda tu elección.

## Costos
La ejecución diaria no cuesta nada (son scripts, sin IA). La configuración inicial, `/job-harness:job-tailor` (adapta el CV y la carta de las mejores ofertas) `/job-harness:job-interview` (preparación de entrevistas) y `/job-harness:job-inbox` (lee las respuestas de empresas en tu Gmail, solo lectura, y propone cambiar el estado; tú apruebas) y `/job-harness:job-improve` (plan para mejorar tu perfil) usan tu plan de Claude.

Los documentos de postulación se escriben en inglés australiano (`docs_language`); el idioma de lo que lees (resumen diario) se elige con `ui_language` (`es` para español). Claude te responde en tu idioma.

## Versión lite (Cowork y claude.ai)
¿No quieres instalar Claude Code? La carpeta [`lite/`](../../lite/README.md) trae tres habilidades (skills) independientes que subes a claude.ai o a Cowork: revisar un aviso contra tu CV, adaptar tu CV y escribir la carta, y prepararte para una entrevista. No incluyen la búsqueda diaria, el panel ni las verificaciones automáticas de cifras: lee siempre el resultado antes de enviarlo. Las instrucciones para subirlas están en [lite/README.md](../../lite/README.md) (en inglés).

## Otras aplicaciones de IA
Hay una guía por aplicación (en inglés) con su nivel de soporte, instalación, inicio de sesión y una nota de seguridad: [Claude Desktop](../apps/claude-desktop.md), [Claude Code](../apps/claude-code.md), [Codex app](../apps/codex-app.md), [Codex CLI](../apps/codex-cli.md), [OpenCode](../apps/opencode.md), [Gemini CLI](../apps/gemini-cli.md) y [Cursor](../apps/cursor.md). Para las demás: `job setup`, luego `job mcp register --app <app>` y `job skills install --app <app>`. `job review <nombre> <clave> --engine claude|codex` hace una revisión independiente de una postulación adaptada con una sesión nueva de solo lectura.

## Contribuir
Los reportes de errores, los sitios que dejaron de funcionar, las nuevas fuentes de avisos y los nuevos países son bienvenidos. Empieza por [CONTRIBUTING.md](../../CONTRIBUTING.md) (en inglés) y el [Código de Conducta](../../CODE_OF_CONDUCT.md). Para problemas de seguridad: [SECURITY.md](../../SECURITY.md). Los cambios de cada versión están en el [CHANGELOG](../../CHANGELOG.md).

## Página de presentación
Una página corta con lo esencial: [100founts.github.io/job-harness](https://100founts.github.io/job-harness/).

## Apoya el proyecto
job-harness es gratis, de código abierto y no usa servicios pagos. Si te ayudó en tu búsqueda, un café ayuda a mantenerlo.

<p align="center"><a href="https://donate.stripe.com/4gM28t7b1g0kgHd5YE4wM00"><img src="../assets/buy-me-a-coffee.png" alt="Buy me a coffee: apoya a 100 FOUNTS, que construye job-harness" width="180"></a><br><a href="https://donate.stripe.com/4gM28t7b1g0kgHd5YE4wM00"><b>☕ Buy me a coffee</b></a><br>¿Prefieres un aporte mensual? <a href="https://github.com/sponsors/100FOUNTS">Patrocina a 100FOUNTS en GitHub</a>.</p>

### Conectar una aplicación de IA por MCP

El plugin de Claude incluye el servidor MCP. Si usas un clon, ejecuta `job mcp register --dry` para ver los cambios de configuración y `job mcp register` para registrar las aplicaciones instaladas. Consulta su estado con `job mcp status`. Abre `job panel` para responder preguntas, revisar propuestas y firmar aprobaciones. [Herramientas y configuración por aplicación](../MCP.md)

Con Playwright, las herramientas `browser_*` de MCP permiten revisar y rellenar formularios HTTPS en el perfil del navegador de la persona. LinkedIn es de solo lectura. Enviar una postulación requiere una aprobación go-live vigente, cupo disponible y un permiso de un solo uso de la ejecución autorizada. [Herramientas del navegador](../MCP.md#browser-tools)

Para conectar desde otro equipo, crea el token con `job mcp token` e inicia `job mcp http --remote`, que habilita solo lectura por defecto. [Acceso remoto y clientes compatibles](../MCP.md#from-the-web)
