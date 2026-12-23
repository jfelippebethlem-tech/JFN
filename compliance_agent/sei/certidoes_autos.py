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
MAX_CHARS = 9_000                   # certidão tem 1–3 páginas; acima disso é juntada de várias peças
_D = r"(\d{2}/\d{2}/\d{4})"
_CNPJ = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/\d{4}-\d{2}")
_CNDT = re.compile(r"(NAO )?CONSTA COMO INADIMPLENTE NO BANCO NACIONAL DE DEVEDORES TRABALHISTAS")
_CNDT_EFEITO = re.compile(r"CERTIDAO POSITIVA (DE DEBITOS TRABALHISTAS )?COM EFEITOS? DE NEGATIVA")
_FGTS = re.compile(r"(EMPRESA ACIMA IDENTIFICADA|EMPREGADOR ACIMA IDENTIFICADO) ENCONTRA-SE EM SITUACAO REGULAR PERANTE O FUNDO DE GARANTIA")
_FED = re.compile(r"CERTIDAO (NEGATIVA|POSITIVA COM EFEITOS? DE NEGATIVA|POSITIVA) DE DEBITOS RELATIVOS AOS TRIBUTOS FEDERAIS E A DIVIDA ATIVA DA UNIAO")
_FED_PROPRIA = re.compile(r"CODIGO DE CONTROLE DA CERTIDAO|CERTIDAO EMITIDA GRATUITAMENTE COM BASE NA PORTARIA CONJUNTA RFB/PGFN")


_NOME = {"CNDT": re.compile(r"CNDT|TRABALHISTA"), "FGTS": re.compile(r"CRF|FGTS"),
         "federal": re.compile(r"TRIBUTOS FEDERAIS|DIVIDA ATIVA DA UNIAO|CND FEDERAL|FAZENDA NACIONAL|RFB|PGFN|FAZENDA FEDERAL")}
_TITULO = re.compile(r"CERTID|CNDT?\b|CRF\b|REGULARIDADE|HABILITA")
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
        achados.append(("CNDT", "negativa" if m[1] else ("positiva com efeito de negativa" if _CNDT_EFEITO.search(t) else "positiva"),
                        re.search(r"VALIDADE: ?" + _D, t)))
    if _FGTS.search(t):
        achados.append(("FGTS", "regular", re.search(r"VALIDADE: ?\d{2}/\d{2}/\d{4} (?:A|ATE) " + _D, t)))
    if (m := _FED.search(t)) and _FED_PROPRIA.search(t):
        achados.append(("federal", {"N": "negativa"}.get(m[1][0], "positiva com efeito de negativa" if "EFEITO" in m[1] else "positiva"),
                        re.search(r"VALIDA ATE ?:? ?" + _D, t)))
    validades = set(re.findall(r"VALID(?:ADE|A|O)(?: ATE)? ?:? ?(?:\d{2}/\d{2}/\d{4} (?:A|ATE) )?" + _D, t))
    if len(achados) != 1 or len(validades) > 1:  # nenhuma, ou várias no mesmo arquivo: qual validade é de qual?
        return None
    tipo, resultado, val = achados[0]
    raizes = {re.sub(r"\D", "", c)[:8] for c in _CNPJ.findall(t)} - {"00360305"}       # Caixa, que emite a do FGTS
    v = _data(val[1]) if val else None
    if v is None or len(raizes) != 1:
        return None
    return {"tipo": tipo, "resultado": resultado, "raiz": raizes.pop(), "validade": v}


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
        if c := ler(t):
            lidas.append({"doc_id": d, **c})
        else:
            ilegiveis |= tipos(t)                # pode ser justamente a certidão nova: sobre esse tipo nada se afirma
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
