"""MATÉRIA do painel (dono, 21/12/2026): cada ponto de luz da cena é UMA Ordem Bancária paga do exercício.

`gerar` lê o SIAFE uma vez e grava quatro arquivos em `data/cache/materia/<ano>/`:
  • `pontos.bin` — colunas contíguas, little-endian, N = meta["n"], ordenadas por dia de emissão:
    valor f32[N] · credor u32[N] · dia u16[N] (0 = 1º de janeiro) · ug u16[N] · categoria u8[N] ·
    município u8[N] (posição em meta["municipios"]; 255 = a OB não é repasse a município identificado) ·
    tipo u8[N] (de contratação, posição em meta["tipos"]) · prova u8[N] (de onde o tipo saiu, posição em meta["provas"]);
  • `linhas.bin` — rowid u32[N] (fica no servidor: é o que liga o ponto tocado à OB);
  • `credores.json` — [doc, nome, categoria, total, n] por credor (fica no servidor: busca «siga o dinheiro»);
  • `meta.json` — versão, totais por categoria, órgãos e os maiores fornecedores.
"Paga" = regra única `_ob_paga`; "fornecedor" = CNPJ que não é ente público (a mesma régua de `tools.site_dados`).
Pessoa física sai com o CPF mascarado; o meta só leva nome de quem tem CNPJ."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from array import array
from datetime import date
from pathlib import Path

from compliance_agent import tipo_gasto
from compliance_agent import ugs as nomes_ug

CATEGORIAS = ("fornecedor", "ente_publico", "unidade_do_estado", "generico", "pessoa_fisica", "outro")
PASTA = Path(__file__).resolve().parent.parent / "data" / "cache" / "materia"
N_MAIORES = 400
FORMATO = 2                                        # muda quando `pontos.bin` ganha coluna: o navegador guarda o arquivo por versão


def _digitos(v) -> str:
    return re.sub(r"\D", "", v or "")


def categoria(credor: str, nome: str, fora: set) -> int:
    """Índice em CATEGORIAS. `fora` = raízes de CNPJ da administração pública."""
    from compliance_agent.entidades_gov import eh_nao_fornecedor
    d = _digitos(credor)
    if (credor or "").upper().startswith("CG"):
        return 3
    if len(d) == 14:
        return 1 if d[:8] in fora or eh_nao_fornecedor(nome or "") else 0
    return {6: 2, 11: 4}.get(len(d), 5)


def _municipios() -> tuple[list[dict], dict[str, int]]:
    """Os 92 do IBGE, e o índice por nome sem acento (a mesma casa de nomes do mapa do Início)."""
    from tools.site_dados import _sem_acento
    arq = Path(__file__).resolve().parent.parent / "config" / "ibge_municipios_rj.json"
    ms = json.loads(arq.read_text(encoding="utf-8"))["municipios"]
    return ms, {_sem_acento(m["nome"]): i for i, m in enumerate(ms)}


def municipio(nome: str, por_nome: dict[str, int]) -> int:
    from tools.site_dados import _RE_MUN, _expandir, _sem_acento
    m = _RE_MUN.search(_sem_acento(nome or ""))
    if not m:
        return 255
    return por_nome.get(_expandir(re.sub(r"\s+(PMVR|SMS|FMS|-).*$", "", m.group(1)).strip(" .-")), 255)


def _bytes(tipo: str, valores) -> bytes:
    a = array(tipo, valores)
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


def montar(con: sqlite3.Connection, ano: int) -> tuple[dict, bytes, bytes, list]:
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.credor_generico import raizes_publicas
    paga = _ob_paga(con)
    linhas = con.execute(
        f"SELECT rowid, data_emissao_iso, ug_emitente, credor, nome_credor, valor, ug_liquidante, nl, processo FROM ob_orcamentaria_siafe "
        f"WHERE {paga} AND exercicio = ? AND data_emissao_iso BETWEEN ? AND ? AND valor > 0 ORDER BY data_emissao_iso, rowid",
        (ano, f"{ano}-01-01", f"{ano}-12-31")).fetchall()
    fora = raizes_publicas(con)
    zero = date(ano, 1, 1).toordinal()
    credores: dict[str, int] = {}
    ugs: dict[str, int] = {}
    info: list[list] = []                              # por credor: [doc, nome, categoria, total, n]
    tot_ug: list[list] = []                            # por UG: [total, n]
    cats = [[0.0, 0] for _ in CATEGORIAS]
    muns, por_nome = _municipios()
    tot_mun = [[0.0, 0] for _ in muns]
    val, cre, dia, ug, cat, mun, tip, prv = [], [], [], [], [], [], [], []
    de_que = tipo_gasto.Classificador(con, ano)
    tot_tipo = [[0.0, 0] for _ in tipo_gasto.TIPOS]
    for _, iso, u, c, nome, v, ul, nl, proc in linhas:
        c = (c or "").strip()
        ic = credores.get(c)
        if ic is None:
            ic = credores[c] = len(info)
            k = categoria(c, nome, fora)
            info.append([c, (nome or "").strip(), k, 0.0, 0, municipio(nome, por_nome) if k == 1 else 255])
        iu = ugs.get(u)
        if iu is None:
            iu = ugs[u] = len(tot_ug)
            tot_ug.append([0.0, 0])
        k = info[ic][2]
        info[ic][3] += v; info[ic][4] += 1
        tot_ug[iu][0] += v; tot_ug[iu][1] += 1
        cats[k][0] += v; cats[k][1] += 1
        im = info[ic][5]
        if im != 255:
            tot_mun[im][0] += v; tot_mun[im][1] += 1
        mun.append(im); val.append(v); cre.append(ic); dia.append(date.fromisoformat(iso).toordinal() - zero); ug.append(iu); cat.append(k)
        it, ip = de_que.de(categoria=CATEGORIAS[k], credor=c, nome=nome, ug=u, ug_liquidante=ul, nl=nl, processo=proc)
        tot_tipo[it][0] += v; tot_tipo[it][1] += 1
        tip.append(it); prv.append(ip)
    maiores = sorted((i for i, x in enumerate(info) if x[2] == 0), key=lambda i: -info[i][3])[:N_MAIORES]
    meta = {
        "ano": ano, "n": len(linhas), "total": round(sum(val), 2), "credores": len(info),
        "de": linhas[0][1] if linhas else None, "ate": linhas[-1][1] if linhas else None,
        "categorias": [{"id": n, "total": round(t, 2), "n": q} for n, (t, q) in zip(CATEGORIAS, cats)],
        "tipos": [{"id": i, "nome": n, "total": round(t, 2), "n": q} for (i, n), (t, q) in zip(tipo_gasto.TIPOS, tot_tipo)],
        "provas": list(tipo_gasto.PROVAS),
        "orgaos": [{"ug": u, "nome": nomes_ug.nome_canonico(u, f"UG {u}"), "curto": nomes_ug.nome_curto(u), "total": round(tot_ug[i][0], 2), "n": tot_ug[i][1]}
                   for u, i in ugs.items()],
        "municipios": [{**m, "total": round(tot_mun[i][0], 2), "n": tot_mun[i][1]} for i, m in enumerate(muns)],
        "maiores": [{"i": i, "doc": info[i][0], "nome": info[i][1], "total": round(info[i][3], 2), "n": info[i][4]} for i in maiores],
        "fonte": "SIAFE-Rio · Ordem Bancária paga (regra _ob_paga)",
        "recorte": f"OB com valor, exercício {ano}, todos os credores",
    }
    meta["versao"] = f"{ano}-{len(linhas)}-{max((x[0] for x in linhas), default=0)}-{round(meta['total'] * 100)}-{FORMATO}"
    pontos = _bytes("f", val) + _bytes("I", cre) + _bytes("H", dia) + _bytes("H", ug) + _bytes("B", cat) + _bytes("B", mun) + _bytes("B", tip) + _bytes("B", prv)
    return meta, pontos, _bytes("I", (x[0] for x in linhas)), [x[:5] for x in info]



PRIMEIRO_ANO = 2021                                # antes disso a base tem só 2 mil OB por ano, de poucos órgãos: não é o ano inteiro


def anos_com_ob(con: sqlite3.Connection, hoje: date | None = None) -> list[int]:
    """Os anos que têm cena, do mais novo ao mais velho. O corrente entra na 1ª OB paga (dono 31/12/2026: uma galáxia por ano)."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    paga = _ob_paga(con)
    return [a for a in range((hoje or date.today()).year, PRIMEIRO_ANO - 1, -1) if con.execute(
        f"SELECT 1 FROM ob_orcamentaria_siafe WHERE {paga} AND exercicio = ? AND data_emissao_iso BETWEEN ? AND ? AND valor > 0 LIMIT 1",
        (a, f"{a}-01-01", f"{a}-12-31")).fetchone()]


