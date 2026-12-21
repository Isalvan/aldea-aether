# La aldea en un VPS, con la IA en casa

```mermaid
flowchart LR
    V[Navegador] -->|HTTPS y WebSocket| C[Caddy]
    C -->|web| W[Archivos estáticos]
    C -->|solo mirar| A[Aldea en Docker]
    A -->|socket privado| T((Túnel SSH))
    T --> O[Ollama en tu PC]
```

El mundo vive en el VPS. Tu PC solo presta la IA: abre él la conexión, así que no hay que tocar el router. Sin túnel, la aldea se pausa, lo explica en pantalla y sigue sola cuando vuelve la IA. Con `PAUSE_WITHOUT_AI=false` seguiría con reglas.

## La primera vez

1. En el DNS, crea un registro `A` de `aldea` hacia la IP del VPS.
2. En el VPS, prepara la configuración y pon una clave larga en `ADMIN_TOKEN`:

   ```bash
   mkdir -p ~/aldea && nano ~/aldea/aldea.env   # parte de aldea.env.example
   chmod 600 ~/aldea/aldea.env
   ```

3. Desde el repositorio, publica con `deploy/vps/publicar.sh usuario@servidor` (en WSL, `SSH=ssh.exe` delante usa las claves de Windows).
4. Añade [aldea.caddy](aldea.caddy) al Caddyfile, valídalo con `caddy validate` y recarga Caddy. Si tiene `admin off`, no admite recargas: reinicia el contenedor.

## Publicar sola

Al juntar en `main`, si las pruebas pasan, GitHub Actions empaqueta y publica. Si el servidor nuevo no arranca, vuelve el anterior. Necesita el entorno `production`, limitado a `main`, con tres secretos:

- `ALDEA_SSH_KEY`: una clave solo para esto.
- `VPS_DESTINO`: `usuario@servidor`.
- `VPS_KNOWN_HOSTS`: la línea del servidor en `known_hosts`.

En el VPS, la clave pública va en `~/.ssh/authorized_keys` atada a un único comando:

```text
restrict,command="/home/USUARIO/aldea/vps/recibir.sh" ssh-ed25519 AAAA… aldea-github
```

`compose.yml` y `recibir.sh` no viajan en el paquete: quien los cambia controla Docker, y con él el VPS. Si los tocas, publica una vez a mano. Lo mismo con Caddy y el túnel.

## Prestar la IA

En Windows, con Ollama abierto:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\vps\tunel.ps1 usuario@servidor
```

Mientras la ventana siga abierta, la aldea piensa con tu PC. Ciérrala para jugar. Ollama no queda en internet: el túnel termina en un archivo que solo puede abrir tu usuario del VPS.

## Administrar

Caddy no publica ninguna ruta de administración. Se entra por SSH, con la interfaz en tu equipo:

```bash
ssh -N -L 8100:127.0.0.1:8100 usuario@servidor
cd frontend && VITE_API_TARGET=http://127.0.0.1:8100 npm run dev
```

## Copias

La partida está en `~/aldea/data`. Con `HISTORY_DAYS=60` se olvidan los sucesos de hace más de 60 días de aldea y el archivo deja de crecer; los recuerdos importantes se quedan.
