# Access methods / Métodos de acceso

## English

Run `job methods <slug> [--json]` for a read-only list of methods, their risk and the reason each is enabled or disabled. `job doctor [slug] [--json]` includes the same information for one person or everyone. With no candidates it shows defaults. In the panel, open **Profile → Approvals**.

The optional file `candidates/<slug>/methods.json` sits beside `targets.json`. Keep searches in targets. For each platform and capability, use a method ID from the list or `false` to disable it. Unknown names and invalid values stop the run. Omitted entries use the defaults. This example disables LinkedIn searches and selects SEEK Quick Apply, which still requires consent.

```json
{
  "seek": {"read": "search", "apply": "quick-apply"},
  "linkedin": {"read": false},
  "wagov": {"read": "search"}
}
```

- Permitted methods are enabled, including the five company APIs and Adzuna (developer credentials required separately). Searches without a login are also enabled. SEEK internal search, LinkedIn guest search and WA Government search have IP risk because the relevant paths or terms restrict access. A disabled search is skipped before any request or retry.
- Unpermitted automation with an account may lead to account restrictions. To opt in, choose **Request approval** in the local panel, review the risk and sign with your passphrase. An agent can request approval but cannot sign, even with `JOB_HUMAN_SIGN=""`. Selecting a method in JSON cannot grant consent. The model reserves `profile` and `alerts` for future adapters. Existing browser and anti-bot rules still apply.
- For a terminal request, use the command below. Find the ID with `job gate list <slug>`. Revoke the signed approval with `job gate reject <slug> <id> --note "Withdraw consent"`: like granting, rejecting or revoking a risk approval is only for you (it asks for your passphrase in your own terminal or the local panel, and an agent shell is refused). An older signature will not reactivate the method. SEEK also checks the method for scripted dry runs. Sending still requires the right mode, intact go-live, available quota and a single-use permit.
- Anyone who already had SEEK Quick Apply authorised by a 0.12.1 go-live keeps it. The list shows `legacy`. The release recognises the exact 0.12.1 code seal and keeps that original human signature as the consent, including an old signature without a MAC (the legacy list is frozen the first time any command looks at it). Creating `methods.json` (even `{}`), changing a search setting, renewing go-live or a repeated risk request does **not** switch it off. Only your explicit decision does: `"apply": false` in `methods.json`, or rejecting or revoking the risk approval. A request replaced by a newer one is marked `superseded` and is never counted as a refusal. Changed candidate files or code still invalidate seals.
- **One go-live re-approval is expected after this release.** The go-live seal now covers more code (below), so a go-live signed under 0.12.1 shows "seal broken" and sending pauses until you approve a new go-live in **Profile → Approvals** or in your own terminal. This is deliberate: the files that decide whether anything is sent changed, and your old signature cannot vouch for them. Your SEEK consent (`legacy`) does not need renewing, and a schedule installed by 0.12.1 with the script runner (`run_prepare.sh`, the default) keeps working without reinstalling: only the LinkedIn path uses the scheduler token.
- **Sealed code in this release.** The seal lists `scripts/gates.py`, `scripts/apply.py`, `apply/apply_seek.js`, `scripts/browser.py` and `apply/harness_browser.js` (as before) plus `scripts/methods.py`, `scripts/run_daily.py`, `scripts/schedule.py`, `scripts/tracker.py`, `hooks/gate.py`, `apply/indeed.js` and `scripts/indeed_apply.py`. This release changes every file of the earlier seal, `apply_seek.js` included, and adds `methods.py`, `indeed.js` and `indeed_apply.py`.
- **Quota.** Every application that was sent counts for the day and week, whatever its status is afterwards: changing a job from `submitted` to another status does not give quota back. An attempt with no confirmation (`manual-review`) is recorded and shown by `job track <slug> quota`, and does not use the limits; after three in a row on a platform, sending stops there for the day. The dispatch is written when the send permit is spent, before the click.

```sh
job gate request <slug> --type riesgo-seek-quick-apply --description "Review SEEK account risk"
```

### SEEK in a signed-out browser (`"seek": {"read": "browser"}`)

Since 2026-12-16 SEEK answers 403 (Cloudflare) to the plain requests behind the default SEEK search. This opt-in method reads the same public pages the way a person would, in the Google Chrome you already have, and it is **off unless you choose it**:

