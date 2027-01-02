# -*- coding: utf-8 -*-
"""Entidade sem fins lucrativos paga, com o dinheiro da parceria, empresa de que o próprio dirigente é sócio.

ORIGEM: ponto 07-A do mapa da perícia (02/01/2027). Federação de esportes eletrônicos do Rio, SEI-300001/000079/2026: o diretor de projetos, pela relação nominal
de dirigentes (127941367), é sócio-administrador da empresa que recebeu R$ 1.516.462,00 na relação de pagamentos (135597740).

SINAL: nos papéis de pagamento ou de cotação da parceria aparece o CNPJ de uma empresa, e um sócio dela (QSA da Receita) é dirigente da entidade paga pelo Estado.
  forte = a empresa está em papel de pagamento; medio = só em cotação (o preço «de mercado» veio de dentro de casa).
ELO: nome completo igual E os seis dígitos visíveis do CPF iguais, no QSA da entidade ou na relação de dirigentes dos autos. Nome igual sozinho não acende.
FORA (por código): empresa que também é entidade sem fins lucrativos ou órgão público; sócio que entrou depois do último pagamento do Estado; e a empresa citada em
relatório, atestado ou doação, sem pagamento nem preço (NATA, 280001/000254/2024: kits doados; Metrópoles, 150002/001816/2025: divulgação).
INOCENTES NÃO EXCLUÍDAS: o plano de trabalho aprovado já dizia quem executaria; preço de mercado com cotação real; o dirigente já tinha saído. O QSA é o de hoje.
LIMITE: parente do dirigente e sócio oculto não aparecem; prestação de contas guardada em outro processo também não. Na saída, só o cargo: nunca o nome.
Norma: Lei 13.019/2014, arts. 5º e 6º, VIII (impessoalidade; coibir vantagem indevida a quem decide); na OS de saúde, Lei RJ 6.043/2011, arts. 30, §3º, e 46.
MEDIÇÃO (02/01/2027), nas 364 pastas de parceria desta máquina: 156 com OB a entidade, 113 com papel de pagamento ou de cotação, 3 acesos em 2 processos. Os 3 foram
abertos no original e estão certos: a federação acima e o Instituto do Desporto e Juventude (300001/002302/2025), com duas empresas, de um diretor e do presidente.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes._comum import con_ro
from compliance_agent.padroes._mrosc_comum import tags_de_entidade, universo

ID = "osc_contrata_empresa_do_dirigente"
_TIT_PAGA = re.compile(r"rela[cç][aã]o[ _]de[ _]pag|comprovante|documentos?[ _]fisca|nota[ _]fiscal|\bnf|extrato|planilha|presta[cç][aã]o[ _]de[ _]contas|recibo|despesas", re.I)
_TIT_COTA = re.compile(r"or[cç]amento|cota[cç]|pesquisa[ _]de[ _]pre|mapa[ _]de[ _]pre|levantamento[ _]de[ _]pre", re.I)
_TIT_FORA = re.compile(r"relat[oó]rio|atestado|despacho|parecer|of[ií]cio|e-?mail|termo|minuta|regularidade|certid", re.I)
_TIT_DIRIGENTE = re.compile(r"dirigente|diretoria|regularidade|quadro[ _]diretivo", re.I)
_CNPJ = re.compile(r"(?<!\d)(\d{2}\.?\d{3}\.?\d{3}/\d{4}-?\d{2})(?!\d)")
_CPF = re.compile(r"(?<![\d.])(?:\d{3}|[*xX]{3})\.?(\d{3})\.?(\d{3})-?(?:\d{2}|[*xX]{2})(?!\d)")
_VALOR = re.compile(r"R\$\s*([\d.]+,\d{2})")
_CARGO = re.compile(r"\b(vice-?presidente|presidente|diretor\w*|tesoureir\w+|secretari[oa]|conselheir\w+|coordenador\w*)\b")
_SEM_FINS = ("3", "1")          # naturezas 3xxx (sem fins lucrativos) e 1xxx (administração pública)


def papel(titulo: str) -> str | None:
    """'pagamento' ou 'cotacao', pelo título do documento."""
    t = titulo or ""
    if re.search(r"rela[cç][aã]o[ _]de[ _]pag", t, re.I):
        return "pagamento"
    if _TIT_FORA.search(t):
        return None
    return "cotacao" if _TIT_COTA.search(t) else "pagamento" if _TIT_PAGA.search(t) else None


def empresas_do_papel(texto: str) -> dict[str, dict]:
    """{raiz do CNPJ: {trecho, valor}}: o valor é o primeiro R$ depois do CNPJ, antes do próximo CNPJ, somado nas linhas do documento."""
    t, out = re.sub(r"\s+", " ", texto or ""), {}
    ms = list(_CNPJ.finditer(t))
    for m, prox in zip(ms, [*ms[1:], None]):
        v = _VALOR.search(t, m.end(), min(m.end() + 200, prox.start() if prox else len(t)))
        e = out.setdefault(re.sub(r"\D", "", m[1])[:8], {"trecho": C.trecho(t, m.start(), v.end() if v else m.end(), 60), "valor": 0.0})
        e["valor"] = round(e["valor"] + (C.num(v[1]) if v else 0.0), 2)
    return out


def _miolo(doc_socio: str | None) -> str:
    """Os seis dígitos visíveis de «***NNNNNN**»."""
    d = re.sub(r"\D", "", doc_socio or "")
    return d if len(d) == 6 else ""


def cargo_no_documento(nome_norm: str, miolo: str, texto_norm: str) -> str | None:
    """Cargo escrito junto do nome completo E do CPF compatível na relação de dirigentes. Função pura."""
    nome = (nome_norm or "").lower()
    if len(nome.split()) < 2 or not miolo:
        return None
    for m in re.finditer(r"\b" + re.escape(nome) + r"\b", texto_norm):
        perto = texto_norm[max(0, m.start() - 250):m.end() + 300]
        if any(a + b == miolo for a, b in _CPF.findall(perto)) and (c := _CARGO.search(texto_norm, max(0, m.start() - 60), m.end() + 300)):
            return c[1]
    return None


def elo(socios_empresa: list[tuple], socios_entidade: list[tuple], relacoes: list[tuple[str, str]]) -> dict | None:
    """Sócio da empresa que dirige a entidade. Sócio = (nome_norm, doc_socio, qualificação, data_entrada); relação = (documento, texto normalizado). Função pura."""
    dirige = {(n, _miolo(d)): q for n, d, q, _ in socios_entidade if _miolo(d)}
    for nome, doc, quali, entrada in socios_empresa:
        if not (meio := _miolo(doc)):
            continue
        base = {"na_empresa": quali or "sócio", "desde": entrada or ""}
        if (nome, meio) in dirige:
            return {**base, "cargo": dirige[(nome, meio)] or "dirigente", "fonte": "QSA da entidade na Receita"}
        for nd, texto in relacoes:
            if cargo := cargo_no_documento(nome, meio, texto):
                return {**base, "cargo": cargo, "fonte": nd}
    return None


def _socios(con, raiz: str) -> list[tuple]:
    """`socios_receita` só tem quem recebe do Estado; a empresa paga pela entidade costuma estar apenas em `socios_reverso` (Brasil inteiro, sem data de entrada)."""
    return (con.execute("SELECT nome_norm, doc_socio, qualificacao_txt, data_entrada FROM socios_receita WHERE cnpj_basico=? AND ident='2'", (raiz,)).fetchall()
            or con.execute("SELECT nome_norm, doc_socio, 'sócio ou administrador', '' FROM socios_reverso WHERE cnpj_basico=? AND doc_socio LIKE '***%'", (raiz,)).fetchall())


def _empresa(con, raiz: str) -> tuple[str, str]:
    for tabela in ("empresas_min", "empresas_cadastro"):
        if r := con.execute(f"SELECT razao_social, natureza_cod FROM {tabela} WHERE cnpj_basico=?", (raiz,)).fetchone():
            return str(r[0] or ""), str(r[1] or "")
    return "", ""


def _ymd(s: str) -> str:
    d = C.data_br(s)
    return f"{d:%Y%m%d}" if d else ""


def _processo(pasta, man, sel):
    proc = C.processo(pasta.name)
    con = con_ro()
    try:
        obs = C.obs_pagas(con, [proc]).get(proc, [])
        entidades = {r for o in obs if len(r14 := re.sub(r"\D", "", str(o["credor"] or ""))) == 14 and _empresa(con, r := r14[:8])[1].startswith("3")}
        if not entidades:
            return [], {}
        papeis: dict[str, list[dict]] = {}
        relacoes = []
        for d in sel:
            titulo = str(d.get("titulo") or "")
            if _TIT_DIRIGENTE.search(titulo):
                relacoes.append((C.numero_doc(d), C.norm(C.ler(pasta, man, d))))
            if p := papel(titulo):
                for raiz, e in empresas_do_papel(C.ler(pasta, man, d)).items():
                    papeis.setdefault(raiz, []).append({**e, "papel": p, "doc": C.numero_doc(d)})
        da_entidade = [s for r in entidades for s in _socios(con, r)]
        ultima = max((_ymd(o["data_emissao"]) for o in obs), default="")
        achados = []
        for raiz in papeis.keys() - entidades:
            nome, natureza = _empresa(con, raiz)
            if not natureza or natureza.startswith(_SEM_FINS):
                continue
            socios = [s for s in _socios(con, raiz) if not (s[3] and ultima and s[3] > ultima)]
            if e := elo(socios, da_entidade, relacoes):
                achados.append(_achado(proc, raiz, nome, e, papeis[raiz]))
        return achados, {"parcerias_avaliadas": 1, "com_papel_de_pagamento_ou_cotacao": int(bool(papeis))}
    finally:
        con.close()


def _achado(proc: str, raiz: str, nome: str, e: dict, papeis: list[dict]) -> dict:
    papeis = sorted(papeis, key=lambda p: (p["papel"] != "pagamento", -p["valor"]))
    p, pago = papeis[0], papeis[0]["papel"] == "pagamento"
    desde = f", sócio desde {e['desde'][6:8]}/{e['desde'][4:6]}/{e['desde'][:4]}" if len(e["desde"]) == 8 else ""
    return {"processo": proc, "grau": "forte" if pago else "medio", "empresa": nome, "cnpj_raiz": raiz, "valor_a_empresa": p["valor"] or None, "fato": raiz,
            "prova": (f"{nome} (CNPJ {raiz[:2]}.{raiz[2:5]}.{raiz[5:]}) em {p['doc']}: «{C.mascarar_cpf(p['trecho'])}»"
                      + (f"; soma das linhas: R$ {C.fmt(p['valor'])}" if p["valor"] else "; valor não lido")
                      + f". {e['na_empresa']} da empresa{desde} é {e['cargo']} da entidade (nome completo e CPF mascarado conferem; {e['fonte']})"),
            "porque": ("a entidade " + ("pagou, com dinheiro da parceria, empresa" if pago else "usou como cotação o preço de empresa") + " do próprio dirigente: quem decide a compra ganha com ela. "
                       "Pedir as cotações, a nota e quem autorizou. Inocentes não excluídas: o plano aprovado já previa a empresa; preço de mercado; dirigente já fora do cargo. Não prova dano"),
            "fonte": "papéis da prestação de contas (SEI) × QSA da Receita × OB do SIAFE"}


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    if so is None:
        so = sorted({*universo(None, limite), *tags_de_entidade()})[: limite or None]
    achados, cob, _ = C.varrer_acervo(None, _processo, so=so)
    C.completar_com_ob(achados)
    cob["universo_definicao"] = "processos com OB paga a entidade sem fins lucrativos e papel de pagamento ou de cotação na pasta"
    return C.resultado(ID, cob.get("parcerias_avaliadas", 0), cob, achados, "data/sei_arquivo; compliance.db (socios_receita, empresas_min, ob_orcamentaria_siafe)")
