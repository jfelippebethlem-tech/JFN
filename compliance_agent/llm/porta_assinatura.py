# -*- coding: utf-8 -*-
"""As duas chaves que tiram o Claude de uma tarefa, lidas do ambiente (o supervisor do fluxo as exporta do PG:
`fluxo/interruptores.py`, chaves `sem_assinatura` e `opus_fora_pericia`).

Moravam no módulo do freebuff. O freebuff saiu do sistema em 23/12/2026 (dono: «tira o freebuff do sistema pq nao
funciona»): com a chave ligada a tarefa ESPERA a assinatura — nenhuma outra IA julga no lugar dela."""
from __future__ import annotations

import os

ENV_SEM_ASSINATURA = "JFN_SEM_ASSINATURA"          # só o serviço do FLUXO; painel e Yoda seguem como estão (dono 2/12)
ENV_SO_PARA = "JFN_ASSINATURA_SO_PARA"            # dono 28/12: «Pode fazer a leitura por ia dos fatos e segura a pericia»
ENV_OPUS_FORA = "JFN_OPUS_FORA_PERICIA"
MOTIVO_SEM_ASSINATURA = "assinatura fora do fluxo do JFN (interruptor sem_assinatura)"
MOTIVO_OPUS_FORA = "Opus fora da perícia e da conferência (interruptor opus_fora_pericia)"
TAREFAS_SEM_OPUS = ("pericia_integral", "pericia_execucao", "pericia_fornecedor", "conferencia_e12",
                    "conferencia_opus", "verificacao_opus")


def sem_assinatura(tarefa: str = "") -> bool:
    """A assinatura está fechada para esta tarefa? Com a chave ligada, só passam as tarefas nomeadas em
    `assinatura_so_para` (e o canário, que prova o motor para elas). Sem tarefa, responde pela trava geral."""
    if os.environ.get(ENV_SEM_ASSINATURA, "").strip() != "1":
        return False
    abertas = {t.strip() for t in os.environ.get(ENV_SO_PARA, "").split(",") if t.strip()}
    return tarefa not in (abertas | {"canario"} if abertas else ())


def opus_fora(tarefa: str, modelo: str) -> str | None:
    """Motivo para NÃO chamar o Claude nesta tarefa (None = pode). `sem_assinatura` vale para todo modelo;
    `opus_fora_pericia`, só para o Opus nas tarefas de juízo."""
    if sem_assinatura(tarefa):
        return MOTIVO_SEM_ASSINATURA
    if os.environ.get(ENV_OPUS_FORA, "").strip() != "1" or "opus" not in (modelo or "").lower():
        return None
    return MOTIVO_OPUS_FORA if tarefa in TAREFAS_SEM_OPUS else None
