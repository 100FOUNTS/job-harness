<div align="center">

# job-harness

**Un asistente diario y honesto para buscar trabajo en Australia, hecho para Claude Code.**

Busca ofertas nuevas en SEEK, LinkedIn, WA Government Jobs y ACT Government Jobs, las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.
Busca ofertas nuevas en SEEK, LinkedIn, WA Government Jobs, Careers Vic y Queensland SmartJobs, las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.
Busca ofertas nuevas en SEEK, LinkedIn, WA Government Jobs e I WORK FOR SA, las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.
Busca ofertas nuevas en SEEK, LinkedIn, WA Government Jobs y NT Government Jobs, las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.
Busca ofertas nuevas en SEEK, LinkedIn, WA Government Jobs y APSJobs, las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.
Busca ofertas nuevas en SEEK, LinkedIn, WA Government Jobs y EthicalJobs, las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.
Busca ofertas nuevas en SEEK, LinkedIn y WA Government Jobs, Gumtree Jobs (opcional, requiere permiso escrito), las ordena según tu perfil real y prepara un CV y una carta revisados para las mejores. Tú haces clic en Aplicar.

[![CI: macOS · Windows · Linux](https://github.com/100FOUNTS/job-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/100FOUNTS/job-harness/actions/workflows/ci.yml)
[![Licencia: MIT](https://img.shields.io/badge/license-MIT-22c55e.svg)](../../LICENSE)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776ab.svg)
![Hecho para Claude Code](https://img.shields.io/badge/built%20for-Claude%20Code-d97757.svg)

[Paso a paso](../GETTING-STARTED.md) · [Funciones](FUNCIONES.md) · [Solución de problemas](../TROUBLESHOOTING.md) · [English](../../README.md) · [Página de presentación](https://100founts.github.io/job-harness/)

<img src="../assets/panel.png" alt="El panel local: las ofertas del día para postular con su puntaje y los botones Open ad e I applied; columnas Applied, Interview, Offer y Closed. Datos de ejemplo de un candidato ficticio." width="900">
<br><sub>El panel local (<code>job panel</code>), con datos de ejemplo de un candidato ficticio. La interfaz se abre en inglés y se cambia con ES/EN.</sub>

</div>

> [!NOTE]
> Esta guía resume lo esencial en español. Los demás documentos, como el paso a paso, el glosario y las guías por aplicación, están en inglés.

## Contenido
- [Por qué job-harness](#por-qué-job-harness)
- [Funciones](#funciones)
- [Cómo funciona](#cómo-funciona)
- [Qué necesitas](#qué-necesitas)
- [Instalación](#instalación)
- [Primeros pasos](#primeros-pasos)
- [Comandos de todos los días](#comandos-de-todos-los-días)
- [Seguridad y aprobaciones](#seguridad-y-aprobaciones)
- [Privacidad y costos](#privacidad-y-costos)
- [Límites](#límites)
- [Configuración](#configuración)
- [Contribuir](#contribuir) · [Apoya el proyecto](#apoya-el-proyecto) · [Licencia](#licencia)

## Por qué job-harness
- **Honesto por diseño.** Cada cifra de un CV o carta tiene que salir de tu propio `facts.json`, y las revisiones rechazan cualquier otra. Los avisos se tratan como datos: se les quita el texto oculto y se marcan los que intentan dar instrucciones a una IA.
- **Tú decides.** Por defecto nunca se envía nada por ti. Los modos opcionales que envían necesitan tu firma con tu frase secreta.
- **Gratis de usar.** La corrida diaria son scripts: sin IA, sin APIs de pago, sin servicios de scraping. Los pasos con IA (configuración inicial, adaptación de documentos, preparación de entrevistas) usan tu propio plan de Claude.
- **Tus datos quedan en tu computador.** No hay servidor. Un candidato es una carpeta.

¿Sin terminal? Sigue el **[paso a paso](../GETTING-STARTED.md)** (en inglés). ¿No quieres instalar nada? La **[versión lite](../../lite/README.md)** funciona en un chat normal de claude.ai o Cowork.

## Funciones
| | |
|---|---|
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, PageUp) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Dayforce) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, ACT Government Jobs (RSS), feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, Careers Vic, Queensland SmartJobs, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, I WORK FOR SA, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, NT Government Jobs, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, APSJobs, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Búsqueda diaria** | SEEK, páginas públicas de LinkedIn, WA Government Jobs, EthicalJobs, feeds de empresas (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) y Adzuna con una clave gratuita. También puedes pegar el link de cualquier aviso. |
| **Filtro y ranking** | Tus títulos, nivel, años pedidos, reglas de ciudadanía o habilitación y lugares. Puntaje por calce más probabilidad, con prioridades por línea y ofertas que casi calzaron para rescatar. |
| **Documentos revisados** | Hasta 15 CV y cartas adaptados al día (docx y PDF), verificados contra `facts.json` y tus propias reglas (`job lint`). |
| **Adaptación y entrevistas** | `/job-tailor` usa un redactor y un revisor independiente para las mejores ofertas del día. `/job-interview` arma la preparación y hace entrevistas de práctica. |
| **Un panel local** | Un tablero con lo que tienes por postular, lo que postulaste y qué pasó después, con estadísticas y una pestaña para revisar preguntas, propuestas y comentarios en documentos. También funciona en el celular, en casa o por un túnel con contraseña. |
| **Después de postular** | Borradores de seguimiento a los 10 días sin noticias, "sin respuesta" automático a los 30, respuestas de Gmail a estados con `/job-inbox`, y `job eval` para ver si el puntaje predice entrevistas. |
| **Vacíos del perfil** | `job gaps` / `/job-improve`: las licencias, certificados, herramientas y conocimientos que pide el mercado y tu CV no muestra, y cómo conseguirlos. |
| **Empresas y visitas** | Empresas favoritas, tamaño y datos de contratación, y un mapa para planear visitas en persona. |
| **Alertas rojas** | Sueldo bajo el mínimo, pruebas sin pago, trabajo solo a comisión, cobros por adelantado, empleador oculto y avisos que se republican sin parar. |
| **Cualquier app de IA** | `job mcp` da a Claude, Codex, OpenCode, Gemini CLI y Cursor las mismas herramientas seguras. |

Para activar ACT Government Jobs, añade una búsqueda guardada con `platform: "actgov"`. Por defecto se usa el [RSS de todas las vacantes](https://www.jobs.act.gov.au/rss/subscribe?search_page_449671_submit_button=all). Puedes usar `keywords` para filtrar localmente o `feed` para elegir otro RSS de vacantes de ACT.

Cada función se explica en **[FUNCIONES.md](FUNCIONES.md)**.

<details>
<summary>Recorrido de 20 segundos por el panel</summary>
<p align="center"><img src="../assets/demo.gif" alt="Recorrido de 20 segundos por el panel con datos de ejemplo: detalle del aviso, descartar con Deshacer, qué lleva a entrevistas y lo descartado." width="900"></p>
</details>

## Cómo funciona
```mermaid
flowchart LR
    SCHED["Programador 09:00<br/>launchd / Programador de tareas / systemd-cron<br/>un archivo STOP lo apaga"]
    subgraph SRC["Fuentes de ofertas (públicas, sin login)"]
        direction TB
        B1["SEEK, LinkedIn, WA Government Jobs"]
        B2["Feeds de ATS: Greenhouse, Lever, Workable,<br/>SmartRecruiters, Ashby, PageUp<br/>Adzuna (opcional, clave gratis)"]
        B2["Feeds de ATS: Greenhouse, Lever, Workable,<br/>SmartRecruiters, Ashby, Dayforce<br/>Adzuna (opcional, clave gratis)"]
        B1["SEEK, LinkedIn, WA Government Jobs, ACT Government Jobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, Careers Vic, Queensland SmartJobs"]
        B1["SEEK, LinkedIn, WA Government Jobs,<br/>I WORK FOR SA"]
        B1["SEEK, LinkedIn, WA Government Jobs, NT Government Jobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, APSJobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, EthicalJobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, Gumtree"]
        B2["Feeds de ATS: Greenhouse, Lever, Workable,<br/>SmartRecruiters, Ashby<br/>Adzuna (opcional, clave gratis)"]
    end
    PASTE["Pegas un link<br/>en el panel"]
    DISC["Buscar<br/>registro de fuentes, solo avisos nuevos"]
    TRI["Filtrar<br/>tus reglas, texto completo"]
    RANK["Ordenar + preparar<br/>calce y probabilidad, hasta 15 al día"]
    CHECK["Revisión de documentos<br/>facts verify, lint"]
    PKG[("Carpeta del día<br/>resumen, CV, carta")]
    FLAGS["Alertas rojas<br/>en cada tarjeta"]
    FOLLOW["Borradores de seguimiento<br/>para postulaciones sin noticias"]
    YOU["Tú postulas<br/>abres el link, subes los PDF"]
    GOLIVE{{"Sello go-live<br/>firmado e intacto"}}
    QA["SEEK Quick Apply<br/>solo en modo easy"]

    SCHED --> DISC
    SRC --> DISC --> TRI --> RANK --> CHECK --> PKG --> YOU
    PASTE -.-> TRI
    RANK -.-> FLAGS
    PKG -.-> FOLLOW
    PKG -. "modo easy" .-> GOLIVE -.-> QA
```
<sub>Las líneas punteadas son opcionales. Solo el último paso puede enviar, y necesita tu go-live firmado.</sub>

La búsqueda y el filtro son código. Claude solo evalúa la preselección, escribe los documentos adaptados y, en los modos opcionales, rellena formularios. Un ejemplo de carpeta del día: [sample-package.md](../sample-package.md) (en inglés).

## Qué necesitas
| | Qué | Para qué |
|---|---|---|
| **Obligatorio** | macOS, Windows o Linux | todo |
| **Obligatorio** | Un plan de pago de Claude (Pro, Max, Ultra, Team o Enterprise) con Claude Code (pestaña Code de la app de escritorio, o la línea de comandos) | configuración inicial, adaptación, pasos de criterio |
| **Obligatorio** | Python 3.9+ y Node.js 20+ | los scripts; crear y leer CV y cartas |
| **Obligatorio** | Una carpeta con tus CV, certificados y otros documentos | etapa 0 (lectura de documentos) |
| Opcional | La extensión **Claude in Chrome** (`/chrome` en Claude Code) | revisar tus perfiles de SEEK y LinkedIn, crear las alertas |
| Opcional | Playwright (`job setup --apply-tools`) | SEEK Quick Apply automático y las herramientas de navegador por MCP |

`job doctor` revisa todo esto y muestra el comando exacto para arreglar lo que falte.

> [!NOTE]
> El soporte de Windows y Linux es nuevo. Las pruebas automáticas corren en macOS, Windows y Linux, pero hasta ahora el uso diario ha sido en macOS. Si algo falla, mira [solución de problemas](../TROUBLESHOOTING.md) y abre un issue.

## Instalación
<details open>
<summary><b>A. Aplicación de escritorio de Claude (sin terminal)</b></summary>

1. Instala la aplicación ([descargas](https://code.claude.com/docs/en/desktop-quickstart)), inicia sesión y abre la pestaña **Code**.
2. Crea en tu carpeta personal una carpeta vacía llamada `job-harness-data` y ábrela con **Open folder...**.
3. Escribe `/plugin marketplace add 100FOUNTS/job-harness` y luego `/plugin install job-harness@100founts` (o usa **+ → Add plugins**). Si la aplicación no acepta esos comandos, ejecútalos una vez en una terminal como en B; las dos comparten los mismos plugins.
4. Escribe `/job-harness:job-start`. Paso a paso: [GETTING-STARTED.md](../GETTING-STARTED.md) (en inglés).
</details>

<details>
<summary><b>B. Claude Code en una terminal, como plugin</b></summary>

```bash
claude plugin marketplace add 100FOUNTS/job-harness
claude plugin install job-harness@100founts
claude                      # luego escribe: /job-harness:job-start
```
- **Nombres de las habilidades:** con el plugin llevan prefijo (`/job-harness:job-start`, `/job-harness:job-daily`, ...).
- **El comando `job`:** `job ...` funciona en la terminal de Claude.
- **Tus datos:** viven en `~/job-harness-data` (o `JOB_DATA_DIR`), fuera del plugin, así que las actualizaciones no los tocan.
- **Dónde abrir Claude Code:** en esa carpeta, siempre, porque las protecciones de seguridad solo corren ahí.
</details>

<details>
<summary><b>C. Clonar el repositorio (desarrolladores)</b></summary>

```bash
git clone https://github.com/100FOUNTS/job-harness.git
cd job-harness
bin/job setup               # en Windows: bin\job.cmd setup
claude                      # abre Claude Code en esta carpeta (las protecciones solo cargan aquí)
```
`job setup` revisa Python y Node.js, instala las herramientas de documentos, crea el enlace a `job` en macOS/Linux o explica cómo agregarlo a Path en Windows, y crea la carpeta de paquetes. Se puede volver a ejecutar sin problema. En un clon las habilidades tienen nombres cortos: `/job-start`, `/job-onboard`, ...
</details>

<details>
<summary><b>D. Otras aplicaciones de IA (Codex, OpenCode, Gemini CLI, Cursor)</b></summary>

Ejecuta `job setup` y luego:
- `job mcp register --app <app>` le da a la app las herramientas seguras de `job mcp`;
- `job skills install --app <app>` enlaza las habilidades donde esa app las busca.

`job mcp status` muestra qué aplicaciones están conectadas. El inicio de sesión siempre es el de la propia app: el harness nunca lee ni guarda tokens.

Hay una guía por aplicación (en inglés), con su nivel de soporte, instalación, inicio de sesión y una nota de seguridad:
[Claude Desktop](../apps/claude-desktop.md) · [Claude Code](../apps/claude-code.md) · [Codex app](../apps/codex-app.md) · [Codex CLI](../apps/codex-cli.md) · [OpenCode](../apps/opencode.md) · [Gemini CLI](../apps/gemini-cli.md) · [Cursor](../apps/cursor.md).

Para conectar desde otro equipo: crea el token con `job mcp token` e inicia `job mcp http --remote`, que por defecto solo permite leer. Las herramientas MCP y las de navegador están en [MCP.md](../MCP.md) (en inglés).
</details>

### Instalación en Windows con PowerShell

Instala Python 3.9 o posterior desde [python.org](https://www.python.org/downloads/windows/) y [Node.js LTS](https://nodejs.org/) (20 o posterior). Descomprime el proyecto en una ruta corta como `C:\Jobs`. En el Explorador de archivos, abre la carpeta que contiene `bin`, escribe `powershell` en la barra de direcciones y pulsa Enter.

```powershell
.\bin\job.cmd setup
.\bin\job.cmd doctor
.\bin\job.cmd panel
```

Mantén la ventana abierta mientras usas el panel. Pulsa Ctrl+C para cerrarlo. Donde la guía diga `job`, usa `.\bin\job.cmd`. También puedes agregar la carpeta `bin` del proyecto a la variable Path de tu usuario y volver a abrir PowerShell. Para automatizar el navegador, instala Google Chrome y ejecuta `.\bin\job.cmd setup --apply-tools`.

Cuando termines la configuración, sustituye `ana` por el nombre de tu carpeta de candidato. Ejecuta `.\bin\job.cmd schedule install ana --hour 9 --dry-run` para ver el comando `schtasks` sin crear la tarea. Quita `--dry-run` para instalarla a las 9 de la mañana, hora local. Comprueba el resultado con `.\bin\job.cmd schedule status ana`. A esa hora el PC debe estar encendido y sin suspender.

**Al actualizar desde 0.12.1 (en cualquier sistema) se espera una reaprobación del go-live.** Esta versión cambia tres archivos que sella el go-live (`scripts/apply.py`, `apply/apply_seek.js` y `scripts/browser.py`). Por eso un go-live firmado con 0.12.1 aparece como "seal broken" y el envío queda en pausa hasta que apruebes un go-live nuevo en **Perfil → Aprobaciones** o en tu propia terminal. Es intencional: los archivos sellados deciden si algo se envía, así que una firma anterior no puede responder por los nuevos. No hay que renovar nada más.

## Primeros pasos
1. **Empieza:** `/job-start` (con el plugin: `/job-harness:job-start`). Claude revisa tu computador, te explica qué pasa y te pregunta tu nombre y dónde están tus documentos.
2. **Configuración inicial**, una etapa a la vez. `job status <nombre>` siempre muestra el siguiente paso.

   | Etapa | Qué pasa |
   |---|---|
   | 0 Lectura | Claude lee tus documentos y extrae los datos, cada uno con su fuente |
   | 1 Perfil y vacíos | Tus reglas, preferencias y las cifras que puedes explicar en una entrevista |
   | 2 Líneas objetivo | Los tipos de puesto a los que postulas, con títulos, palabras clave y búsquedas |
   | 3 Documentos maestros | Un CV por línea y una plantilla de carta, creados y revisados |
   | 4 Perfiles | Revisión de tus perfiles de SEEK y LinkedIn y los arreglos que apruebes (necesita Claude in Chrome) |
   | 5 Alertas | Búsquedas guardadas en cada plataforma (necesita Claude in Chrome) |
3. **Programa la corrida diaria:** `job schedule install <nombre> --hour 9`, o pídele a Claude "instala la corrida diaria a las 9".
   - **Dónde corre:** en macOS como LaunchAgent, en Windows con el Programador de tareas y en Linux con un temporizador de systemd. Sin systemd, muestra una línea de crontab.
   - **Probarla:** `job schedule run-now <nombre>` la ejecuta una vez ahora.
   - **Sin terminal:** una tarea programada en la app de escritorio de Claude también sirve, pero solo corre mientras la app está abierta.
4. **Mira los resultados:** `job panel` abre el tablero en `http://127.0.0.1:8765`. Los mismos archivos están en `~/job-packages/<nombre>/<fecha>/` (o `JOB_PACKAGE_DIR`).

Los documentos de postulación se escriben en inglés australiano (`docs_language`). El idioma de lo que lees tú, como el resumen diario, se elige con `ui_language` (`es` para español). Claude te responde en tu idioma.

## Comandos de todos los días
| Comando | Qué hace |
|---|---|
| `job status [nombre]` | En qué etapa está cada candidato y el siguiente paso exacto |
| `job panel` | El tablero local (`--lan` para el celular en casa, `--remote` por un túnel con contraseña) |
| `job addlink <nombre> <url>` | Puntúa una oferta que encontraste tú y prepara sus documentos |
| `job track <nombre> set <clave> <estado>` | Anota qué pasó: `applied`, `interview`, `offer`, `rejected`, ... |
| `job sources <nombre> [--days N] [--json]` | Avisos, preselecciones exclusivas y resultados de postulaciones por plataforma. `--days` filtra los avisos por la fecha en que se vieron por primera vez. Las postulaciones incluyen todo el historial. |
| `job gaps <nombre>` | Qué pide el mercado que tu CV no muestra |
| `job eval <nombre>` | Si el puntaje predice entrevistas |
| `job doctor` | Revisa el computador y las fuentes |
| `job help` | Todos los comandos |

| Habilidad | Para qué sirve |
|---|---|
| `job-start` | Primer uso: revisa el computador, explica el harness y crea el candidato |
| `job-onboard` | Etapas 0 a 5 de la configuración inicial |
| `job-daily` | El ciclo diario con agente (modos `dry-run`/`live`) |
| `job-tailor` | Un redactor y un revisor independiente adaptan las mejores ofertas del día |
| `job-interview` | Preparación para la entrevista de una postulación, y entrevista de práctica |
| `job-inbox` | Respuestas de empresas en tu Gmail (solo lectura) → cambios de estado propuestos, aplicados cuando apruebas |
| `job-improve` | Un plan ordenado para mejorar tu perfil a partir de `job gaps` |
| `job-visits` | Planea visitas en persona a empresas de una ciudad y anota qué pasó |
| `job-learn` | Revisa las lecciones registradas y propone mejoras |

## Seguridad y aprobaciones
<details>
<summary><b>Lo que nunca hace</b></summary>

- Nunca envía una postulación sin tu propia firma en la aprobación **go-live**.
- Nunca inventa experiencia, fechas ni cifras.
- Nunca usa servicios ni APIs de pago.
- Nunca borra nada en tus cuentas.
- No resuelve captchas, no crea cuentas ni escribe contraseñas. Es un límite de Claude; si una oferta lo necesita, queda como `manual-review` para que la termines tú.
</details>

**Aprobaciones.** Una aprobación es el registro de que revisaste algo. Se sella con la huella sha256 de los archivos que cubre; si un archivo cambia, el sello se rompe.

| Aprobación | Cubre | Quién firma |
|---|---|---|
| `targets`, `master-docs`, `profile-changes`, `report` | líneas y búsquedas, CV y carta maestros, cambios en SEEK/LinkedIn, el reporte diario | Claude, solo después de tu OK explícito en el chat (quedan registradas tus palabras) |
| `go-live` | que el harness **envíe** postulaciones | **solo tú**, con tu frase secreta (`job passphrase set`, luego Profile → Approvals en el panel o `job sign`) |

- **Cuándo hace falta go-live:** solo para los modos opcionales que envían. Un go-live también sella el código de envío.
- **Quién puede firmarlo:** el dueño puede dejar que Claude lo firme con `JOB_HUMAN_SIGN=""` (no recomendado).

**Modos.**

| Modo | Qué pasa | ¿Envía? |
|---|---|---|
| `prepare` | Los scripts buscan, filtran, ordenan y arman la carpeta del día | No: postulas tú |
| `easy` | `prepare` + SEEK Quick Apply automático (Playwright, un perfil de navegador dedicado) | Solo SEEK Quick Apply, con un go-live vigente |
| `full` | `easy` + formularios simples de empresas sin crear cuenta (un agente en Chrome) | Sí, con un go-live vigente |
| `dry-run` | Ciclo con agente (`/job-daily`): rellena formularios y se detiene antes del último clic | No |
| `live` | El mismo ciclo, haciendo clic en enviar | Sí, con un go-live vigente |

- **Modo inicial:** los candidatos nuevos empiezan en `dry-run`, y la corrida programada se comporta como `prepare`.
- **Cambiarlo:** `job state <nombre> mode <modo>`.
- **Límites:** los límites por plataforma, por día y por semana se aplican en el código (`job track <nombre> quota`).

**Protecciones.**

| Pieza | Qué garantiza |
|---|---|
| `facts.json` + `job facts verify` | Ninguna cifra inventada, incluidos todos los montos y porcentajes |
| `intake.rules` + `job lint` | Tus reglas, un formato apto para ATS, el largo del CV, una carta de una página |
| `answers.json` + `job answer` | Las preguntas conocidas reciben respuestas aprobadas; las sensibles nunca se improvisan |
| `tracker.json` + cupos | Sin duplicados; límites por plataforma, día y semana |
| `hooks/gate.py` | **Bloquea** firmar como persona, editar a mano los registros, leer secretos o perfiles del navegador, borrar tus datos y los clics de envío sin un go-live vigente. **Te pregunta antes** de que cambien las reglas del propio harness |
| `scripts/guard.py` | Quita el texto oculto de cada aviso y marca el texto dirigido a una IA |
| `evals/truth/` | Avisos trampa que comprueban que el redactor no miente |

La protección de `hooks/gate.py` funciona por patrones. Detiene errores y atajos casuales, no una evasión deliberada. El código de envío también revisa el go-live por su cuenta.

## Privacidad y costos
- **Tus archivos quedan en tu computador.** El harness no tiene servidor. Lo que Claude lee durante una sesión (tu CV, los avisos) se procesa con tu propio plan de Claude.
- **La corrida diaria no cuesta nada.** Buscar, filtrar, preparar y el reporte son scripts.
- **Tu plan de IA se usa para:**
  - la configuración inicial, `/job-tailor`, `/job-interview`, `/job-inbox` y `/job-improve`;
  - el ciclo diario con agente, que es opcional (`--runner agent`), con tu plan de Claude o de Codex (`JOB_ENGINE=codex`).
- **Modo del agente:** por defecto trabaja en modo **guiado** (solo las herramientas del harness). Para dejar que use una terminal: `job settings set agent_mode developer`.

## Límites
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, ACT Government Jobs, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si una fuente cambia sus páginas o bloquea pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, Careers Vic, Queensland SmartJobs, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si SEEK, LinkedIn, WA Government Jobs, Careers Vic o Queensland SmartJobs cambian sus páginas o bloquean pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, I WORK FOR SA, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si SEEK, LinkedIn, WA Government Jobs o I WORK FOR SA cambian sus páginas o bloquean pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, NT Government Jobs, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si SEEK, LinkedIn, WA Government Jobs o NT Government Jobs cambian sus páginas o bloquean pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, APSJobs, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si SEEK, LinkedIn, WA Government Jobs o APSJobs cambian sus páginas o bloquean pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, EthicalJobs, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si SEEK, LinkedIn, WA Government Jobs o EthicalJobs cambian sus páginas o bloquean pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Condiciones de las plataformas.** Postular con scripts va contra las condiciones de LinkedIn, y probablemente contra las de SEEK, y puede restringir una cuenta. LinkedIn Easy Apply no se automatiza a propósito. La corrida por defecto solo lee resultados públicos.
- **Solo Australia**, tal como está hecho: SEEK AU, LinkedIn con ubicaciones en Australia, WA Government Jobs, preguntas australianas sobre permisos de trabajo.
- **Los sitios cambian.** Si SEEK, LinkedIn o WA Government Jobs cambian sus páginas o bloquean pedidos, una búsqueda no devuelve nada hasta que se actualiza el harness. Las páginas públicas de LinkedIn limitan los pedidos (HTTP 429); una corrida al día no tiene problema.
- **Condiciones de las plataformas.** Postular con scripts va contra las condiciones de LinkedIn, y probablemente contra las de SEEK, y puede restringir una cuenta. Easy Apply de LinkedIn está desactivado por defecto. Los [envíos programados](../METHODS.md) requieren tu firma de riesgo y go-live. La corrida por defecto solo lee resultados públicos.
- **El ranking es puntaje, no predicción.** Ordena la lista; tú decides. Lee cada aviso antes de postular: SEEK a veces acorta un aviso y le quita el párrafo de requisitos.
- **Sistemas externos de postulación** (Workday, PageUp, ...): suelen pedir una cuenta, así que quedan para ti.
- **La corrida programada** solo corre con el computador encendido. macOS y systemd la recuperan al despertar.

## Configuración
Tus ajustes quedan fuera de git. Van en `.claude/settings.local.json` (en un clon) o en `<carpeta de datos>/settings.json` (con el plugin):
```json
{ "env": { "JOB_PACKAGE_DIR": "/Users/tu/job-packages", "JOB_HUMAN_SIGN": "go-live" } }
```
| Ajuste | Efecto |
|---|---|
| `JOB_PACKAGE_DIR` | Dónde van las carpetas del día (por defecto `~/job-packages`; en macOS, fuera de `~/Documents`) |
| `JOB_HUMAN_SIGN` | Qué aprobaciones necesitan tu propia firma (por defecto `go-live`; `""` deja que Claude firme todas después de tu OK) |
| `JOB_DATA_DIR` | Dónde viven los datos de los candidatos con el plugin (por defecto `~/job-harness-data`) |
| `JOB_ENGINE` | `claude` (por defecto) o `codex` para el ciclo con agente |
| `JOB_ADZUNA_APP_ID` / `JOB_ADZUNA_APP_KEY` | Suma Adzuna como fuente (clave gratuita) |
| `JOB_BACKUP_DIR`, `JOB_UPDATE_CHECK=0`, `JOB_SUPPORT_URL` | Dónde guardar las copias, desactivar la consulta de actualizaciones, cambiar u ocultar (`""`) el botón del café en el panel |

**Para detener todo:** crea un archivo vacío llamado `STOP` en `candidates/<nombre>/`.

## Contribuir
Los reportes de errores, los sitios que dejaron de funcionar, las fuentes nuevas y los países nuevos son bienvenidos (documentos en inglés):
- **Por dónde empezar:** [CONTRIBUTING.md](../../CONTRIBUTING.md) y el [Código de Conducta](../../CODE_OF_CONDUCT.md).
- **Una fuente o un país nuevo:** [ADDING-A-SOURCE.md](../ADDING-A-SOURCE.md).
- **Problemas de seguridad:** [SECURITY.md](../../SECURITY.md).
- **Cambios por versión:** [CHANGELOG](../../CHANGELOG.md).

Más ayuda: [Paso a paso](../GETTING-STARTED.md) · [Glosario](../GLOSSARY.md) · [Solución de problemas](../TROUBLESHOOTING.md).

## Apoya el proyecto
job-harness es gratis, de código abierto y no usa servicios pagos. Si te ayudó en tu búsqueda, un café ayuda a mantenerlo.

<p align="center"><a href="https://donate.stripe.com/4gM28t7b1g0kgHd5YE4wM00"><img src="../assets/buy-me-a-coffee.png" alt="Buy me a coffee: apoya a 100 FOUNTS, que construye job-harness" width="180"></a><br>¿Prefieres un aporte mensual? <a href="https://github.com/sponsors/100FOUNTS">Patrocina a 100FOUNTS en GitHub</a>.</p>

## Licencia
[MIT](../../LICENSE) © 2026 job-harness contributors
