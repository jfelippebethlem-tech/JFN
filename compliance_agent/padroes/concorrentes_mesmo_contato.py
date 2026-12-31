# -*- coding: utf-8 -*-
"""Duas empresas que cotam ou disputam no mesmo processo atendem pelo mesmo e-mail ou telefone, ou uma declara no papel timbrado da outra.

ORIGEM (31/12/2026, pergunta do dono: «tem como saber se vieram do mesmo computador?»): UERJ, SEI-260007/015998/2025. O arquivo da proposta da Biofios
(139550461) foi gravado com o usuário da concorrente RJD. No texto a prova é melhor: a «declaração de elaboração independente de proposta» da Biofios
(127036487) está no papel timbrado da RJD e dá o e-mail da RJD para as intimações. As duas foram contratadas no mesmo pregão.
Também lidos: Priom e Super DR (SEI-270058/001822/2020, que a regra deixa passar: ver nao_coberto na ficha), RAD e Radcare (SEI-270064/000156/2022), Estapar e Cinelândia como dois «fornecedores» da mesma
pesquisa (SEI-310006/001702/2023), Servioeste do Rio e Servioeste Soluções no mesmo edital (SEI-080002/000199/2024).

SINAL, dentro de proposta, cotação, orçamento, habilitação ou declaração:
  · bloco de identificação = CNPJ da empresa e contato a até 350 letras, sem outra empresa nem «cliente», «para» ou «contratante» no meio;
  · o mesmo contato no bloco de duas raízes de CNPJ no mesmo processo; ou
  · timbre: o bloco da empresa B seguido, a até 900 letras, de declaração própria de licitante («elaboração independente», menor, idoneidade) feita por A.
Os dois blocos têm de estar em arquivos diferentes: na mesma peça, vizinhos se confundem.
  forte = timbre, ou contato que no acervo só essas duas usam; medio = contato de 3 a 5 empresas (contador ou despachante) ou mesmo nome de grupo.
FORA (por código): contato do órgão, de cartório, tribunal, conselho, Fazenda ou contador; empresa que nunca aparece sem a outra (filial com CNPJ próprio, contador
que assina o balanço); e-mails de vários fornecedores impressos num PDF só; contato de mais de 5 empresas; matriz e filial; integrantes de consórcio; cliente citado na cotação; lista de banco de
preços (blocos vizinhos se misturam, SEI-470001/000440/2023); fabricante citado na proposta (Marck e Medix, SEI-260006/048558/2025); atestado que B dá a A, que é o uso normal do timbre de B.
INOCENTES NÃO EXCLUÍDAS: mesmo contador ou representante comercial; grupo econômico declarado, que pode existir mas não vale por dois preços independentes.
IRMÃS: `osint/cocontato_certame` (contato do cadastro da Receita × participantes do PNCP), `propostas_gemeas` (texto e preços), `cotacoes_diferenca_fixa`.
Norma: Lei 14.133/2021 arts. 14, §1º, e 23; Lei 12.529/2011 art. 36, §3º, I, d; Código Penal art. 337-F.
"""
from __future__ import annotations

import re

from compliance_agent.padroes import _pagamento_comum as C

ID = "concorrentes_mesmo_contato"
PERTO = 350
TIMBRE = 900
MAX_EMPRESAS = 5
_TIT = re.compile(r"propost|cota[cç][aã]o|or[cç]amento|habilita|declara[cç]|documentos? (?:da|de|do) (?:empresa|licitante|fornecedor)", re.I)
_TIT_FORA = re.compile(r"despacho|minuta|modelo|\bmapa\b|banco de pre|pncp|or[cç]ament[aá]ri|programa[cç]|ordenador|dota[cç]|termo de refer|"
                       r"or[cç]amento estim|cadastrad|classifica", re.I)
