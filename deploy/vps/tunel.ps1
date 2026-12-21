# Presta la IA de este PC a la aldea del VPS mientras la ventana siga abierta.
# Uso: .\tunel.ps1 usuario@servidor      Para jugar, ciérrala: la aldea se pausa hasta que vuelvas.
param(
    [Parameter(Mandatory)][string]$Destino,
    [string]$Socket = '/home/aether/aldea/run/ollama.sock',
    [string]$Ollama = '127.0.0.1:11434'
)
$Host.UI.RawUI.WindowTitle = 'IA de la aldea'
while ($true) {
    # Un corte deja el socket anterior en el VPS y ssh no lo sobrescribe
    ssh -o ConnectTimeout=10 $Destino "rm -f '$Socket'"
    if ($?) {
        Write-Host "$(Get-Date -Format HH:mm)  Conectado. La aldea piensa con este PC."
        ssh -N -o ExitOnForwardFailure=yes -o StreamLocalBindMask=0177 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -R "${Socket}:${Ollama}" $Destino
    }
    Write-Host "$(Get-Date -Format HH:mm)  Sin conexión. Reintento en 15 segundos."
    Start-Sleep 15
}
