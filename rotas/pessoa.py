# -*- coding: utf-8 -*-
"""Ficha de pessoa — `/api/pessoa/ficha` (10/12/2026). Módulo próprio: `rotas/intel_pessoas.py` tem o inventário
congelado da divisão O7.6 (tests/test_rotas_investigacao_paridade.py)."""
from __future__ import annotations

import json
import re

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from rotas.intel_pessoas import (api_intel_nepotismo, api_intel_porta_giratoria, api_intel_socio_oculto,
                                 api_intel_socio_servidor)

router = APIRouter()

# ── Ficha de pessoa (pedido do dono, 10/12/2026: «tudo clicável… no detalhe», «não é pra perder informação
# nenhuma»). NÃO calcula nada: lê os MESMOS caches das abas (Poder, Sócio na folha, Sócio oculto, Agente público)
# e devolve cada registro INTEIRO, com a fonte e o selo de identidade DAQUELA fonte. O casamento entre fontes é
# pelo nome normalizado — por isso o CPF mascarado de cada fonte vai junto, e a tela separa quem tem CPF diferente
# (outra pessoa) de quem não tem CPF para conferir (possível homônimo). Fonte que falhar vem como INDISPONÍVEL,
# nunca como «sem registro».
_RX_CPF_MASC = re.compile(r"^\*{3}\.\d{3}\.\d{3}-\*{2}$")


class _SemGzip:
    headers: dict = {}


def _ficha_fontes():
    from rotas.investigacao import api_nomeados_candidatos

    def poder():
        d = json.loads(api_nomeados_candidatos(_SemGzip(), esfera="todos").body)
        return d if d.get("ok") is not False else None, {"itens": "Nomeado × candidato (Poder)"}

    def socserv():
        return json.loads(api_intel_socio_servidor().body), {
            "pessoas": "Sócio na folha", "indeterminados": "Sócio na folha — indeterminado",
            "homonimos": "Sócio na folha — homônimo descartado"}

    def ocult():
        return json.loads(api_intel_socio_oculto().body), {
            "achados": "Sócio oculto", "indeterminados": "Sócio oculto — indeterminado"}

    def agente():
        from tools.agente_publico_reverso import _FILA_JSON
        if not _FILA_JSON.exists():
            return None, {}
        return json.loads(_FILA_JSON.read_text(encoding="utf-8")), {"itens": "Agente público × entidade paga"}

    def comis():
        from rotas.pcrj import api_pcrj_comissionados_candidatos
        return json.loads(api_pcrj_comissionados_candidatos(limite=1000).body), {
            "comissionados": "Comissionado da Prefeitura × candidato"}

    def benef():
        from rotas.pcrj import api_pcrj_beneficios_vinculo
        return json.loads(api_pcrj_beneficios_vinculo().body), {"casos": "Benefício social × vínculo público"}

    def nepot():   # grupo de parentes: casa se a pessoa é MEMBRO; o grupo vem inteiro
        return json.loads(api_intel_nepotismo(limite=150).body), {
            "achados": "Nepotismo", "hipoteses": "Nepotismo — hipótese (mesmo sobrenome no órgão)"}

    def porta():
        return json.loads(api_intel_porta_giratoria(limite=150).body), {
            "achados": "Porta giratória", "indeterminados": "Porta giratória — indeterminado"}

    def fant():   # Fantasmas (Câmara/PCRJ) — a aba pede limite=800, faixa vazia
        from rotas.pcrj import api_pcrj_fantasmas
        return json.loads(api_pcrj_fantasmas(faixa="", limite=800).body), {
            "itens": "Servidor-fantasma (Câmara/PCRJ) — sinais"}

    # mesmos parâmetros das abas = mesmas chaves de cache (nada recalculado)
    return {"poder": poder, "socio_servidor": socserv, "socio_oculto": ocult, "agente_publico": agente,
            "comissionados_pcrj": comis, "beneficios": benef, "nepotismo": nepot, "porta_giratoria": porta,
            "fantasmas_pcrj": fant}


def _nome_do(x: dict) -> str:
    return x.get("nome") or x.get("socio") or x.get("agente") or x.get("nome_pcrj") or x.get("nome_norm") or ""


def _cpf_masc(x: dict) -> str:
    cpf = str(x.get("cpf_mascarado") or x.get("doc") or "")
    if _RX_CPF_MASC.match(cpf):
        return cpf
    f = str(x.get("cpf_frag") or "")
    return f"***.{f[:3]}.{f[3:]}-**" if re.fullmatch(r"\d{6}", f) else ""


@router.get("/api/pessoa/ficha")
def api_pessoa_ficha(nome: str = ""):
    from compliance_agent.cruzamentos_intel import _norm_nome
    alvo = _norm_nome(nome)
    if len(alvo.split()) < 2:
        return JSONResponse({"ok": False, "erro": "informe o nome completo"}, status_code=400)
    registros, fontes = [], []
    for fonte, ler in _ficha_fontes().items():
        try:
            d, listas = ler()
        except (OSError, ValueError, ImportError, RuntimeError) as exc:  # fonte quebrada = INDISPONÍVEL declarado
            fontes.append({"fonte": fonte, "estado": "INDISPONIVEL", "erro": str(exc)[:200]})
            continue
        if not d or d.get("ok") is False:
            fontes.append({"fonte": fonte, "estado": "INDISPONIVEL", "erro": (d or {}).get("erro") or "sem dados"})
            continue
        n = 0
        for lista, rotulo in listas.items():
            for x in d.get(lista) or []:
                if not isinstance(x, dict):
                    continue
                membro = None
                if isinstance(x.get("membros"), list):
                    membro = next((m for m in x["membros"] if isinstance(m, dict)
                                   and _norm_nome(_nome_do(m)) == alvo), None)
                    if membro is None:
                        continue
                elif _norm_nome(_nome_do(x)) != alvo:
                    continue
                cpf = _cpf_masc(membro or x)
                registros.append({
                    "fonte": fonte, "lista": lista, "rotulo": rotulo,
                    "selo": (x.get("selo") or x.get("verificacao") or x.get("identidade") or x.get("certeza")
                             or x.get("confianca") or x.get("faixa") or ""),
                    "motivo": x.get("motivo") or x.get("motivo_verificacao") or x.get("identidade_motivo") or "",
                    "cpf_mascarado": cpf,
                    "item": x})
                n += 1
        fontes.append({"fonte": fonte, "estado": "OK", "n": n})
    return JSONResponse({
        "ok": True, "nome": alvo, "registros": registros, "fontes": fontes,
        "cpfs": sorted({r["cpf_mascarado"] for r in registros if r["cpf_mascarado"]}),
        "ressalva": ("Fontes juntadas pelo NOME. Cada registro traz o selo de identidade da própria fonte. "
                     "CPF mascarado diferente = outra pessoa; registro sem CPF = possível homônimo até conferir. "
                     "Indício, nunca acusação.")})