_ARQUIVO = re.compile(r"^=== .{1,200} ===$", re.M)          # a casa junta os arquivos de um ZIP com esta linha
_EMAIL = re.compile(r"[\w.+-]{2,40}\s?@\s?[\w-]{2,40}(?:\.[a-z]{2,6}){1,3}", re.I)
_FONE = re.compile(r"\(\s?0?(\d{2})\s?\)\s*(9?\s?\d{4})[\s.–-]{0,3}(\d{4})(?!\d)")
_CNPJ = re.compile(r"(\d{2})[.\s]{0,2}(\d{3})[.\s]{0,2}(\d{3})\s?/\s?(\d{4})\s?-\s?(\d{2})(?!\d)")
_ORGAO = re.compile(r"\.gov|\.jus|\.leg|\.mil\b|uerj|uenf|\.edu\.br|crea-|cbmerj|pmerj|seirj")
_EMPRESA = re.compile(r"\b(?:LTDA|EIRELI|EPP|S[./]A\b|S\.A\.?)", re.I)
_TERCEIRO = re.compile(r"cliente|destinat[aá]ri|contratante|\bpara\s*:|\bA/C\b|aos cuidados|sacado|tomador|signat[aá]rio|visualizou|"
                       r"solicitante|atestad?o?\b|s[oó]cio 1?00|gmail\s-|mail\.google|webmail", re.I)
# telefone ou e-mail de quem emitiu o papel, e não da empresa: cartório, tribunal, conselho, Fazenda, contador, assinatura de e-mail do órgão
_DE_OUTRO = re.compile(r"cart[oó]rio|tabeli|of[ií]cio de notas|tribunal|poder judici|conselho (?:federal|regional)|\bCRC\b|certid[aã]o|\bsefaz\b|"
                       r"secretaria (?:de|da) (?:estado|fazenda)|receita federal|prefeitura|cont[aá]bi?l|contabilidade|\.gov\.br|\.edu\.br", re.I)
_PUBLICO_TXT = re.compile(r"funda[cç][aã]o|secretaria|bombeiro|munic[ií]pio|prefeitura|estado do rio|universidade", re.I)
_PROPRIA = re.compile(r"elabora[cç][aã]o independente|menor(?:es)? de (?:dezoito|18)|fatos? (?:superveniente|impeditiv)|inidone|idoneidade|"
                      r"reserva de cargos|cumpre plenamente|trabalho (?:degradante|for[cç]ado)", re.I)
_CONSORCIO = re.compile(r"cons[oó]rcio", re.I)
_LISTA = re.compile(r"fabricante n[aã]o informado|modelo n[aã]o informado|banco de pre[cç]os|painel de pre[cç]os", re.I)
_COMPRADOR = {"10834118", "28176998", "42498600"}       # Fundação Saúde, Bombeiros e Estado: compradores citados na proposta
_PUBLICA = {"2011", "2038", "2151"}       # empresa pública, economia mista e consórcio
_GENERICA = {"COMERCIO", "SERVICOS", "SERVICO", "DISTRIBUIDORA", "CONSTRUTORA", "EMPRESA", "INDUSTRIA", "CENTRO", "GRUPO", "BRASIL", "NOVA", "RIO", "DENTAL"}
_NATUREZA: dict[str, tuple[str, str]] = {}


def _dv(c: str) -> bool:
    def d(b):
        p = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(b):]
        r = sum(int(x) * y for x, y in zip(b, p)) % 11
        return 0 if r < 2 else 11 - r
    return len(set(c)) > 1 and int(c[12]) == d(c[:12]) and int(c[13]) == d(c[:13])


def _comercial(raiz: str, volta: str) -> bool:
    """Empresa privada: pela natureza na Receita; sem cadastro local, pelo tipo societário escrito ao lado do CNPJ."""
    if raiz in _COMPRADOR:
        return False
    if raiz in _NATUREZA:
        nat = _NATUREZA[raiz][1]
        return nat.startswith("2") and nat not in _PUBLICA
    return bool(_EMPRESA.search(volta)) and not _PUBLICO_TXT.search(volta)


def cnpjs(t: str) -> list[tuple[int, int, str]]:
    """[(início, fim, raiz)] das empresas privadas; o CNPJ de órgão ou associação fica com raiz vazia, porque também separa blocos."""
    out = []
    for m in _CNPJ.finditer(t):
        c = "".join(m.groups())
        if _dv(c):
            out.append((m.start(), m.end(), c[:8] if _comercial(c[:8], t[max(0, m.start() - 160):m.end() + 100]) else ""))
    return out


