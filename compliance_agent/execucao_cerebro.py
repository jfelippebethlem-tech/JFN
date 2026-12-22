# -*- coding: utf-8 -*-
"""O ATESTO FAZ SENTIDO? — sinais dos autos × leitura da perícia, conciliados (dono, 24/07/2026: «o atesto não basta
existir, precisa fazer sentido»).

`execucao_sinais` (determinístico) responde se o atesto EXISTE. Se ele é COERENTE com a medição, o período e o objeto é
juízo de leitura — e a perícia do motor (E11, eixo «execucao») já o faz sobre os documentos inteiros, com citação
literal. Aqui os dois lados são conciliados por `fundir_graus`: nenhum alarme objetivo é silenciado e a divergência
fica registrada.

22/12/2026: a versão anterior recortava «atesto» e «medição» por palavra-chave e pedia nova leitura a uma IA. Em 14
processos reais com as duas peças, o recorte quase sempre trazia cláusula de contrato ou item de checklist, não a peça;
e a chamada repetiria uma leitura que a perícia já fez. Por isso a camada de leitura vem do laudo: sem custo de IA.

HONESTIDADE: sem laudo, ou com os pontos do atesto não aferidos, o estado é 'pendente' com o que buscar — nunca 'verde'.
"""
from __future__ import annotations

from compliance_agent import execucao_sinais as ES
from compliance_agent.direcionamento_cerebro import com_fusao

# pontos do eixo «execucao» que julgam o SENTIDO do atesto: medição × período, segregação, prova material, ordem
PONTOS_ATESTO = ("X2", "X4", "X5", "X6")


def coerencia_do_laudo(eixo: dict | None) -> dict:
    """Leitura da perícia sobre o atesto → {grau, achados, lacunas, resumo}. `grau`: verde|amarelo|vermelho|pendente."""
    if not eixo:
        return {"grau": "pendente", "achados": [], "lacunas": [],
                "resumo": "Processo ainda sem leitura pericial: a coerência do atesto não foi aferida."}
    achados = [a for a in eixo.get("achados") or [] if a.get("ponto") in PONTOS_ATESTO and a.get("estado") == "VERIFICADO"]
    lacunas = list(eixo.get("lacunas") or [])
    pior = max((int(a.get("grau") or 0) for a in achados), default=0)
    if pior:
        return {"grau": "vermelho" if pior >= 2 else "amarelo", "achados": achados, "lacunas": lacunas,
                "resumo": f"{len(achados)} apontamento(s) com citação dos autos sobre medição, atesto ou prova da entrega."}
    pontos = [(eixo.get("pontos") or {}).get(p) for p in PONTOS_ATESTO]
    aferidos = [p for p in pontos if p not in (None, "nao_se_aplica")]
    if eixo.get("estado") == "PROPOSTA" and aferidos and all(p == "conforme" for p in aferidos):
        return {"grau": "verde", "achados": [], "lacunas": lacunas,
                "resumo": "Medição, atesto e prova da entrega lidos nos autos e coerentes entre si."}
    return {"grau": "pendente", "achados": [], "lacunas": lacunas,
            "resumo": "Pontos do atesto não aferidos por inteiro (documento ausente ou não lido): não se afirma nem se nega."}


def avaliar_execucao(texto: str, eixo: dict | None, *, titulos=()) -> dict:
    """Determinístico × leitura da perícia, conciliados. Estado 'pendente' não é grau: não rebaixa nem tinge o objetivo."""
    det = ES.analisar_execucao_det(texto or "", titulos_documentos=list(titulos))
    coer = coerencia_do_laudo(eixo)
    lido = coer["grau"] if coer["grau"] in ("verde", "amarelo", "vermelho") else None
    return com_fusao({"deterministico": det, "coerencia_atesto": coer, "resumo": coer["resumo"]}, lido, det.get("grau"))
