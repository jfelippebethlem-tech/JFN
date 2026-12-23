# -*- coding: utf-8 -*-
"""As duas chaves que tiram o Claude de uma tarefa, lidas do ambiente (o supervisor do fluxo as exporta do PG:
`fluxo/interruptores.py`, chaves `sem_assinatura` e `opus_fora_pericia`).

Moravam em `tools/freebuff_p.py`. O freebuff saiu do sistema em 23/12/2026 (dono: «tira o freebuff do sistema pq nao
funciona»): com a chave ligada a tarefa ESPERA a assinatura — nenhuma outra IA julga no lugar dela."""
from __future__ import annotations

import os

ENV_SEM_ASSINATURA = "JFN_SEM_ASSINATURA"          # só o serviço do FLUXO; painel e Yoda seguem como estão (dono 2/12)
ENV_OPUS_FORA = "JFN_OPUS_FORA_PERICIA"
MOTIVO_SEM_ASSINATURA = "assinatura fora do fluxo do JFN (interruptor sem_assinatura)"
MOTIVO_OPUS_FORA = "Opus fora da perícia e da conferência (interruptor opus_fora_pericia)"
TAREFAS_SEM_OPUS = ("pericia_integral", "pericia_execucao", "pericia_fornecedor", "conferencia_e12",
                    "conferencia_opus", "verificacao_opus")


def sem_assinatura() -> bool:
    return os.environ.get(ENV_SEM_ASSINATURA, "").strip() == "1"


def opus_fora(tarefa: str, modelo: str) -> str | None:
    """Motivo para NÃO chamar o Claude nesta tarefa (None = pode). `sem_assinatura` vale para todo modelo;
    `opus_fora_pericia`, só para o Opus nas tarefas de juízo."""
    if sem_assinatura():
        return MOTIVO_SEM_ASSINATURA
    if os.environ.get(ENV_OPUS_FORA, "").strip() != "1" or "opus" not in (modelo or "").lower():
        return None
    return MOTIVO_OPUS_FORA if tarefa in TAREFAS_SEM_OPUS else None