```json
{"seek": {"read": "browser"}}
```

- **robots.txt.** SEEK's `robots.txt` disallows ad pages. This method is therefore shown with the same "may block your connection" risk as the other reads that sites restrict, and nothing turns it on except this line in your own `methods.json`. Choosing it turns the default SEEK search (`"search"`) off. SEEK email alerts stay on beside it as the backup: choosing any read method leaves email alerts enabled (`"read": false` turns everything off, `"read": "email-alerts"` selects only email).
- **What it does.** One fresh, temporary Chrome profile that is deleted afterwards. Never signed in, never your own browser profile, cookies or accounts. It only opens SEEK results pages and ad pages, reads what the page shows, and never clicks, types or submits anything. It does not call SEEK's API or GraphQL.
- **Undisguised.** It is a plain Playwright run of Chrome: no changed user agent, no stealth plugin, no hidden automation flags, no proxy.
- **Stops at the first "no".** On HTTP 403 or 429, a Cloudflare page, a CAPTCHA or a sign-in wall it stops reading SEEK, with the same messages as the default method, and does not retry. The block is remembered until the next local date for the whole computer (same connection): later steps and other people's runs do not open SEEK again that day. Hand any CAPTCHA or sign-in prompt to yourself in your own browser.
- **Small and slow.** At most 25 search pages and 40 ad pages per person per day in total, however many times the harness runs, 6 to 12 seconds apart. All result pages count towards the same limit. The count is kept in `.cache/seek-browser.json` in the data folder (a file that cannot be read counts as spent for that day, never as unlimited). Ad pages are split so no step starves the others: reading descriptions (triage) up to 25, preparing packages up to 10, and the closed-ad sweep and add-link share the remaining 15; the sweep checks the ads it looked at least recently first. If you have more than 15 SEEK searches, a different set of 15 runs each day so all of them are covered over the following days; the report says "seek: N searches left for the next days (daily budget)" and does not count them as errors.
- **Needs** Node.js, the browser tools (`job setup --apply-tools`) and Google Chrome. `job doctor` checks them, shows today's use and any block with its reason and time (without any request to SEEK) when you have chosen this method; if something is missing, the SEEK searches report one clear error and the rest of the run goes on.
- **Release note.** `scripts/methods.py` is part of the go-live seal, so after updating you sign `go-live` again.

### LinkedIn with a logged-in account (`"linkedin": {"read": "account"}`)

LinkedIn limits signed-out requests (HTTP 429). This opt-in method reads the same results and ads in a separate Chrome profile with a saved session. **LinkedIn does not allow automated reading and can restrict the account you use**, so it stays off until you do all three:

1. `job linkedin login`: a Chrome window opens on LinkedIn's login page. You enter your own details; the harness never sees them. The session stays in your private folder on this computer.
2. Approve `riesgo-linkedin-account` in **Profile → Approvals**. An agent cannot approve it.
3. Add `{"linkedin": {"read": "account"}}` to the candidate's `methods.json`.

- **Only reads.** It opens results and ad pages. It never clicks, types, applies, messages or changes the profile.
- **Small and slow.** 8 searches and 25 ads a day for the account, shared by every candidate on the computer, 15 to 30 seconds apart, one page (about 25 ads) per search. Searches left out go first the next day.
- **Stops at the first "no".** HTTP 403, 429 or 999, a security check or a closed session ends LinkedIn reading until the next day. It does not go back to signed-out requests. If the session ended, run `job linkedin login` again. `job linkedin status` shows today's use without contacting LinkedIn.

### LinkedIn Easy Apply

Off by default. Only you can sign `riesgo-linkedin-easy-apply` for your account. Sign in yourself with `job apply <slug> login linkedin` and close Chrome. Register local MCP again and reinstall `job schedule install <slug> --runner agent` after upgrading. Guest search stays independent.

In easy/full, only the scheduled agent run issues a single-use permit per job already marked `prepared`. `browser_submit` checks the job URL, Easy Apply dialog, risk signature, intact go-live and platform, daily and weekly limits. The browser helper then asks the Python harness once more, right before the final click, and refuses to click if that check fails or cannot run. Otherwise stop at review. Login, CAPTCHA, anti-bot or verification prompts always go back to you. Check uncertain sends yourself before retrying.

