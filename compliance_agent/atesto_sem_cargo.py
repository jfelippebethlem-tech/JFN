"""Atestado de serviço assinado por quem ainda não tinha o cargo no mês em que o serviço foi prestado.

O papel diz «este servidor acompanhou e fez as devidas inspeções». Caso de origem (24/12/2026): diretor nomeado em 05/08/2026 assinou em
24/08, no mesmo minuto, quatro atestados de maio e junho da UPA Campos, todos já pagos. Base: Lei 14.133/2021, art. 117 (fiscal designado
acompanha a execução) e Lei 4.320/1964, art. 63. Tudo sai de cruzamento, sem IA.

São DUAS provas, porque cada uma falha sozinha: a 1ª nomeação no Diário Oficial depois do fim do serviço (o acervo tem dias faltando) e
a folha da Fundação começando depois dele (a folha registra a posse com atraso). Indício a apurar: a pessoa pode ter trabalhado na
unidade por outro vínculo, e colega que estava no cargo pode ter assinado o mesmo papel (`outros_no_cargo`)."""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from compliance_agent.identidade_pessoa import normalizar_nome

FONTE = "gesperj_estado"
_RX_NOMEIA = re.compile(r"\b(?:NOMEIA|NOMEAR|DESIGNA|DESIGNAR)\W+(?:(?:A|O) SERVIDOR[A]? )?$")


def primeira_nomeacao(fonte: sqlite3.Connection, nome: str) -> str:
    """AAAA-MM-DD da 1ª nomeação ou designação publicada, ou «» se o acervo do Diário não tem nenhuma (não é «nunca nomeado»)."""
    datas = []
    for dia, texto in fonte.execute("SELECT p.data_publicacao, p.texto FROM fts_doerj f JOIN publicacoes_doerj p ON p.id = f.rowid "
                                    "WHERE fts_doerj MATCH ?", (f'"{nome}"',)):
        t = normalizar_nome(texto)
        if any(_RX_NOMEIA.search(t[max(0, m.start() - 40):m.start()]) for m in re.finditer(re.escape(nome), t)):
            datas.append(dia[:10])
    return min(datas, default="")


def atesto_sem_cargo(fonte: sqlite3.Connection, assinam: list[tuple], orgao: str = "FUNDACAO SAUDE") -> list[dict]:
    """`assinam` = (processo, cnpj_raiz, empresa, mês final do serviço AAAA-MM, pago, doc_id, nome, cargo, AAAA-MM-DD). Um item por pessoa."""
    por_doc: dict[tuple[str, str], set[str]] = defaultdict(set)
    por_nome: dict[str, list[tuple]] = defaultdict(list)
    for a in assinam:
        por_doc[a[0], a[5]].add(a[6])
        por_nome[a[6]].append(a)
    itens, tarde = [], {}
    # uma varredura só: a folha não tem índice por nome, e uma consulta por pessoa relia 2,4 milhões de linhas (25/12/2026: 94 s)
    desde = dict(fonte.execute("SELECT nome, min(competencia) FROM registros_folha WHERE fonte = ? AND orgao_nome LIKE ? GROUP BY nome",
                               (FONTE, f"%{orgao}%")))
    for nome, ass in sorted(por_nome.items()):
        folha = desde.get(nome)
        nomeado = primeira_nomeacao(fonte, nome) if folha else ""      # sem folha não há a 2ª prova
        if not nomeado:
            continue
        docs = [a for a in ass if a[3] and a[3][:7] < min(nomeado[:7], folha[:7]) and a[8] >= nomeado]
        if docs:
            tarde[nome] = {(a[0], a[5]) for a in docs}
            itens.append({"nome": nome, "cargo": docs[-1][7], "nomeado_em": nomeado, "folha_desde": folha[:7], "_docs": docs})
    for x in itens:
        docs = x.pop("_docs")
        x["processos"] = len({a[0] for a in docs})
        x["pago"] = round(sum({a[0]: float(a[4] or 0) for a in docs}.values()), 2)
        x["empresas"] = sorted({a[2] for a in docs})
        x["raizes"] = sorted({a[1] for a in docs})
        x["docs"] = [{"processo": a[0], "doc_id": a[5], "servico_ate": a[3][:7], "assinou_em": a[8],
                      "outros_no_cargo": sum((a[0], a[5]) not in tarde.get(n, ()) for n in por_doc[a[0], a[5]])}
                     for a in sorted(docs, key=lambda a: (a[8], a[0]))]
    return sorted(itens, key=lambda x: (-x["pago"], x["nome"]))