VERSOES = 6    # 22/12/2026: com 2, três trocas seguidas davam 404 a quem ainda carregava a cena (3,4 MB por versão)


def gerar(con: sqlite3.Connection, ano: int, pasta: Path = PASTA) -> dict:
    """Grava os arquivos (cada um por troca atômica; o meta por último: é ele que anuncia a versão)."""
    meta, pontos, linhas, credores = montar(con, ano)
    if not meta["n"]:
        return meta                                    # nada a mostrar: não apaga o que já estava bom
    d = pasta / str(ano)
    d.mkdir(parents=True, exist_ok=True)
    v = meta["versao"]
    for nome, dados in ((f"pontos-{v}.bin", pontos), (f"linhas-{v}.bin", linhas),
                        (f"credores-{v}.json", json.dumps(credores, ensure_ascii=False).encode()), ("meta.json", json.dumps(meta, ensure_ascii=False).encode())):
        tmp = d / f".{nome}.{os.getpid()}"
        tmp.write_bytes(dados)
        os.replace(tmp, d / nome)
    velhos = sorted(d.glob("pontos-*.bin"), key=lambda p: p.stat().st_mtime)[:-VERSOES]      # as anteriores ficam: há tela aberta nelas
    for p in velhos:
        p.unlink(missing_ok=True)
        (d / p.name.replace("pontos-", "linhas-")).unlink(missing_ok=True)
        (d / p.name.replace("pontos-", "credores-").replace(".bin", ".json")).unlink(missing_ok=True)
    return meta


