# -*- coding: utf-8 -*-
"""SESSÃO DO PREGÃO NO SIGA lida por código (24/12/2026, custo zero): quem ofertou quanto, quem caiu, quando e por quê.

Dono, 24/12: «as formas como as empresas sao desclassificadas nos certames e como a corrupcao ocorre pra determinada empresa
ganhar». A tela «Acompanhamento de Lances» e o chat vão impressos aos autos e nenhum programa as lia: a perícia por fatias via a
cláusula num trecho e a queda noutro, sem juntar. Aqui sai o QUADRO DO CERTAME; o juízo é de quem lê os autos.

    ler(texto)          → uma tela: pregão, lote, placar (proposta, lance), eliminados, mensagens com data e hora
                          (também o «Mapa comparativo de lances / propostas»: todos os participantes, sem dizer quem caiu)
    juntar(telas)       → {(pregão, lote): quadro}, somando as telas do mesmo processo
    sinais(quadro)      → fatos objetivos do quadro (nunca «fraude»)
    bloco(peças)        → as linhas que a perícia (E11) põe no contexto de TODAS as fatias: o certame inteiro + o que testar
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

_CNPJ = r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}"
_PREGAO = r"(?:PE|PD|PREG|CC|CE|DL)[^\n-]{0,6}?\s*\d{1,4}/\d{2,4}(?:\s*R\d{1,2}\b)?"
_RX_TELA = re.compile(r"Acompanhamento de Lances|(?:LICITANTES|FORNECEDORES) (?:DESCLASSIFICADOS|INABILITADOS)|Sistema\s*:\s*Proponente", re.I)
_RX_PREGAO = re.compile(rf"Acompanhamento de Lances\s*-\s*({_PREGAO})\s*-\s*([^\n(]{{3,160}})")
# 25/12/2026: na dispensa a tela diz «FORNECEDORES INABILITADOS»; sem isso quem caiu contava como ativo
_RX_FORA = re.compile(r"(?:LICITANTES|FORNECEDORES) (?:DESCLASSIFICADOS|INABILITADOS)(?:\s*/\s*INABILITADOS)?")
_RX_UNIT = re.compile(r"Unit\.? Prop.{0,80}?Unit\.? Lance", re.S | re.I)      # item: unitário e total, na proposta e no lance
_RX_LOTE = re.compile(r"^\s*(?:Lote|Item)\s+(\d{1,3})\s*(?:-|\n)", re.M)
_RX_LOTE_FEITO = re.compile(r"para o (?:Lote|Item) (\d{1,3})", re.I)
_RX_LINHA = re.compile(rf"([A-ZÀ-Ü0-9][^()]{{2,170}}?)\s*\(({_CNPJ})\)\s*((?:R\$\s*[\d.]+,\d{{2,4}}\s*){{1,5}})")
_RX_MSG = re.compile(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s*-?\s*([^:\n]{3,90}?)\s*:\s*(.*?)"
                     r"(?=\n?\s*\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}|\n\s*(?:Enviar|Limpar|Legenda|Hist[óo]rico)\b|\Z)", re.S)
_RX_CAIU = re.compile(rf"Proponente\s+(.{{3,170}}?)\s*(?:\(({_CNPJ})\))?\s*(?:Desclassificado|Inabilitado)\s+para\s+o"
                      r"(?:\(s\))?\s+(?:Lote|Item)(?:\(?s\)?)?\s*(\d{1,3})(?:.{0,6}Justificativa\s*:\s*(.*))?", re.S | re.I)
_RX_VENC = re.compile(r"Defini[çc][ãa]o dos Vencedores|Proponentes Habilitados", re.I)
_RX_VENC_ABAS = re.compile(r"^([^\n]*\d/\d{2}[^\n]*)\n\s*(?:Licita[çc][ãa]o|Dispensa de Licita[çc][ãa]o|LICIT & DISP) Lances", re.M)
_RX_VENC_BLOCO = re.compile(r"^\s*(?:Lote|Item)\s+(\d{1,3})\s*(?:-|\n)(.*?)(?=^\s*(?:Lote|Item)\s+\d{1,3}\s*(?:-|\n)|\Z)", re.M | re.S)
_RX_VENC_LINHA = re.compile(r"^\s*\d{1,3}\s*-\s*([^\n]{3,150}(?:\n(?!\s*(?:R\$|\d{1,3}\s*-))[^\n]{2,80}){0,2})\n\s*((?:R\$\s*[\d.]+,\d{2,4}\s*){1,2})", re.M)
# «Mapa comparativo» (25/12/2026: 178 no acervo, 3 lidos): por item, sem CNPJ e com a marca na última linha; por lote, com CNPJ
_RX_MAPA = re.compile(rf"MAPA COMPARATIVO DE LANCES\s*/\s*PROPOSTAS\s*-\s*({_PREGAO})\s+([^\n]{{3,160}})")
_RX_MAPA_BLOCO = re.compile(r"^\s*(?:Item\s*\n\s*C[óo]digo|Lote\s*\n\s*Vl\. Total)", re.M)
_RX_MAPA_QTD = re.compile(r"\s*[\d.,]+ ?[A-ZÀ-Ü][^\n]{0,40}$")
_RX_MAPA_VALORES = re.compile(r"\s*[\d.]+,\d{4}\s+([\d.]+,\d{2})(?![\d,])")
_RX_RODAPE = re.compile(r"^\s*(?:\d{2}/\d{2}/\d{4},? \d{2}:\d{2}.*|Sistema Integrado de Gest[^\n]*|https?://\S*|\d{1,3}/\d{1,3}|Retornar|Imprimir)\s*$\n?", re.M)
_RX_SO_NUMEROS = re.compile(r"[\s\d.,/-]+$")
_RX_MAPA_LOTE = re.compile(rf"([A-ZÀ-Ü0-9](?:[^()]|\([^()\d]{{1,60}}\)){{2,170}}?)\s*\(({_CNPJ})\)\s*(?:Ver Itens)?\s*R\$\s*([\d.]+,\d{{2}})")
_RX_DECLARADO = re.compile(r"Declarado Vencedor para o (?:Lote|Item) (\d{1,3})\s*:\s*(?:Proponente\s+)?(.{3,170}?)\.?$", re.I)
_RX_CONVOCA = re.compile(r"solicit|convoc|apresent|enviar|envio|prazo|encaminh", re.I)

# por que caiu, na ordem em que a frase decide (a 1ª que casa vence)
CALOU = "não respondeu ou não enviou"
# caiu sem motivo escrito DEPOIS de outra proposta ser classificada no mesmo lote: o pregoeiro encerra o julgamento e as que sobraram caem
# juntas, em segundos (PE 080002/008913/2024: 14 às 09h31min40s, 15 s depois da classificada). Ficou atrás, não foi eliminada do páreo
PRETERIDA = "já havia proposta classificada"
_RX_DECIDE = re.compile(r"desclassificad|inabilitad|reprovad|n[ãa]o (?:foi|foram|encaminh|apresent|envi|atend|cumpr)|(?:acima|superior) (?:do|ao)", re.I)
_RX_OUTRA = re.compile(rf"solicit|convoc|\bpeço\b|\blembr|participantes|\?|\bLTDA\b|\bEIRELI\b|{_CNPJ}", re.I)      # fala dirigida a outra, ou que nomeia alguém
_RX_CLASSIFICOU = re.compile(r"Proponente\s+.{3,190}?\s*Classificado para o (?:Lote|Item) (\d{1,3})", re.S)
MOTIVOS = (
    ("pediu para sair", r"solicit\w+ (?:formalmente )?(?:a |sua )*(?:pr[óo]pria )?desclassifica|formalmente solicitou|desist|declin|pe(?:di\w*|ço) (?:a |nossa |minha )?desclassifica"),
    ("garantia de proposta não anexada", r"n[ãa]o\s+(?:\w+\s+){0,3}?(?:anex|apresent|envi|junt)\w*\s+(?:\w+\s+){0,2}?garantias?\s+d[ea]s?\s+propostas?|"
                                         r"aus[êe]ncia\s+d[ea]\s+garantia\s+d[ea]\s+proposta"),
    (CALOU, r"n[ãa]o\s+(?:\w+\s+){0,4}?(?:apresent|envi|respond|manifest|encaminh|anex|inser|renov|confirmarem)|aus[êe]ncia de (?:resposta|manifesta|envio)|"
                                    r"aus[êe]ncia de respostas?|(?:confirm|manifest)\w+ (?:\w+ )?anu[êe]ncia|renova\w+ (?:d?[aeo]s? )?(?:suas? )?propostas?|"
                                    r"transcorr\w+ o prazo|dentro do prazo|deix\w+ de (?:apresent|envi|encaminh)|quedou-se inerte|amostras? n[ãa]o fo(?:i|ram) entregues?|n[ãa]o foram entregues|"
                                    r"n[ãa]o atendeu [àa] convoca"),
    ("preço dito inexequível", r"inexequ|irris[óo]ri|inviabilidade de (?:sua )?execu"),
    ("preço acima do estimado", r"acima do (?:valor )?(?:estimad|m[áa]xim|refer)|superior(?:es)? ao (?:valor )?(?:estimad|m[áa]xim|refer)"),
    ("amostra ou catálogo reprovado", r"amostra|cat[áa]logo|prova de conceito"),
    ("atestado ou capacidade técnica", r"atestad|capacidade t[ée]cnic|qualifica[çc][ãa]o t[ée]cnic|acervo"),
    ("balanço, índice ou patrimônio", r"balan[çc]o|[íi]ndice|patrim[ôo]nio|econ[ôo]mico|garantia de proposta|capital social"),
    ("planilha de custos", r"planilha|composi[çc][ãa]o de custo|encargo|sal[áa]rio|\bCCT\b|conven[çc][ãa]o coletiva"),
    ("especificação do produto", r"especifica[çc]|n[ãa]o atende (?:ao|[àa]|o determinado no) (?:edital|termo|descri)|marca|modelo"),
    ("certidão, declaração ou documento", r"certid|declara[çc]|documenta|habilita|cadastr|assinatur"),
    ("impedida ou punida", r"san[çc][ãa]o|impedid|suspens|inid[ôo]ne|rescis[ãa]o"),
    ("decisão em recurso", r"decis[ãa]o (?:da autoridade|(?:sobre|de|do|no|em) recurso)"),
    # a tela diz onde está o motivo, não qual é: quem quiser a razão abre o documento
    ("motivo em documento à parte", r"raz[õo]es[^.]{0,40}\bdocumento|parecer t[ée]cnico|(?:despacho|doc\.?)[^.]{0,30}\d{8,9}"),
)
_RX_MOTIVOS = tuple((n, re.compile(p, re.I)) for n, p in MOTIVOS)


def limpo(texto: str) -> str:
    t = re.sub(r"[\ue000-\uf8ff]", "", str(texto or "").replace("\xa0", " "))
    t = re.sub(r"(\d{4})-\s*\n\s*(\d{2}\))", r"\1-\2", t)          # CNPJ partido na quebra de linha
    t = re.sub(r"(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s*\n\s*(?=\w[^\n:]{2,60}:)", r"\1 - ", t)
    return re.sub(r"[ \t]+", " ", t)


def e_tela(texto: str) -> bool:
    return bool(_RX_TELA.search(texto or ""))


def _reais(s: str) -> list[float]:
    return [float(v.replace(".", "").replace(",", ".")) for v in re.findall(r"R\$\s*([\d.]+,\d{2,4})", s)]


def _nome(s: str) -> str:
    linhas = [x.strip() for x in s.strip().split("\n") if x.strip()]
    fim = max((i for i, x in enumerate(linhas) if re.match(r"(?:R\$|VL\.|Unit|Proponente|LICITANTES|Selecione|Aplicar|[\d,.]+%|-{4,})", x)), default=-1)
    return " ".join(linhas[fim + 1:])[-140:].strip(" -")


def _plano(s: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", s or "") if not unicodedata.combining(c)).upper().split())


def motivo(texto: str) -> str | None:
    return next((n for n, rx in _RX_MOTIVOS if rx.search(texto or "")), None)


def _placar(t: str) -> list[dict]:
    corte = _RX_FORA.search(t)
    ativos, fora = (t[:corte.start()], t[corte.end():]) if corte else (t, "")
    por_item, placar = bool(_RX_UNIT.search(t)), []
    for parte, caiu in ((ativos, False), (fora, True)):
        for m in _RX_LINHA.finditer(parte):
            v = _reais(m[3])
            if por_item:                        # [unitário, total, unitário do lance, total do lance]
                v = [v[1], v[3]] if len(v) >= 4 else v[1:2]
            if v:
                placar.append({"nome": _nome(m[1]), "cnpj": re.sub(r"\D", "", m[2]), "proposta": v[0],
                               "lance": v[1] if len(v) > 1 else v[0], "eliminado": caiu})
    return placar


_RX_SUFIXO = re.compile(r"\b(?:LTDA|EPP|ME|EIRELI|S/?A|MATRIZ|FILIAL)\b|[^A-Z0-9 ]")


def _chave(p: dict) -> str:
    """O mapa por item não traz CNPJ: ali a empresa é o nome, sem o tipo societário."""
    return p["cnpj"] or "nome:" + " ".join(_RX_SUFIXO.sub(" ", _plano(p["nome"])).split())


def _mesmo_nome(a: str, b: str) -> bool:
    """A marca em duas linhas gruda no começo do nome seguinte do mapa: vale também um nome terminar no outro."""
    a, b = sorted((_chave({"cnpj": "", "nome": x})[5:] for x in (a, b)), key=len)
    return a == b or (len(a) >= 10 and b.endswith(" " + a))


def _linhas_do_mapa(linhas: list[str]) -> list[tuple[str, str, str]]:
    """Por item: nome (1 a 4 linhas), quantidade, [meses], unitário e total do lance, o negociado e, por fim, a marca."""
    out, nome, i = [], [], 0
    while i < len(linhas):
        if nome and _RX_MAPA_QTD.match(linhas[i]):
            j = i + 1
            while j < len(linhas) and re.match(r"\s*(?:Meses|Temp|\d+ Meses)", linhas[j]):
                j += 1
            if m := _RX_MAPA_VALORES.match("\n".join(linhas[j:j + 2])):
                out.append((" ".join(nome[-4:]), "", m[1]))
                while j < len(linhas) and _RX_SO_NUMEROS.match(linhas[j]):
                    j += 1
                nome, i = [], j + 1             # a linha depois dos números é a marca
                continue
        nome.append(linhas[i])
        i += 1
    return out


def _mapa(texto: str) -> dict | None:
    t = _RX_RODAPE.sub("", limpo(texto).replace("\f", "\n"))
    if not (cab := _RX_MAPA.search(t)):
        return None
    ini = [m.start() for m in _RX_MAPA_BLOCO.finditer(t)]
    lotes: dict[int | None, list] = {}
    lidas, esperadas, ruim = 0, 0, False
    for a, b in zip(ini, ini[1:] + [len(t)]):
        estimado, _, linhas = t[a:b].partition("\nParticipante")
        n = re.search(r"^\s*(\d{1,4})\s*$", estimado, re.M)
        if "Marca" in linhas:                   # o cabeçalho das colunas acaba em «Marca»
            corpo = linhas.partition("Marca")[2]
            achados = _linhas_do_mapa([x for x in corpo.split("\n") if x.strip()])
            esperadas += len(re.findall(r"^\s*[\d.]+,\d{4}\s+[\d.]+,\d{2}(?![\d,])", corpo, re.M))
        else:
            esperadas += linhas.count("Ver Itens")
            achados = [(re.sub(r"^.*(?:Negociado|R\$\s*[\d.,]+)\s", "", m[1], flags=re.S), re.sub(r"\D", "", m[2]), m[3])
                       for m in _RX_MAPA_LOTE.finditer(linhas)]
        lidas += len(achados)
        ruim = ruim or any(len(_chave({"cnpj": "", "nome": n})) < 9 for n, _, _ in achados)
        for nome, cnpj, valor in achados:
            v = _reais("R$ " + valor)[0]
            if v > 0:
                lotes.setdefault(int(n[1]) if n else None, []).append(
                    {"nome": " ".join(nome.split()), "cnpj": cnpj, "proposta": v, "lance": v, "eliminado": False})
    if ruim or lidas != esperadas:              # linha perdida ou tabela embaralhada no OCR: contar daria número errado
        lotes = {}
    todas = [p for ps in lotes.values() for p in ps]
    nomes = sorted({p["nome"] for p in todas}, key=len)
    for p in todas:
        p["nome"] = next(n for n in nomes if _mesmo_nome(n, p["nome"]))
    return {"pregao": " ".join(cab[1].split()), "objeto": " ".join(cab[2].split()), "lotes": lotes, "mensagens": [], "mapa": True}


def ler(texto: str) -> dict | None:
    """Uma tela impressa do SIGA. None = não é tela de lances."""
    if not e_tela(texto):
        return None
    if mapa := _mapa(texto):
        return mapa
    t = limpo(texto)
    pg = _RX_PREGAO.search(t)
    marcas = list(_RX_LOTE.finditer(t))
    if marcas:                                  # a mesma impressão pode trazer todos os lotes, um embaixo do outro
        blocos = [(int(m[1]), t[m.start():(marcas[i + 1].start() if i + 1 < len(marcas) else len(t))]) for i, m in enumerate(marcas)]
    else:
        feito = _RX_LOTE_FEITO.search(t.partition("ltimas 20 Mensagens")[0])
        blocos = [(int(feito[1]) if feito else None, t)]
    lotes: dict[int | None, list] = {}
    for lote, bloco in blocos:
        lotes.setdefault(lote, []).extend(_placar(bloco))
    msgs = []
    for m in _RX_MSG.finditer(t):
        try:
            em = datetime.strptime(m[1], "%d/%m/%Y %H:%M:%S")
        except ValueError:
            continue
        msgs.append({"em": em, "autor": m[2].strip(), "texto": " ".join(m[3].split())})
    return {"pregao": " ".join(pg[1].split()) if pg else None, "objeto": " ".join(pg[2].split()) if pg else None,
            "lotes": lotes, "mensagens": msgs}


def vencedores(texto: str) -> dict | None:
    """Tela «Definição dos Vencedores» → {pregao, lotes: {nº: (nome, valor)}}. None = não é essa tela."""
    if not _RX_VENC.search(texto or ""):
        return None
    t = limpo(texto)
    abas = _RX_VENC_ABAS.search(t)              # com mais de um pregão aberto, a impressão não diz qual é o da tela
    abas = re.findall(_PREGAO, abas[1]) if abas else []
    lotes = {}
    for b in _RX_VENC_BLOCO.finditer(t):
        linhas = _RX_VENC_LINHA.findall(b[2])
        if len(linhas) == 1:                    # mais de um habilitado no lote: a tela não diz sozinha quem venceu
            lotes[int(b[1])] = (" ".join(linhas[0][0].split()), _reais(linhas[0][1])[0])
    return {"pregao": " ".join(abas[0].split()) if len(abas) == 1 else None, "lotes": lotes} if lotes else None


def por_vencedor(quadros: dict[tuple, dict], telas: list[dict]) -> None:
    """Anota o vencedor DECLARADO em cada quadro. Tela sem o nº do pregão só serve se o processo tiver um pregão."""
    pregoes = {pg for pg, _ in quadros if pg}
    for v in telas:
        pg = v["pregao"] if v["pregao"] in pregoes else (next(iter(pregoes)) if len(pregoes) == 1 else None)
        for lote, (nome, valor) in v["lotes"].items():
            q = quadros.get((pg, lote))
            if q:
                _anota_vencedor(q, nome, valor)


def _anota_vencedor(q: dict, nome: str, valor: float | None) -> None:
    """O preço é o lance dele no placar do MESMO lote; o da tela de vencedores só vale se ele não estiver no placar lido."""
    p = next((p for p in q["placar"].values() if _mesmo_nome(p["nome"], nome)), None)
    if p or valor:
        q["vencedor"] = {"nome": nome, "cnpj": (p["cnpj"] or None) if p else None, "lance": p["lance"] if p else valor}
        if p:
            p["eliminado"] = False


def juntar(telas: list[tuple[str, dict]]) -> dict[tuple, dict]:
    """[(doc_id, tela)] de UM processo → {(pregão, lote): quadro}. Quem apareceu eliminado numa tela posterior segue eliminado;
    a mensagem repetida entre telas conta uma vez."""
    out: dict[tuple, dict] = {}
    msgs: dict[str | None, dict] = {}
    for doc, x in telas:
        for m in x["mensagens"]:
            msgs.setdefault(x["pregao"], {})[(m["em"], m["autor"], m["texto"][:80])] = {**m, "doc": doc}
        for lote, placar in x["lotes"].items():
            q = out.setdefault((x["pregao"], lote), {"pregao": x["pregao"], "lote": lote, "objeto": x["objeto"],
                                                     "placar": {}, "docs": []})
            q["docs"].append(doc)
            q["mapa"] = q.get("mapa", False) or (bool(placar) and x.get("mapa", False))
            for p in placar:
                k = _chave(p)                   # a mesma empresa sem CNPJ (mapa) e com CNPJ (tela de lances) é uma só
                par = next((c for c, o in q["placar"].items() if c != k and not (o["cnpj"] and p["cnpj"])
                            and _mesmo_nome(o["nome"], p["nome"])), None)
                if par:
                    a = q["placar"].pop(par)
                    p, k = ({**p, "cnpj": a["cnpj"]}, a["cnpj"]) if a["cnpj"] else (p, k)
                    q["placar"][k] = a
                a = q["placar"].get(k)
                q["placar"][k] = {**p, "lance": min(p["lance"], a["lance"]) if a and a["lance"] > 0 else p["lance"],
                                          "eliminado": p["eliminado"] or bool(a and a["eliminado"]), "doc": doc}
    for (pg, lote), q in out.items():
        q["mensagens"] = sorted(msgs.get(pg, {}).values(), key=lambda m: m["em"])
        q["quedas"] = _quedas(q["mensagens"], lote)
        for c in q["quedas"]:
            p = q["placar"].get(c["cnpj"] or "")
            if p:
                p["eliminado"] = True
        for m in q["mensagens"]:                # «Declarado Vencedor para o Lote 1: Proponente X»
            d = _RX_DECLARADO.search(m["texto"])
            if d and int(d[1]) == lote:
                _anota_vencedor(q, d[2].strip(" ."), None)
    return out


MASSA = 5           # tantas quedas seguidas «por não responder» já não são o caso de uma empresa


def silencio_em_massa(quedas: list[dict]) -> dict | None:
    """A maior leva seguida de quedas por falta de resposta (até 10 min entre uma e outra): {n, dia, de, ate}.
    30/12/2026: na Secretaria das Cidades, cinco concorrências eliminaram de uma vez (163 quedas) quem não renovou a proposta em
    cerca de 20 min de chat. Fato, não juízo: vencida a proposta, quem não a renova está liberado (Lei 14.133, art. 90, § 3º); o que
    se apura é o aviso e o prazo dado. Garantia de proposta não anexada é outro motivo: falta de documento, não silêncio."""
    levas: list[list] = [[]]
    for em in sorted(x["em"] for x in quedas if x["motivo"] == CALOU):
        if levas[-1] and (em - levas[-1][-1]).total_seconds() > 600:
            levas.append([])
        levas[-1].append(em)
    leva = max(levas, key=len)
    if len(leva) < MASSA:
        return None
    return {"n": len(leva), "dia": f"{leva[0]:%d/%m/%Y}", "de": f"{min(leva):%H:%M}", "ate": f"{max(leva):%H:%M}"}


def _quedas(msgs: list[dict], lote: int | None) -> list[dict]:
    out, vistos, ultima = [], set(), None
    for i, m in enumerate(msgs):
        c = _RX_CAIU.search(m["texto"])
        if not c or (lote is not None and int(c[3]) != lote):
            continue
        cnpj, nome = re.sub(r"\D", "", c[2] or ""), " ".join(c[1].split())
        if (cnpj or nome) in vistos:
            continue
        vistos.add(cnpj or nome)
        # tempo de chance: da 1ª fala depois da queda anterior, no mesmo dia, até esta queda
        inicio = next((x["em"] for x in msgs[:i] if ultima and x["em"] > ultima and x["em"].date() == m["em"].date()), None)
        chance = round((m["em"] - inicio).total_seconds() / 60) if inicio else None
        anterior, ultima = ultima, m["em"]
        p2 = _plano(nome).split()[:2]
        chave = p2[0] if p2 and len(p2[0]) >= 6 else " ".join(p2)
        antes = [x for x in msgs[:i] if "sistema" not in x["autor"].lower()]
        dela = [x for x in antes if chave and (chave in _plano(x["texto"]) or (cnpj and c[2] in x["texto"]))]
        # o porquê: a justificativa do próprio registro; senão as últimas falas do pregoeiro antes da queda (depois da queda
        # anterior, até 15 min); senão a última fala que cita a empresa ou o aviso único para várias, até 60 min antes
        perto = [x for x in antes if (m["em"] - x["em"]).total_seconds() <= 900 and "preg" in x["autor"].lower()
                 and not (anterior and x["em"] <= anterior) and _RX_FALA.search(x["texto"])][-2:]
        longe = next((x for x in reversed(antes) if (m["em"] - x["em"]).total_seconds() <= 3600
                      and (x in dela or re.search(r"inabilit|desclassific", x["texto"], re.I))), None)
        falas = perto or ([longe] if longe else [])
        porque = (c[4] or "").strip() or " / ".join(x["texto"][:300] for x in falas)
        if motivo(porque) in (None, "decisão em recurso", "motivo em documento à parte"):      # «por descumprimento do item 7.1.4»: a explicação ficou numa fala anterior, da mesma queda
            exp = next((x for x in reversed(antes) if (m["em"] - x["em"]).total_seconds() <= 300 and not (anterior and x["em"] <= anterior)
                        and re.search(r"preg|governo|agente|equipe", x["autor"], re.I) and motivo(x["texto"]) == CALOU), None)
            porque = f"{exp['texto'][:300]} / {porque}" if exp else porque
        if not porque:      # o pregoeiro derruba e explica em seguida; só até a próxima queda, e sem citar a empresa a frase tem de ser decisão
            for x in msgs[i + 1:]:
                depois = (x["em"] - m["em"]).total_seconds()
                if depois > 900 or _RX_CAIU.search(x["texto"]):
                    break
                cita = chave and (chave in _plano(x["texto"]) or (cnpj and c[2] in x["texto"]))
                if re.search(r"preg|governo|agente|equipe", x["autor"], re.I) and _RX_DECIDE.search(x["texto"]) and motivo(x["texto"]) \
                        and (cita or (depois <= 300 and not _RX_OUTRA.search(x["texto"]))):
                    porque = x["texto"][:300]
                    break
        pedido = next((x for x in dela if _RX_CONVOCA.search(x["texto"]) and x not in falas), None)
        antes_dela = next((x for x in reversed(msgs[:i]) if (k := _RX_CLASSIFICOU.search(x["texto"])) and k[1] == c[3]), None)
        preterida = not porque and antes_dela and (m["em"] - antes_dela["em"]).total_seconds() <= 900
        out.append({"em": m["em"], "cnpj": cnpj, "nome": nome, "porque": porque[:600], "motivo": PRETERIDA if preterida else motivo(porque),
                    "min_desde_pedido": round((m["em"] - pedido["em"]).total_seconds() / 60) if pedido else None,
                    "min_de_chance": chance, "doc": m["doc"]})
    return out


SILENCIO_MIN = 15    # caiu «por não responder» com até 15 min de chat (a outra ponta do prazo: ver o aviso de reabertura)
ISOLADO = 0.5
ESCALA = 5.0        # lance 5× menor que o do vencedor é outra unidade de medida (unitário × total) ou erro de digitação


def sinais(q: dict) -> dict:
    """Fatos do quadro. `mais_baratos_fora`: quem caiu com lance menor que o do vencedor DECLARADO, e a diferença.
    Sem vencedor declarado nos autos lidos, a diferença fica None (INDISPONÍVEL), nunca zero."""
    ativos = sorted((p for p in q["placar"].values() if not p["eliminado"] and p["lance"] > 0), key=lambda p: p["lance"])
    fora = [p for p in q["placar"].values() if p["eliminado"]]
    # a tela é paginada: quem sobrou nela NÃO é o vencedor. Só o vencedor declarado sustenta a diferença de preço
    venc = q.get("vencedor")
    s: dict = {"participantes": len(q["placar"]), "eliminados": len(fora), "restou": ativos[0] if ativos else None, "vencedor": venc,
               "mais_baratos_fora": [], "diferenca": None, "diferenca_pct": None, "sem_motivo_na_tela": 0, "fora_de_escala": 0, "isolados": [], "menores_sem_explicacao": []}
    if venc and venc["lance"] > 0 and q["lote"] is not None:
        baratos = [p for p in fora if 0 < p["lance"] < venc["lance"] and p["cnpj"] != venc["cnpj"]]
        s["mais_baratos_fora"] = sorted((p for p in baratos if p["lance"] * ESCALA >= venc["lance"]), key=lambda p: p["lance"])
        s["fora_de_escala"] = len(baratos) - len(s["mais_baratos_fora"])
        # até 2 lances abaixo da metade do vencedor, sozinhos lá embaixo = provável erro de unidade ou preço inviável
        # (PE 119/24: as mesmas duas empresas a um terço de todas as outras, em todos os lotes). 3 ou mais já é faixa de mercado
        metade = [p for p in s["mais_baratos_fora"] if p["lance"] < venc["lance"] * ISOLADO]
        if len(metade) < 3:
            s["isolados"] = metade
            s["mais_baratos_fora"] = [p for p in s["mais_baratos_fora"] if p not in metade]
        if s["mais_baratos_fora"]:
            m = s["mais_baratos_fora"][0]["lance"]
            s["diferenca"], s["diferenca_pct"] = round(venc["lance"] - m, 2), round((venc["lance"] / m - 1) * 100, 1)
        # o mapa traz todos e não diz quem caiu: menor que o do vencedor e sem queda conhecida = pergunta, não resposta
        s["menores_sem_explicacao"] = sorted((p for p in ativos if q.get("mapa") and p["lance"] < venc["lance"] <= p["lance"] * ESCALA
                                              and not _mesmo_nome(p["nome"], venc["nome"])), key=lambda p: p["lance"])
    s["sem_motivo_na_tela"] = sum(1 for c in q["quedas"] if not c["porque"])
    s["queda_em_minutos"] = [c for c in q["quedas"] if c["min_desde_pedido"] is not None and c["min_desde_pedido"] < 120]
    s["silencio_em_minutos"] = [c for c in q["quedas"] if c["motivo"] == CALOU and c["min_de_chance"] is not None
                                and c["min_de_chance"] <= SILENCIO_MIN]
    return s


_RX_QUEDA = re.compile(r"\b(?:desclassific|inabilit)(?:ad[ao]s?|[ao]u|ar|a[çc][ãa]o d[aeo]s? (?:empresa|licitante|proponente))", re.I)
_RX_PORQUE = re.compile(r"motiv|raz[ãa]o|por (?:n[ãa]o|descumpr|aus)|pois|devido|deix|desaten|descumpr|n[ãa]o (?:apresent|aten|compro)|item \d", re.I)
_RX_FALA = re.compile(r"inabilit|desclassific|aus[êe]ncia|n[ãa]o (?:apresent|envi|respond|manifest|atend)|equivoc|solicitando|diante d|conforme (?:certific|parecer|despacho)", re.I)
_RX_EDITAL = re.compile(r"edital|termo de refer|minuta|estudo t[ée]c|checklist|contrato", re.I)
_RX_ATA = re.compile(r"\bata\b|relat[óo]rio|julgament|recurso|decis[ãa]o|inabilit|desclassific|dilig[êe]ncia|an[áa]lise|parecer t[ée]c", re.I)
TETO_BLOCO, TETO_TRECHOS = 5000, 2200

COMO_TESTAR = (
    "COMO TESTAR (C5 e C7). Só há indício de direcionamento com os DOIS sinais E sem a explicação inocente nos autos; só o 1º = "
    "falha a verificar, grau baixo. (a) régua dupla: vício igual perdoado no vencedor e fatal no mais barato | inocente: vícios "
    "diferentes; (b) caiu por documento de fato que já existia na abertura, sem diligência (art. 64 da Lei 14.133/2021), e era o melhor "
    "preço ou outro teve diligência | inocente: foi chamado e não respondeu no prazo; (c) exigência fora do edital, ou que só o vencedor "
    "atende | inocente: exigência legal ou necessidade técnica demonstrada antes do edital; (d) preço dito inexequível sem prova pedida "
    "(art. 59, § 2º) | inocente: lance simbólico; (e) queda por silêncio em minutos, reabertura mal avisada, e o vencedor com prazo folgado | "
    "inocente: aviso claro e prazo igual; (f) motivo novo depois do recurso; (g) amostra reprovada por critério não escrito; (h) cláusula "
    "restritiva do edital que é a MESMA que derrubou os mais baratos. Diga qual letra, quem caiu, quem ganhou e a diferença; cite a peça.")


def _valor(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _linhas_do_quadro(q: dict) -> list[str]:
    s = sinais(q)
    if not (q["quedas"] or s["eliminados"] or s["menores_sem_explicacao"]):
        return []
    v = s["vencedor"]
    out = [f"- {q['pregao'] or 'pregão'} lote/item {q['lote'] if q['lote'] is not None else '?'}: {s['participantes'] or '?'} "
           f"licitante(s) na tela, {max(s['eliminados'], len(q['quedas']))} eliminado(s); vencedor declarado: "
           + (f"{v['nome']} por {_valor(v['lance'])}" if v else "INDISPONÍVEL nas telas")]
    if s["diferenca"] and s["mais_baratos_fora"]:
        out.append("  mais baratos que o vencedor e eliminados: "
                   + "; ".join(f"{p['nome']} {_valor(p['lance'])}" for p in s["mais_baratos_fora"][:6])
                   + f" (vencedor {(v['lance'] / s['mais_baratos_fora'][0]['lance'] - 1) * 100:.1f}% acima do menor)".replace(".", ",", 1))
    if s["menores_sem_explicacao"]:
        out.append("  no mapa de lances, abaixo do vencedor e sem queda registrada nas telas (verificar por que não levaram; o mapa pode "
                   "ser anterior à negociação): " + "; ".join(f"{p['nome']} {_valor(p['lance'])}" for p in s["menores_sem_explicacao"][:6]))
    if s["isolados"]:
        out.append("  lance isolado, menos da metade do vencedor (provável erro ou preço inviável): "
                   + "; ".join(f"{p['nome']} {_valor(p['lance'])}" for p in s["isolados"]))
    for c in q["quedas"][:10]:
        t = f", {c['min_de_chance']} min após ser chamado" if c in s["silencio_em_minutos"] else ""
        out.append(f"  caiu {c['nome']} em {c['em']:%d/%m/%Y %H:%M}{t}: {c['porque'][:320] or 'motivo não está nas telas'} [{c['doc']}]")
    return out


def _trechos(pecas: list[tuple[str, str, str]], telas: set[str]) -> list[str]:
    """Frases que dizem quem caiu e por quê nas atas, pareceres e recursos (a tela do SIGA já saiu no quadro)."""
    out, vistos, total = [], set(), 0
    for doc, titulo, texto in pecas:
        if doc in telas or not _RX_ATA.search(titulo or "") or _RX_EDITAL.search(titulo or ""):
            continue
        t, n, fim = " ".join(limpo(texto).split()), 0, -1
        for m in _RX_QUEDA.finditer(t):
            if m.start() < fim or n >= 3:
                continue
            f = t[max(0, m.start() - 160):m.end() + 240]
            chave = re.sub(r"\W", "", f[100:220]).lower()
            if not _RX_PORQUE.search(f) or chave in vistos:
                continue
            vistos.add(chave)
            fim, n = m.end() + 240, n + 1
            total += len(f)
            if total > TETO_TRECHOS:
                return out
            out.append(f"- [{doc}] …{f}…")
    return out


def bloco(pecas: list[tuple[str, str, str]]) -> list[str]:
    """[(doc_id, título, texto)] do PROCESSO INTEIRO → linhas de contexto, ou [] quando não há queda de licitante nos autos."""
    telas, venc = [], []
    for doc, _, texto in pecas:
        x = ler(texto)
        if x:
            telas.append((doc, x))
        v = vencedores(texto)
        if v:
            venc.append(v)
    quadros = juntar(telas)
    por_vencedor(quadros, venc)
    linhas: list[str] = []
    for _, q in sorted(quadros.items(), key=lambda kv: (str(kv[0][0]), kv[0][1] if kv[0][1] is not None else 999)):
        novas = _linhas_do_quadro(q)
        if sum(map(len, linhas)) + sum(map(len, novas)) > TETO_BLOCO:
            linhas.append("- (há mais lotes nas telas além deste limite)")
            break
        linhas += novas
    trechos = _trechos(pecas, {d for d, _ in telas})
    if not linhas and not trechos:
        return []
    return (["QUADRO DO CERTAME (montado por código com TODAS as peças do processo; não é documento, não cite: cite a peça entre "
             "colchetes se ela estiver nesta fatia):"] + linhas
            + (["O QUE AS ATAS, PARECERES E RECURSOS DIZEM DE QUEM CAIU:"] + trechos if trechos else []) + [COMO_TESTAR])
