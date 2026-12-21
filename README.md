# Aldea Aether

¿Qué pasa con el precio de la madera cuando diez vecinos empiezan a construir una taberna? En Aldea Aether puedes seguir a los habitantes, observar sus intercambios y consultar la crónica de cada día. La aldea continúa en marcha mientras el proceso de simulación está activo, aunque cierres el navegador.

**Python · FastAPI · WebSockets · SQLite · React · TypeScript · Phaser · Ollama opcional**

![En la plaza de Aether los vecinos cambian de actividad mientras avanza el reloj](docs/media/aldea.gif)

[Ver en escritorio](docs/media/escritorio.png) · [Ficha de habitante en móvil](docs/media/movil.png) · [Explorar el motor](backend/app/simulation/engine.py) · [Ver las pruebas](backend/tests)

La animación reproduce 24 estados consecutivos del motor en modo demo. El navegador recibió los datos en memoria, sin servidor ni modelo externo.

## Primer recorrido

1. Abre **Población**, selecciona a Lucía y pulsa **Seguir**. Su ficha muestra necesidades, actividad y vínculos.
2. En **Cronología**, busca su nombre para ver las consecuencias de sus decisiones.
3. Consulta **Política** para ver el gobierno, los proyectos de construcción y el mercado. En **Diario** aparecen las crónicas cuando termina cada día.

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
| Administrador | Cambiar el reloj o el modelo, entrevistar, intervenir, reiniciar y gestionar partidas. |

La API usa `Authorization: Bearer <clave>` para las operaciones privadas. Mantén la clave fuera del repositorio y de las variables `VITE_*`. El historial de la aldea es visible para los espectadores. Para una demo pública utiliza un mundo de prueba, mantén la administración desactivada, limita solicitudes y conexiones en el proxy y usa HTTPS y WSS. Mantén Ollama en la red local.

### Inferencia opcional

Con Ollama disponible en local, descarga el modelo mediante `ollama pull qwen3:4b-instruct`. Selecciona Ollama en **Inferencia** como administrador o configura `INFERENCE_MODE=ollama` antes de crear el mundo. Las partidas recuperan su modo guardado. Si el proveedor falla, las reglas permiten que la simulación continúe.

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
- **Reglas por dominio.** El motor coordina [comercio](backend/app/simulation/economy.py), [conversaciones](backend/app/simulation/relationships.py), [elecciones y leyes](backend/app/simulation/politics.py) y [construcción](backend/app/simulation/construction.py).
- **Persistencia local.** [SQLite](backend/app/persistence/repository.py) conserva el estado entre reinicios. Usa un único proceso de simulación por mundo. La base de datos y las partidas locales se excluyen de Git.

## Pruebas

Con las dependencias instaladas, ejecuta desde la raíz en Linux o WSL.

```bash
(cd backend && DATABASE_PATH="$(mktemp -d)/tests.db" .venv/bin/python -m pytest -q)
(cd frontend && npm run build)
```

La suite usa clientes en memoria y dobles de inferencia. Cubre sincronización de dos navegadores, permisos, pausa con decisiones pendientes, conservación de recursos, elecciones y recuperación desde SQLite. [GitHub Actions](.github/workflows/ci.yml) ejecuta las pruebas y compila TypeScript y Vite en cada push y pull request.

## Licencia

[MIT](LICENSE) para el código del proyecto. Las dependencias, fuentes y modelos externos conservan sus propias licencias.
