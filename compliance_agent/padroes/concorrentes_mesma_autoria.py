# -*- coding: utf-8 -*-
"""A mesma pessoa assina, ou o mesmo usuário de computador fez, a proposta de duas empresas que cotam ou disputam no mesmo processo.

ORIGEM (31/12/2026, pergunta do dono: «passou no computador ou autor de outra empresa que tenha documento do mesmo autor?»). UERJ, SEI-260007/015998/2025:
o arquivo da proposta da Biofios (139550461) foi gravado pelo usuário que grava as da concorrente RJD (139551623).

SINAL, em proposta, cotação, orçamento, habilitação ou declaração:
  · dona da peça = a empresa privada que domina os CNPJ dela, sem contar o que vem depois de fabricante, detentor de registro, cliente ou atestado;
  · elo no texto = CPF do representante, ou certificado digital, com a dona como empresa mais próxima;
  · elo no arquivo = autor, quem salvou, pasta do usuário ou impressora de rede, em código (`forense/origem_arquivos`), que o E4 grava e a réplica põe no manifesto;
  · o mesmo elo em peças de duas empresas, e as duas com proposta, cotação ou habilitação própria no mesmo processo. O elo do arquivo pode vir de outro processo.
  forte = elo no mesmo processo; medio = elo do arquivo visto em outro processo, nome de usuário de uma palavra só, ou empresas com a mesma marca no nome.
FORA (por código): peça de uma que cita a outra (fabricante, distribuidora, sócia pessoa jurídica, atestado); contador, testemunha, cartório, servidor e
responsável técnico; pessoa ou usuário com mais de 3 empresas no acervo; credenciamento, onde ninguém disputa; consórcio; caderno com propostas de várias empresas;
assinatura achada no texto do mesmo pacote para as duas (o OCR mistura folhas vizinhas).
INOCENTES NÃO EXCLUÍDAS: mesmo procurador ou despachante; grupo econômico declarado, que pode existir mas não vale por dois preços independentes.
Nome de pessoa NUNCA sai: só o código. IRMÃS: `concorrentes_mesmo_contato` (e-mail, telefone, timbre), `cotantes_ligados`, `propostas_gemeas`.
Norma: Lei 14.133/2021 arts. 14, §1º, e 23; Lei 12.529/2011 art. 36, §3º, I, d; Código Penal art. 337-F.
"""
from __future__ import annotations

import collections
import json
import re
import unicodedata

from compliance_agent.forense.origem_arquivos import codigo
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes import concorrentes_mesmo_contato as K

ID = "concorrentes_mesma_autoria"
MAX_EMPRESAS = 3
MAX_CITADAS = 6
SEMENTE = C.RAIZ / "data" / "padroes" / "_origem_arquivos.json"      # originais lidos à parte em 31/12/2026: {processo: {nº: origem}}
_TIT_FORA = re.compile(K._TIT_FORA.pattern + r"|pesquisa|solicita|pedido|estudo t|nota fiscal|contrato social|\bedital\b|medi[cç][aã]o|recibo|atestad|an[aá]lise|parecer|relat[oó]rio", re.I)
_DISPUTA = re.compile(r"propost|cota[cç]|or[cç]amento|habilita", re.I)          # carta ou declaração solta não põe a empresa na disputa
_DO_ORGAO = re.compile(r"\s*(?:governo do estado|secretaria de estado|minist[eé]rio)", re.I)
_CPF = re.compile(r"(?<!\d)(\d{3})\.?(\d{3})\.?(\d{3})\s?-\s?(\d{2})(?!\d)")
_CERT = re.compile(r"[A-ZÀ-Ú][A-ZÀ-Ú&.\-' \n]{7,70}?\s*:\s*((?:\d[\s\n]?){11})(?!\d)")
_ICP = re.compile(r"assinad[oa]\s+(?:de\s+forma\s+)?digital|digitally signed|assinado digitalmente", re.I)
_REPRESENTA = re.compile(r"representante|s[oó]ci[oa]|administrador|diretor|procurador|propriet|titular|respons[aá]vel legal|gerente", re.I)
_OUTRO_PAPEL = re.compile(r"contador|contab|\bCRC\b|testemunh|tabeli|escrevente|servidor|matr[ií]cula|pregoeir|respons[aá]vel t[eé]cnic|farmac[eê]utic|"
                          r"\bCRF\b|\bCREA\b|\bCRM\b|\bOAB\b|cart[oó]rio|junta comercial|secret[aá]ri|contratante|cliente", re.I)