How a "scheduled run" is proven: `job schedule install <slug> --runner agent` creates a secret in your private folder and the operating system's scheduler passes it back (`--scheduled <token>`). The runner checks it, then creates a one-run proof tied to its run lock and start time, valid for that run only. A manual `run_daily.py --scheduled` without the token, or from an agent's shell, gets no permits. Limit: someone who can already read the scheduler's own definition as you (the plist, systemd unit or task) can replay the token. `job schedule install --print` hides it. Reinstall the schedule after upgrading so it carries the token.

Chrome: the hook judges the person the session works for (`JOB_ACTIVE_CANDIDATE`, set by the scheduled runner, or the only candidate) and blocks send clicks that name LinkedIn in any field or URL. A bare "Submit" click on an already open LinkedIn tab cannot be attributed by the hook, so it is a remaining limit; the harness never gives an agent a permit outside `browser_submit`.

## Español

Consulta `job methods <slug> [--json]` para ver los métodos, su riesgo y el motivo de cada estado sin modificar datos. `job doctor [slug] [--json]` muestra la misma información para una persona o para todas. Si no hay candidatos, muestra los valores predeterminados. En el panel, abre **Perfil → Aprobaciones**.

El archivo opcional `candidates/<slug>/methods.json` se guarda junto a `targets.json`, donde siguen las búsquedas. Usa el identificador del método o `false` para desactivarlo por plataforma y capacidad. Los nombres desconocidos y valores inválidos detienen la ejecución. Las entradas omitidas conservan los valores predeterminados. El ejemplo JSON de arriba desactiva las búsquedas de LinkedIn y selecciona Quick Apply de SEEK, que aún requiere consentimiento.

- Se habilitan los métodos permitidos, incluidas las cinco API de empresas y Adzuna, que requiere credenciales de desarrollador. También se habilitan las búsquedas sin iniciar sesión. La búsqueda interna de SEEK, la de invitados de LinkedIn y la del Gobierno de Australia Occidental conllevan riesgo de bloqueo de IP por restricciones de acceso. Las búsquedas desactivadas se omiten antes de enviar solicitudes o reintentos.
- La automatización no permitida con una cuenta puede provocar restricciones en ella. En el panel local, elige **Solicitar aprobación**, revisa el riesgo y firma con tu frase de contraseña. Un agente solo puede solicitar la aprobación, incluso con `JOB_HUMAN_SIGN=""`. Elegir un método en JSON no concede permiso. Las capacidades `profile` y `alerts` quedan reservadas para futuros métodos. Se mantienen las reglas del navegador y las paradas ante controles antibots.
- Para solicitar la aprobación desde la terminal, usa el comando anterior. Busca el identificador con `job gate list <slug>` y revoca la firma con `job gate reject <slug> <id> --note "Retiro mi consentimiento"`: igual que al concederla, rechazar o revocar una aprobación de riesgo es solo cosa tuya (pide tu frase de contraseña en tu propia terminal o en el panel local, y la terminal de un agente se rechaza). Ninguna firma anterior reactivará el método. SEEK también comprueba el método en simulaciones con el script. Enviar requiere además el modo adecuado, un go-live válido, cupo y un permiso de un solo uso.
- Quien ya tenía Quick Apply de SEEK autorizado con un go-live de 0.12.1 lo conserva. La lista muestra `legacy`. Esta versión reconoce el sello exacto del código de 0.12.1 y conserva esa firma humana original como consentimiento, incluso una firma antigua sin MAC (la lista heredada se congela la primera vez que cualquier comando la consulta). Crear `methods.json` (incluso `{}`), cambiar una búsqueda, renovar el go-live o repetir una solicitud de riesgo **no** lo desactiva. Solo lo hace tu decisión explícita: `"apply": false` en `methods.json`, o rechazar o revocar la aprobación de riesgo. Una solicitud sustituida por otra más nueva queda como `superseded` y nunca cuenta como rechazo. Los cambios en archivos del candidato o en el código siguen invalidando los sellos.
- **Tras esta versión se espera una reaprobación del go-live.** El sello ahora cubre más código (abajo), así que un go-live firmado con 0.12.1 aparece como "seal broken" y el envío queda en pausa hasta que apruebes un go-live nuevo en **Perfil → Aprobaciones** o en tu propia terminal. Es intencional: cambiaron los archivos que deciden si algo se envía y tu firma anterior no puede responder por ellos. Tu consentimiento de SEEK (`legacy`) no necesita renovarse, y una tarea instalada con 0.12.1 con el runner de scripts (`run_prepare.sh`, el predeterminado) sigue funcionando sin reinstalarla: solo la ruta de LinkedIn usa el token del programador.
- **Código sellado en esta versión.** El sello incluye `scripts/gates.py`, `scripts/apply.py`, `apply/apply_seek.js`, `scripts/browser.py` y `apply/harness_browser.js` (como antes) más `scripts/methods.py`, `scripts/run_daily.py`, `scripts/schedule.py`, `scripts/tracker.py` y `hooks/gate.py`. Esta versión cambia `gates.py`, `apply.py`, `browser.py`, `harness_browser.js`, `run_daily.py`, `schedule.py`, `tracker.py` y `hooks/gate.py`, y añade `methods.py`. `apply_seek.js` no cambia aquí.
- **Cupo.** Toda postulación enviada cuenta para el día y la semana, sea cual sea su estado después: pasar un trabajo de `submitted` a otro estado no devuelve cupo. Un intento sin confirmación (`manual-review`) queda anotado y se ve con `job track <slug> quota`, pero no gasta cupo; tras tres seguidos en una plataforma, los envíos paran ahí por ese día. El despacho se anota cuando se gasta el permiso de envío, antes del clic.

