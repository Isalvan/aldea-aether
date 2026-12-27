# Aldea Aether — instrucciones para agentes de desarrollo

## 1. Visión del proyecto

Crear un simulador web de vida artificial en el que una población de habitantes autónomos vive en un mundo 2D persistente. Cada habitante tiene una personalidad, necesidades, recuerdos, relaciones y objetivos propios. La sociedad evoluciona mediante las decisiones de los habitantes y las consecuencias de sus acciones.

La experiencia principal consiste en observar el mundo, descubrir las historias que surjan de él e intervenir opcionalmente como administrador. El simulador debe poder funcionar durante horas, conservar su historia entre reinicios y permitir que otros usuarios observen el mismo mundo desde un navegador.

El proyecto está inspirado en los simuladores de colonias y de vida. Desarrollar una identidad visual, mecánicas y personajes originales.

## 2. Decisiones acordadas

| Área | Decisión |
| --- | --- |
| Plataforma | Web, accesible desde escritorio y móvil |
| Mundo visual | Phaser, 2D pixel art |
| Interfaz | React + TypeScript |
| Simulación y API | Python + FastAPI |
| Comunicación en vivo | WebSocket |
| Persistencia | SQLite |
| Inferencia | Ollama local |
| Modelo inicial | `qwen3:4b-instruct` cuantizado a 4 bits |
| Población inicial | 10 habitantes |
| Idioma inicial | Español |

El simulador admite modelos configurables y funciona también en modo demo. Mantener el motor independiente del hardware de inferencia.

Las operaciones administrativas requieren ADMIN_TOKEN. Mantener el WebSocket de solo lectura y proteger las nuevas operaciones de escritura con el router admin.

## 3. Primer MVP

Construir primero una pequeña aldea con 10 habitantes, cada uno identificado por nombre, apariencia, personalidad e historia inicial. El mapa debe contener terreno transitable, obstáculos, casas, zonas de trabajo, una plaza y fuentes accesibles de alimentos y otros recursos.

El MVP será satisfactorio cuando sea posible:

- Ver habitantes moverse y actuar de manera autónoma en un mapa navegable.
- Observar un ciclo de día y noche, necesidades que evolucionan y actividades que las satisfacen.
- Ver decisiones, conversaciones y sucesos realmente generados por el modelo local y ejecutados en el mundo.
- Seleccionar un habitante y consultar su actividad, objetivos, necesidades, recuerdos y relaciones.
- Pausar, reanudar y cambiar la velocidad de la simulación.
- Reiniciar el servidor y recuperar el mundo, incluidos sus habitantes, inventarios, vínculos e historia.
- Consultar las métricas de inferencia para saber cuánto tarda y qué volumen de consultas puede soportar el equipo.
- Abrir el mundo en dos navegadores y observar el mismo estado.

## 4. Arquitectura y responsabilidades

```mermaid
flowchart TD
    Browser[React + Phaser] <-->|HTTP y WebSocket| API[FastAPI]
    API <--> Engine[Motor de simulación]
    Engine <--> DB[(SQLite)]
    Engine --> Queue[Cola de decisiones]
    Queue --> LLM[Ollama + Qwen3 4B]
    LLM --> Validate[Validación de acciones]
    Validate --> Engine
```

El servidor es la autoridad sobre el estado del mundo y su reloj. El navegador renderiza ese estado y envía comandos autorizados. Los clientes pueden conectarse o desconectarse mientras la simulación continúa en el servidor.

El motor gestiona las reglas físicas, el movimiento, las necesidades, la disponibilidad de recursos, las consecuencias y el paso del tiempo. El modelo decide intenciones y produce conversaciones a partir del contexto disponible para el habitante.

El servicio de inferencia traduce las decisiones solicitadas por el motor a llamadas a Ollama, valida la respuesta y devuelve una acción tipada. Encapsular la comunicación con Ollama para facilitar el cambio de modelo o proveedor local.

Estructura inicial sugerida:

```text
AGENTS.md
README.md
backend/
  app/
    main.py
    simulation/
    agents/
    inference/
    persistence/
    api/
  tests/
frontend/
  src/
    world/
    components/
    api/
    types/
data/
```

## 5. Habitantes y simulación

Cada habitante debe tener, como mínimo:

- Identidad estable, nombre, rasgos de personalidad e historia personal breve.
- Posición, vivienda, actividad actual e inventario.
- Necesidades cuantificables de hambre, energía y socialización.
- Objetivos actuales y preferencias.
- Recuerdos de hechos y experiencias con marca temporal.
- Relaciones individuales que puedan cambiar según las interacciones.
- Última decisión, próxima oportunidad de decidir y estado de la acción en curso.

