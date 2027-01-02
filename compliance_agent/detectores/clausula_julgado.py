# -*- coding: utf-8 -*-
"""Cláusula do edital contra julgado do TCU, por código e com data: gravação para a página do processo e o painel.

As regras moram em `editais/clausula_julgado.py`; aqui se lê o edital do Estado, se compara o dia da publicação no PNCP com o dia da
sessão do julgado e se grava em achados.db (`achado_detector`). Relê só edital novo, texto trocado ou regra mudada.

    python -m compliance_agent.detectores.clausula_julgado --gravar
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path

from compliance_agent.detectores.base import ResultadoDetector
from compliance_agent.detectores.emergencia_e_prazo import _br, processo_sei
from compliance_agent.editais import clausula_julgado as K
from compliance_agent.esfera_orgao import RAIZ_ESTADO_RJ
from compliance_agent.reporting.intel_base import reais

DETECTOR = ESCOPO = "CLAUSULA-JULGADO"
INOCENTE = ("Motivo da exigência escrito no processo e fora do edital publicado, cláusula corrigida por errata, ou objeto que a justifica: "
            "ler o estudo técnico e os esclarecimentos nos autos.")
# cláusula de minuta padrão ou que o julgado só condena sem motivo nos autos: sinal fraco, nunca destaque
FRACAS = {"consorcio_vedado", "firma_no_modelo_de_declaracao", "tres_anos_em_terceirizacao", "escritorio_no_local", "carona_sem_justificativa",
          "alvara_na_habilitacao", "vinculo_ja_existente", "pagamento_antecipado_sem_garantia",
          "certidao_negativa_de_recuperacao", "credenciamento_nos_bombeiros", "cooperativa_barrada_pela_assinatura",
          "raio_maximo_do_deposito", "tecnica_pesa_demais", "consorcio_com_limite_de_empresas", "laudo_de_ergonomia"}
SEM_DESCONTO = 0.97


def versao() -> str:
    return hashlib.sha256(Path(K.__file__).read_bytes()).hexdigest()[:12]


def _schema(ca: sqlite3.Connection) -> None:
    ca.execute("CREATE TABLE IF NOT EXISTS clausula_julgado_leitura (certame TEXT PRIMARY KEY, versao TEXT, tamanho INTEGER, data TEXT, "
               "prefeitura INTEGER, achados TEXT, lido_em TEXT)")


def ler(con: sqlite3.Connection, ca: sqlite3.Connection, minutos: float = 60) -> dict[str, int]:
    """Lê os editais que faltam, do maior valor para o menor; grava um a um, e a parada retoma de onde ficou."""
    _schema(ca)
    v, fim, n = versao(), time.time() + minutos * 60, Counter()
    feitos = {c: (ver, t, d) for c, ver, t, d in ca.execute("SELECT certame, versao, tamanho, data FROM clausula_julgado_leitura")}
    datas = dict(con.execute("SELECT certame, substr(data_publicacao, 1, 10) FROM pncp_certame_datas WHERE data_publicacao IS NOT NULL"))
    fila = [(c, t) for c, t in con.execute(
        "SELECT numero_controle_pncp, length(texto) FROM edital_documento WHERE orgao_cnpj LIKE ? AND length(texto) > 2000 "
        "ORDER BY valor_estimado DESC", (RAIZ_ESTADO_RJ + "%",)) if feitos.get(c) != (v, t, datas.get(c))]
    for c, t in fila:
        if time.time() > fim:
            break
        texto = con.execute("SELECT texto FROM edital_documento WHERE numero_controle_pncp = ?", (c,)).fetchone()[0]
        pref = K.da_prefeitura(texto)
        achados = [] if pref else K.cruzar(texto, data=datas.get(c), ano=K.ano_do_edital(c))
        for a in achados:
            a["julgado"] = {"citacao": a["julgado"].citacao, "data": a["julgado"].data}
        ca.execute("INSERT OR REPLACE INTO clausula_julgado_leitura VALUES (?,?,?,?,?,?,datetime('now'))",
                   (c, v, t, datas.get(c), int(pref), json.dumps(achados, ensure_ascii=False)))
        ca.commit()
        n["lidos"] += 1
    n["faltam"] = len(fila) - n["lidos"]
    return dict(n)


def efeitos(con: sqlite3.Connection) -> dict[str, dict]:
    """Como terminou cada disputa do Estado: o TCU manda olhar o prejuízo no certame, não só a cláusula (1065/2024 e 2066/2016-Plenário).

    Só certame com resultado em todos os itens; fora dele a soma homologada não se compara com o estimado. O NÚMERO de cláusulas não
    prevê desconto baixo (02/01/2027: 22,4% sem desconto em 1.294 disputas sem cláusula, 14,0% em 235 com uma): nunca somar como nota.
    """
    siga: dict[str, float] = {}
    for p, v in con.execute("SELECT processo, valor_contrato FROM contratos_siga"):
        if v and processo_sei(p):
            siga[processo_sei(p)] = siga.get(processo_sei(p), 0) + float(v)
    out = {}
    for c, hom, vencedores, est, proc in con.execute(
            "SELECT r.certame, SUM(r.valor_homologado), COUNT(DISTINCT r.fornecedor_cnpj), e.valor_estimado, d.processo FROM pncp_resultado r "
            "JOIN pncp_certame_itens i ON i.certame = r.certame AND i.n_itens = i.n_com_resultado "
            "JOIN edital_documento e ON e.numero_controle_pncp = r.certame LEFT JOIN pncp_certame_datas d ON d.certame = r.certame "
            "WHERE r.orgao_cnpj LIKE ? AND r.modalidade IN ('4', '5', '6') GROUP BY r.certame", (RAIZ_ESTADO_RJ + "%",)):
        if hom and est and 0.2 < hom / est <= 1.3:                                      # fora disso o estimado é de outra unidade ou sigiloso
            # idêntico ao estimado não é preço, é registro: o PNCP e até o SIGA repetem o estimado (INEA 070002/004135/2025: R$ 96,0 mi nos
            # dois, lance de R$ 69,3 mi na ata; 070002/028334/2025: R$ 24,6 mi no PNCP, R$ 20,7 mi nos autos)
            confere = abs(hom - est) >= 5 and abs(siga.get(processo_sei(proc) or "", 0) - hom) < max(1, hom * 0.005)
            out[c] = {"homologado": hom, "estimado": est, "vencedores": vencedores, "confere_no_siga": confere,
                      "sem_desconto": confere and hom / est >= SEM_DESCONTO}
    for c, lic, inab in con.execute("SELECT certame, licitantes, inabilitados FROM certame_julgamento WHERE licitantes > 0"):
        if c in out:
            out[c].update(licitantes=lic, inabilitados=inab)
    return out


def _texto_efeito(e: dict) -> str:
    d = 100 * (1 - e["homologado"] / e["estimado"])
    return (f" Terminou em {reais(e['homologado'])}, " + (f"{abs(d):.1f}% ".replace(".", ",") + ("abaixo" if d >= 0 else "acima"))
            + f" do estimado de {reais(e['estimado'])}" + ("" if e["confere_no_siga"] else " (valor do PNCP, a confirmar na ata e no contrato)") + f", com {e['vencedores']} vencedor" + ("es" if e["vencedores"] > 1 else "")
            + (f"; {e['licitantes']} licitantes, {e['inabilitados'] or 0} inabilitados" if e.get("licitantes") else "") + ".")


def texto(x: dict) -> str:
    j, trecho = x["julgado"], re.sub(r"\s+", " ", x["trecho"])[:280]
    return (f"{x['titulo']} ({j['citacao']}, {_br(j['data'])})" + (", e outro ponto do edital diz o contrário" if x["contraditorio"] else "")
            + (", mas só no estudo preliminar ou em peça de outro processo" if x.get("fora_do_edital") else "")
            + f": «{trecho}».")


def _fraca(x: dict) -> bool:
    """Regra que pede leitura do processo, cláusula que outro ponto do edital desmente ou que só está em anexo de outra peça."""
    return x["regra"] in FRACAS or bool(x.get("contraditorio") or x.get("fora_do_edital"))


def _fonte(citacao: str) -> str:
    return citacao if "TCE-RJ" in citacao or "TCU" in citacao or citacao.startswith(("Lei ", "PGE-RJ")) else f"TCU, Acórdão {citacao}"


def resultados(con: sqlite3.Connection, ca: sqlite3.Connection) -> list[tuple[str, ResultadoDetector]]:
    """(unidade, resultado), um por processo. Cláusula ANTERIOR ao julgado não é achado: vale a orientação da época (LINDB, art. 24)."""
    from compliance_agent.collectors.pncp_resultados import certames_municipais_sob_o_estado
    info = {c: (p, u, o, v) for c, p, u, o, v in con.execute(
        "SELECT e.numero_controle_pncp, d.processo, d.unidade, e.objeto, e.valor_estimado FROM edital_documento e "
        "LEFT JOIN pncp_certame_datas d ON d.certame = e.numero_controle_pncp WHERE e.orgao_cnpj LIKE ?", (RAIZ_ESTADO_RJ + "%",))}
    por: dict[tuple[str, str], list[dict]] = {}
    municipais, fim = certames_municipais_sob_o_estado(con), efeitos(con)
    for c, bruto in ca.execute("SELECT certame, achados FROM clausula_julgado_leitura WHERE versao = ? AND prefeitura = 0", (versao(),)):
        proc, uni, objeto, valor = info.get(c, (None, None, None, None))
        for a in json.loads(bruto) if c not in municipais else []:
            if a["quando"] == "posterior_ao_julgado":
                por.setdefault((str(uni or "?"), processo_sei(proc) or str(proc or c)), []).append({**a, "certame": c, "objeto": objeto, "valor": valor})
    out = []
    for (uni, proc), g in por.items():
        g.sort(key=_fraca)
        g = list({x["regra"]: x for x in reversed(g)}.values())[::-1]                  # o mesmo processo pode ter dois avisos
        fortes = [x for x in g if not _fraca(x)]
        efeito = fim.get(g[0]["certame"])
        r = ResultadoDetector(DETECTOR, proc, score=min(0.6, 0.5 + 0.05 * (len(fortes) - 1)) if fortes else 0.3, status="confirmado",
                              explicacao_inocente=INOCENTE, motivo_refutacao=" ".join(texto(x) for x in g[:5])
                              + (f" Estimado: {reais(g[0]['valor'])}." if g[0]["valor"] else "")
                              + (_texto_efeito(efeito) if efeito else ""))
        r.valores = {"n": len(g), "valor": g[0]["valor"], "destaque": bool(fortes), "regras": [x["regra"] for x in g],
                     "certame": g[0]["certame"], "objeto": (g[0]["objeto"] or "")[:200], "lei": g[0]["lei"],
                     "efeito": efeito}
        for x in g:
            r.add_evidencia(f"Edital no PNCP, certame {x['certame']}", x["trecho"][:700])
            r.add_evidencia(_fonte(x["julgado"]["citacao"]), f"sessão de {_br(x['julgado']['data'])}")
        out.append((uni, r))
    return out


def gravar(con: sqlite3.Connection, ca: sqlite3.Connection, minutos: float = 60) -> dict[str, int]:
    from compliance_agent.varredura_orgaos import _persistir, rebaixar_os_que_cairam
    n = ler(con, ca, minutos)
    rs = resultados(con, ca)
    for uni, r in rs:
        _persistir(ca, uni, ESCOPO, [r])
    if rs and not n["faltam"]:                                                         # só a passada inteira diz o que caiu
        n["cairam"] = rebaixar_os_que_cairam(ca, DETECTOR, ESCOPO, {(uni, r.processo) for uni, r in rs})
    ca.commit()
    return {"lidos": 0, **n, "processos": len(rs), "destaque": sum(r.valores["destaque"] for _, r in rs)}


def main(argv: list[str] | None = None) -> int:
    import argparse

    from compliance_agent import emergencia_prazo
    from compliance_agent.varredura_orgaos import abrir_achados
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(emergencia_prazo.DB))
    ap.add_argument("--minutos", type=float, default=60)
    ap.add_argument("--gravar", action="store_true", help="persiste em achados.db (achado_detector)")
    a = ap.parse_args(argv)
    con, ca = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True, timeout=30), abrir_achados()
    try:
        if a.gravar:
            print("clausula_julgado: gravados " + json.dumps(gravar(con, ca, a.minutos), ensure_ascii=False))
        else:
            _schema(ca)
            print(json.dumps(Counter(x for _, r in resultados(con, ca) for x in r.valores["regras"]), ensure_ascii=False))
    finally:
        con.close()
        ca.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