def detalhe(con: sqlite3.Connection, ug: str, numero_ob: str, ano: int, pasta: Path = PASTA) -> dict:
    """Tudo o que a base sabe em volta de UMA OB: o lançamento inteiro, as outras OB do mesmo processo e da mesma
    liquidação, e o histórico do credor naquele órgão. Só OB paga; documento de pessoa física sai mascarado."""
    from compliance_agent.cpf_cnpj import mascarar_cpf_no_texto
    from compliance_agent.cruzamentos_intel import _ob_paga
    paga = _ob_paga(con)
    cur = con.execute(f"SELECT * FROM ob_orcamentaria_siafe WHERE numero_ob = ? AND ug_emitente = ? AND exercicio = ? AND {paga}",
                      (numero_ob, ug, int(ano)))
    r = cur.fetchone()
    if not r:
        return {"ok": False, "erro": "esta OB não consta como paga na base", "estado": "INDISPONIVEL"}
    x = dict(zip([c[0] for c in cur.description], r))

    def lista(onde: str, par: tuple, limite: int = 40) -> dict:
        n, total, de, ate = con.execute(f"SELECT COUNT(*), SUM(valor), MIN(data_emissao_iso), MAX(data_emissao_iso) FROM ob_orcamentaria_siafe "
                                        f"WHERE {onde} AND {paga}", par).fetchone()
        ls = con.execute(f"SELECT numero_ob, ug_emitente, exercicio, data_emissao_iso, valor, nome_credor, competencia FROM ob_orcamentaria_siafe "
                         f"WHERE {onde} AND {paga} ORDER BY data_emissao_iso DESC, numero_ob DESC LIMIT ?", (*par, limite)).fetchall()
        return {"n": n, "total": round(total or 0, 2), "de": de, "ate": ate,
                "itens": [{"numero_ob": a, "ug": b, "ano": c, "data": d, "valor": e, "credor": mascarar_cpf_no_texto((f or "").strip()),
                           "competencia": g, "esta": (a, b, c) == (numero_ob, ug, int(ano))} for a, b, c, d, e, f, g in ls]}
    proc, nl, cred = (x.get("processo") or "").strip(), (x.get("nl") or "").strip(), (x.get("credor") or "").strip()
    anos = [{"ano": a, "n": n, "total": round(t or 0, 2)} for a, n, t in con.execute(
        f"SELECT exercicio, COUNT(*), SUM(valor) FROM ob_orcamentaria_siafe WHERE credor = ? AND ug_emitente = ? AND {paga} "
        "GROUP BY exercicio ORDER BY exercicio", (cred, ug))] if cred else []
    limpo = {k: mascarar_cpf_no_texto(str(x[k]).strip()) for k in ("tipo_ob", "tipo", "finalidade", "competencia", "nl", "pd", "re",
             "vinculacao_pagamento", "ug_pagadora", "ug_liquidante", "status", "status_envio", "coletado_em") if str(x.get(k) or "").strip()}
    return {"ok": True, "estado": "VERIFICADO", "numero_ob": numero_ob, "ug": ug, "ano": int(ano), "orgao": nomes_ug.nome_canonico(ug, f"UG {ug}"),
            "data": x.get("data_emissao_iso"), "valor": x.get("valor"), "credor": mascarar_cpf_no_texto((x.get("nome_credor") or "").strip()),
            "cnpj": d if len(d := _digitos(cred)) == 14 else None, "processo": proc, "lancamento": limpo,
            "do_processo": lista("processo = ?", (proc,)) if proc else None,
            "da_liquidacao": lista("nl = ? AND ug_emitente = ? AND exercicio = ?", (nl, ug, int(ano))) if nl else None,
            "no_orgao": anos, "fonte": "SIAFE-Rio · Ordem Bancária paga",
            "ressalva": "2016–2020 com cobertura parcial (coleta do SIAFE 1): comparação entre anos só a partir de 2021."}


