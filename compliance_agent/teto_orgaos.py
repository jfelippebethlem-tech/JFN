# -*- coding: utf-8 -*-
"""Vencimentos acima do teto, por órgão, por classe e por pessoa ao longo do tempo (dono, 29/12/2026).

Parte de `registros_folha` (total do mês) e de `folha_verbas` (a composição de quem passa do teto). O que passa do teto é repartido em:
  fora_do_limite : férias, 13º, auxílios, indenizações e o que a própria folha cortou (`acima_do_teto.classificar_contracheque`);
  a_conferir     : verba que a fonte não detalha, atrasado provável, soma de cargos;
  indicio        : passa do teto mesmo sem nada disso;
  sem_composicao : a fonte ainda não deu as verbas daquele mês. É o que falta ler, não é zero nem suspeita.
Receber acima do teto não é ilegal por si; o subteto de cada carreira (90,25%) depende de norma estadual ainda não lida."""
from __future__ import annotations

import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime

from compliance_agent.acima_do_teto import classificar_contracheque, meses_vizinhos, teto_da_competencia
from compliance_agent.collectors.arquivos import abrir_banco, dir_dados, gravar_atomico
from compliance_agent.collectors.folha_mes import ler_conferencia

ORGAOS = {"tjrj_anexo8": "Tribunal de Justiça", "mprj_cnmp115": "Ministério Público", "tcerj_folha": "Tribunal de Contas",
          "alerj_portal": "Assembleia Legislativa", "dprj_transparencia": "Defensoria Pública", "gesperj_estado": "Executivo do Estado", "pcrj_folha": "Prefeitura do Rio"}
PARTES = ("fora_do_limite", "a_conferir", "indicio", "sem_composicao")
_PARTE = {"DENTRO_APOS_EXCLUSAO": "fora_do_limite", "VERIFICAR": "a_conferir", "RRA_RETROATIVO_PROVAVEL": "a_conferir",
          "INDICIO_SUPERSALARIO": "indicio"}
JANELA = 12                # órgão, classe e unidade: média dos 12 últimos meses publicados. Um mês só engana: dezembro traz o 13º
MINIMO_CLASSE = 5          # classe com menos gente que isto não vira porcentagem
_RANKING = 200
_CLASSES = [(re.compile(p), n) for p, n in (
    (r"PENSIONISTA|PENSAO", "Pensionistas"),
    (r"DESEMBARGADOR", "Desembargadores"), (r"^JUI[ZS]", "Juízes"),
    (r"CONSELHEIRO", "Conselheiros do Tribunal de Contas"), (r"PROCURADOR DO MINISTERIO PUBLICO ESPECIAL", "Procuradores do MP de Contas"),
    (r"PROCURADOR(A)? DE JUSTICA", "Procuradores de Justiça"), (r"^PROMOTOR(A)? DE JUSTICA", "Promotores de Justiça"),
    (r"PROCURADOR(A)? DO ESTADO|PROCURADOR(A)? DE ESTADO|PROCURADOR ASSISTENTE|PROCURADOR(A)? CHEFE", "Procuradores do Estado"),
    (r"PROCURADOR", "Outros procuradores"), (r"^DEFENSOR(A)?\b", "Defensores públicos"), (r"DELEGADO", "Delegados de polícia"),
    (r"AUDITOR(A)? FISCAL|FISCAL DE RENDAS", "Auditores fiscais"), (r"AUDITOR(A)? DE CONTROLE EXTERNO|CONTROLE EXTERNO", "Servidores de controle externo"),
    (r"^CORONEL\b", "Coronéis da PM e dos Bombeiros"), (r"\b(PM|BM)\b", "Demais policiais militares e bombeiros"),
    (r"POLICIA|INSPETOR|PERITO|INVESTIGADOR", "Policiais civis e penais"), (r"PROFESSOR|DOCENTE", "Professores"),
    (r"MEDICO", "Médicos"), (r"ANALISTA", "Analistas"), (r"TECNICO", "Técnicos"),
    (r"ASSESSOR|DIRETOR|CHEFE|COORDENADOR|SUPERINTENDENTE|SECRETARIO|ASSISTENTE|CARGO COMISSAO", "Chefia e assessoramento"))]


