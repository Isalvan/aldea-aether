# Aldea Aether

**Diez vecinos, un modelo de lenguaje local y ningún guion.** Se proponen metas, comercian, se enamoran, se pelean, votan sus leyes y salen a ayudarse cuando baja un lobo del bosque. Tú miras lo que pasa.

[![CI](https://github.com/Isalvan/aldea-aether/actions/workflows/ci.yml/badge.svg)](https://github.com/Isalvan/aldea-aether/actions/workflows/ci.yml)

**[Mírala en directo](https://aldea.aetherhub.es)**. Si está en pausa, es que mi ordenador está apagado: la IA corre ahí.

**Python · FastAPI · WebSockets · SQLite · React · TypeScript · Phaser · Ollama**

![Anochece en la aldea: se encienden los faroles mientras los vecinos siguen con lo suyo](docs/media/aldea.gif)

> **Día 46.** Los lobos bajan a la aldea. Tomás cae ante uno y pasa un día en casa. Al anochecer otro ataca a Javier; Elena acude a ayudarle y lo abaten entre los dos. Se reparten la carne: cuatro raciones para él y tres para ella. Cuatro días antes alguien había propuesto en el tablón una «Aldea sin armas». Se aprobó.
>
> Pasó en una partida de prueba. Nadie lo escribió.

La simulación corre en el servidor y sigue aunque cierres el navegador. Funciona sin GPU ni modelo en modo demo, con decisiones por reglas.

| Escritorio | Móvil |
| --- | --- |
| ![Vista de escritorio con la lista de habitantes y la fauna cercana](docs/media/escritorio.png) | ![Vista móvil de la plaza](docs/media/movil.png) |

## Qué pasa en la aldea

- **Metas propias.** Cada habitante se propone algo para varios días, lo divide en pasos y busca otra vía o renuncia cuando se tuerce.
- **Vida social.** Dan, piden, prometen, roban, enseñan, fundan grupos, se hacen amigos o pareja y rompen. Los préstamos, los negocios y los boicots salen de combinar esas piezas.
- **Ideas inventadas.** El modelo puede escribir algo que no está en la lista. Se traduce a esas piezas y, si es imposible, fracasa y se recuerda.
- **Política.** Con el modelo activo, los votos, las propuestas y las candidaturas los decide cada habitante con su carácter y sus recuerdos. Antes de proponer ve lo que ya hay en el tablón.
- **Peleas y animales.** Hay ocho especies, del conejo al oso; cuanto más dura es la presa, más comida da. Quien se queda sin vida pasa 24 horas en casa y pierde sus monedas. Los amigos acuden a ayudar.
- **Un pueblo que crece.** Talan el bosque para ganar sitio, construyen y pueden derribar lo que levantaron.
- **Memoria que cambia.** Al empezar el día repasan lo vivido y se forman opiniones. Los rumores solo pasan si alguien los cuenta, y pueden deformarse.

## Primer recorrido

1. Abre **Población**, selecciona a Lucía y pulsa **Seguir**. Su ficha muestra necesidades, meta, vínculos y recuerdos.
2. En **Cronología**, el filtro **Historias** reúne lo más jugoso.
3. **Política** enseña el tablón, las leyes y las obras. **Diario** guarda la crónica de cada día.
4. Como administrador, **Pregunta al pueblo** responde dudas sobre lo que está pasando.

## Ejecución local

Necesitas Python 3.11 o posterior y Node.js 22 con npm. Los comandos presuponen una shell de Linux o WSL. Abre dos terminales en la raíz del proyecto.

En la primera, copia la configuración solo si aún no tienes un archivo `.env`. El ejemplo inicia los mundos nuevos en modo demo con decisiones basadas en reglas.

```bash
cp -n .env.example .env
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

En la segunda, instala la interfaz y ejecútala.

```bash
cd frontend
npm ci
npm run dev
```

Abre [la aldea](http://127.0.0.1:5173) o consulta [la API interactiva](http://127.0.0.1:8000/docs). Vite redirige `/api` y `/ws` a FastAPI. Si cambias los puertos, ajusta `VITE_API_TARGET` en `frontend/.env.local` y los orígenes permitidos en el backend.

### Espectadores y administración

Por defecto se puede observar la aldea. Sin `ADMIN_TOKEN` el backend rechaza las operaciones administrativas. Para habilitarlas, genera una clave local.

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Guarda el resultado en `ADMIN_TOKEN` dentro del archivo `.env` de la raíz y reinicia el backend. Pulsa el candado de la cabecera e introduce la clave. La pestaña la conserva en memoria hasta cerrar sesión o recargar.

| Acceso | Operaciones |
| --- | --- |
| Espectador | Consultar el mundo, habitantes, sucesos, crónicas y métricas. Recibir actualizaciones por WebSocket. |
| Administrador | Cambiar el reloj o el modelo, preguntar al pueblo, entrevistar, intervenir, reiniciar y gestionar partidas. |

La API usa `Authorization: Bearer <clave>` para las operaciones privadas. Mantén la clave fuera del repositorio y de las variables `VITE_*`. El historial de la aldea es visible para los espectadores. Para una demo pública utiliza un mundo de prueba, mantén la administración desactivada, limita solicitudes y conexiones en el proxy y usa HTTPS y WSS. Mantén Ollama en la red local.

### Inferencia opcional

Con Ollama disponible en local, descarga el modelo mediante `ollama pull qwen3:4b-instruct`. Selecciona Ollama en **Inferencia** como administrador o configura `INFERENCE_MODE=ollama` antes de crear el mundo. Las partidas recuperan su modo guardado. Una partida antigua de 48×36 se ensancha a 72×54 al cargarla y no se puede deshacer; copia antes `data/world.db` si quieres conservarla igual. Si el proveedor falla, las reglas permiten que la simulación continúe.

## Arquitectura

```mermaid
flowchart LR
    UI[React y Phaser] -->|HTTP| API[FastAPI]
    API -->|WebSocket| UI
    API <--> Motor[Motor Python]
    Motor <--> DB[(SQLite)]
    Motor --> Cola[Cola de decisiones]
    Cola --> LLM[Ollama]
    Cola --> Reglas[Reglas locales]
    LLM --> Validar[Validación de acciones]
    Reglas --> Validar
    Validar --> Motor
```

- **Un reloj compartido.** [AppRuntime](backend/app/api/runtime.py) coordina el avance y las actualizaciones. Phaser interpola el movimiento. Cada navegador controla su cámara sin modificar la simulación.
- **Decisiones con latencia.** El [servicio de inferencia](backend/app/inference/service.py) limita las solicitudes simultáneas. El motor comprueba que la acción siga siendo posible antes de aplicarla. Una pausa puede invalidar una respuesta pendiente.
- **El modelo decide, el motor ejecuta.** El hambre, el sueño y los pasos de un plan ya empezado no consultan al modelo. Solo se encolan las decisiones que pueden responderse antes de caducar; el resto sigue la rutina por reglas.
- **Lo serio lo decide el modelo.** [civic](backend/app/simulation/civic.py) pregunta cada voto aparte, con lo que ese vecino sabe. Con «¿a favor o en contra?» el modelo de 4B decía que sí a todo, así que ahora elige entre dos aldeas, con la norma o sin ella, tras pensar lo mejor y lo peor.
- **Un bosque con límites.** [forestry](backend/app/simulation/forestry.py) permite talar seis árboles al día entre todos y conserva al menos la mitad.
- **Un buscador de recuerdos.** [memory_search](backend/app/simulation/memory_search.py) elige los recuerdos de cada habitante por parecido, importancia, actualidad y personas. Trabaja con texto, sin otro modelo ni base vectorial.
- **Reglas por dominio.** El motor coordina [comercio](backend/app/simulation/economy.py), [conversaciones](backend/app/simulation/relationships.py), [elecciones y leyes](backend/app/simulation/politics.py), [construcción](backend/app/simulation/construction.py), [combate](backend/app/simulation/combat.py) y [fauna](backend/app/simulation/wildlife.py).
- **Persistencia local.** [SQLite](backend/app/persistence/repository.py) conserva el estado entre reinicios. Usa un único proceso de simulación por mundo. La base de datos y las partidas locales se excluyen de Git.

## Pruebas

Con las dependencias instaladas, ejecuta desde la raíz en Linux o WSL.

```bash
(cd backend && DATABASE_PATH="$(mktemp -d)/tests.db" .venv/bin/python -m pytest -q)
(cd frontend && npm run build)
```

La suite usa clientes en memoria y dobles de inferencia. Cubre sincronización de dos navegadores, permisos, pausa con decisiones pendientes, conservación de recursos, elecciones y recuperación desde SQLite. [GitHub Actions](.github/workflows/ci.yml) ejecuta las pruebas y compila TypeScript y Vite en cada push y pull request.

## Ponerla en internet

[deploy/vps](deploy/vps/README.md) deja el mundo en un servidor con Docker y Caddy, en modo de solo mirar, y usa la IA de tu PC por un túnel privado.

## Licencia

[MIT](LICENSE) para el código del proyecto. Las dependencias, fuentes y modelos externos conservan sus propias licencias.