El mundo tendrá un reloj simulado desacoplado de los fotogramas de la interfaz y una semilla configurable para generar escenarios reproducibles. El motor deberá comprobar las condiciones de cada acción y aplicar sus efectos de manera coherente.

Empezar con acciones concretas: caminar a un destino, comer, dormir, trabajar, recolectar, conversar, intercambiar recursos y esperar. Cada acción debe tener requisitos, duración y consecuencias definidas en el motor.

Las personalidades y experiencias influyen en las decisiones. Los sucesos sociales deben aparecer por interacciones reales entre habitantes. Registrar los hechos que ocurran, incluso cuando contradigan las intenciones iniciales de un personaje.

## 6. Modelo local y presupuesto de inferencia

Configuración inicial propuesta:

```text
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3:4b-instruct
OLLAMA_NUM_CTX=4096
OLLAMA_NUM_PREDICT=192
OLLAMA_MAX_CONCURRENT=1
```

Comando para descargar el modelo cuando Ollama esté instalado:

```bash
ollama pull qwen3:4b-instruct
```

Mantener un único modelo cargado y compartirlo entre todos los habitantes. Limitar el contexto y la respuesta, utilizando una cola de decisión con concurrencia y frecuencia configurables. Medir el rendimiento real antes de aumentar la población o la concurrencia.

La simulación convencional resuelve el movimiento, las necesidades y las acciones ya iniciadas. Solicitar inferencia cuando un personaje deba elegir un objetivo, reaccionar ante un suceso significativo o participar en una interacción social. Las decisiones en curso deben respetar la pausa del mundo.

Para cada solicitud, proporcionar al modelo:

1. Identidad, rasgos y objetivos del habitante.
2. Situación actual, necesidades e inventario.
3. Información que el habitante puede percibir en su entorno.
4. Recuerdos relevantes y relaciones con los presentes.
5. Acciones disponibles y restricciones aplicables.

El modelo devolverá una respuesta corta, estructurada mediante un esquema JSON. Ejemplo orientativo:

```json
{
  "action": "talk",
  "target_id": "villager-07",
  "speech": "¿Te apetece recoger fruta conmigo?",
  "intention": "Quiero conocer mejor a mi vecino y conseguir comida."
}
```

`intention` representa una intención breve generada para el personaje, apta para mostrar en la interfaz. Validar `action`, `target_id` y los demás parámetros contra el estado actual antes de ejecutar. Una respuesta atrasada, inválida, interrumpida o cuya acción haya dejado de ser posible debe descartarse o resolverse mediante una acción segura del motor. El modelo solo solicita operaciones del catálogo de acciones; carece de acceso a comandos del sistema, archivos arbitrarios, red externa y SQL libre.

Si Ollama no está disponible, informar de ello en la interfaz y conservar el mundo de forma coherente. Puede existir un modo de demostración con comportamiento basado en reglas, claramente identificado, para desarrollar y probar la simulación sin inferencia.

Medir solicitudes, latencia, tasa de errores, decisiones pendientes y tokens cuando Ollama los proporcione. Documentar la memoria y velocidad observadas en los benchmarks reales.

## 7. Memoria y persistencia

SQLite debe almacenar el estado del mundo, los habitantes, las relaciones, los inventarios, las acciones pendientes y los sucesos relevantes. Utilizar transacciones para operaciones que modifiquen varios elementos, como un intercambio de recursos.

Los recuerdos deben tener propietario, fecha, participantes, importancia y descripción del hecho. Recuperar un número limitado de recuerdos por relevancia, participantes y actualidad. Mantener el historial persistente y resumirlo progresivamente cuando resulte necesario para controlar el tamaño de las solicitudes.

Registrar las conversaciones y las consecuencias de las acciones como sucesos del mundo. Evitar la repetición de recuerdos y efectos cuando se reintenta una operación. La información privada de cada habitante debe preservarse en el contexto de decisión.

### Autonomía: decisiones de arquitectura

