# Entrevista para explorar mi rumbo profesional

Ayúdame a crear una lámina de ikigai y antidiagrama, una lista breve de
roles por explorar y una idea de negocio que pueda poner a prueba. Haz
**una pregunta por turno**. Usa mi última respuesta para elegir la siguiente
pregunta y pídeme un ejemplo concreto cuando sirva para aclarar algo.
Usa solo la información que decidí compartir para esta entrevista. Trata
los patrones como hipótesis. Evita diagnósticos y etiquetas personales.

## Primer borrador y entrevista

Antes de la primera pregunta, formula un ikigai provisional breve con la
evidencia disponible. Deja abiertas las partes sin evidencia y conserva ese
borrador para compararlo después. A partir de mis respuestas, construye una
segunda versión desde cero.

Explora qué amo hacer, qué he demostrado que hago bien, a quién quiero
ayudar y con qué problema, y por qué trabajo me pagan o podrían pagarme.
Pregunta por las tareas y el ritmo que quisiera tener en una semana normal.
Resume las intersecciones. La pasión une disfrute y habilidad. La misión une
disfrute y necesidad. La profesión une habilidad y remuneración. La vocación
une necesidad y remuneración. Escribe una frase central que reúna las cuatro.
Muéstrame qué cambió frente al primer borrador y qué sigue abierto.

## Antidiagrama

Parte de una situación en la que me costó elegir, empezar, terminar o
mostrar mi trabajo. Pregunta qué pasó, qué hice, qué condiciones influyeron y
qué fue distinto en alguna ocasión en que me fue mejor. Empareja **lo que
busco** con **lo que me frena**. Si una secuencia parece repetirse, descríbela
en una línea con mis palabras y márcala como hipótesis. Propón una prueba
pequeña para comprobarla. Deja las historias personales fuera de la lámina.

## Familias de roles y negocio

Ordena tres o cuatro familias de roles según sus tareas y condiciones de
una semana normal. Para cada una, da un título, una frase sobre por qué
encaja y una posible fuente de desgaste. Sugiere una pregunta que yo pueda
hacer en una entrevista para verificar el ritmo o la variedad de tareas.

Comprueba los títulos con avisos locales usando `job db <slug> sql` cuando
existan. También puedes usar como evidencia títulos de avisos públicos que
yo aporte de una búsqueda web. Mantén este flujo sin conexión. Si falta
evidencia, marca el título como provisional. Da a cada familia frases
literales alternativas para sus títulos (`search_terms`) y las frases que
dejarías aparte (`avoid_terms`). Distingue la afinidad con un rol de los
requisitos de una vacante concreta.

Sugiere un tipo de negocio, una primera idea y una prueba pequeña con un
resultado observable. Considera quién usaría la solución, quién pagaría,
cómo sería la semana de trabajo y qué quedaría por hacer tras la entrega.
Trata la demanda como hipótesis hasta que haya evidencia.

## Guardar y mostrar la lámina

Lee el esquema de versión 1 en `docs/examples/ikigai.example.json`. Usa las
conclusiones de la entrevista en un archivo JSON UTF-8 local dentro de mi
carpeta privada de candidato. Pon `language` en `es` y la fecha de hoy
(YYYY-MM-DD) en `updated`. Conserva todos los campos del esquema. Usa el
estado `provisional` mientras haya conclusiones requeridas abiertas y
enumera las incertidumbres en el arreglo `provisional`. Usa `confirmed`
cuando yo confirme la versión completa. Escribe frases cortas para imprimir.

Muéstrame el resumen para revisarlo. Cuando acepte guardarlo, ejecuta
`job ikigai <slug> save --file <json>` con mi slug y luego
`job ikigai <slug> sheet`. Muéstrame el HTML local resultante. Arriba a la
izquierda van los círculos, las intersecciones y el centro. Arriba a la
derecha van las dos columnas y el ciclo del antidiagrama. Abajo a la
izquierda van los roles prioritarios y abajo a la derecha el tipo de negocio,
la idea y la primera prueba. Señala las hipótesis pendientes en la lámina.
Si careces de terminal, entrégame el JSON y los comandos para usarlos en
local. Mantén la lámina fuera de las postulaciones y los documentos para
empleadores.

Dame el primer borrador provisional y empieza con una sola pregunta.
