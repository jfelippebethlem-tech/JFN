# -*- coding: utf-8 -*-
"""Bolsas, auxílios e salários na UERJ, na UENF e na FAPERJ: o que saiu por ano e por programa (dono, 29/12/2026).

O SIAFE paga bolsa em lote, a um «credor genérico» («UERJ-AC/BOLSISTAS», «SERVS DE PF»): a Ordem Bancária diz quanto e em qual processo,
não quem recebeu. É o meio comum de pagar folha; a relação de nomes e valores tem de estar no processo. Aqui se mede quanto sai assim e
em que processos, que é onde pedir a relação. Só OB paga (`ob_paga_sql`). Nome de aluno não entra em lugar nenhum."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime

from compliance_agent.collectors.arquivos import abrir_banco, dir_dados, gravar_atomico
from compliance_agent.dominio.pagamento import ob_paga_sql

ORGAOS = {"404310": "UERJ", "404500": "UENF", "404100": "FAPERJ"}
DESDE = 2020
SALARIO, SERVIDOR, PROJETO, BOLSA, RESIDENCIA = (
    "Salários", "Incentivos e auxílios a servidores", "Pessoas físicas em projetos", "Bolsas e auxílios", "Residentes")
_GRUPOS = [(re.compile(p, re.I), g) for p, g in (
    (r"^folha de pagamentos|prof\.?contr", SALARIO),
    (r"servs de pf", PROJETO),
    (r"resident|acad[eê]micos", RESIDENCIA),
    (r"proci[eê]ncia|proatec|doc[eê]ncia|prodoc[eê]ncia|programa de incentivo|gratifica|aux[ií]lio (sa[uú]de|educa|alimenta)|ajuda custo", SERVIDOR),
    (r"bols|estagi|fin\.estud|aux[ií]lio ao pesquisador|papic", BOLSA))]


def grupo(credor: str) -> str | None:
    """None = não é pagamento a pessoas em lote (banco, vara de justiça, importação)."""
    return next((g for r, g in _GRUPOS if r.search(credor or "")), None)


def montar(con=None) -> dict:
    fechar, con = con is None, con or abrir_banco()
    try:
        paga, serie, prog = ob_paga_sql(con), defaultdict(lambda: [0.0, 0]), defaultdict(dict)
        proc = defaultdict(lambda: [0.0, 0, set()])
        for ug, ano, credor, processo, n, valor in con.execute(
                f"SELECT ug_emitente, exercicio, nome_credor, processo, count(*), sum(valor) "
                f"FROM ob_orcamentaria_siafe WHERE ug_emitente IN ({','.join('?' * len(ORGAOS))}) AND exercicio>=? AND credor LIKE 'CG%' "
                f"AND {paga} GROUP BY 1,2,3,4", (*ORGAOS, DESDE)):
            g = grupo(credor)
            if g is None:
                continue
            nome = re.sub(r"\s*¿\s*", " ", credor).strip()
            serie[(ORGAOS[ug], ano, g)][0] += valor
            serie[(ORGAOS[ug], ano, g)][1] += n
            d = prog[(ORGAOS[ug], g, nome)]
            d[ano] = d.get(ano, 0.0) + valor
            if g != SALARIO and processo:
                p = proc[(ORGAOS[ug], processo)]
                p[0] += valor
                p[1] += n
                p[2].add(nome)
        ultimo = max((a for _, a, _ in serie), default=None)
        return {"gerado_em": datetime.now().isoformat(timespec="seconds"), "desde": DESDE, "ultimo_ano": ultimo,
                "serie": [{"orgao": o, "ano": a, "grupo": g, "valor": round(v, 2), "ordens": n} for (o, a, g), (v, n) in sorted(serie.items())],
                "programas": sorted(({"orgao": o, "grupo": g, "programa": p, "total": round(sum(d.values()), 2),
                                      "anos": {str(a): round(v, 2) for a, v in sorted(d.items())}} for (o, g, p), d in prog.items()),
                                    key=lambda x: -x["total"]),
                "processos": sorted(({"orgao": o, "processo": p, "valor": round(v, 2), "ordens": n, "programas": ", ".join(sorted(ps))}
                                     for (o, p), (v, n, ps) in proc.items()), key=lambda x: -x["valor"])[:300],
                "fonte": "SIAFE-Rio, Ordens Bancárias pagas a credor genérico",
                "nao_se_sabe": "Quem recebeu, por quantos meses e quanto cada um: a Ordem Bancária paga o lote e não traz a relação. "
                               "Ela tem de estar no processo; enquanto não for lida, o tempo de cada bolsa é INDISPONÍVEL."}
    finally:
        if fechar:
            con.close()


def gravar() -> dict:
    d = montar()
    gravar_atomico(dir_dados() / "bolsas_universidades.json", json.dumps(d, ensure_ascii=False))
    return {"ok": bool(d["serie"]), "programas": len(d["programas"])}
