"""Servidor do Estado que ASSINA contrato, aditivo ou credenciamento PELA EMPRESA (24/12/2026). Sem IA.

Caso de origem: médico efetivo da Secretaria de Saúde assinou pela clínica o 3º aditivo do credenciamento dela com a própria Secretaria.
`c8_servidor_socio` parte do quadro de sócios da Receita; aqui a prova está no processo: o CPF escrito no contrato, na frase
«representada por», e a assinatura no SEI como «Usuário Externo», que é como o SEI mostra quem não assina pelo Estado.
Base: Decreto-Lei RJ 220/1975, art. 40, V; Lei 14.133/2021, art. 9º, § 1º; Lei 8.666/1993, art. 9º, III (contratos antigos).

  ler       (vm2 e it-campo, cada um o texto que tem) contratos com texto no nó → `contrato_assina` (só os dígitos 4–9 do CPF, os que a folha publica)
  cruzar    (VM-1)  nome E dígitos iguais aos da folha do Estado → data/assina_pela_empresa.json

O que a conferência à mão derrubou, e virou regra: aposentado que a folha ainda chama de efetivo (duas médicas, R$ 148,8 milhões que
sairiam errados), exonerado antes de assinar, estatal, e o presidente da fundação que assina PELO ESTADO ao lado do CNPJ da empresa.

    python -m compliance_agent.assina_pela_empresa ler|cruzar
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

from compliance_agent.identidade_pessoa import COMPATIVEL, comparar_cpf, normalizar_nome, posicoes_folha
from compliance_agent.inatividade import aposentado_desde
from compliance_agent.pessoas_tac import FONTE, _RX_ASSINA, _RX_CPF, _dv_ok

_REPO = Path(__file__).resolve().parent.parent
SAIDA = _REPO / "data" / "assina_pela_empresa.json"
LOTE = 200
REGRA = 1                 # contrato_lido.regra: subir quando a leitura passar a tirar outra coisa do documento
RESSALVA = ("Indício a apurar, não acusação. Nome e seis dígitos do CPF do contrato iguais aos da folha do Estado. A folha publicada "
            "começa em maio de 2026: para contrato mais antigo, o vínculo na data da assinatura precisa da ficha funcional. Pode haver "
            "licença, aposentadoria não publicada ou autorização.")
_RX_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}\s?/\s?\d{4}\s?-\s?\d{2}(?!\d)")
_RX_REPRES = re.compile(r"\brepresentad[oa]s?\b", re.I)


def representantes(texto: str) -> list[tuple[str, str, str, str | None, bool]]:
    """[(CNPJ, dígitos 4–9 do CPF, letras antes do CPF, AAAA-MM-DD, assinou como externo)] de quem o contrato diz representar a empresa.
    Quem assinou no SEI com cargo assina pelo ESTADO e não entra: o CPF dele também fica perto do CNPJ da empresa. Contrato assinado
    no papel não tem a assinatura do representante no SEI: vale a data da última assinatura do documento, e `externo` diz que falta ver."""
    x = " ".join(texto.split())
    ass = [(normalizar_nome(m[1]), "USUARIO EXTERNO" in normalizar_nome(m[2]), f"{m[5]}-{m[4]}-{m[3]}") for m in _RX_ASSINA.finditer(x)]
    ultima = max((a[2] for a in ass), default=None)
    out: dict[tuple[str, str], tuple[str, str | None, bool]] = {}
    for m in _RX_REPRES.finditer(x):
        cnpjs = _RX_CNPJ.findall(x[max(0, m.start() - 900):m.start()])
        if not cnpjs:
            continue
        depois = x[m.end():m.end() + 650]
        for rx in (_RX_CNPJ, _RX_REPRES):                # daí em diante já é a outra parte do contrato
            if k := rx.search(depois):
                depois = depois[:k.start()]
        for c in _RX_CPF.finditer(depois):
            s = "".join(c.groups())
            ctx = re.sub(r"\d", "", normalizar_nome(depois[:c.start()]))
            dele = [a for a in ass if f" {a[0]} " in f" {ctx} "]
            if _dv_ok(s) and all(a[1] for a in dele):
                out.setdefault((re.sub(r"\D", "", cnpjs[-1]), s[3:9]), (" ".join(ctx.split()), dele[-1][2] if dele else ultima, bool(dele)))
    return [(*k, *v) for k, v in out.items()]


_SQL_LER = """SELECT DISTINCT ON (d.processo, d.doc_id) d.processo, d.doc_id, t.parametros->>'lateral', t.parametros->>'lateral_sha'
 FROM documentos d JOIN transformacao t USING (processo, doc_id)
 WHERE d.titulo ~* 'contrato|aditivo|credenciamento|termo de ajuste|ata de registro' AND d.titulo !~* 'minuta|despacho|parecer|contrato social'
   AND t.tipo IN ('ocr', 'texto_nativo') AND t.parametros->>'lateral' IS NOT NULL
 ORDER BY d.processo, d.doc_id, (t.tipo = 'ocr') DESC, t.id DESC"""


def ler(con, prazo_s: float = 1500) -> dict:
    """Lê o que mudou desde a última vez. Texto que não está neste nó é CONTADO e fica para a próxima rodada."""
    from compliance_agent.aplicacao.estagios import texto as E5
    fim, r = time.monotonic() + prazo_s, {"lidos": 0, "assinaturas": 0, "ausentes": 0, "de_outra_versao": 0, "faltam": 0}
    visto = {(p, d): s for p, d, s in con.execute("SELECT processo, doc_id, lateral_sha FROM contrato_lido WHERE regra >= %s", (REGRA,))}
    pend = [x for x in con.execute(_SQL_LER).fetchall() if visto.get((x[0], x[1])) != x[3]]
    for i in range(0, len(pend), LOTE):
        if time.monotonic() > fim:
            r["faltam"] = len(pend) - i
            break
        docs, quem = [], []
        for p, d, caminho, sha in pend[i:i + LOTE]:
            try:
                corpo = E5.corpo_lateral(caminho)
            except (OSError, E5.TextoIndisponivel):
                r["ausentes"] += 1
                continue
            if E5.sha256_bytes(corpo) != sha:
                r["de_outra_versao"] += 1
                continue
            lat = json.loads(corpo)
            t = E5.QUEBRA.join(lat["compostas"]) if lat.get("compostas") else E5.texto_composto(lat)
            docs.append((p, d, sha, REGRA))
            quem += [(p, d, *x) for x in representantes(t)]
        with con.transaction(), con.cursor() as cur:
            cur.executemany("DELETE FROM contrato_assina WHERE processo = %s AND doc_id = %s", [x[:2] for x in docs])
            cur.executemany("INSERT INTO contrato_assina(processo, doc_id, cnpj, cpf6, contexto, em, externo) VALUES (%s,%s,%s,%s,%s,%s,%s)", quem)
            cur.executemany("INSERT INTO contrato_lido(processo, doc_id, lateral_sha, regra) VALUES (%s,%s,%s,%s) ON CONFLICT (processo, doc_id) "
                            "DO UPDATE SET lateral_sha = excluded.lateral_sha, regra = excluded.regra", docs)
        r["lidos"] += len(docs)
        r["assinaturas"] += len(quem)
    return r


def _estatal(fonte: sqlite3.Connection, raiz: str) -> bool:
    """Empresa pública (2011) ou sociedade de economia mista (2038): quem assina é o dirigente dela."""
    x = fonte.execute("SELECT natureza_cod FROM empresas_min WHERE cnpj_basico = ?", (raiz,)).fetchone()
    return bool(x) and str(x[0]) in ("2011", "2038")


def cruzar(fonte: sqlite3.Connection, linhas: list[tuple]) -> dict:
    """`linhas` = (processo, doc_id, cnpj, cpf6, contexto, AAAA-MM-DD ou None, externo). Um item por pessoa e empresa, com o que saiu e por quê."""
    from compliance_agent.credor_generico import raizes_publicas
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.socio_na_folha import entidade_nao_comercial, ugs_do_vinculo
    paga, fora, por = ob_paga_sql(fonte), {"estatal": 0, "aposentado": 0, "fora_do_cargo": 0, "sem_data": 0, "sem_cadastro": 0}, {}
    publicas = raizes_publicas(fonte)
    # em que mês a folha publicada de cada órgão fica COMPLETA (a da Saúde tem poucas linhas em maio e só começa de verdade em junho):
    # antes dele a ausência da pessoa não quer dizer nada
    gente: dict[str, dict[str, int]] = {}
    for orgao, comp, n in fonte.execute("SELECT orgao_nome, competencia, count(*) FROM registros_folha WHERE fonte = ? GROUP BY 1, 2", (FONTE,)):
        gente.setdefault(orgao, {})[comp] = n
    comeco = {o: min(c for c, n in m.items() if 2 * n >= max(m.values())) for o, m in gente.items()}
    ultimo = fonte.execute("SELECT max(competencia) FROM registros_folha WHERE fonte = ?", (FONTE,)).fetchone()[0]
    folhas: dict[str, list] = {}
    for proc, doc, cnpj, cpf6, ctx, em, externo in linhas:
        if cpf6 not in folhas:
            folhas[cpf6] = fonte.execute("SELECT nome, cpf, orgao_nome, cargo, vinculo, matricula, min(competencia), max(competencia) FROM registros_folha "
                                         "WHERE cpf = ? AND fonte = ? GROUP BY 1, 2, 3, 4, 5, 6", (f"XX{cpf6}XXX", FONTE)).fetchall()
        for f in folhas[cpf6]:
            n = normalizar_nome(f[0])                    # o nome INTEIRO da folha, e os seis dígitos, junto do «representada por»
            if f" {n} " in f" {ctx} " and comparar_cpf({4 + i: ch for i, ch in enumerate(cpf6)}, posicoes_folha(f[1], FONTE, f[6]))[0] == COMPATIVEL:
                x = por.setdefault((cnpj[:8], n), {"folha": set(), "docs": set()})
                x["folha"].add(f)
                x["docs"].add((em or "", proc, doc, bool(externo)))
    itens = []
    for (raiz, nome), x in por.items():
        if raiz in publicas or _estatal(fonte, raiz):
            fora["estatal"] += 1
            continue
        datados = [d for d in x["docs"] if d[0]]
        if not datados:
            fora["sem_data"] += 1
            continue
        pago = fonte.execute(f"SELECT ug_emitente, sum(valor) FROM ob_orcamentaria_siafe WHERE substr(credor, 1, 8) = ? AND {paga} GROUP BY 1",
                             (raiz,)).fetchall()
        empresa = fonte.execute("SELECT razao_social FROM empresas_min WHERE cnpj_basico = ?", (raiz,)).fetchone()
        if not empresa and not pago:                    # nem cadastro nem pagamento: quase sempre autarquia que assina com outro órgão
            fora["sem_cadastro"] += 1
            continue
        vinculos, saiu = [], ""
        for _n, _c, orgao, cargo, vinculo, mat, de, ate in x["folha"]:
            na_ativa = [d for d in datados if (ate == ultimo or d[0][:7] <= ate) and (de <= comeco[orgao] or d[0][:7] >= de)]
            inativo = aposentado_desde(fonte, mat, nome, cargo, vinculo)
            if inativo:                                 # vale o que assinou ANTES de se aposentar
                na_ativa = [d for d in na_ativa if d[0] < inativo["desde"]]
            if not na_ativa:
                saiu = "aposentado" if inativo else saiu or "fora_do_cargo"
                continue
            ugs = ugs_do_vinculo(orgao, FONTE)
            vinculos.append({"orgao": orgao, "cargo": cargo, "vinculo": vinculo, "folha_de": de, "folha_ate": ate,
                             "provado_na_data": any(de <= d[0][:7] <= ate for d in na_ativa), "assinou_no_sei": any(d[3] for d in na_ativa),
                             "pago_pelo_orgao": round(sum(v for u, v in pago if str(u) in ugs), 2), "docs": sorted(na_ativa, reverse=True)})
        if not vinculos:
            fora[saiu] += 1
            continue
        v = max(vinculos, key=lambda y: (y["pago_pelo_orgao"], y["provado_na_data"]))
        razao = empresa[0] if empresa else None
        itens.append({"nome": nome, "cnpj_raiz": raiz, "empresa": razao, "vinculos": len(vinculos), **v, "mesmo_orgao": v["pago_pelo_orgao"] > 0,
                      "sem_fim_comercial": entidade_nao_comercial(razao), "pago": round(sum(p for _u, p in pago), 2),
                      "docs": [{"em": e, "processo": p, "doc_id": d, "externo": ex} for e, p, d, ex in v["docs"]]})
    itens.sort(key=lambda y: (y["sem_fim_comercial"], not y["mesmo_orgao"], not y["assinou_no_sei"], -y["pago"], y["nome"]))
    return {"itens": itens, "assinaturas": len(linhas), "servidores_e_empresas": len(por), "fora": fora, "ressalva": RESSALVA}


def ler_saida() -> dict | None:
    """O último cruzamento gravado, ou None (INDISPONÍVEL) se nunca rodou."""
    try:
        return json.loads(SAIDA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("passo", choices=("ler", "cruzar"))
    ap.add_argument("--prazo-s", type=float, default=1500)
    a = ap.parse_args(argv)
    from compliance_agent.aplicacao.estagios import arvore as A
    con = A.conectar()
    try:
        if a.passo == "ler":
            r = ler(con, a.prazo_s)
        else:
            fonte = sqlite3.connect(f"file:{_REPO / 'data' / 'compliance.db'}?mode=ro", uri=True)
            d = cruzar(fonte, con.execute("SELECT processo, doc_id, cnpj, cpf6, contexto, to_char(em, 'YYYY-MM-DD'), externo FROM contrato_assina").fetchall())
            tmp = SAIDA.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(SAIDA)
            r = {"itens": len(d["itens"]), "mesmo_orgao": sum(x["mesmo_orgao"] for x in d["itens"]), **d["fora"]}
    finally:
        con.close()
    print("assina_pela_empresa:", json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
