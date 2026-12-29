#!/bin/bash
# Laço do supervisor do it-campo, DENTRO do Linux. Chamado por C:\JFN-Fluxo\jfn_fluxo_boot.ps1 (diretório ~/JFN-worker).
#
# 22/12/2026, medido: o supervisor saía para recarregar o código, mas o wsl.exe só devolvia o controle ao Windows 3 a 8 min
# depois (16:43:39 → 16:51:41), com o nó parado; e, sem outro wsl.exe aberto, o WSL desligava a distro inteira em 15 s
# (16:51:24), matando perícia, OCR e folha. Aqui a volta leva 3 s e o wsl.exe nunca é solto.
# Pausa: criar C:\JFN-Fluxo\PAUSA e encerrar o supervisor (é o que compactar.ps1 faz) — o laço termina.
laco() {
  local E=~/.local/state/jfn-fluxo L PAUSA=/mnt/c/JFN-Fluxo/PAUSA rc
  L=$E/supervisor.log; mkdir -p "$E"
  exec 9>"$E/laco.lock"; flock 9            # vigia trocado com o laço antigo vivo: espera a vez, nunca dois supervisores
  bash deploy/itcampo/ocr_gpu/vllm_surya.sh 9>&- </dev/null 2>&1 | grep -E 'PRONTO|checkpoint'
  while [ ! -e "$PAUSA" ]; do
    [ "$(stat -c %s "$L" 2>/dev/null || echo 0)" -gt 52428800 ] && mv "$L" "$L.1"
    (                                        # subshell: o ambiente é relido a cada volta; os filhos não herdam a trava
      set -a; . deploy/fluxo/producao.env || exit 3
      [ -f ~/.config/jfn/visao.env ] && . ~/.config/jfn/visao.env
      set +a; unset JFN_ASSINATURA_ESCOPO DISPLAY WAYLAND_DISPLAY   # com a tela do Windows, navegador sem janela trava (29/12/2026)
      PYTHONPATH=. exec .venv/bin/python -m compliance_agent.fluxo supervisor --no itcampo
    ) 9>&- </dev/null >>"$L" 2>&1
    rc=$?; echo "$(date '+%F %T') laco: supervisor saiu (codigo $rc), religo em 3 s" >>"$L"
    sleep 3
  done
  echo "PAUSA presente: laco encerrado"
}
laco; exit
