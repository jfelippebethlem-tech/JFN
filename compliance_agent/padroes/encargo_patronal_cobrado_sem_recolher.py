# -*- coding: utf-8 -*-
"""Contratada cobra do Estado o INSS patronal de 20% e só mostra recolhimento da parte descontada do empregado.

ORIGEM (releitura de 1º/01/2027): SEGOV × associação de Niterói, SEI-420001/004990/2025: a planilha de preço traz INSS de 20% (R$ 431,20 por auxiliar, doc 116679409); a
guia de 08/2025 (116679419) tem só o código 1082 (segurado), 1099 e IRRF; a entidade se declara imune à cota patronal (116679428). Mesmo desenho em duas empresas pagas
por TAC na Fundação Saúde: SEI-080002/003706/2026 (124989192 × 124997157) e SEI-080002/015010/2026 (133622343 × 133373904).

Radiologia do HEAL, SEI-080002/015423/2024: 28 técnicos a R$ 1.382,87 de encargos cada e o supervisor a R$ 2.242,85 (78876062), R$ 40.963,21 por mês; a DCTFWeb
(78879628) diz «Simples com tributação previdenciária substituída», patronal e outras entidades R$ 0,00.

SINAL: no mesmo processo, composição de custo da própria contratada com INSS a 20% e guia federal dela com o código 1082 e sem a cota patronal (1138, 1646) nem terceiros.
  forte = a composição também cobra terceiros (salário-educação, SESC, SENAC, SEBRAE, INCRA), que não se abatem da retenção de 11% da nota; medio = só os 20%.
  `valor_mes` = encargos de cada quadro da planilha × quantidade do resumo (sem a quantidade, um posto: piso), antes do lucro e dos tributos por cima. Recibo da
  DCTFWeb com segurados e patronal e terceiros zerados vale como guia, e é a prova mais direta.
FORA (por código): empresa que em QUALQUER processo do acervo (no mesmo ano, se o recibo zerado diz Simples) mostra a cota patronal em guia ou no recibo da DCTFWeb (o IDESI só junta a guia do segurado, mas o recibo
99287900 declara R$ 1.510.085,96 de patronal: SEI-080002/007288/2025); pesquisa de preços e planilha de outra empresa.
INOCENTES NÃO EXCLUÍDAS: outra guia que não foi juntada; crédito da retenção de 11% que zera a patronal; desoneração da folha (contribuição sobre a receita, em guia à parte).
Simples ou imunidade explicam não recolher, mas não explicam COBRAR: o custo que não existe sai do preço. O achado prova o que os autos mostram, não sonegação.
Norma: Lei 8.212/1991 arts. 22 e 31; Lei Complementar 187/2021 (imunidade); Lei Complementar 123/2006 art. 13; Lei 14.133/2021 art. 11, III (sobrepreço); Lei 4.320/1964 art. 63.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "encargo_patronal_cobrado_sem_recolher"
_TIT = re.compile(r"guia|darf|inss|gps|dctf|previd|encargo|planilha|proposta|custo|forma[çc][ãa]o de pre|faturamento", re.I)
_TIT_PLANILHA = re.compile(r"planilha|proposta|custo|forma[çc][ãa]o de pre|faturamento", re.I)
_TIT_PESQUISA = re.compile(r"pesquisa|cota[çc]|similar|estimativ|mapa", re.I)
_CNPJ = re.compile(r"\b(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})\b")
_COD_PATRONAL = r"1138|1646|1141|1170|1176|1181|1184|1191|1196|1200|1205|1209|1213|1218|1221"      # patronal, RAT e terceiros
_PATRONAL = re.compile(r"(?<![\d.,])(?:" + _COD_PATRONAL + r")[ -]+[A-ZÀ-Ú]|CP PATRONAL(?! ?-? ?RETEN)|CP TERCEIROS", re.I)
_RECIBO = re.compile(r"Previdenci[áa]ria Segurados R\$ (" + C.MOEDA + r").{0,40}?Previdenci[áa]ria Patronal R\$ (" + C.MOEDA + r")(?:.{0,40}?Outras Entidades e Fundos R\$ (" + C.MOEDA + "))?", re.I)      # DCTFWeb: débito apurado
_SEGURADO = re.compile(r"(?<![\d.,])1082[ -]+[A-ZÀ-Ú][^\d]{5,80}(" + C.MOEDA + ")")
_PA = re.compile(r"(?:PA|Per[ií]odo (?:de )?apura[çc][ãa]o(?: D[ée]bito)?):? ?(\d{2}/20\d{2})", re.I)
_INSS = re.compile(r"(?:\bINSS\b|Seguro Social)[^%]{0,40}?(?:20(?:[.,]0+)? ?% ?(?:R\$ ?)?(" + C.MOEDA + r")|(" + C.MOEDA + r") 20(?:[.,]0+)? ?%)", re.I)
_TERCEIROS = re.compile(r"Sal[áa]rio[ -]Educa[çc][ãa]o[^%]{0,20}?2[.,]50? ?%|SEBRAE[^%]{0,20}?0[.,]60? ?%", re.I)

_SUBSTITUIDA = re.compile(r"Simples com tributa[çc][ãa]o previdenci[áa]ria substitu[íi]da", re.I)
_V = r"[\s|]*(?:\d{1,2}(?:[.,]\d{1,4})? ?%)?[\s|]*R?\$? ?(" + C.MOEDA + r")(?![\d%])"
_ENCARGOS = {"INSS": r"INSS(?: patronal| empresa)?", "SAT": r"(?:SAT|RAT|GIIL[- /]?RAT)", "salário-educação": r"Sal[áa]rio[ -]Educa[çc][ãa]o", "SESC": r"SES[CI](?: (?:ou|/|-) SES[CI])?",
             "SENAC": r"SENA[CI](?: (?:ou|/|-) SENA[CI])?", "SEBRAE": "SEBRAE", "INCRA": "INCRA"}
_RX_ENCARGOS = {n: re.compile(rf"\b{x}\b" + _V, re.I) for n, x in _ENCARGOS.items()}
_QUADRO = re.compile(r"\bINSS\b(?: patronal| empresa)?[\s|]*20(?:[.,]0+)? ?%", re.I)
_POSTO = re.compile(r"Valor Total por Empregado[\s|]*(?:R\$)? ?(" + C.MOEDA + ")", re.I)


def postos(texto: str) -> list[dict]:
    """[{preco, quantidade, encargos}], um por quadro de encargos da planilha (INSS a 20% e ao menos uma contribuição a terceiros, em reais)."""
    t = _plano(texto)
    ini, out = [m.start() for m in _QUADRO.finditer(t)], {}
    for a, b in zip(ini, [*ini[1:], len(t)]):
        itens = {n: C.num(m[1]) for n, rx in _RX_ENCARGOS.items() if (m := rx.search(t[a:min(b, a + 900)]))}
        if len(itens) < 2 or "INSS" not in itens or not set(itens) - {"INSS", "SAT"}:
            continue
        p = _POSTO.search(t[a:b])
        q = re.search(r"(?<![\d.,])(\d{1,3}) R\$ ?" + re.escape(p[1]) + r"(?!\d)", t) if p else None
        out[p and p[1], tuple(itens.values())] = {"preco": C.num(p[1]) if p else None, "quantidade": int(q[1]) if q else None, "encargos": round(sum(itens.values()), 2)}
    return list(out.values())          # quadro repetido na mesma planilha conta uma vez


def _plano(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "")


def _e_planilha(titulo: str) -> bool:
    return bool(_TIT_PLANILHA.search(titulo)) and not _TIT_PESQUISA.search(titulo)


def guia(texto: str) -> dict | None:
    """{cnpj, pa, segurado, patronal, pis_folha} de guia federal ou recibo da DCTFWeb; None se não é uma coisa nem outra."""
    t = _plano(texto)
    if not re.search(r"Arrecada[çc][ãa]o de Receitas Federais|DCTFWeb", t, re.I) or not (c := _CNPJ.search(t)):
        return None
    s, pa, patronal, zerado = _SEGURADO.search(t), _PA.search(t), bool(_PATRONAL.search(t)), False
    segurado = C.num(s[1]) if s else None
    if r := _RECIBO.search(t):
        patronal = patronal or C.num(r[2]) >= max(C.num(r[1]) / 2, 0.01)       # a cota de 20% passa do que se desconta do empregado (7,5% a 14%)
        zerado = C.num(r[1]) > 0 and C.num(r[2]) == 0 and bool(r[3]) and C.num(r[3]) == 0
        segurado = segurado or C.num(r[1]) or None
    if not segurado and not patronal:
        return None
    return {"cnpj": re.sub(r"\D", "", c[1]), "pa": pa[1] if pa else None, "segurado": segurado, "patronal": patronal, "zerado": zerado, "simples": bool(_SUBSTITUIDA.search(t)),
            "pis_folha": bool(re.search(r"PIS\W+FOLHA", t, re.I))}


def planilha(texto: str) -> dict | None:
    """{cnpjs, inss, terceiros} da composição de custo que cobra INSS a 20%; `inss` = o do primeiro posto."""
    t = _plano(texto)
    m = _INSS.search(t)
    if not m:
        return None
    return {"cnpjs": {re.sub(r"\D", "", c) for c in _CNPJ.findall(t)}, "inss": C.num(m[1] or m[2]), "terceiros": bool(_TERCEIROS.search(t)), "postos": postos(t)}


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    gs, ps = [], []
    for d in sel:
        t = C.ler(pasta, man, d, teto=400000) or ""
        if g := guia(t):
            gs.append({**g, "doc": C.numero_doc(d)})
        elif _e_planilha(str(d.get("titulo") or "")) and (p := planilha(t)):
            ps.append({**p, "doc": C.numero_doc(d)})
    return ([{"processo": C.processo(pasta.name), "guias": gs, "planilhas": ps}] if gs else []), {"processos_com_guia": int(bool(gs)), "processos_com_guia_e_planilha": int(bool(gs and ps))}


def montar(brutos: list[dict], credores: dict[str, set[str]]) -> list[dict]:
    """Achados por processo. `credores` = CNPJ das OB pagas de cada processo, para a planilha que não traz CNPJ."""
    recolhe = {g["cnpj"][:8] for b in brutos for g in b["guias"] if g["patronal"]}
    # guia sem mês legível: vale para o ano do processo e o anterior
    no_ano = {(g["cnpj"][:8], a) for b in brutos for g in b["guias"] if g["patronal"]
              for a in ([g["pa"][-4:]] if g["pa"] else [b["processo"][-4:], str(int(b["processo"][-4:]) - 1)])}
    out = []
    for b in brutos:
        for cnpj in sorted({g["cnpj"] for g in b["guias"]}):
            gs = [g for g in b["guias"] if g["cnpj"] == cnpj]
            if cnpj[:8] in recolhe:          # a opção pelo Simples vale por ano: o recibo zerado de 2024 não se explica pela patronal declarada em 2026 (HEAL)
                gs = [g for g in gs if g["zerado"] and g["simples"] and g["pa"] and (cnpj[:8], g["pa"][-4:]) not in no_ano]
            if not gs:
                continue
            ps = [p for p in b["planilhas"] if cnpj in p["cnpjs"] or (not p["cnpjs"] and cnpj in credores.get(b["processo"], ()))]
            if not ps:
                continue
            p, g = max(ps, key=lambda p: (p["terceiros"], len(p["postos"]))), max(gs, key=lambda g: (g["zerado"], g["simples"]))
            mostra = (f"recibo da DCTFWeb{' de ' + g['pa'] if g['pa'] else ''} com patronal e outras entidades R$ 0,00 e R$ {C.fmt(g['segurado'])} de segurados" if g["zerado"] else
                      f"guia{' de ' + g['pa'] if g['pa'] else ''} só com a parte do empregado (código 1082, R$ {C.fmt(g['segurado'])})")
            out.append({
                "processo": b["processo"], "cnpj": cnpj, "grau": "forte" if p["terceiros"] else "medio", "competencia": g["pa"],
                "valor_mes": round(sum(x["encargos"] * (x["quantidade"] or 1) for x in p["postos"]), 2) or None,
                "postos": sum(x["quantidade"] or 1 for x in p["postos"]) or None, "quantidade_conhecida": bool(p["postos"]) and all(x["quantidade"] for x in p["postos"]), "fato": f"{b['processo']}|{cnpj}",
                "prova": (f"{p['doc']}: a composição de custo cobra INSS de 20% (R$ {C.fmt(p['inss'])} no primeiro posto)" + (" e contribuição a terceiros" if p["terceiros"] else "")
                          + f"; {g['doc']}: {mostra}" + (", no Simples com previdência substituída" if g["simples"] else "")
                          + (" e PIS sobre a folha, próprio de entidade sem fins lucrativos" if g["pis_folha"] else "") + ("; em outro ano ela declara a cota patronal: o indício vale só para o ano do recibo" if cnpj[:8] in recolhe else "; nenhuma guia dela no acervo traz a cota patronal")),
                "porque": ("o Estado paga no preço um encargo que os autos não mostram recolhido. Inocentes não excluídas: outra guia não juntada, crédito da retenção de 11%, desoneração da "
                           "folha. Pedir a DCTFWeb do mês e, se houver imunidade ou Simples, tirar o encargo do preço e devolver"),
                "fonte": "composição de custo × guia federal da contratada (data/sei_arquivo)"})
    return out


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos if b["planilhas"]]) if brutos else {}
    finally:
        con.close()
    achados = montar(brutos, {p: {re.sub(r"\D", "", str(o["credor"] or "")) for o in os} for p, os in obs.items()})
    cob = collections.Counter(cob)
    cob["empresas_com_patronal_no_acervo"] = len({g["cnpj"][:8] for b in brutos for g in b["guias"] if g["patronal"]})
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo")
