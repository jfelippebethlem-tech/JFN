# -*- coding: utf-8 -*-
"""O que é PARCERIA (Lei 13.019/2014, MROSC) no acervo — porta comum dos padrões mrosc_* e gestor_recebe_da_osc.

Seleção barata, só pelos TÍTULOS do manifesto (não abre .txt): o processo é de parceria quando algum documento é
termo de fomento/colaboração, relatório de execução da OSC, comissão de monitoramento e avaliação, ou plano de trabalho
junto de prestação de contas. Convênio com município (Lei 8.666 art. 116 / Decreto) entra como plano de trabalho +
prestação de contas — os sinais desta família (execução escrita no limiar, atesto que o próprio relatório nega) valem
igual para ele; o fundamento citado muda (`norma`).
"""
from __future__ import annotations

import json
import re
import time

from compliance_agent.padroes._comum import RAIZ
from compliance_agent.rotina_base import gravar_json

_FORTE = re.compile(r"termo de (fomento|colabora)|relat[oó]rio\s+(de\s+)?execu[cç][aã]o\s+(da\s+)?osc|\bOSC\b|"
                    r"monitoramento e avalia|mrosc|13\.019|termo\s+(aditivo\s+.{0,12})?(de|do)\s+conv[eê]nio|"
                    r"registro da assinatura do conv[eê]nio|coordenador\w*\s+(geral\s+)?(de\s+)?conv[eê]nio|"
                    r"gestor\w*\s+do\s+conv[eê]nio", re.I)
_PLANO = re.compile(r"plano de trabalho", re.I)
_PC = re.compile(r"presta[cç][aã]o de contas", re.I)


def eh_parceria(man: dict) -> bool:
    ts = [str(d.get("titulo") or "") for d in (man.get("docs") or []) if isinstance(d, dict)]
    if any(_FORTE.search(t) for t in ts):
        return True
    return any(_PLANO.search(t) for t in ts) and any(_PC.search(t) for t in ts)


def plano(texto: str) -> str:
    """Texto em uma linha (as quebras do PDF não podem cortar a frase)."""
    return re.sub(r"\s+", " ", texto or "")


_CACHE = RAIZ / "data" / "padroes" / "_universo_parcerias.json"
VALIDADE_CACHE_S = 6 * 3600


def universo(so: list[str] | None, limite: int | None) -> list[str]:
    """Os processos pedidos (`so`) ou, sem pedido, as parcerias do acervo."""
    return so if so is not None else tags_parceria(limite)


def tags_parceria(limite: int | None = None) -> list[str]:
    """Tags das pastas de parceria; lista cacheada por 6 h (as 4 passadas da família leem 10 mil manifestos só 1×)."""
    from compliance_agent.padroes import _pagamento_comum as C
    if not limite and _CACHE.is_file() and time.time() - _CACHE.stat().st_mtime < VALIDADE_CACHE_S:
        try:
            return json.loads(_CACHE.read_text(encoding="utf-8"))["tags"]
        except (OSError, ValueError, KeyError):
            pass
    ps = C.pastas()
    if limite:
        ps = ps[:limite]
    tags = [p.name for p in ps if (m := C.manifesto(p)) and eh_parceria(m)]
    if not limite:
        gravar_json(_CACHE, {"pastas": len(ps), "tags": tags})
    return tags


# Associação privada, fundação privada, organização social, OSCIP e afins (CONCLA/IBGE).
_NATUREZA_ENTIDADE = ("3069", "3220", "3301", "3999")
_TITULO_ENTIDADE = re.compile(
    r"plano[ _]de[ _]trab|converj|colabora|fomento|presta[cç][aã]o[ _]de[ _]contas|\bosc\b|conv[eê]nio|"
    r"acordo[ _]*de[ _]coop|parceria|metas|parcela", re.I)


def tags_de_entidade() -> list[str]:
    """Pastas do acervo com OB paga a entidade sem fins lucrativos e título com cara de repasse. Acha a parceria cujo
    título não diz «termo de colaboração» (Oficina do Parque: «Acordo_de_Cooperacao_Tecnica»). Não entra em
    `tags_parceria` porque os irmãos filtram de novo por `eh_parceria`."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.padroes import _pagamento_comum as C
    from compliance_agent.padroes._comum import con_ro
    con = con_ro()
    try:
        marcas = ",".join("?" * len(_NATUREZA_ENTIDADE))
        osc = {b for b, in con.execute(
            f"SELECT cnpj_basico FROM empresas_cadastro WHERE CAST(natureza_cod AS TEXT) IN ({marcas})", _NATUREZA_ENTIDADE)}
        tags = set()
        for credor, proc in con.execute(
                f"SELECT DISTINCT credor, processo FROM ob_orcamentaria_siafe WHERE processo <> '' AND {ob_paga_sql(con)}"):
            cnpj = re.sub(r"\D", "", credor or "")
            if len(cnpj) == 14 and cnpj[:8] in osc and (m := re.search(r"(\d{6})/(\d{6})/(\d{4})", proc)):
                tags.add("_".join(m.groups()))
    finally:
        con.close()
    return sorted(p.name for p in C.pastas() if p.name in tags and (m := C.manifesto(p))
                  and any(_TITULO_ENTIDADE.search(str(d.get("titulo") or "")) for d in C.docs(m)))