_DE_TERCEIRO = re.compile(r"fabrica|detentor|notifica[cç]|registro|importador|marca|cliente|atest|contratante|tomador|\bpara\b|destinat|benefici|sacado|"
                          r"valida[cç]", re.I)
_CREDENCIA = re.compile(r"credenciamento", re.I)
_ONDE = {"cpf": "CPF do representante, no texto da peça", "autor": "campo «autor» gravado no arquivo", "salvou": "campo «salvo por» gravado no arquivo",
         "pasta": "pasta do usuário gravada no arquivo", "impressora": "impressora de rede gravada no arquivo"}


def _dv_cpf(c: str) -> bool:
    return len(set(c)) > 1 and all(sum(int(c[i]) * (n + 1 - i) for i in range(n)) * 10 % 11 % 10 == int(c[n]) for n in (9, 10))


def dona(t: str) -> tuple[str, list]:
    """(raiz da empresa dona da peça ou "", CNPJ privados com posição)."""
    cs = [(a, b, r) for a, b, r in K.cnpjs(t) if r]
    n = collections.Counter(r for a, _b, r in cs if not _DE_TERCEIRO.search(t[max(0, a - 110):a])).most_common(2)
    if not n or len({r for *_, r in cs}) > MAX_CITADAS or (len(n) > 1 and n[0][1] < 2 * n[1][1]):
        return "", cs
    return n[0][0], cs


def _marca(raiz: str) -> str:
    """As duas primeiras palavras da razão social: a peça que as traz fala da empresa, mesmo sem o CNPJ dela."""
    return " ".join(re.findall(r"[a-z0-9]+", C.norm(K._NATUREZA.get(raiz, ("", ""))[0]).lower())[:2])


def assinantes(t: str, empresa: str, cs: list) -> set[str]:
    """Códigos de quem assina pela dona: o CPF do representante, ou o do certificado digital, com a dona como empresa mais próxima."""
    marcas = [(m.start(), m.end(), "".join(m.groups())) for m in _CPF.finditer(t) if _REPRESENTA.search(t[max(0, m.start() - 200):m.end() + 120])]
    for m in _ICP.finditer(t):
        a = max(0, m.start() - 160)
        marcas += [(a + z.start(), a + z.end(), re.sub(r"\D", "", z[1])) for z in _CERT.finditer(t[a:m.end() + 160])]
    out = set()
    for ini, fim, cpf in marcas:
        if not _dv_cpf(cpf) or _OUTRO_PAPEL.search(t[max(0, ini - 200):fim + 120]):
            continue
        perto = min(((ini - b if b <= ini else a - fim, r) for a, b, r in cs), default=(0, ""))
        if perto[1] == empresa:
            out.add(codigo(cpf))
    return out


def _nome(s: str) -> str:
    s = unicodedata.normalize("NFC", s.rsplit("/", 1)[-1]).lower()
    return re.sub(r"[^a-z0-9]", "", s.encode("ascii", "ignore").decode())


def _partes(t: str) -> list[tuple[str, str]]:
    """[(nome do arquivo dentro do ZIP, texto)]; documento comum tem uma parte sem nome."""
    ms = list(K._ARQUIVO.finditer(t))
    fins = [m.start() for m in ms[1:]] + [len(t)]
    return [("", t[:ms[0].start()] if ms else t)] + [(_nome(m[0].strip("= ")), t[m.end():f]) for m, f in zip(ms, fins)]


def _semente() -> dict:
    try:
        return json.loads(SEMENTE.read_text(encoding="utf-8"))
    except OSError:
        return {}