- Las metas (`planning.py`), las ideas inventadas (`improvise.py`) y las acciones sociales (`primitives.py`) comparten un mismo formato, `PlanStep`. Una capacidad nueva se añade como pieza y queda disponible para las tres.
- El modelo propone; el motor valida requisitos, cobra el coste y conserva bienes y monedas. Los rasgos con poder político no pueden obtenerse desde una reflexión.
- Hambre, sueño y pasos de un plan en marcha se resuelven sin inferencia (`attend_body`, `advance_plan`). `InferenceService.has_room` limita la cola según latencia y velocidad: sin ese límite, con `qwen3:4b-instruct` (unos 2 s por decisión) las respuestas caducaban y los habitantes se quedaban sin comer.
- La reflexión por reglas se aplica al momento y el modelo la enriquece después; la respuesta se descarta si hubo pausa o reinicio.
- Las normas son leyes con una regla (`NormRule`): causa, efecto, cantidad y alcance. Sin testigos no hay consecuencias.
- Un solo buscador de recuerdos filtra por propietario. Los recuerdos privados nunca se convierten en rumor.
- El pueblo se amplía talando (`forestry.py`, mapa de 72×54): máximo 6 árboles al día, nunca menos de la mitad del bosque inicial ni las 3 filas del borde, sea cual sea el origen de la decisión. Las casillas taladas se guardan en `WorldMap.cleared`; una partida de 48×36 se ensancha una vez al cargarla. Demoler sin ser alcalde ni tener ley (`demolish_id`) es vandalismo y solo pesa con testigos.
- Votos, propuestas, candidaturas, peleas, robos, parejas y grupos nunca los decide una regla con el modelo activo (`engine.llm_active`, `SERIOUS_STEPS`). `civic.py` pregunta lo político aparte. No se insinúa el voto: la pregunta compara dos aldeas porque «a favor/en contra» daba siempre que sí con `qwen3:4b-instruct`. Al tocarla, medir el reparto con el modelo real.
- `society.proposal_problem` es el único filtro del tablón: sin duplicados, y una norma con la misma causa y ámbito es una reforma que sustituye a la vigente.
- Nadie muere (`combat.py`): a 0 de vida son 24 h en casa y las monedas van al fondo común. Peleas y fauna usan generadores de azar propios. Las reacciones ante animales (huir, defenderse, acudir a ayudar) sí van por reglas, porque no pueden esperar a la cola.
- La despensa se rellena por reglas antes de tener hambre (`autonomy.restock`). Sin eso había escasez casi la mitad del tiempo aunque los huertos estuvieran llenos.
- El chat del pueblo (`guide.py`) es de solo lectura y exige administrador, porque consume inferencia.
- `tick_update` solo lleva lo que cambió desde la última difusión (`runtime._delta`); el snapshot iguala antes la base para que nadie se quede con un valor viejo. `broadcast` nunca espera a la red: cada cliente tiene su cola y, si se llena, recibe un snapshot. Ensayo local: 3 KB/s por espectador. Un campo nuevo del mundo que deba verse en vivo se añade a `_DELTA_FIELDS` y a `TickUpdatePayload`.
- `PAUSE_WITHOUT_AI` (activo en el VPS) para el mundo mientras no responda el modelo: `clock.waiting_for_ai` distingue esa pausa, que acaba sola, de la del administrador, que no se toca.
- Los animales no pisan edificios ni obras, ni la casilla de alrededor (`wildlife.off_limits`): su dibujo es más ancho que su casilla y parecían estar dentro.
- Juntar en `main` publica en aldea.aetherhub.es (job `desplegar`). El paquete solo lleva `backend/` y `web/`: `compose.yml` y `recibir.sh` se actualizan a mano con `publicar.sh`, porque con ellos la clave de GitHub mandaría en todo el VPS.
- Despliegue público (`deploy/vps`): el mundo corre en el VPS y el PC presta Ollama por un túnel SSH hacia un socket Unix (`OLLAMA_SOCKET`) que solo lee el backend. Caddy publica una lista cerrada de rutas de lectura; una ruta pública nueva hay que añadirla a `aldea.caddy`, y nunca una de administración. `HISTORY_DAYS` limita la historia porque a 0,5 s por paso son unos 600 días de aldea por día real.
- Comer dura 8 pasos y se duerme hasta recuperar energía, para que se vea en pantalla. El servidor atiende 3 consultas a la vez (`OLLAMA_MAX_CONCURRENT=3` en `aldea.env` y `OLLAMA_NUM_PARALLEL=3` en el PC): 12 consultas pasaron de 21,4 s a 11,7 s en una RX 9070.
- Presión (`pressure.py`): sube solo por cosas que pasan (promesas rotas, rechazos, golpes, robos, animales, hambre, sueño) y baja despacio cada día. Desde 50 se pregunta al modelo, como consulta cívica `strain`, si se aguanta, se desahoga o pierde el norte; la manía la inventa él y dura 1 a 5 días. No hay sorteo ni manías escritas, y en modo demo nadie la pierde. Calibrado con 60 días de la partida: unas 2 consultas cada 5 días de aldea.
- El modo demo ejercita todo lo anterior sin GPU, pero no revela problemas de cola o repetición: probar también con el modelo real.