def contatos(t: str) -> list[tuple[int, int, str]]:
    out = [(m.start(), m.end(), re.sub(r"\s", "", m[0]).lower().strip(".-")) for m in _EMAIL.finditer(t)]
    out += [(m.start(), m.end(), re.sub(r"\D", "", m[1] + m[2] + m[3])) for m in _FONE.finditer(t)]
    return sorted(x for x in out if not _ORGAO.search(x[2]) and len(set(x[2])) > 3)


def blocos(t: str) -> list[tuple[str, str, int]]:
    """[(contato, raiz, posição)]: o contato no bloco de identificação da empresa."""
    cs, out = cnpjs(t), []
    for ini, fim, contato in contatos(t):
        if _DE_OUTRO.search(t[max(0, ini - 160):fim + 100]):
            continue
        perto = []
        for a, b, raiz in cs:
            dist = ini - b if b <= ini else a - fim
            if 0 <= dist <= PERTO:
                perto.append((dist, a, b, raiz))
        if not perto:
            continue
        _dist, a, b, raiz = min(perto)
        meio = t[b:ini] if b <= ini else t[fim:a]
        volta = t[max(0, min(a, ini) - 60):min(a, ini)] + " | " + t[max(b, fim):max(b, fim) + 60]
        if raiz and not _TERCEIRO.search(meio) and not _TERCEIRO.search(volta) and not _EMPRESA.search(meio):
            out.append((contato, raiz, ini))
    return out


def timbres(t: str) -> list[tuple[str, str, str, int]]:
    """[(contato, raiz do timbre, raiz de quem declara, posição)]: declaração própria de A logo abaixo do bloco de B."""
    cs, out = cnpjs(t), []
    for contato, b, pos in blocos(t):
        prox = next(((i, r) for i, _f, r in cs if i > pos and r != b), None)
        if not prox or not prox[1] or prox[0] - pos > TIMBRE:
            continue
        meio = t[pos:prox[0]]
        if _PROPRIA.search(meio) and re.search(r"\bempresa\b|inscrit[ao]|licitante", meio, re.I) and not re.search(r"atest|forneceu|prestou", meio, re.I):
            out.append((contato, b, prox[1], pos))
    return out


def mascara(contato: str) -> str:
    """O contato pode levar nome de pessoa: sai o domínio, ou o fim do telefone; o resto está no documento citado."""
    if "@" in contato:
        nome, dominio = contato.split("@", 1)
        return f"{nome[:2]}…@{dominio}"
    return f"({contato[:2]}) …{contato[-4:]}"


def mesmo_grupo(a: str, b: str) -> bool:
    def marca(n):
        return next((p for p in re.findall(r"[A-Z0-9]{3,}", C.norm(n).upper()) if p not in _GENERICA), "")
    x, y = marca(a), marca(b)
    return bool(x and y) and (x.startswith(y) or y.startswith(x))


def _do_processo(pasta, man, sel):
    usos: dict[tuple[str, str], tuple] = {}
    citam: dict[str, set] = {}
    selos, consorcio, cob = [], set(), {}
    for d in sel:
        titulo = str(d.get("titulo") or "")
        if _TIT_FORA.search(titulo):
            continue
        texto = C.ler(pasta, man, d, 600_000) or ""
        if len(_LISTA.findall(texto)) > 5:
            cob["lista_de_banco_de_precos"] = cob.get("lista_de_banco_de_precos", 0) + 1
            continue
        for n, parte in enumerate(_ARQUIVO.split(texto)):
            onde = (C.numero_doc(d), n)
            achou = blocos(parte)
            for _i, _f, raiz in cnpjs(parte):
                citam.setdefault(raiz, set()).add(onde)
            for contato, raiz, _pos in achou:
                usos.setdefault((contato, raiz), onde)
            if achou:
                selos += [(c, b, a, onde) for c, b, a, _p in timbres(parte)]
            if len(_CONSORCIO.findall(parte)) >= 2 or _CONSORCIO.search(titulo):
                consorcio |= {r for _i, _f, r in cnpjs(parte) if r}
    if not usos:
        return [], cob
    por: dict[str, dict[str, tuple]] = {}
    for (contato, raiz), v in usos.items():
        por.setdefault(contato, {})[raiz] = v
    donas = {r for _c, r in usos}
    pares = [(contato, a, b, v[a], v[b]) for contato, v in por.items() for i, a in enumerate(sorted(v))
             for b in sorted(v)[i + 1:] if v[a] != v[b] and citam[a] - citam[b] and citam[b] - citam[a]]
    fora = [p for p in pares if {p[1], p[2]} <= consorcio]
    if fora:
        cob["integrantes_de_consorcio"] = len(fora)
    return [{"processo": C.processo(pasta.name), "usos": list(usos), "pares": [p for p in pares if p not in fora],
             "timbres": [s for s in selos if s[2] in donas and not {s[1], s[2]} <= consorcio]}], cob