_SEMENTE: dict | None = None


def _do_processo(pasta, man, sel):
    global _SEMENTE
    if _SEMENTE is None:
        _SEMENTE = _semente()
    processo, cob, pecas = C.processo(pasta.name), collections.Counter(), []
    if any(_CREDENCIA.search(str(d.get("titulo") or "")) for d in C.docs(man)):
        return [], {"credenciamento": 1}
    lidos, consorcio, textos = _SEMENTE.get(processo) or {}, [], []

    def origem_de(d):
        return [o for o in d.get("origem") or () if o[2]] or lidos.get((re.findall(r"\d+", C.numero_doc(d)) or [""])[-1]) or []
    # autor que também aparece em peça do órgão é o do modelo do edital, preenchido por várias empresas
    modelo = {cod for d in C.docs(man) if _TIT_FORA.search(str(d.get("titulo") or "")) for _p, _t, cod, *_ in origem_de(d)}
    for d in sel:
        titulo = str(d.get("titulo") or "")
        if _TIT_FORA.search(titulo):
            continue
        num = C.numero_doc(d)
        origem = origem_de(d)
        cob["peças"] += 1
        cob["peças_com_origem_do_arquivo"] += bool(origem)
        partes = _partes(C.ler(pasta, man, d, 600_000) or "")
        for n, (nome, t) in enumerate(partes):
            empresa, cs = dona(t)
            if len(K._CONSORCIO.findall(t)) >= 2:
                consorcio.append(sorted({r for *_, r in cs}))
            if not empresa or _DO_ORGAO.match(t):
                continue
            elos = {("cpf", c, 9) for c in assinantes(t, empresa, cs)}
            elos |= {(tipo, cod, pal) for peca, tipo, cod, pal, *_ in origem if (_nome(peca) == nome if peca else len(partes) == 1)}
            pecas.append({"doc": num, "disputa": bool(_DISPUTA.search(titulo)), "parte": n, "empresa": empresa, "cita": sorted({r for *_, r in cs}), "elos": sorted(elos)})
            textos.append(" ".join(re.findall(r"[a-z0-9]+", C.norm(t).lower())))
    donas = {p["empresa"]: _marca(p["empresa"]) for p in pecas}
    for p, t in zip(pecas, textos):
        p["cita"] = sorted({*p["cita"], *(e for e, m in donas.items() if " " in m and f" {m} " in f" {t} ")})
    if not pecas:
        return [], cob
    return [{"processo": processo, "pecas": pecas, "consorcio": consorcio, "modelo": sorted(modelo)}], cob


