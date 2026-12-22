# Rumbo profesional (ikigai)

[English](../IKIGAI.md)

El rumbo profesional es un ejercicio local y opcional. Reúne tu ikigai,
un antidiagrama de lo que buscas y lo que te frena, algunas familias de
roles y una idea de negocio que puedes probar. Úsalo para comparar tus
intereses y condiciones de trabajo con los avisos que ya vio el harness.
Los patrones y la demanda del negocio son hipótesis.

## Comandos

Ejecuta estos comandos desde el harness. Reemplaza `<slug>` por tu slug.

| Comando | Qué hace |
|---|---|
| `job ikigai <slug> prompt [--lang es\|en]` | Imprime la entrevista para el asistente que elijas. El idioma predeterminado es inglés. |
| `job ikigai <slug> save --file <json>` | Valida y guarda el JSON de versión 1 en `candidates/<slug>/ikigai.json`. |
| `job ikigai <slug> check` | Valida el archivo guardado y enumera los campos o conclusiones que faltan. |
| `job ikigai <slug> sheet [--out <ruta>]` | Genera una lámina HTML autónoma, en A4 horizontal. Por defecto queda en `candidates/<slug>/ikigai.html`. Muestra hasta los primeros cuatro roles. |
| `job ikigai <slug> fit [--json]` | Compara todos los roles guardados con los títulos y veredictos históricos. |
| `job ikigai <slug> tracks` | Crea una propuesta de tracks pendiente. Revísala en el panel antes de aplicarla. |

[Consulta el ejemplo ficticio](../examples/ikigai.example.json) para ver
el esquema del JSON. Usa UTF-8, un máximo de 64 KiB y una fecha en formato
YYYY-MM-DD. Conserva todos los campos. Usa el estado `provisional` y
cadenas o listas vacías para conclusiones pendientes. Usa `confirmed`
cuando estén completas las conclusiones requeridas. Puedes dejar el ciclo
vacío si no identificaste uno. Escribe frases cortas y usa hasta seis roles,
cinco pares en el antidiagrama y tres entradas por círculo.

## Cómo leer el informe histórico

Cada rol busca frases literales en los títulos, respetando los límites de
palabra e ignorando mayúsculas y minúsculas. Si varias frases coinciden
dentro de un rol, el aviso cuenta una vez. Un aviso puede coincidir con
varios roles. Los títulos que incluyen una frase a evitar o una palabra de
seniority se cuentan como fuera de alcance (*Out of reach*). Para las demás
coincidencias se indica el último veredicto almacenado y cuántas carecen de
preselección o rechazo. Se muestran hasta cinco ejemplos de rechazo por rol,
con clave, título y empresa. Por cada track, se cuentan los preseleccionados
cuyo título no coincide con ninguna familia, independientemente de las
frases a evitar. El informe refleja decisiones históricas de los avisos
almacenados. El filtro habitual puede usar coincidencias más amplias,
requisitos y descripciones.

`tracks` propone añadir un track por cada nueva familia de roles con sus
frases de título, ajuste de ranking cero y las rutas de documentos y palabras
clave disponibles en el track principal. Usa el primero si ninguno está
marcado como principal. Tú decides el orden final. Revisa la lista completa
y vuelve a generar la propuesta si tus tracks cambiaron desde que la creaste.
El comando conserva el archivo de objetivos y las búsquedas vigentes.

## Privacidad

El comando usa archivos locales y SQLite. Funciona sin red y sin llamadas
a modelos. Si eliges un asistente externo para la entrevista, comparte solo
la información que quieras entregar a ese servicio. Mantén el JSON y cualquier
HTML exportado en un lugar privado. Git ignora las rutas predeterminadas del
JSON y del HTML. La lámina queda fuera del paquete diario, de los documentos
para empleadores y del flujo habitual de go-live. La propuesta solo toma de
la lámina los identificadores derivados de los roles y las frases de título,
junto con los ajustes heredados. Escribe tus notas personales en otros campos.

## Ejemplo ficticio

Una persona que disfruta redactar instrucciones claras y quiere recibir
comentarios temprano podría explorar redacción técnica y diseño de
aprendizaje. Su antidiagrama podría vincular ese deseo con el hábito de
pulir cada captura antes de compartirla. Una primera prueba sería observar
a alguien usando un borrador de la guía antes de editarlo. El informe permite
ver si los avisos históricos con esos títulos quedaron preseleccionados y
qué exclusiones influyeron.