### SEEK en un navegador sin sesión (`"seek": {"read": "browser"}`)

Desde el 2026-12-16 SEEK responde 403 (Cloudflare) a las solicitudes simples de la búsqueda predeterminada de SEEK. Este método opcional lee las mismas páginas públicas como lo haría una persona, en el Google Chrome que ya tienes, y **está apagado salvo que lo elijas**:

```json
{"seek": {"read": "browser"}}
```

- **robots.txt.** El `robots.txt` de SEEK no permite las páginas de avisos. Por eso este método se muestra con el mismo riesgo de bloqueo de conexión que otras lecturas que los sitios restringen, y solo se activa con esta línea en tu propio `methods.json`. Al elegirlo se apaga la búsqueda predeterminada de SEEK (`"search"`). Las alertas por correo de SEEK siguen activas como respaldo: elegir cualquier método de lectura deja activas las alertas por correo (`"read": false` lo apaga todo, `"read": "email-alerts"` elige solo el correo).
- **Qué hace.** Un perfil de Chrome nuevo y temporal que se borra al terminar. Nunca con sesión iniciada, nunca tu propio perfil, cookies o cuentas. Solo abre páginas de resultados y de avisos de SEEK, lee lo que muestran, y nunca hace clic, escribe ni envía nada. No llama a la API ni al GraphQL de SEEK.
- **Sin disfraz.** Es una ejecución normal de Chrome con Playwright: sin cambiar el user agent, sin plugin de sigilo, sin banderas para ocultar la automatización, sin proxy.
- **Se detiene ante el primer "no".** Ante HTTP 403 o 429, una página de Cloudflare, un CAPTCHA o una pantalla de inicio de sesión deja de leer SEEK, con los mismos mensajes que el método predeterminado, y no reintenta. El bloqueo se recuerda hasta la siguiente fecha local para todo el computador (misma conexión): los pasos siguientes y las ejecuciones de otras personas no vuelven a abrir SEEK ese día. Resuelve tú mismo cualquier CAPTCHA o inicio de sesión en tu propio navegador.
- **Pocas páginas y despacio.** Como máximo 25 páginas de búsqueda y 40 de avisos por persona y por día en total, sin importar cuántas veces corra el harness, con 6 a 12 segundos entre una y otra. Todas las páginas de resultados cuentan para el mismo límite. La cuenta se guarda en `.cache/seek-browser.json` de la carpeta de datos (un archivo ilegible cuenta como agotado ese día, nunca como ilimitado). Las páginas de avisos se reparten para que ningún paso deje sin cupo a los demás: lectura de descripciones (triage) hasta 25, preparación de paquetes hasta 10, y la revisión de avisos cerrados y add-link comparten los 15 restantes; la revisión mira primero los avisos que revisó hace más tiempo. Si tienes más de 15 búsquedas de SEEK, cada día corre un grupo distinto de 15 para cubrirlas todas en los días siguientes; el informe dice "seek: N searches left for the next days (daily budget)" y no las cuenta como errores.
- **Necesita** Node.js, las herramientas del navegador (`job setup --apply-tools`) y Google Chrome. `job doctor` las revisa, muestra el uso de hoy y cualquier bloqueo con su motivo y hora (sin ninguna solicitud a SEEK) cuando eliges este método; si falta algo, las búsquedas de SEEK dan un error claro y el resto de la ejecución sigue.
- **Nota de versión.** `scripts/methods.py` forma parte del sello del go-live, así que tras actualizar debes firmar `go-live` de nuevo.