def ponto(con: sqlite3.Connection, ano: int, versao: str, i: int, pasta: Path = PASTA) -> dict:
    """A OB por trás do ponto `i` daquela versão."""
    from compliance_agent.cpf_cnpj import mascarar_cpf_no_texto, mascarar_doc
    from compliance_agent.cruzamentos_intel import _ob_paga
    arq = pasta / str(int(ano)) / f"linhas-{versao}.bin"
    if not re.fullmatch(r"[\d-]+", versao or "") or not arq.exists():
        return {"ok": False, "erro": "versão da cena não existe mais: recarregue a página", "estado": "INDISPONIVEL"}
    with arq.open("rb") as f:
        f.seek(max(0, i) * 4)
        b = f.read(4)
    if i < 0 or len(b) < 4:
        return {"ok": False, "erro": "ponto fora da cena", "estado": "INDISPONIVEL"}
    r = con.execute("SELECT numero_ob, ug_emitente, data_emissao_iso, credor, nome_credor, valor, processo, nl, competencia "
                    f"FROM ob_orcamentaria_siafe WHERE {_ob_paga(con)} AND rowid = ?", (int.from_bytes(b, "little"),)).fetchone()
    if not r:
        return {"ok": False, "erro": "esta OB deixou de constar como paga depois que a cena foi montada", "estado": "INDISPONIVEL"}
    d = _digitos(r[3])
    return {"ok": True, "estado": "VERIFICADO", "numero_ob": r[0], "ug": r[1], "orgao": nomes_ug.nome_canonico(r[1], f"UG {r[1]}"), "ano": int(ano),
            "data": r[2], "doc": r[3] if len(d) == 14 else (mascarar_doc(d) if len(d) == 11 else r[3]), "cnpj": d if len(d) == 14 else None,
            "credor": mascarar_cpf_no_texto((r[4] or "").strip()), "valor": r[5], "processo": r[6], "nl": r[7], "competencia": r[8],
            "fonte": "SIAFE-Rio · Ordem Bancária paga"}