def achado(processo: str, a: str, b: str, provas: list[dict], casas: dict[str, set]) -> dict | None:
    """Um achado por par de empresas no processo, com a prova mais forte primeiro."""
    na, nb = (_NATUREZA.get(r, (f"CNPJ {r}", ""))[0] for r in (a, b))
    for p in provas:
        n = len(casas.get(p["contato"], ()))
        p["grau"] = "forte" if p["timbre"] or (n <= 2 and not mesmo_grupo(na, nb)) else "medio" if n <= MAX_EMPRESAS else ""
    provas = sorted((p for p in provas if p["grau"]), key=lambda p: (p["grau"] != "forte", not p["timbre"]))
    if not provas:
        return None
    p = provas[0]
    como = (f"{p['docs']}: declaração de {nb if p['timbre'] == b else na} no papel timbrado de {na if p['timbre'] == b else nb}" if p["timbre"] else
            f"{p['docs']}: {na} e {nb} se identificam com o mesmo contato ({'e-mail' if '@' in p['contato'] else 'telefone'} {mascara(p['contato'])})")
    return {"processo": processo, "grau": p["grau"], "cnpj_raiz": a, "empresa": na, "outra": nb, "outra_raiz": b, "fato": f"{a}|{b}",
            "prova": como,
            "porque": ("dois preços só são independentes se vêm de duas empresas independentes; o mesmo contato, ou o timbre de uma na declaração da outra, indica que a "
                       "mesma pessoa preparou os dois. Inocentes não excluídas: mesmo contador ou representante comercial; grupo econômico declarado. Pedir o "
                       "registro de acesso das propostas no sistema (IP e hora), a procuração de quem assinou e os quadros de sócios"),
            "fonte": "propostas, cotações e habilitações nos autos (SEI) × Receita"}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    global _NATUREZA
    con = C.con_ro()
    try:
        _NATUREZA = {r[0]: (r[1], r[2] or "") for r in con.execute("SELECT cnpj_basico, razao_social, natureza_cod FROM empresas_min")}
        brutos, cob, n = C.varrer_acervo(_TIT, _do_processo, so, limite)
    finally:
        con.close()
    casas: dict[str, set] = {}
    for b in brutos:
        for contato, raiz in b["usos"]:
            casas.setdefault(contato, set()).add(raiz)
    cob |= {"contatos": len(casas), "contato_de_mais_de_5_empresas": sum(1 for v in casas.values() if len(v) > MAX_EMPRESAS)}
    achados = []
    for x in brutos:
        por: dict[tuple[str, str], list[dict]] = {}
        for contato, a, b, oa, ob in x["pares"]:
            por.setdefault((a, b), []).append({"contato": contato, "timbre": "", "docs": " e ".join(dict.fromkeys((oa[0], ob[0])))})
        for contato, b, a, onde in x["timbres"]:
            par = tuple(sorted((a, b)))
            por.setdefault(par, []).append({"contato": contato, "timbre": a, "docs": onde[0]})
        achados += [z for (a, b), provas in por.items() if (z := achado(x["processo"], a, b, provas, casas))]
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × empresas_min")