### Easy Apply de LinkedIn

Desactivado por defecto. Solo tú puedes firmar `riesgo-linkedin-easy-apply` para tu cuenta. Inicia sesión con `job apply <slug> login linkedin` y cierra Chrome. Tras actualizar, vuelve a registrar el MCP local y reinstala la tarea con `job schedule install <slug> --runner agent`. La búsqueda pública sigue siendo independiente.

En easy/full, solo la ejecución programada del agente emite un permiso de un uso por vacante que ya esté en `prepared`. `browser_submit` comprueba la URL, el formulario Easy Apply, la firma de riesgo, el go-live vigente y los límites por plataforma, día y semana. Después el ayudante del navegador vuelve a consultar al arnés en Python justo antes del clic final y no hace clic si esa comprobación falla o no puede ejecutarse. Si falta algo, se detiene en la revisión. El inicio de sesión, los CAPTCHA, los controles antibots y las verificaciones quedan siempre en tus manos. Comprueba cualquier envío incierto antes de reintentar.

Cómo se acredita una "ejecución programada": `job schedule install <slug> --runner agent` crea un secreto en tu carpeta privada y el programador del sistema lo devuelve (`--scheduled <token>`). El runner lo comprueba y crea una prueba de una sola ejecución, ligada a su bloqueo y a la hora de inicio. Un `run_daily.py --scheduled` manual sin el token, o desde la terminal de un agente, no recibe permisos. Límite: quien ya pueda leer como tú la definición del programador (plist, unidad systemd o tarea) puede reutilizar el token. `job schedule install --print` lo oculta. Reinstala la tarea tras actualizar para que lleve el token.

Chrome: el hook evalúa a la persona de la sesión (`JOB_ACTIVE_CANDIDATE`, que fija el runner programado, o el único candidato) y bloquea los clics de envío que nombren LinkedIn en cualquier campo o URL. Un clic "Submit" sin nombre en una pestaña de LinkedIn ya abierta no se puede atribuir desde el hook; es un límite que queda. El arnés nunca entrega un permiso a un agente fuera de `browser_submit`.

### LinkedIn con una cuenta (`"linkedin": {"read": "account"}`)

LinkedIn limita las peticiones sin sesión (HTTP 429). Este método opcional lee los mismos resultados y ofertas en un perfil de Chrome aparte, con la sesión guardada. **LinkedIn no permite la lectura automática y puede restringir la cuenta que uses**, por eso está apagado hasta que hagas las tres cosas:

1. `job linkedin login`: se abre Chrome en la página de acceso de LinkedIn. Escribes tus datos tú; el harness nunca los ve. La sesión queda en tu carpeta privada, en este equipo.
2. Aprueba `riesgo-linkedin-account` en **Perfil → Aprobaciones**. Un agente no puede aprobarlo.
3. Agrega `{"linkedin": {"read": "account"}}` al `methods.json` del candidato.

Solo lee: no hace clic, no escribe, no postula y no cambia el perfil. Hace como máximo 8 búsquedas y abre 25 ofertas al día por cuenta, con pausas de 15 a 30 segundos. Lo que no cabe un día va primero al siguiente. Se detiene hasta el día siguiente ante el primer rechazo, control de seguridad o sesión cerrada, y no vuelve a las peticiones sin sesión. `job linkedin status` muestra el uso del día sin contactar a LinkedIn.
