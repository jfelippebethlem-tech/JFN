# JFN - supervisor do motor de fluxo no it-campo (jfn-fluxo@itcampo), SUBIDO NO BOOT, sem logon (O1.10).
# Tarefa: JFN-Fluxo-Boot (gatilho: inicializacao; "executar estando o usuario conectado ou nao"; conta do usuario).
# Criada DESABILITADA na parada de obras (24/11/2026); habilita na O9.0:  schtasks /change /tn JFN-Fluxo-Boot /enable
# A captura SEI visivel (JFN-SEI-Paralelo) continua no LOGON - esta tarefa nao abre janela.
# Passos: (1) sobe o WSL e confere/monta o D: (montar_d.sh, como root do WSL, sem sudo);
#         (2) roda o supervisor em ~/JFN-worker e o religa se sair (o wsl.exe vivo segura a VM do WSL acordada).
# Ambiente (O9.0): deploy/fluxo/producao.env da arvore do worker; + ~/.config/jfn/visao.env (600, fora do git) com SO as
# chaves de visao gratis do 4o passo do OCR (dono 29/11/2026); JFN_ASSINATURA_ESCOPO sempre fora (so do ensaio).
# DSN do PG: o supervisor ACHA pelo resolvedor (compliance_agent.credenciais, VM-1 por ssh); nada copiado para ca.
# Instalar/atualizar: tools/religar_o90.py passo R2 copia este arquivo da arvore para C:\JFN-Fluxo\ (md5 conferido).
# Log: C:\JFN-Fluxo\boot.log (subidas e quedas); o do supervisor fica no Linux    Pausar sem desabilitar: criar C:\JFN-Fluxo\PAUSA
$ErrorActionPreference = 'Continue'
$Base = 'C:\JFN-Fluxo'
$Log  = Join-Path $Base 'boot.log'
function Diga($m) { Add-Content -Path $Log -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) }
Diga "boot: subindo o WSL (Ubuntu)"
& wsl.exe -d Ubuntu -u root -e bash /mnt/c/JFN-Fluxo/montar_d.sh 2>&1 | ForEach-Object { Diga "montar_d: $_" }
Diga "montar_d saiu com $LASTEXITCODE (0 = HD2 F: montado e conferido; 3 = ausente, segue sem o HD)"
while ($true) {
  if (Test-Path (Join-Path $Base 'PAUSA')) { Diga "PAUSA presente - espero 60 s"; Start-Sleep -Seconds 60; continue }
  if ((Get-Item $Log).Length -gt 50MB) { Move-Item $Log "$Log.1" -Force }   # guarda so a volta anterior
  Diga "supervisor: subindo (no itcampo, ~/JFN-worker)"
  # 26/11/2026: o vLLM do Surya (GPU) sobe NESTA mesma chamada do wsl.exe, antes do supervisor: processo lancado por
  # uma chamada curta do wsl.exe morre quando ela termina (SIGTERM medido as 15h27). O E5 (ExecutorGPU) e so o
  # CLIENTE dele; sem o servidor a GPU fica parada e o OCR cai na CPU. vllm_surya.sh nao religa se a 8790 responde.
  # 22/12/2026: o log do supervisor vai a um ARQUIVO do Linux (~/.local/state/jfn-fluxo/supervisor.log). Pelo cano do
  # wsl.exe, um engasgo do Windows (uma linha levou 5min49s) encheu o cano e o motor congelou em anon_pipe_write.
  & wsl.exe -d Ubuntu --cd /home/iterj/JFN-worker -e bash -lc 'bash deploy/itcampo/ocr_gpu/vllm_surya.sh | grep -E "PRONTO|checkpoint"; set -a; . deploy/fluxo/producao.env || exit 3; [ -f ~/.config/jfn/visao.env ] && . ~/.config/jfn/visao.env; set +a; unset JFN_ASSINATURA_ESCOPO; L=~/.local/state/jfn-fluxo/supervisor.log; mkdir -p ${L%/*}; [ $(stat -c %s $L 2>/dev/null || echo 0) -gt 52428800 ] && mv $L $L.1; PYTHONPATH=. exec .venv/bin/python -m compliance_agent.fluxo supervisor --no itcampo >>$L 2>&1' 2>&1 | ForEach-Object { Diga "sup: $_" }
  # 22/12/2026: sem wsl.exe aberto o WSL desliga a distro em 15 s (medido: 12:52:10 -> 12:52:25). Com 30 s de espera,
  # cada recarga de codigo derrubava o Ubuntu inteiro, com pericias, OCR e servicos em andamento. Manter ABAIXO de 15 s.
  Diga "supervisor saiu (codigo $LASTEXITCODE) - religo em 5 s"
  Start-Sleep -Seconds 5
}
