# -*- coding: utf-8 -*-
"""Pago a credor genérico e nenhum documento do processo mostra quem recebeu (dono, 29/12/2026: «igual tinha no escândalo do CEPERJ»).

Alvo: Ordem Bancária PAGA cujo credor é uma rubrica de pessoas («BOLSISTAS», «SERVS DE PF», «Bolsa Atleta»), a conta de um setor do
próprio órgão ou o código da própria unidade, e não uma empresa nem uma pessoa. A folha de salários fica de fora (tem contracheque).
Por processo: há relação/lista/folha aberta e com texto → identificado; a árvore foi lida inteira, sem peça fechada, e não há nenhuma →
INDÍCIO; o resto (não lido, peça fechada, peça sem texto, anexo a conferir) → INDISPONÍVEL, que não é indício. Indício para pedir a relação, não acusação:
a relação pode estar fora dos autos, em sistema próprio, ou numa peça de título que não se reconhece."""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime

from compliance_agent.bolsas_universidades import _numero, eh_relacao
from compliance_agent.collectors.arquivos import abrir_banco, dir_dados, gravar_atomico
from compliance_agent.dominio.pagamento import ob_paga_sql

DESDE = 2025
_DE_PESSOAS = re.compile(r"bols|estagi|estag\.|credores|rela[cç][aã]o|servs? de pf|pessoas? f[ií]sicas?|benefici[aá]ri|atleta|aux[ií]lio|resident", re.I)
_SETOR = re.compile(r"^\d{3} \d{4} -[\d-]+-")      # «237 6897 -175-9-…»: conta bancária de um setor do órgão
# anexo que pode ser a própria relação e o título não diz («Anexo Bolsa Auxílio»): sem conferir o conteúdo, não se afirma que falta
_TALVEZ = re.compile(r"^\s*(anexo|demonstrativo|quadro)\b.*(bols|benefici|credor|pagament|aux)", re.I)
_SALARIO = re.compile(r"folha de pagamentos|prof\.?contr|inativos|pensionist|judicia", re.I)


def eh_generico(ug: str, credor: str, nome: str) -> bool:
    credor, nome = (credor or "").strip(), (nome or "").strip()
    if credor == ug:
        return True
    if not credor.startswith("CG") or _SALARIO.search(nome):
        return False
    return bool(_DE_PESSOAS.search(nome) or _SETOR.match(nome))


def pagamentos(con, desde: int = DESDE) -> dict[tuple[str, str], dict]:
    """{(UG, processo): {valor, ordens, credores, de, ate}} das Ordens Bancárias pagas a credor genérico."""
    out: dict[tuple[str, str], dict] = {}
    for ug, credor, nome, processo, data, valor in con.execute(
            f"SELECT ug_emitente, credor, nome_credor, processo, data_emissao_iso, valor FROM ob_orcamentaria_siafe "
            f"WHERE exercicio>=? AND (credor LIKE 'CG%' OR credor=ug_emitente) AND {ob_paga_sql(con)}", (desde,)):
        if not eh_generico(ug, credor, nome):
            continue
        chave = (ug, _numero(processo) or (processo or "").strip() or "sem processo")
        d = out.setdefault(chave, {"valor": 0.0, "ordens": 0, "credores": set(), "de": data, "ate": data})
        d["valor"] += valor or 0.0
        d["ordens"] += 1
        d["credores"].add(_SETOR.sub("", re.sub(r"\s*¿\s*", " ", nome or "")).strip())
        d["de"], d["ate"] = min(d["de"] or data, data or d["de"]), max(d["ate"] or data, data or d["ate"])
    return out


def classificar(docs: list[tuple[str, bool, bool]]) -> str:
    """docs = [(título, restrito, tem_texto)] do processo."""
    if not docs:
        return "não lido"
    relacoes = [(r, t) for titulo, r, t in docs if eh_relacao(titulo)]
    if any(t and not r for r, t in relacoes):
        return "identificado"
    if any(r for _, r, _ in docs):
        return "peça fechada"
    if any(_TALVEZ.search(titulo or "") for titulo, _, _ in docs):
        return "anexo a conferir"
    if not all(t for _, _, t in docs):
        return "peça sem texto"
    return "indício"


def pecas(processos: list[str]) -> dict[str, list[tuple]]:
    from compliance_agent.aplicacao.estagios import arvore as A
    con = A.conectar()
    try:
        out: dict[str, list[tuple]] = {}
        for p, titulo, restrito, texto in con.execute(
                "SELECT d.processo, d.titulo, d.restrito, EXISTS (SELECT 1 FROM public.transformacao t WHERE t.processo=d.processo "
                "AND t.doc_id=d.doc_id AND t.tipo IN ('ocr','texto_nativo')) FROM public.documentos d WHERE d.processo = ANY(%s)", (processos,)):
            out.setdefault(p, []).append((titulo, bool(restrito), bool(texto)))
        return out
    finally:
        con.close()


def montar(con=None, ler_pecas=pecas, desde: int = DESDE) -> dict:
    fechar, con = con is None, con or abrir_banco()
    try:
        pag = pagamentos(con, desde)
    finally:
        if fechar:
            con.close()
    docs = ler_pecas(sorted({p for _, p in pag}))
    ugs, achados = {}, []
    for (ug, processo), d in pag.items():
        situacao = classificar(docs.get(processo, []))
        u = ugs.setdefault(ug, {"processos": Counter(), "valor": Counter(), "ordens": 0})
        u["processos"][situacao] += 1
        u["valor"][situacao] += d["valor"]
        u["ordens"] += d["ordens"]
        if situacao == "indício":
            achados.append({"ug": ug, "processo": processo, "valor": round(d["valor"], 2), "ordens": d["ordens"],
                            "credores": sorted(d["credores"]), "de": d["de"], "ate": d["ate"], "pecas_lidas": len(docs[processo])})
    return {"gerado_em": datetime.now().isoformat(timespec="seconds"), "desde": desde,
            "ugs": {ug: {"ordens": u["ordens"], "processos": dict(u["processos"]),
                         "valor": {k: round(v, 2) for k, v in u["valor"].items()}} for ug, u in sorted(ugs.items())},
            "indicios": sorted(achados, key=lambda a: -a["valor"]),
            "fonte": "SIAFE-Rio, Ordens Bancárias pagas × peças do processo no SEI-RJ já lidas",
            "ressalva": "Indício, não acusação: nenhuma peça lida do processo tem título de relação, lista ou folha de quem recebeu. A "
                        "relação pode estar fora dos autos ou numa peça de outro título. Processo não lido (inclusive restrito no SEI), com peça fechada, sem texto "
                        "ou com anexo a conferir é INDISPONÍVEL, não é indício."}


def gravar() -> dict:
    d = montar()
    gravar_atomico(dir_dados() / "credor_sem_beneficiario.json", json.dumps(d, ensure_ascii=False))
    return {"ok": bool(d["ugs"]), "ugs": len(d["ugs"]), "indicios": len(d["indicios"])}


if __name__ == "__main__":
    print(json.dumps(gravar(), ensure_ascii=False))
