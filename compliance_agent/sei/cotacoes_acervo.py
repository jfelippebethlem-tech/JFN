# -*- coding: utf-8 -*-
"""
Cotações da pesquisa de preços lidas dos AUTOS → contexto do P2 (cotações combinadas / orçamento de fachada).

POR QUE EXISTE. O P2 (`detectores/p2_cotacoes_combinadas`) estava no REGISTRO, testado e sem caller que lhe desse
`cotacoes`: ninguém montava a lista — sétimo "construído, testado, nunca rodado" da casa. As cotações estão no
acervo do SEI (pesquisa de preços, propostas, mapas), e o contato de cada cotante está na base da Receita local.

COMO SE RECONHECE UM COTANTE — regras medidas no acervo em 31/10/2026 (6.086 processos):
  • documento de pesquisa de preço/proposta/cotação com UM SÓ CNPJ privado = a cotação daquele fornecedor. CNPJ
    citado de passagem não é cotante: a versão que juntava todos os CNPJs do documento achou 13 "pares ligados" e o
    maior era uma página de site com as duas empresas do Grupo Orzil — uma fonte, não duas cotações;
  • pessoa jurídica de direito público (natureza 1xxx) fica fora; filiais do mesmo CNPJ básico contam uma vez;
  • ENDEREÇO só com a SALA: QUATTUOR, JESBAN e CONSTRUIR "dividiam" a Av. Pastor Martin Luther King 126 — salas
    1213, 1301 e 1316 do mesmo complexo. Mesmo prédio não é vínculo ([[ninho-mesma-sala-nao-predio]]);
  • e-mail de contabilidade vira CONTADOR (o P2 o gradua fraco, exculpatória regional), e o telefone desse cadastro
    também — é o do escritório, não o da empresa.
Resultado: 115 processos com 2+ cotantes de documento próprio; 2 com vínculo forte (GRANÁ 298 × GUARAILHA,
mesmo telefone, cotando na SEPM e na SECC).

CADERNO E MAPA (26/12/2026). Documento com VÁRIAS cotações era descartado inteiro, e o cadastro local é quase só do RJ:
o caderno da ginástica (SEI-300001/001837/2025), com três pares de empresas paulistas no mesmo imóvel, e o mapa do vôlei
(SEI-300001/002020/2026), com duas filiais do mesmo CNPJ como cotações distintas, davam zero. Agora:
  • no documento com vários CNPJs, cotante = CNPJ com VALOR próprio antes do CNPJ da empresa seguinte;
  • o contato vem do TIMBRE (as linhas logo abaixo do CNPJ) e, na falta dele, do cadastro; o do cadastro
    segue em `cadastro`, e o P2 compara os dois (Visual × Criarte: a carta traz outro endereço);
  • mesmo número de rua só liga com sala/casa de um algarismo (imóvel pequeno) ou com a sala igual: torre não é vínculo;
  • telefone ou e-mail de mais de TETO_USO_CONTATO empresas (Receita) é de contabilidade ou coworking → `contador`; o que
    aparece no timbre de 4 ou mais empresas do documento é do órgão ou do proponente → descartado;
  • relatório de banco ou painel de preços e página de pregão não são cotação deste processo: fora;
  • mapa em COLUNAS (rótulo «Contato:»/«Fone:» repetido) não diz de quem é o telefone: contato do timbre descartado;
  • «Contratante:», «Cliente:» ou «Tomador: … CNPJ» (ART, TRT, ficha da proponente) é CLIENTE de quem
    cota, e (21) 2222-2222 é campo de preenchimento;
  • CNPJ de balanço publicado (a controladora, anexada à habilitação) não é cotante; «Faturamento: … CNPJ» repetido na mesma
    proposta é UM fornecedor com dois CNPJs; abaixo de uma linha de assinatura começa a carta SEGUINTE;
  • preço de sistema oficial, contrato similar, site ou nota fiscal não é cotação de proponente; companhia aberta (varejo
    de prateleira: Magazine Luiza × KaBuM) fica fora do cruzamento de sócios;
  • sócio ou dirigente vem de `socios_receita` e `socios_reverso` (compliance.db): documento mascarado E nome iguais;
  • filial só entra quando está na linha VIZINHA à outra no mapa: vira `filial_ao_lado_de`, nunca segunda empresa.

COTANTE FORA DE ATIVIDADE (31/12/2026). Ambulâncias do SAMU (SEI-080002/007349/2026): uma das três cotantes estava inapta na
Receita havia dois meses. Medido em 8.601 peças: 56 com data posterior à baixa ou à inaptidão, antes dos filtros. Ver `_fora_de_atividade`.
LIMITE: exige CNPJ e data na MESMA peça. No próprio SAMU não acende: a carta não traz o CNPJ, e o mapa não traz a data.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

from compliance_agent.cpf_cnpj import cnpj_valido
from compliance_agent.detectores.p2_cotacoes_combinadas import _norm_end
from compliance_agent.osint.cocontato_certame import TETO_USO_CONTATO

log = logging.getLogger(__name__)

_RECEITA = Path(os.environ.get("JFN_RECEITA_DB") or Path(__file__).resolve().parents[2] / "data" / "receita_estab.db")
_COMPLIANCE = Path(os.environ.get("JFN_COMPLIANCE_DB") or Path(__file__).resolve().parents[2] / "data" / "compliance.db")
_CNPJ = re.compile(r"\b(\d{2})\.?(\d{3})\.?(\d{3})/?(\d{4})-?(\d{2})\b")
_TITULO = re.compile(r"pesquisa de pre|cota[cç](?:[aã]o|[oõ]es)|or[cç]amento|mapa comparativo|planilha comparativa|proposta", re.I)
_MESES = {m: i for i, m in enumerate("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1)}
_DATA = re.compile(rf"\b(\d{{1,2}})(?:[ºo°]?\s+de\s+({'|'.join(_MESES)}),?\s+(?:de\s+)?|/(\d{{1,2}})/)(20\d\d)\b", re.I)
# data que não é a da cotação: norma citada, abertura da empresa, emissão de certidão
_DATA_ALHEIA = re.compile(r"\blei\b|decreto|portaria|resolu|instru[çc]|constitu|abertura|nascim|emiss|emitid|registro|cadastr", re.I)
_PRECO_PUBLICO = re.compile(r"sistemas? oficia|(?:contrata[çc][õo]es|contratos) similares|dom[íi]nio amplo|s[íi]tios eletr|inertes|"
                            r"notas fiscais|(?:banco|painel) de pre[çc]o|apostilamento", re.I)
_TIPOS = ("pesquisa_precos", "planilha_preco", "proposta")
_EMAIL_CONTADOR = re.compile(r"contab|contador|contax|escritorio|assessoria", re.I)

_VALOR = re.compile(r"R\$\s*\d[\d.]*,\d\d")
_LINHA_MAPA = re.compile(_CNPJ.pattern + r"[\s|;]{1,12}R\$\s*(\d[\d.]*,\d\d)")
_LOGR = re.compile(r"\b(?:R|RUA|AV|AVENIDA|AL|ALAMEDA|TRAV|TRAVESSA|P[CÇ]A|PRA[CÇ]A|ROD|RODOVIA|ESTR|ESTRADA|LARGO)\b\.?\s+"
                   r"([^\n,;:]{4,60}?)\s*,?\s*(?:N[º°o]?\.?\s*)?\b(\d{1,5})\b([^\n]{0,60})", re.I)
_SALA = re.compile(r"\b(?:SALA|SL|SAL|CASA|CS|APTO|AP|LOJA|LJ|CONJ|CJ|GRUPO)\b\.?\s*(?:N[º°]\s*)?0*(\d{1,5})\b", re.I)
_TEL = re.compile(r"(?<![\d./-])\(?0?(\d{2})\)?[ .-]{0,2}(9?\d{4})[ .-]{0,2}(\d{4})(?![\d./-])")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CLIENTE = re.compile(r"\b(?:contratante|cliente|tomador)\s*:(?:(?!\d{3}/?\d{4}-?\d{2}).){0,150}?CNPJ\s*:?\s*$", re.I | re.S)
_BANCO = re.compile(r"\bUASG\b|\*VENCEDOR\*|proposta desclassificada|(?:banco|painel) de pre[cç]os|comprasnet", re.I)
_BALANCO = re.compile(r"relat[óo]rio da (?:diretoria|administra)|demonstra[çc][õo]es (?:financeiras|cont[áa]beis)|balan[çc]o patrimonial", re.I)
_FATURA = re.compile(r"\bfaturamento\s*:[^\n]{0,90}$", re.I)                           # «Faturamento: Fulana Ltda - CNPJ:»
_ASSINATURA = re.compile(r"_{8,}")
_ROTULO = re.compile(r"\b(contato|fone)\s*:", re.I)                                    # repetido = mapa em colunas
_TEL_FALSO = re.compile(r"\d\d9?(\d)\1{7}")                                         # (21) 2222-2222
_LINHAS_DO_TIMBRE = 8                       # abaixo do CNPJ: endereço, CEP, e-mail e telefone; depois vem a proposta


def _timbre(trecho: str) -> dict:
    """Contato impresso logo abaixo do CNPJ. `rua` = (logradouro normalizado, número); `sala` = '' quando não há."""
    topo = "\n".join(trecho.splitlines()[:_LINHAS_DO_TIMBRE])
    rotulos = [r.lower() for r in _ROTULO.findall(topo)]
    if len(rotulos) > len(set(rotulos)):
        topo = ""
    tel, mail, end = _TEL.search(topo), _EMAIL.search(topo), _LOGR.search(topo)
    sala = _SALA.search(end[3]) if end else None
    return {"telefone": "".join(tel.groups()) if tel else "", "email": mail[0].lower() if mail else "",
            "rua": (_norm_end(end[1]), end[2].lstrip("0")) if end else None, "sala": sala[1] if sala else ""}


def _cotantes_do_caderno(texto: str) -> list[tuple[str, dict]]:
    """[(cnpj, timbre)] dos CNPJs com valor próprio antes do CNPJ de outra empresa, na ordem do documento."""
    oc = [("".join(m.groups()), m.end()) for m in _CNPJ.finditer(texto) if cnpj_valido("".join(m.groups()))
          and not _CLIENTE.search(texto, max(0, m.start() - 160), m.start())
          and not _BALANCO.search(texto, m.end(), m.end() + 60)]
    fatura = sorted({"".join(m.groups()) for m in _CNPJ.finditer(texto)
                     if _FATURA.search(texto, max(0, m.start() - 120), m.start())})
    oc = [(c, fim) for c, fim in oc if c not in fatura[1:]]
    saida: dict[str, dict] = {}
    for n, (c, fim) in enumerate(oc):
        prox = next((f for d, f in oc[n + 1:] if d[:8] != c[:8]), len(texto))
        if not _VALOR.search(texto, fim, prox):
            continue
        assinou = _ASSINATURA.search(texto, max(0, fim - 180), fim)
        t, velho = _timbre("" if assinou else texto[fim:prox]), saida.get(c)
        saida[c] = {k: (velho or {}).get(k) or t[k] for k in t}
    return list(saida.items())


def _linhas_do_mapa(texto: str) -> list[tuple[str, float]]:
    """[(cnpj, valor)] das linhas (empresa, CNPJ, valor) do mapa comparativo, na ordem em que aparecem."""
    return [("".join(m.groups()[:5]), float(m[6].replace(".", "").replace(",", ".")))
            for m in _LINHA_MAPA.finditer(texto) if cnpj_valido("".join(m.groups()[:5]))]


def _uso(con: sqlite3.Connection, coluna: str, valor: str) -> int:
    """Quantas empresas (CNPJ básico) da Receita usam o contato — para em TETO_USO_CONTATO + 1."""
    return len(con.execute(f"SELECT DISTINCT cnpj_basico FROM estabelecimentos WHERE {coluna} = ? LIMIT ?",
                           (valor, TETO_USO_CONTATO + 1)).fetchall())


def _enderecos_do_timbre(cotantes: dict[str, dict], timbres: dict[str, dict]) -> None:
    """Endereço do timbre em `contato`, só quando a sala permite afirmar o mesmo lugar (ver cabeçalho)."""
    pequeno = {t["rua"] for t in timbres.values() if t["rua"] and len(t["sala"]) == 1}
    for c, t in timbres.items():
        if c in cotantes and t["rua"] and (t["sala"] or t["rua"] in pequeno):
            rua = " ".join(t["rua"])
            cotantes[c]["contato"]["endereco"] = f"{rua} | {t['sala']}" if len(t["sala"]) > 1 else rua


def _cadastro(con: sqlite3.Connection, cnpj: str) -> dict | None:
    r = con.execute("SELECT e.telefone1, e.correio_eletronico, e.endereco_norm, TRIM(COALESCE(e.complemento, '')), "
                    "m.natureza_cod, m.razao_social FROM estabelecimentos e LEFT JOIN empresas m "
                    "ON m.cnpj_basico = e.cnpj_basico WHERE e.cnpj = ?", (cnpj,)).fetchone()
    if not r:
        return None
    tel, email, end, compl, nat, razao = r
    tel = "" if _TEL_FALSO.fullmatch(tel or "") else tel
    contador = email if email and _EMAIL_CONTADOR.search(email) else ""
    return {"publico": str(nat or "").startswith("1"), "razao": razao or "",
            # cadastro feito pelo CONTADOR (e-mail dele): o telefone também é do escritório — FORTALEZA AMBIENTAL ×
            # ÁGUAS DE PÁDUA "dividiam" o telefone da cmmcontabilidade. Vira contador (fraco), não telefone comum.
            "contato": {"telefone": "" if contador else (tel or ""), "email": "" if contador else (email or ""),
                        # sem sala não se afirma "mesmo lugar": prédio comercial tem centenas de CNPJs
                        "endereco": f"{end} | {compl}" if end and compl else "",
                        "contador": contador}}


def _primeira_data(texto: str) -> str:
    """A MENOR data da peça (AAAAMMDD), fora as de norma, abertura e certidão. "" = peça sem data."""
    datas = []
    for m in _DATA.finditer(texto):
        mes = _MESES[m[2].lower()] if m[2] else int(m[3])
        frase = re.split(r"[.;\n]\s", texto[max(0, m.start() - 40):m.start()])[-1]      # «Lei …/1993. Rio, 07 de julho»
        if 1 <= mes <= 12 and 1 <= int(m[1]) <= 31 and not _DATA_ALHEIA.search(frase):
            datas.append(f"{m[4]}{mes:02d}{int(m[1]):02d}")
    return min(datas, default="")


def _sucessora(con: sqlite3.Connection, cnpj: str, endereco: str, cnae: str, dia: str) -> str:
    """CNPJ de outra raiz, mesmo ramo, rua, número e CEP, aberto a até 120 dias da baixa: a Ebikon virou Ltda. e o papel ficou velho."""
    m = re.fullmatch(r"(\D+?)0*(\d+) (.*?)(\d{8})", endereco or "")
    if not m:
        return ""
    baixa = datetime.strptime(dia, "%Y%m%d")
    for outro, end, inicio in con.execute(
            "SELECT cnpj, endereco_norm, data_inicio_atividade FROM estabelecimentos WHERE endereco_norm >= ? AND endereco_norm < ? "
            "AND cnae_principal = ? AND cnpj_basico <> ? AND situacao_cadastral = 'ATIVA'", (m[1], m[1] + "~", cnae, cnpj[:8])):
        n = re.fullmatch(r"(\D+?)0*(\d+) (.*?)(\d{8})", end or "")
        if (n and (n[1], n[2], n[4]) == (m[1], m[2], m[4]) and re.fullmatch(r"\d{8}", inicio or "")
                and abs((datetime.strptime(inicio, "%Y%m%d") - baixa).days) <= 120):
            return outro
    return ""


def _fora_de_atividade(con: sqlite3.Connection, cnpj: str, texto: str) -> dict | None:
    """A cotação é POSTERIOR à baixa ou à inaptidão? → {situacao, desde, cotou_em, sucessora}. None = não, ou não dá para afirmar.

    Vale a menor data da peça. Situação com a MESMA data da abertura não conta: a Receita a lança para trás («inexistência de
    fato» da Blauberg, 20/02/2019), e não se sabe o que constava no dia da cotação."""
    r = con.execute("SELECT situacao_cadastral, data_situacao, data_inicio_atividade, endereco_norm, cnae_principal "
                    "FROM estabelecimentos WHERE cnpj = ?", (cnpj,)).fetchone()
    if not r or r[0] not in ("BAIXADA", "INAPTA") or not re.fullmatch(r"\d{8}", r[1] or "") or r[1] == r[2]:
        return None
    dia = _primeira_data(texto)
    if not dia or dia <= r[1]:
        return None
    return {"situacao": r[0], "desde": r[1], "cotou_em": dia, "sucessora": _sucessora(con, cnpj, r[3], r[4], r[1])}


def _socios(cotantes: list[dict], base: Path) -> None:
    """Põe em cada cotante `socios` = {documento mascarado|nome: entrada na sociedade, '' quando a base não traz}."""
    if not base.exists():
        return
    con = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
    try:
        for c in cotantes:
            raiz = (c["cnpj"][:8],)
            c["socios"] = {f"{d}|{n}": "" for d, n in con.execute(
                "SELECT doc_socio, nome_norm FROM socios_reverso WHERE cnpj_basico = ?", raiz) if d and n}
            c["socios"].update({f"{d}|{n}": e or "" for d, n, e in con.execute(
                "SELECT doc_socio, nome_norm, MIN(data_entrada) FROM socios_receita WHERE cnpj_basico = ? "
                "GROUP BY doc_socio, nome_norm", raiz) if d and n})
    except sqlite3.OperationalError as e:
        log.warning("quadro de sócios indisponível em %s: %s", base, e)
    finally:
        con.close()


def montar_cotacoes(docs: list[dict], receita: Path | None = None, socios: Path | None = None) -> list[dict]:
    """`docs` = [{ref, tipo, texto}] → [{cnpj, razao, contato, contador, evidencia}] dos cotantes (um por empresa).

    Filial em linha vizinha do mapa entra à parte, com `filial_ao_lado_de`."""
    alvo = [d for d in docs or [] if d.get("tipo") in _TIPOS or _TITULO.search(str(d.get("ref") or ""))]
    alvo = [d for d in alvo if not _PRECO_PUBLICO.search(str(d.get("ref") or ""))]
    if not alvo:
        return []
    caminho = receita or _RECEITA
    if not caminho.exists():
        return []
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        cache: dict[str, dict | None] = {}
        cotantes: dict[str, dict] = {}
        timbres: dict[str, dict] = {}
        linhas: dict[str, list[tuple[str, int, float]]] = {}

        rotulados = Counter("".join(m.groups()) for d in alvo for m in _CNPJ.finditer(d.get("texto") or "")
                            if _CLIENTE.search(d["texto"], max(0, m.start() - 160), m.start()))
        clientes = {c for c, n in rotulados.items() if n > 1}        # a proponente aparece sem rótulo em outra carta

        def cadastro(c: str) -> dict | None:
            if c not in cache:
                cache[c] = _cadastro(con, c)
            return cache[c]

        def incluir(c: str, ref: str, texto: str) -> None:
            info = cadastro(c) or {"razao": "", "contato": {"telefone": "", "email": "", "endereco": "", "contador": ""}}
            cotantes[c] = {"cnpj": c, "razao": info["razao"], "contato": dict(info["contato"]),
                           "cadastro": dict(info["contato"]), "contador": info["contato"]["contador"], "evidencia": ref,
                           "fora_de_atividade": _fora_de_atividade(con, c, texto)}

        for d in alvo:
            texto, ref = d.get("texto") or "", str(d.get("ref") or "")
            achados = {"".join(g) for g in _CNPJ.findall(texto)}
            privados = [c for c in sorted(achados) if cnpj_valido(c) and (cadastro(c) or {}).get("publico") is False]
            raizes = {c[:8] for c in achados if cnpj_valido(c) and not (cadastro(c) or {}).get("publico")}
            if len(raizes) > 1 and _BANCO.search(texto):
                continue                             # preço homologado em outro órgão: ninguém ali cotou neste processo
            if len(raizes) > 1:
                do_doc = [(c, t) for c, t in _cotantes_do_caderno(texto)
                          if c not in clientes and not (cadastro(c) or {}).get("publico")]
                comum = {v for k in ("telefone", "email") for v in {t[k] for _, t in do_doc} if v
                         and len({c[:8] for c, t in do_doc if t[k] == v}) >= 4}
                for c, t in do_doc:
                    if c[:8] in {k[:8] for k in cotantes} and c not in cotantes:
                        continue
                    if c not in cotantes:
                        incluir(c, ref, texto)
                    timbres[c] = {k: "" if v in comum else v for k, v in t.items()}
                    for k in ("telefone", "email"):
                        cotantes[c]["contato"][k] = timbres[c][k] or cotantes[c]["contato"][k]
                    cotantes[c]["de_caderno"] = True
                for n, (c, v) in enumerate(_linhas_do_mapa(texto)):
                    linhas.setdefault(c, []).append((ref, n, v))
            elif len(privados) == 1 and privados[0][:8] not in {k[:8] for k in cotantes}:
                incluir(privados[0], ref, texto)        # citação de passagem ou matriz com vários: não é cotação de um
        _enderecos_do_timbre(cotantes, timbres)
        for c in cotantes.values():
            for k, coluna in (("telefone", "telefone1"), ("email", "correio_eletronico")):
                for fonte in (c["contato"], c["cadastro"]):
                    v = fonte[k]
                    if v and _uso(con, coluna, v) > TETO_USO_CONTATO:
                        fonte[k], c["contador"] = "", c["contador"] or v
            c["linhas_mapa"] = linhas.get(c["cnpj"], [])
        # pela RAIZ: a filial de outro estado não está em `estabelecimentos` (Magazine Luiza /1088-36, 300002/000786/2023)
        _socios([c for c in cotantes.values() if not con.execute(
            "SELECT 1 FROM empresas WHERE cnpj_basico = ? AND natureza_cod = '2046'", (c["cnpj"][:8],)).fetchone()],
            socios or _COMPLIANCE)
        saida, vistas = list(cotantes.values()), sorted((r, n, v, c) for c, ls in linhas.items() for r, n, v in ls)
        for (r1, n1, v1, a), (r2, n2, v2, b) in zip(vistas, vistas[1:]):
            if (r1 == r2 and a != b and a[:8] == b[:8] and n2 - n1 == 1 and max(v1, v2) <= 2 * min(v1, v2)
                    and not any({a, b} == {f["cnpj"], f["filial_ao_lado_de"]} for f in saida if "filial_ao_lado_de" in f)):
                saida.append({"cnpj": b, "razao": (cadastro(b) or {}).get("razao", ""), "contato": {}, "contador": "",
                              "evidencia": r1, "filial_ao_lado_de": a})
        return saida
    finally:
        con.close()