def recebido(con: sqlite3.Connection, cnpj: str, limite: int = 12) -> dict:
    """Tudo o que um CNPJ recebeu por OB paga na base: por órgão, por ano e os maiores pagamentos. Serve a ficha de
    QUALQUER caso (dono, 22/12/2026: «detalhamentos dos casos, não apenas os graves»). Sem OB = INDISPONIVEL, nunca zero."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    from compliance_agent.cpf_cnpj import mascarar_cpf_no_texto
    d = _digitos(cnpj)
    if len(d) != 14:
        return {"ok": False, "erro": "informe o CNPJ completo (14 dígitos)", "estado": "INDISPONIVEL"}
    paga = _ob_paga(con)
    n, total, de, ate, nome = con.execute(f"SELECT COUNT(*), SUM(valor), MIN(data_emissao_iso), MAX(data_emissao_iso), MAX(nome_credor) "
                                          f"FROM ob_orcamentaria_siafe WHERE credor = ? AND {paga}", (d,)).fetchone()
    if not n:
        return {"ok": False, "cnpj": d, "erro": "nenhuma OB paga a este CNPJ na base do Estado", "estado": "INDISPONIVEL"}
    anos = con.execute(f"SELECT exercicio, COUNT(*), SUM(valor) FROM ob_orcamentaria_siafe WHERE credor = ? AND {paga} GROUP BY exercicio ORDER BY exercicio", (d,)).fetchall()
    ugs = con.execute(f"SELECT ug_emitente, COUNT(*), SUM(valor), MAX(exercicio) FROM ob_orcamentaria_siafe WHERE credor = ? AND {paga} GROUP BY ug_emitente ORDER BY 3 DESC", (d,)).fetchall()
    maiores = con.execute(f"SELECT numero_ob, ug_emitente, exercicio, data_emissao_iso, valor, processo FROM ob_orcamentaria_siafe WHERE credor = ? AND {paga} "
                          "ORDER BY valor DESC, rowid LIMIT ?", (d, limite)).fetchall()
    return {"ok": True, "estado": "VERIFICADO", "cnpj": d, "nome": mascarar_cpf_no_texto((nome or "").strip()), "n": n, "total": round(total or 0, 2), "de": de, "ate": ate,
            "anos": [{"ano": a, "n": q, "total": round(t or 0, 2)} for a, q, t in anos],
            "orgaos": [{"ug": u, "nome": nomes_ug.nome_canonico(u, f"UG {u}"), "n": q, "total": round(t or 0, 2)} for u, q, t, a in ugs[:limite]], "n_orgaos": len(ugs),
            "maiores": [dict(zip(("numero_ob", "ug", "ano", "data", "valor", "processo"), r)) for r in maiores],
            "fonte": "SIAFE-Rio · Ordem Bancária paga", "ressalva": "2016–2020 com cobertura parcial (coleta do SIAFE 1)."}


def credores(ano: int, versao: str, q: str, limite: int = 60, pasta: Path = PASTA) -> dict:
    """Credores que casam com `q`: CNPJ (a raiz de 8 dígitos junta matriz e filiais) ou todas as palavras do nome."""
    from compliance_agent.cpf_cnpj import mascarar_cpf_no_texto, mascarar_doc
    from tools.site_dados import _sem_acento
    arq = pasta / str(int(ano)) / f"credores-{versao}.json"
    if not re.fullmatch(r"[\d-]+", versao or "") or not arq.exists():
        return {"ok": False, "erro": "versão da cena não existe mais: recarregue a página", "estado": "INDISPONIVEL"}
    dig, termos = _digitos(q), _sem_acento(q).split()
    if len(dig) < 8 and len("".join(termos)) < 3:
        return {"ok": False, "erro": "escreva ao menos 3 letras do nome ou 8 dígitos do CNPJ", "estado": "INDISPONIVEL"}
    achou = []
    for i, (doc, nome, k, total, n) in enumerate(json.loads(arq.read_text(encoding="utf-8"))):
        d = _digitos(doc)
        if (len(d) == 14 and d.startswith(dig[:8])) if len(dig) >= 8 else all(t in _sem_acento(nome) for t in termos):
            achou.append({"i": i, "doc": mascarar_doc(d) if len(d) == 11 else doc, "nome": mascarar_cpf_no_texto(nome),
                          "categoria": CATEGORIAS[k], "total": round(total, 2), "n": n})
    achou.sort(key=lambda x: -x["total"])
    return {"ok": True, "estado": "VERIFICADO", "achados": len(achou), "credores": achou[:limite]}


def main(argv: list[str]) -> int:
    from compliance_agent.reporting.intel_base import moeda
    base = Path(__file__).resolve().parent.parent / "data" / "compliance.db"
    con = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
    ano = int(argv[0]) if argv else anos_com_ob(con)[0]
    m = gerar(con, ano)
    print(f"materia {ano}: {m['n']} OB, R$ {moeda(m['total'])}, versão {m['versao']}")
    return 0 if m["n"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