def _limpo(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").upper().strip()


def classe(cargo: str, vinculo: str = "") -> str:
    """Carreira em nome comum. Pensionista vale pelo vínculo também: a fonte põe «Pensionista» ora no cargo, ora no vínculo."""
    if re.search(r"PENSIONISTA|PENSAO", _limpo(vinculo)):
        return "Pensionistas"
    c = _limpo(cargo)
    return next((nome for r, nome in _CLASSES if r.search(c)), "Outros cargos" if c else "Cargo não informado")


def inativo(cargo: str, vinculo: str) -> bool:
    return bool(re.search(r"INATIVO|APOSENTAD|REFORMAD|PENSIONISTA|PENSAO", _limpo(f"{cargo} {vinculo}")))


def _folhas(verbas: str, descontos: str) -> list[dict]:
    v = json.loads(verbas)
    return v if isinstance(v, list) else [{"folha": "", "vantagens": v, "descontos": json.loads(descontos)}]


def repartir(bruto: float, teto: float, folhas: list[dict] | None, vizinhos: list[float]) -> dict[str, float]:
    """O que passou do teto (bruto − teto), em reais, por parte. A soma das partes é sempre o excedente."""
    exc = round(bruto - teto, 2)
    if not folhas:
        return {"sem_composicao": exc}
    c = classificar_contracheque(folhas, teto, vizinhos)
    parte = _PARTE[c["status"]]
    if parte == "fora_do_limite":
        return {parte: exc}
    v = min(exc, c["excesso_sobre_teto"])
    if parte == "a_conferir" and not v:           # cabe no teto, mas o rótulo da verba não convence: vai inteiro para conferir
        return {parte: exc}
    out = {parte: v}
    if parte == "indicio":                        # além do indício, o que está em verba sem detalhe
        out["a_conferir"] = round(min(exc - v, max(0.0, c["base_teto"] - teto - v)), 2)
    out["fora_do_limite"] = round(exc - sum(out.values()), 2)
    return {k: x for k, x in out.items() if x}


def _vazio() -> dict:
    return {"pessoas": 0, "acima": 0, "excedente": 0.0, "pago": 0.0, "com_indicio": 0, "teto_dos_acima": 0.0, **dict.fromkeys(PARTES, 0.0)}


def _somar(a: dict, bruto: float, exc: float, partes: dict, teto: float, n: int = 1) -> None:
    a["pessoas"] += n
    a["pago"] += bruto
    if exc > 0:
        a["acima"] += 1
        a["excedente"] += exc
        a["teto_dos_acima"] += teto
        a["com_indicio"] += "indicio" in partes
        for k, v in partes.items():
            a[k] += v


def _fechar(a: dict, meses: int = 1) -> dict:
    """`pessoas`, `acima` e `com_indicio` viram média por mês; os valores em reais ficam somados."""
    out = {k: round(v, 2) if isinstance(v, float) else v if k == "meses" else round(v / meses) for k, v in a.items() if k != "teto_dos_acima"}
    out["pct_acima"] = round(100 * a["acima"] / a["pessoas"], 1) if a["pessoas"] else None
    out["pct_do_teto"] = round(100 * a["excedente"] / a["teto_dos_acima"], 1) if a["acima"] else None
    return out


def _abrir_prefeitura():
    """A folha da Prefeitura mora no banco do município (15 milhões de linhas)."""
    from compliance_agent.pcrj import db
    p = dir_dados() / db.DB_PATH.name
    return db.abrir_leitura(p) if p.exists() else None


def _competencias(con, pref, fonte: str) -> list[str]:
    if fonte != "pcrj_folha":
        return [c for (c,) in con.execute("SELECT DISTINCT competencia FROM registros_folha WHERE fonte=? ORDER BY 1", (fonte,))]
    if pref is None:
        return []
    # só mês lido com todas as folhas da pessoa: antes de 29/12/2026 ficava a primeira, e o total saía a menor
    meses = [c for (c,) in pref.execute("SELECT DISTINCT competencia FROM pcrj_folha_pref ORDER BY 1")]
    return [f"{c[:4]}-{c[4:]}" for c in meses
            if pref.execute("SELECT desc_teto FROM pcrj_folha_pref WHERE competencia=? LIMIT 1", (c,)).fetchone()[0] is not None]


def _verba_prefeitura(tipo: str) -> tuple[str, str]:
    """(folha, verba) no vocabulário de `classificar_contracheque`. A folha normal não abre as verbas, então nada aqui vira indício."""
    t = _limpo(tipo)
    if re.search(r"13|DECIMO", t):
        return "13º salário", "13º salário"
    return tipo, "Férias" if "FERIAS" in t else "Outras vantagens"


def _composicao_prefeitura(tipo: str, bruto: float, corte: float, folhas: str | None) -> list[dict]:
    out = []
    for t, b, c in json.loads(folhas) if folhas else [(tipo, bruto, corte)]:
        folha, verba = _verba_prefeitura(t)
        out.append({"folha": folha, "vantagens": {verba: b}, "descontos": {"Desconto Excedente": c}})
    return out


def _mes_prefeitura(pref, comp: str, verbas: dict) -> list[tuple]:
    pessoas: dict[tuple, list] = {}
    for nome, mat, orgao, tipo, bruto, corte, folhas in pref.execute(
            "SELECT nome_norm, matricula, orgao, tipo_folha, CAST(replace(remun_bruta,',','.') AS REAL), desc_teto, folhas "
            "FROM pcrj_folha_pref WHERE competencia=?", (comp.replace("-", ""),)):
        if bruto > 0:
            pessoas.setdefault((nome, mat), []).append((bruto, orgao or "", tipo or "", corte, folhas))
    out = []
    for (nome, mat), ls in pessoas.items():
        total, maior = round(sum(x[0] for x in ls), 2), max(ls)
        out.append((nome, mat, "", "Inativo" if re.search(r"PREV|APA|- AP|PENS|APOSENT", _limpo(maior[2])) else "", maior[1], total))
        if total > teto_da_competencia(comp):
            verbas[(comp, nome, mat)] = [f for b, _, t, c, fs in ls for f in _composicao_prefeitura(t, b, c or 0.0, fs)]
    return out


def _mes(con, fonte: str, comp: str) -> list[tuple]:
    """Uma linha por pessoa no mês: no Executivo e na Defensoria a mesma pessoa vem em mais de uma folha."""
    return con.execute(
        "SELECT nome, coalesce(matricula,''), max(coalesce(cargo,'')), max(coalesce(vinculo,'')), max(orgao_nome), sum(remuneracao_bruta) "
        "FROM registros_folha WHERE fonte=? AND competencia=? AND remuneracao_bruta>0 GROUP BY nome, coalesce(matricula,''), "
        "CASE WHEN coalesce(matricula,'')='' THEN cargo||vinculo||coalesce(cpf,'') END", (fonte, comp)).fetchall()


def _separar(linhas: list[tuple], teto: float) -> tuple[list[tuple], Counter, Counter]:
    """(quem passou do teto, um a um; os demais só contados e somados por cargo, vínculo e unidade). Guardar todo mundo de todos os
    meses em memória não cabe na VM: são 15 milhões de linhas só na Prefeitura."""
    acima, quantos, soma = [], Counter(), Counter()
    for r in linhas:
        if r[5] > teto:
            acima.append(r)
        else:
            quantos[r[2:5]] += 1
            soma[r[2:5]] += r[5]
    return acima, quantos, soma


def _historico(con, pref, fonte: str, comps: list[str], alvo: set[tuple]) -> dict[tuple, dict]:
    """{(nome, matrícula): {mês: bruto}} de quem passou do teto em algum mês, inclusive nos meses em que não passou."""
    hist: dict[tuple, dict] = defaultdict(dict)
    if not alvo:
        return hist
    if fonte == "pcrj_folha":
        cons = ((f"{c[:4]}-{c[4:]}", n, m, b) for (nome, mat) in alvo for c, n, m, b in pref.execute(
            "SELECT competencia, nome_norm, matricula, CAST(replace(remun_bruta,',','.') AS REAL) FROM pcrj_folha_pref "
            "WHERE nome_norm=? AND matricula=?", (nome, mat)))
    else:
        cons = con.execute("SELECT competencia, nome, coalesce(matricula,''), remuneracao_bruta FROM registros_folha "
                           "WHERE fonte=? AND remuneracao_bruta>0", (fonte,))
    validos = set(comps)
    for c, n, m, b in cons:
        if c in validos and (n, m) in alvo:
            hist[(n, m)][c] = hist[(n, m)].get(c, 0.0) + b
    return hist


def montar(con=None) -> dict:
    fechar, con = con is None, con or abrir_banco()
    pref = _abrir_prefeitura()
    try:
        conf, fontes, serie, classes = ler_conferencia(), [], [], defaultdict(_vazio)
        pessoas: dict[tuple, dict] = {}
        por_orgao: dict[tuple, dict] = defaultdict(_vazio)
        for fonte, orgao in ORGAOS.items():
            comps = [c for c in _competencias(con, pref, fonte) if teto_da_competencia(c)]
            if not comps:
                fontes.append({"chave": fonte, "orgao": orgao, "meses": 0, "estado": "INDISPONIVEL", "conferido_em": None})
                continue
            verbas = {}
            for comp, nome, mat, v, d in con.execute("SELECT competencia, nome, matricula, verbas, descontos FROM folha_verbas WHERE fonte=?", (fonte,)):
                verbas[(comp, nome, mat)] = None if (comp, nome, mat) in verbas else (v, d)     # homônimo sem matrícula: não se sabe de quem é
            meses = {c: _separar(_mes(con, fonte, c) if fonte != "pcrj_folha" else _mes_prefeitura(pref, c, verbas), teto_da_competencia(c))
                     for c in comps}
            hist = _historico(con, pref, fonte, comps, {(n, m) for acima, *_ in meses.values() for n, m, *_ in acima})
            janela, resumo = comps[-JANELA:], _vazio()
            vistos_em = {}                                   # classe que a fonte só passou a publicar no meio da janela
            for c, (acima, quantos, soma) in meses.items():
                teto, tot, visto = teto_da_competencia(c), _vazio(), {}
                gente = [(*r, 1) for r in acima] + [("", "", *k, soma[k], q) for k, q in quantos.items()]
                for n, m, cargo, vinc, unidade, bruto, quantas in gente:
                    exc = round(bruto - teto, 2) if n else 0.0          # sem nome: grupo inteiro abaixo do teto
                    partes = {}
                    if exc > 0:
                        vd = verbas.get((c, n, m))
                        viz = [hist[(n, m)][x] for x in meses_vizinhos(c) if x in hist[(n, m)]]
                        partes = repartir(bruto, teto, vd if isinstance(vd, list) else _folhas(*vd) if vd else None, viz)
                        p = pessoas.setdefault((fonte, n, m), {"nome": n, "orgao": orgao, "unidade": unidade, "cargo": cargo, "classe": "",
                                                               "meses": len(hist[(n, m)]), "acima_meses": 0, "dois_registros": False, "recebido": round(sum(hist[(n, m)].values()), 2),
                                                               "excedente": 0.0, "maior_mes": 0.0, "maior_mes_em": "", "de": c, "ate": c, **dict.fromkeys(PARTES, 0.0)})
                        p.update(cargo=cargo or p["cargo"], classe=classe(cargo, vinc), inativo=inativo(cargo, vinc), ate=c)
                        p["dois_registros"] |= visto.get((n, m)) is not None     # mesmo nome duas vezes no mês: homônimo ou dois vínculos
                        p["acima_meses"] += visto.setdefault((n, m), 0) == 0
                        visto[(n, m)] = 1
                        p["excedente"] += exc
                        if bruto > p["maior_mes"]:
                            p["maior_mes"], p["maior_mes_em"] = round(bruto, 2), c
                        for k, v in partes.items():
                            p[k] += v
                    alvos = [tot]
                    if c in janela:
                        alvos += [resumo, classes[(orgao, classe(cargo, vinc), inativo(cargo, vinc))]]
                        alvos += [por_orgao[(orgao, unidade)]] if fonte in ("gesperj_estado", "pcrj_folha") else []
                        for a in alvos[2:]:
                            vistos_em.setdefault(id(a), (a, set()))[1].add(c)
                    for a in alvos:
                        _somar(a, bruto, exc, partes, teto, quantas)
                serie.append({"orgao": orgao, "mes": c, "teto": teto, **_fechar(tot)})
            for a, ms in vistos_em.values():
                a["meses"] = len(ms)
            f = conf.get(fonte) or {}
            fontes.append({"chave": fonte, "orgao": orgao, "meses": len(comps), "de": comps[0], "ate": comps[-1], "janela": [janela[0], janela[-1], len(janela)], "resumo": _fechar(resumo, len(janela)),
                           "conferido_em": f.get("conferido_em"), "publicado_ate": f.get("publicado_ate"),
                           "estado": "PARCIAL" if resumo["sem_composicao"] else "VERIFICADO"})
        rank = sorted(pessoas.values(), key=lambda p: -p["excedente"])
        # os primeiros de cada órgão também entram: senão o maior órgão ocupa a lista inteira
        escolhidos = {id(p): p for p in rank[:_RANKING]}
        for o in {f["orgao"] for f in fontes}:
            escolhidos |= {id(p): p for p in [p for p in rank if p["orgao"] == o][:40]}
        for p in escolhidos.values():
            p.update({k: round(p[k], 2) for k in ("excedente", *PARTES)})
        return {"gerado_em": datetime.now().isoformat(timespec="seconds"), "fontes": fontes, "serie": serie,
                "classes": [{"orgao": o, "classe": c, "inativo": i, **_fechar(a, a["meses"])} for (o, c, i), a in classes.items() if a["pessoas"] >= MINIMO_CLASSE * a["meses"]],
                "unidades": [{"orgao": o, "unidade": u, **_fechar(a, a["meses"])} for (o, u), a in por_orgao.items() if a["pessoas"] >= MINIMO_CLASSE * a["meses"]],
                "ranking": sorted(escolhidos.values(), key=lambda p: -p["excedente"]), "pessoas_acima": len(pessoas),
                "mediana_excedente": round(statistics.median(p["excedente"] for p in pessoas.values()), 2) if pessoas else None}
    finally:
        if pref is not None:
            pref.close()
        if fechar:
            con.close()


def gravar() -> dict:
    d = montar()
    from compliance_agent import bolsas_universidades
    bolsas_universidades.gravar()
    gravar_atomico(dir_dados() / "teto_orgaos.json", json.dumps(d, ensure_ascii=False))
    return {"ok": bool(d["serie"]), "orgaos": len([f for f in d["fontes"] if f["meses"]]), "pessoas_acima": d["pessoas_acima"]}


if __name__ == "__main__":
    print(json.dumps(gravar(), ensure_ascii=False))
