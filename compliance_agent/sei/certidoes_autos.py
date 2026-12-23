"""Certidões dos autos lidas por CÓDIGO (23/12/2026, dono: «realizar algumas coisas mais determinísticas? deixar cota pros
subjetivismos?»): tipo, CNPJ, resultado e validade das três de formulário nacional único — CNDT, FGTS e federal — contra a
data em que o Estado pagou. Conta de data não é trabalho de IA.

Só vale a CERTIDÃO, reconhecida pela frase que só ela tem: checklist, e-mail e despacho que a mencionam não entram.
Vencida POUCO antes do pagamento é rotina (a do FGTS dura 30 dias e o pagamento sai semanas depois da liquidação): só vira
sinal com folga de `FOLGA_DIAS`. E só se fala quando nada nos autos aponta certidão mais nova: medido em 2.336 processos com
OB, 99 sinais viraram 14 ao conferir os TÍTULOS da árvore do SEI (40 tinham certidão mais nova do mesmo tipo ainda sem texto).
Nada aqui afirma irregularidade: a certidão nova pode estar noutro processo."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

REGRA = "R_CERTIDOES"
FOLGA_DIAS = 60
MAX_CHARS = 9_000                   # uma certidão tem 1–3 páginas; o arquivo com várias é repartido antes (`separar`)
_D = r"(\d{2}/\d{2}/\d{4})"
_CNPJ = re.compile(r"\d{2}[.,]?\d{3}[.,]?\d{3}/\d{4}-\d{2}")      # vírgula = ponto lido pelo OCR; nenhum algarismo muda
_CNDT = re.compile(r"(NAO )?CONSTA COMO INADIMPLENTE NO BANCO NACIONAL DE DEVEDORES TRABALHISTAS")
_CNDT_EFEITO = re.compile(r"CERTIDAO POSITIVA (DE DEBITOS TRABALHISTAS )?COM EFEITOS? DE NEGATIVA")
_FGTS = re.compile(r"(EMPRESA ACIMA IDENTIFICADA|EMPREGADOR ACIMA IDENTIFICADO) ENCONTRA-SE EM SITUACAO REGULAR PERANTE O FUNDO DE GARANTIA")
_FED = re.compile(r"CERTIDAO (NEGATIVA|POSITIVA COM EFEITOS? DE NEGATIVA|POSITIVA) DE DEBITOS RELATIVOS AOS TRIBUTOS FEDERAIS E A DIVIDA ATIVA DA UNIAO")
_FED_PROPRIA = re.compile(r"CODIGO DE CONTROLE DA CERTIDAO|CERTIDAO EMITIDA GRATUITAMENTE COM BASE NA PORTARIA CONJUNTA RFB/PGFN")


# Onde começa outra peça dentro do mesmo arquivo: quebra de página, nome do arquivo juntado, cabeçalho de certidão. 23/12/2026
# (dono: «é pra ser legível os campos das certidões sim»): 6.326 de 14.123 documentos com certidão não eram lidos, 97% por
# trazerem várias no mesmo arquivo. Repartindo: 14.115 de 14.175 lidos por inteiro.
_INICIO = re.compile(
    r"\f|^[ \t]*(?:=== .{1,200} ===[ \t]*$|(?=(?:PODER JUDICI[ÁA]RIO|MINIST[ÉE]RIO DA (?:FAZENDA|ECONOMIA)|GOVERNO DO ESTADO|"
    r"PREFEITURA |PROCURADORIA GERAL DO ESTADO|CERTIFICADO DE REGULARIDADE|"
    r"CERTID[ÃA]O (?:NEGATIVA|POSITIVA|DE REGULARIDADE)[^\n]{0,60}(?:TRABALHISTAS|TRIBUTOS|$))))", re.I | re.M)
# A validade como SÓ aquele formulário a escreve: a data da certidão municipal ao lado nunca serve à CNDT.
_VALIDADE = {"CNDT": re.compile(r"VALIDADE ?: ?" + _D + r" ?[-–.]* ?180"),
             "FGTS": re.compile(r"VAL[IL]DADE ?: ?\d{2}/\d{2}/\d{4} ?(?:A|ATE)? ?" + _D),
             "federal": re.compile(r"(?:(?<=BRASILIA>\. )VALIDA ATE ?:? ?|VALIDA ATE ?:? ?(?=\S{10}[ .]{0,3}CODIGO DE CONTROLE))" + _D)}
_TITULAR = {"CNDT": re.compile(r"CNPJ: ?(" + _CNPJ.pattern + ")"), "FGTS": re.compile(r"INSCRICAO: ?(" + _CNPJ.pattern + ")"),
            "federal": re.compile(r"CNPJ: ?(" + _CNPJ.pattern + ")")}
_PESSOA = re.compile(r"\bCPF: ?[\d*X]{3}\.?[\d*X]{3}\.?[\d*X]{3}-?[\d*X]{2}")
_NOME = {"CNDT": re.compile(r"CNDT|TRABALHISTA"), "FGTS": re.compile(r"CRF|FGTS"),
         "federal": re.compile(r"TRIBUTOS FEDERAIS|DIVIDA ATIVA DA UNIAO|CND FEDERAL|FAZENDA NACIONAL|RFB|PGFN|FAZENDA FEDERAL")}
_TITULO = re.compile(r"CERTID|CNDT?\b|CRF\b|REGULARIDADE|HABILITA")
# 23/12/2026: 330001/000378/2026 pagou R$ 4,4 milhões com a federal vencida em 2024 — e nas últimas páginas do mesmo arquivo a
# 9ª Vara Cível de Niterói dispensa a empresa, em recuperação judicial, de apresentar certidões (Lei 11.101/2005, art. 52, II).
_DISPENSA_JUDICIAL = re.compile(r"DISPENS\w+ (?:D[AEO]S? |A |AS )?(?:APRESENTACAO (?:DE |DAS? )|EXIGENCIA (?:DE |DAS? ))?(?:(?:DAS? |AS )?CERTIDOES NEGATIVAS|CNDS?\b)")
_FALA_DE_CERTIDAO = re.compile(r"CERTID|CERTIFICADO|REGULARIDADE|CRF|CNDT|VALIDADE|VENCIMENTO")


def _n(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper().split())


def _data(s: str | None) -> date | None:
    try:
        d, m, a = (int(x) for x in (s or "").split("/"))
        return date(a, m, d)
    except ValueError:
        return None


def tipos(texto: str) -> set[str]:
    """Os tipos de certidão que o documento contém, ainda que não se leia a validade (várias peças num arquivo, OCR ruim)."""
    t = _n(texto)
    return ({"CNDT"} if _CNDT.search(t) else set()) | ({"FGTS"} if _FGTS.search(t) else set()) | (
        {"federal"} if _FED.search(t) and _FED_PROPRIA.search(t) else set())


def ler(texto: str) -> dict | None:
    """{tipo, resultado, cnpj, validade} de UMA certidão; None se o documento não é certidão ou se falta algum campo —
    campo que não se leu nunca é adivinhado."""
    if len(texto or "") > MAX_CHARS:
        return None
    t = _n(texto)
    achados = []
    if m := _CNDT.search(t):
        achados.append(("CNDT", "negativa" if m[1] else ("positiva com efeito de negativa" if _CNDT_EFEITO.search(t) else "positiva")))
    if _FGTS.search(t):
        achados.append(("FGTS", "regular"))
    if (m := _FED.search(t)) and _FED_PROPRIA.search(t):
        achados.append(("federal", {"N": "negativa"}.get(m[1][0], "positiva com efeito de negativa" if "EFEITO" in m[1] else "positiva")))
    vezes = len(_CNDT.findall(t)) + len(_FGTS.findall(t)) + len(_FED.findall(t))
    if len(achados) != 1:                        # nenhuma, ou várias na mesma peça: qual validade é de qual?
        return None
    tipo, resultado = achados[0]
    datas = _VALIDADE[tipo].findall(t)
    if vezes != 1 and len(datas) != vezes:       # a mesma página impressa N vezes traz N validades iguais
        return None
    datas = set(datas)
    v = _data(datas.pop()) if len(datas) == 1 else None
    if v and not _prazo_confere(tipo, t, v):     # OCR que troca um algarismo (2027 → 2021): o próprio formulário desmente
        return None
    titular = _TITULAR[tipo].search(t)            # o campo do formulário; o corpo pode citar sócia, filial ou a própria Caixa
    raizes = {re.sub(r"\D", "", titular[1])[:8]} if titular else {re.sub(r"\D", "", c)[:8] for c in _CNPJ.findall(t)} - {"00360305"}       # Caixa, que emite a do FGTS
    if v is not None and not raizes and tipo != "FGTS" and _PESSOA.search(t):
        return {"tipo": tipo, "resultado": resultado, "raiz": None, "validade": v}     # de pessoa física: lida, e de nenhum CNPJ
    if v is None or len(raizes) != 1:
        return None
    return {"tipo": tipo, "resultado": resultado, "raiz": raizes.pop(), "validade": v}


def _prazo_confere(tipo: str, t: str, v: date) -> bool:
    """A validade bate com a emissão impressa na mesma peça: CNDT = 180 dias; FGTS = até 4 meses; federal = até 1 ano. Sem
    a data de emissão legível, nada desmente."""
    ini = {"CNDT": r"EXPEDICAO ?: ?" + _D, "FGTS": r"VAL[IL]DADE ?: ?" + _D, "federal": r"EMITIDA AS .{0,40}? DO DIA " + _D}[tipo]
    m = re.search(ini, t)
    e = _data(m[1]) if m else None
    dias = (v - e).days if e else None
    return dias is None or (178 <= dias <= 181 if tipo == "CNDT" else 0 <= dias <= (125 if tipo == "FGTS" else 366))


def separar(texto: str) -> list[str]:
    """As peças de um arquivo que junta várias, na ordem. O corte que parte uma certidão ao meio é desfeito: só quando as duas
    metades, juntas, dão uma certidão legível que nenhuma delas dava."""
    texto, partes, pos, arquivo = texto or "", [], 0, False
    for m in [*_INICIO.finditer(texto), None]:
        p = texto[pos:m.start() if m else len(texto)]
        if p.strip():
            if partes and not arquivo and not ler(partes[-1]) and not ler(p) and ler(partes[-1] + "\n" + p):
                partes[-1] += "\n" + p
            else:
                partes.append(p)
            arquivo = False
        if m:
            pos, arquivo = m.end(), arquivo or "===" in m[0]
    return partes


def ler_todas(texto: str) -> tuple[list[dict], set[str]]:
    """(certidões lidas, tipos que o documento contém e NÃO se conseguiu ler). Cada peça responde só por si: a validade de
    uma nunca é atribuída a outra."""
    if c := ler(texto):
        return [c], set()
    todos = tipos(texto)
    if not todos:
        return [], set()
    lidas, falhas = [], set()
    for p in separar(texto):
        if c := ler(p):
            lidas.append(c)
        else:
            falhas |= tipos(p)
    return lidas, falhas | (todos - {c["tipo"] for c in lidas})


_FONTE = ("Constituição, art. 195, § 3º; Lei 8.036/1990, art. 27; Lei 14.133/2021, arts. 68 e 92, XVI — validade lida por código "
          "nas certidões dos autos × data da OB paga no SIAFE")


def cita_outra_mais_nova(textos: list[str], tipo: str, validade: date) -> bool:
    """Alguma peça fala desta certidão com data posterior? (23/12/2026: checklist com «CRF … validade até 17/11/2026» e a
    certidão nova só em imagem.) `textos` já normalizados."""
    for t in textos:
        for m in _NOME[tipo].finditer(t):
            j = t[max(0, m.start() - 80):m.end() + 160]
            if _FALA_DE_CERTIDAO.search(j) and any((d := _data(x)) and d > validade for x in re.findall(_D, j)):
                return True
    return False


def _numero(doc_id: str) -> int:
    return int(re.sub(r"\D", "", str(doc_id)) or 0)


def vencidas(documentos: list[tuple[str, str, str]], ob_por_credor: dict[str, list[tuple[str, float]]] | None,
             arvore: list[tuple[str, str]] | None) -> list[dict]:
    """Por credor e tipo: as OBs pagas com a certidão mais NOVA dos autos já vencida havia mais de `FOLGA_DIAS`. `arvore` =
    [(doc_id, título)] de TODAS as peças do processo no SEI, lidas ou não; sem ela não se sabe se há mais nova: []."""
    if not arvore:
        return []
    ultima = max((_numero(d) for d, t in arvore if _TITULO.search(_n(t))), default=0)
    from compliance_agent.pericia_regras import data_de
    lidas, ilegiveis = [], set()
    for d, _, t in documentos:
        certidoes, falhas = ler_todas(t)
        lidas += [{"doc_id": d, **c} for c in certidoes]
        ilegiveis |= falhas                      # pode ser justamente a certidão nova: sobre esse tipo nada se afirma
    out, textos = [], None
    for credor, obs in (ob_por_credor or {}).items():
        for tipo in ("CNDT", "FGTS", "federal"):
            suas = [c for c in lidas if c["tipo"] == tipo and len(credor) == 14 and credor[:8] == c["raiz"]]
            if not suas or tipo in ilegiveis:    # não haver certidão nos autos é lacuna, nunca sinal
                continue
            nova = max(suas, key=lambda c: c["validade"])
            if ultima > _numero(nova["doc_id"]):         # há peça de certidão posterior a esta (o nº do SEI é cronológico)
                continue
            fora = [(dt, v) for x, v in obs if (dt := data_de(x)) and (dt - nova["validade"]).days > FOLGA_DIAS]
            if fora and textos is None:
                textos = [_n(t) for _, _, t in documentos]
                if any("RECUPERACAO JUDICIAL" in t and _DISPENSA_JUDICIAL.search(t) for t in textos):
                    return []                    # há decisão judicial que dispensa certidões: não há o que apontar
            if fora and not cita_outra_mais_nova(textos, tipo, nova["validade"]):
                out.append({"credor": credor, "tipo": tipo, "doc_id": nova["doc_id"], "validade": nova["validade"], "obs": len(fora),
                            "valor": sum(v for _, v in fora), "maior_atraso": max((dt - nova["validade"]).days for dt, _ in fora)})
    return out


def regra(documentos: list[tuple[str, str, str]], ob_por_credor: dict[str, list[tuple[str, float]]] | None,
          arvore: list[tuple[str, str]] | None) -> list:
    """[ResultadoRegra] para a perícia; vazio quando não há o que apontar (premissa sem conteúdo gasta cota em todo laudo)."""
    from compliance_agent import pericia_regras as PR
    try:
        v = vencidas(documentos, ob_por_credor, arvore)
    except Exception as e:  # noqa: BLE001 — a perícia segue; o estado fica gravado no laudo
        return [PR.ResultadoRegra(REGRA, ("S2",), PR.INDISPONIVEL, None, False, f"a leitura das certidões falhou ({type(e).__name__})", _FONTE)]
    if not v:
        return []
    linhas = [f"{x['tipo']} do CNPJ {x['credor']} válida até {x['validade']:%d/%m/%Y} ({x['doc_id']}): {x['obs']} OB(s) paga(s) depois, "
              f"{PR.brl(x['valor'])}, até {x['maior_atraso']} dias após o vencimento" for x in v[:6]]
    return [PR.ResultadoRegra(
        REGRA, ("S2",), PR.PENDENTE, True, False,
        "pagamento com a certidão mais nova dos autos já vencida — " + " | ".join(linhas)
        + ". A certidão renovada pode estar em outro processo ou não ter sido capturada: é lacuna a diligenciar, não irregularidade provada",
        _FONTE, tuple({"doc_id": x["doc_id"], "citacao": ""} for x in v))]