def _pares(brutos: list[dict]) -> tuple[dict, collections.Counter]:
    """{(processo, a, b): [prova]}: o elo comum, com as duas empresas donas de peça no processo."""
    usos: dict[tuple, dict] = {}
    modelo = {c for b in brutos for c in b["modelo"]}
    pal, juntas, cob = {}, collections.defaultdict(list), collections.Counter()
    for b in brutos:
        em = sorted({p["empresa"] for p in b["pecas"] if p["disputa"]})
        for i, x in enumerate(em):
            for y in em[i + 1:]:
                juntas[(x, y)].append(b)
        for p in b["pecas"]:
            for tipo, cod, n in p["elos"]:
                if cod in modelo:
                    cob["autor_do_modelo_do_orgao"] += 1
                    continue
                k = ("texto" if tipo == "cpf" else "arquivo", cod)
                pal[k] = n
                usos.setdefault(k, {}).setdefault(p["empresa"], []).append((b["processo"], p["doc"], p["parte"], tipo, p["cita"]))
    out = collections.defaultdict(list)
    for k, em in usos.items():
        if len(em) < 2:
            continue
        if len(em) > MAX_EMPRESAS:
            cob["elo_de_mais_de_3_empresas"] += 1
            continue
        es = sorted(em)
        for i, x in enumerate(es):
            for y in es[i + 1:]:
                ux, uy = [u for u in em[x] if y not in u[4]], [u for u in em[y] if x not in u[4]]
                if k[0] == "texto":          # pacote lido por OCR mistura folhas de propostas vizinhas (SEI-070002/000408/2023, 74437885)
                    dx, dy = {u[:2] for u in em[x]}, {u[:2] for u in em[y]}
                    ux, uy = [u for u in ux if u[:2] not in dy], [u for u in uy if u[:2] not in dx]
                if not ux or not uy:
                    cob["peça_de_uma_cita_a_outra_ou_no_mesmo_pacote"] += 1
                    continue
                if not juntas[(x, y)]:
                    cob["elo_sem_disputa_no_acervo"] += 1
                    continue
                for b in juntas[(x, y)]:
                    if any({x, y} <= set(c) for c in b["consorcio"]):
                        cob["integrantes_de_consorcio"] += 1
                        continue
                    aqui = [[u for u in us if u[0] == b["processo"]] for us in (ux, uy)]
                    if all(aqui):
                        out[(b["processo"], x, y)].append({"k": k, "a": aqui[0][0], "b": aqui[1][0], "mesmo": True, "palavras": pal[k]})
                    elif k[0] == "arquivo":
                        out[(b["processo"], x, y)].append({"k": k, "a": (aqui[0] or ux)[0], "b": (aqui[1] or uy)[0], "mesmo": False,
                                                           "palavras": pal[k]})
    # nome de usuário de uma palavra, visto em outro processo, só vale se as duas já têm um elo dentro do mesmo processo
    provadas = {k[1:] for k, v in out.items() if any(p["mesmo"] for p in v)}
    fracos = [k for k, v in out.items() if k[1:] not in provadas and all(p["palavras"] < 2 for p in v)]
    cob["nome_de_uma_palavra_so_em_outro_processo"] = len(fracos)
    return {k: v for k, v in out.items() if k not in fracos}, cob


def achado(processo: str, a: str, b: str, provas: list[dict]) -> dict:
    na, nb = (K._NATUREZA.get(r, (f"CNPJ {r}", ""))[0] for r in (a, b))
    grupo = a in K._NATUREZA and b in K._NATUREZA and K.mesmo_grupo(na, nb)
    p = min(provas, key=lambda x: (not x["mesmo"], x["palavras"] < 2, x["k"]))
    forte = p["mesmo"] and p["palavras"] >= 2 and not grupo
    lado = [f"{n} em {u[1]}" + ("" if u[0] == processo else f" do {u[0]}") + f" ({_ONDE[u[3]]})" for n, u in ((na, p["a"]), (nb, p["b"]))]
    quem = "a mesma pessoa assina por" if p["k"][0] == "texto" else "o mesmo usuário de computador fez a peça de"
    return {"processo": processo, "grau": "forte" if forte else "medio", "cnpj_raiz": a, "empresa": na, "outra": nb, "outra_raiz": b, "fato": f"{a}|{b}",
            "prova": f"{quem} duas empresas, código #{p['k'][1][:6]}: {lado[0]}; {lado[1]}",
            "porque": ("dois preços só são independentes se vêm de duas empresas independentes; a mesma pessoa nas duas propostas indica que uma conhecia o preço da "
                       "outra. Inocentes não excluídas: mesmo procurador ou despachante; grupo econômico declarado. Pedir o registro de acesso das propostas no "
                       "sistema (IP e hora), as procurações e os quadros de sócios"),
            "fonte": "propostas, cotações e habilitações nos autos (SEI) × dados gravados no arquivo original × Receita"}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    con = C.con_ro()
    try:
        K._NATUREZA = {r[0]: (r[1], r[2] or "") for r in con.execute("SELECT cnpj_basico, razao_social, natureza_cod FROM empresas_min")}
        brutos, cob, n = C.varrer_acervo(K._TIT, _do_processo, so, limite)
    finally:
        con.close()
    pares, corte = _pares(brutos)
    cob |= corte
    achados = [achado(p, a, b, provas) for (p, a, b), provas in sorted(pares.items())]
    C.completar_com_ob(achados)
    return C.resultado(ID, n, cob, achados, "data/sei_arquivo × empresas_min")