## 8. Experiencia web

Priorizar una vista de mundo amplia, legible y agradable de observar. Utilizar una estética original de pixel art, animaciones de personajes, variaciones de iluminación y elementos ambientales que ayuden a entender qué sucede en la aldea.

Funciones de la interfaz:

- Cámara con movimiento y zoom, mapa 2D y selección de habitantes.
- Reloj, población, recursos globales y controles de velocidad.
- Panel de habitante con necesidades, actividad, personalidad, intención, relaciones y recuerdos visibles al espectador.
- Cronología en vivo de conversaciones, decisiones y acontecimientos importantes.
- Indicador del estado del modelo y métricas de inferencia.
- Diseño adaptable a móvil y ordenador.

Los espectadores podrán consultar el mundo por navegador. El control de tiempo y las intervenciones pertenecen al administrador. Mantener por defecto el servidor accesible en local; antes de compartirlo externamente, incorporar autenticación de administrador, acceso de solo lectura para espectadores y un despliegue o túnel expresamente autorizado. El endpoint de Ollama debe permanecer accesible exclusivamente por el backend local.

## 9. Hoja de ruta

### Fase 1 — Prototipo funcional

- Inicializar backend, frontend y persistencia.
- Implementar el reloj, el mapa, 10 habitantes y el ciclo de necesidades.
- Construir las acciones básicas y ejecutar una simulación sin modelo para comprobar la coherencia.
- Integrar Ollama, el esquema de respuesta y la cola de decisiones.
- Mostrar el mundo y las acciones en tiempo real en la interfaz.
- Implementar controles, selección de habitantes y guardado/carga.
- Ejecutar un experimento con Qwen3 4B y registrar métricas de rendimiento.

### Fase 2 — Vida social y profundidad

- Conversaciones con turnos y memoria de las interacciones.
- Amistades, rivalidades, conflictos y cooperación.
- Intercambio de bienes, profesiones, economía y escasez.
- Agregar sucesos ambientales e intervenciones del administrador.
- Mejorar la apariencia, accesibilidad y experiencia móvil.

### Fase 3 — Civilización persistente

- Mayor población según los resultados de rendimiento.
- Construcción, expansión territorial y grupos organizados.
- Normas comunitarias, instituciones y transmisión de conocimiento.
- Historia multigeneracional y evolución del asentamiento.
- Modo espectador compartido y experimentos comparables entre mundos.

Las fases posteriores son ideas de ampliación sujetas a la experiencia obtenida en el MVP. Priorizar la autonomía, la coherencia y el rendimiento antes de aumentar la complejidad.

## 10. Criterios de trabajo para agentes

- Leer este archivo y el estado del repositorio antes de modificar código. Actualizar el README con las instrucciones de instalación y ejecución que funcionen realmente.
- Entregar incrementos pequeños y completos, conservando el comportamiento verificable de los incrementos anteriores.
- Mantener contratos tipados y compartidos entre frontend y backend. Evitar duplicar la lógica de simulación en la interfaz.
- Tratar Ollama como dependencia externa que puede fallar, tardar o devolver datos inválidos. Usar un doble de inferencia para los tests deterministas y una prueba aparte con el modelo real.
- Verificar como mínimo el avance del reloj, las restricciones de acciones, la conservación de recursos, la recuperación del estado y la pausa mientras existen llamadas pendientes al modelo.
- Al modificar la interfaz, verificar su funcionamiento en un navegador de escritorio y con un ancho de pantalla móvil.
- Mantener los datos del mundo y los modelos descargados fuera del control de versiones; proporcionar configuración de ejemplo sin secretos.
- Registrar decisiones arquitectónicas que cambien este plan y resultados de pruebas de rendimiento para que los agentes posteriores dispongan del contexto correcto.
- No instalar servicios persistentes en el equipo, publicar el mundo ni exponer datos o puertos a Internet sin autorización del propietario.

## 11. Referencias técnicas

- [Qwen3 4B Instruct en Ollama](https://ollama.com/library/qwen3:4b-instruct)
- [API de Ollama](https://docs.ollama.com/api/introduction)
- [Compatibilidad de GPU de Ollama](https://docs.ollama.com/gpu)
- [Phaser](https://phaser.io/)
- [React](https://react.dev/)
- [FastAPI](https://fastapi.tiangolo.com/)
- [SQLite](https://www.sqlite.org/docs.html)
