# -*- coding: utf-8 -*-
"""Parcela da parceria paga depois de o próprio órgão escrever que as contas anteriores não foram apresentadas.

ORIGEM: Jucerja × IBAM, SEI-220005/000228/2026: o fiscal escreve que faltam as prestações de contas de cinco trimestres (e-mail 135458642) e a 8ª parcela,
R$ 4.042.360,56, sai em 25/08/2026 (2026OB01541). É o mecanismo de 8 casos do vault que nenhuma regra pegava (mapa de 02/01/2027).

SINAL, só com o texto do órgão: e-mail, ofício, despacho, parecer ou relatório afirma que a prestação de contas de período, parcela ou parceria anterior não foi
apresentada ou segue pendente; depois dele há OB paga à entidade no mesmo processo; e entre os dois nenhum documento traz as contas ou diz que foram aprovadas.
  forte = faltam as contas desta parceria; medio = faltam as de parceria anterior da mesma entidade (a lei impede celebrar, e o órgão pagou).
IRMÃS: `parceria_parcela_sem_prova_de_execucao` (3ª parcela sem prova nenhuma, pelo silêncio dos autos) e `conta_glosada_sem_devolucao` («Despesas Não
Comprovadas pela Entidade R$ …», os 11 processos da SEEL). Esta parte do que o órgão escreveu.
FORA (por código): frase condicional ou de modelo («se não apresentar», «sob pena», «nos casos de»), termo, edital, minuta, lei e declaração da entidade; «não há
pendência»; contas juntadas ou aprovadas depois (Santa Cabrini × Fênix, 210002/002856/2024: cobrada em 06/08/2025 e aprovada antes da parcela de 27/08); adiantamento a servidor;
os 12 pareceres-modelo da Casa Civil («não foram apresentados os documentos comprobatórios das despesas»): o mesmo papel conclui que 100% foi comprovado.
INOCENTES NÃO EXCLUÍDAS: as contas estão no CONVERJ e não foram juntadas; correm em outro processo; o órgão aceitou justificativa fora dos autos. Não prova desvio.
Norma: Lei 13.019/2014, art. 48, II e III (a parcela fica retida até o saneamento), art. 39, II (omissão em parceria anterior); IN AGE-RJ 45/2018, art. 5º.
MEDIÇÃO (02/01/2027), nas 364 pastas de parceria desta máquina: 7 documentos lidos como cobrança, os 7 conferidos no original e certos, em 5 processos; 2 acesos.
Os outros 3 caem com razão: contas aprovadas antes da OB (Fênix), repasse suspenso (310005/001046/2023), pagamento anterior à cobrança (310003/000389/2025).
O médio (310003/002612/2022) tem certidão de cadastro «regular» no CONVERJ depois da cobrança: ela trata de documentos da entidade, não das contas do termo nº 768.
"""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from datetime import date, timedelta

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.padroes._comum import con_ro
from compliance_agent.padroes._mrosc_comum import tags_de_entidade, universo

ID = "parcela_paga_com_contas_em_atraso"
VALE_DIAS = 400                 # cobrança mais velha que isso já é de outro ciclo de contas
_CITA = re.compile(r"presta[cç][^\s]{1,4}\s+de\s+contas", re.I)
_CONTAS = r"prestac(?:ao|oes) de contas"
_ENTREGUE = r"(?:encaminhad|apresentad|entregu|enviad|recebid|protocolad)\w*"
_FALTA = re.compile("|".join((
    rf"nao (?:foi|foram) {_ENTREGUE}[^.;:]{{0,60}}{_CONTAS}",
    rf"{_CONTAS}[^.;:]{{0,90}}nao (?:foi|foram) {_ENTREGUE}\b(?! (?:os|as) (?:documentos|comprovantes))",
    rf"{_CONTAS}[^.;:]{{0,60}}(?:permanec\w+|encontra\w*|segue\w*|continua\w*|esta|estao) [^.;:]{{0,30}}(?:pendentes?|em atraso|vencidas?)\b",
    rf"(?:pendentes?|ausencia) d[ae]s? (?:apresentacao d[ae]s? )?{_CONTAS}",
    rf"reiter\w+[^.;:]{{0,60}}(?:envio|apresentacao|encaminhamento|entrega) d[ae]s? {_CONTAS}")))
# a frase que fala do que pode acontecer, ou que diz o contrário, não é o órgão cobrando
_CONDICIONAL = re.compile(r"\b(?:caso|casos|hipoteses?|quando|(?<!-)se|sob pena|podera|podendo|devera|sera|serao|constitu\w+|impedi\w+|ensej\w+|acarret\w+|nao ha|nao haja|inexist\w+|"
                          r"nao foi constatad[ao]|nao constam?|sem pendencias?|adiantamento|suprimento|data (?:limite|de))\b")
_ANTERIOR = re.compile(r"(?:termos?|convenios?|parcerias?|contratos?)[^.;:]{0,60}(?:anterior|encerrad|vencid|ja findo)|(?:anterior|encerrad)\w*[^.;:]{0,40}(?:termos?|convenios?|parcerias?)\b")
_TIT_ORGAO = re.compile(r"e-?mail|of[ií]cio|despacho|parecer|relat[oó]rio|nota t[eé]c|correspond|notifica|manifesta|pronunciamento", re.I)
_TIT_FORA = re.compile(r"\btermo d|minuta|edital|\blei\b|decreto|resolu|manual|declara|plano de trab|estatuto|proposta|publica|di[aá]rio|recurso|defesa|resposta", re.I)
_TIT_CONTAS = re.compile(r"presta[cç][aã]o[ _]de[ _]contas|presta[cç][oõ]es[ _]de[ _]contas", re.I)
_TIT_COBRA = re.compile(r"solicita|cobran|reitera|e-?mail|of[ií]cio|notifica|despacho", re.I)
_APROVA = re.compile(rf"aprov(?:acao|ad[ao]s?|o|amos)\b[^.;:]{{0,50}}{_CONTAS}|{_CONTAS}[^.;:]{{0,70}}(?:aprovad|regularizad|sanead|homologad|encontra\w* regular|foi apresentada|foram apresentadas)")
_NUM = re.compile(r"\((\d{8,9})\)\s*$|\b(\d{8,9})\s*$")
_DATA_EMAIL = re.compile(r"\b(?:data|enviad[oa] em|date)\W{1,3}(?:(20\d\d)-(\d\d)-(\d\d)|(\d\d)/(\d\d)/(20\d\d))")


def _em_volta(texto: str) -> list[str]:
    """Os pedaços do texto em volta de «prestação de contas», normalizados: o anexo de 400 páginas não passa inteiro pelas expressões."""
    faixas: list[list[int]] = []
    for m in _CITA.finditer(texto or ""):
        ini, fim = max(0, m.start() - 300), m.end() + 300
        if faixas and ini <= faixas[-1][1]:
            faixas[-1][1] = fim
        else:
            faixas.append([ini, fim])
    return [C.norm(texto[a:b]) for a, b in faixas]


def falta(titulo: str, texto: str) -> dict | None:
    """{tipo: 'desta' | 'anterior', trecho} quando o documento do órgão afirma que faltam as contas. Função pura."""
    if not _TIT_ORGAO.search(titulo or "") or _TIT_FORA.search(titulo or ""):
        return None
    for t in _em_volta(texto):
        for m in _FALTA.finditer(t):
            ini = max(t.rfind(c, max(0, m.start() - 220), m.start()) for c in ".;") + 1 or max(0, m.start() - 220)
            fim = min((p for c in ".;" if (p := t.find(c, m.end(), m.end() + 120)) >= 0), default=m.end() + 120)
            if not _CONDICIONAL.search(frase := t[ini:fim]):
                return {"tipo": "anterior" if _ANTERIOR.search(frase) else "desta", "trecho": C.trecho(t, m.start(), m.end(), 130)}
    return None


def traz_contas(titulo: str, texto: str) -> bool:
    """O documento entrega as contas ou diz que foram aprovadas? Cobrança com «prestação de contas» no título não é entrega."""
    if _TIT_CONTAS.search(titulo or "") and not _TIT_COBRA.search(titulo or ""):
        return True
    if _TIT_FORA.search(titulo or ""):
        return False
    return any(not _CONDICIONAL.search(t[max(0, m.start() - 60):m.end()]) for t in _em_volta(texto) for m in _APROVA.finditer(t))


def datas_pelo_numero(pontos: list[tuple[int, date | None]]) -> dict[int, date | None]:
    """{número SEI: data}. O número cresce com o tempo: a maior sequência de assinaturas em ordem crescente dá a régua, e o documento sem assinatura, ou com a data velha
    do anexo, fica na proporção entre os vizinhos. Herdar a data do anterior punha as contas do IBAM (140513733) em 21/07, antes da OB de 25/08; saíram perto de 29/08."""
    fins: list[date] = []
    idx: list[int] = []
    antes: list[int] = []
    pts = sorted({(n, d) for n, d in pontos if n and d})
    for i, (_, d) in enumerate(pts):
        k = bisect_right(fins, d)
        fins[k:k + 1], antes = [d], [*antes, idx[k - 1] if k else -1]
        idx[k:k + 1] = [i]
    regua, i = [], idx[-1] if idx else -1
    while i >= 0:
        regua.append(pts[i])
        i = antes[i]
    regua.reverse()
    nums, out = [n for n, _ in regua], {}
    for n in {n for n, _ in pontos if n}:
        k = bisect_left(nums, n)
        if k < len(nums) and nums[k] == n or k == len(nums):
            out[n] = regua[min(k, len(nums) - 1)][1] if regua else None
        elif k == 0:
            out[n] = None
        else:
            (n0, d0), (n1, d1) = regua[k - 1], regua[k]
            out[n] = d0 + timedelta(days=round((d1 - d0).days * (n - n0) / (n1 - n0)))
    return out


def _assinatura(texto: str) -> date | None:
    """Só a assinatura eletrônica do SEI serve de régua; «Rio de Janeiro, 20 de julho» do anexo é a data de quem o escreveu, não a da juntada."""
    return C.data_do_atesto(texto[-6000:]) if "ssinado eletronicamente" in texto[-6000:] else None


def _datados(pasta, man, sel) -> list[tuple]:
    """[(data, documento, texto)] em ordem de número SEI."""
    linhas = sorted(((int(m[1] or m[2]) if (m := _NUM.search(str(d.get("titulo") or ""))) else 0, i, d, C.ler(pasta, man, d)) for i, d in enumerate(sel)), key=lambda x: x[:2])
    datas = datas_pelo_numero([(n, _assinatura(t)) for n, _, _, t in linhas])
    return [(datas.get(n), d, t) for n, _, d, t in linhas]


def _data(texto: str, herdada):
    """O e-mail não traz assinatura: vale o cabeçalho dele; sem cabeçalho, a data do documento anterior."""
    m = _DATA_EMAIL.search(C.norm(texto[:3000]))
    if not m:
        return herdada
    return C.data_ymd(m[1], m[2], m[3]) if m[1] else C.data_ymd(m[6], m[5], m[4])


def _processo(pasta, man, sel):
    faltas, entregas = [], []
    for ordem, (dt, d, texto) in enumerate(_datados(pasta, man, sel)):
        titulo = str(d.get("titulo") or "")
        if f := falta(titulo, texto):
            quando = _data(texto, dt) if re.search(r"e-?mail", titulo, re.I) else dt
            if quando:
                faltas.append({**f, "em": quando, "ordem": ordem, "doc": C.numero_doc(d)})
        elif traz_contas(titulo, texto):
            entregas.append((ordem, dt))
    return ([{"processo": C.processo(pasta.name), "_faltas": faltas, "_entregas": entregas}] if faltas else []), {"parcerias_avaliadas": 1, "com_cobranca_de_contas": int(bool(faltas))}


_GRAU = {"desta": "forte", "anterior": "medio"}
_DIZ = {"desta": "o órgão registra que faltam contas desta parceria", "anterior": "o órgão registra que faltam contas de parceria anterior da mesma entidade"}


def pagas_depois(faltas: list[dict], entregas: list[tuple], obs: list[dict]) -> dict | None:
    """A cobrança de maior grau seguida de OB sem entrega das contas no meio, com as OBs. Função pura."""
    com_data = [(dt, o) for o in obs if (dt := C.data_br(o["data_emissao"]))]
    for f in sorted(faltas, key=lambda f: (list(_GRAU).index(f["tipo"]), f["ordem"])):
        ate = min((dt for ordem, dt in entregas if ordem > f["ordem"] and dt), default=None)
        ps = [o for dt, o in com_data if 0 < (dt - f["em"]).days <= VALE_DIAS and (ate is None or dt < ate)]
        if ps:
            return {**f, "obs": ps, "valor": round(sum(float(o["valor"] or 0) for o in ps), 2)}
    return None


def _achado(b: dict, obs: list[dict]) -> dict | None:
    p = pagas_depois(b["_faltas"], b["_entregas"], obs)
    if not p:
        return None
    lista = ", ".join(f"{o['numero_ob']} em {o['data_emissao'][:10]}, R$ {C.fmt(float(o['valor'] or 0))}" for o in p["obs"][:4])
    return {"processo": b["processo"], "grau": _GRAU[p["tipo"]], "parcelas_pagas_depois": len(p["obs"]), "valor_pago_depois": p["valor"],
            "fato": p["doc"], "prova": f"{p['doc']}, de {p['em']:%d/%m/%Y}: «{C.mascarar_cpf(p['trecho'])}». Pago depois: {lista}",
            "porque": (f"{_DIZ[p['tipo']]} e a parcela seguinte foi paga; a lei manda reter até o saneamento (Lei 13.019/2014, art. 48). Pedir as contas do período e o ato que "
                       "dispensou a retenção. Inocentes não excluídas: contas no CONVERJ ou em outro processo; justificativa aceita fora dos autos. Não prova desvio"),
            "fonte": "documento do órgão nos autos (SEI) × OB do SIAFE"}


def varrer(limite: int | None = None, so: list[str] | None = None) -> dict:
    if so is None:
        so = sorted({*universo(None, limite), *tags_de_entidade()})[: limite or None]
    brutos, cob, _ = C.varrer_acervo(None, _processo, so=so)
    con = con_ro()
    try:
        obs = C.obs_pagas(con, [b["processo"] for b in brutos]) if brutos else {}
    finally:
        con.close()
    achados = [a for b in brutos if (a := _achado(b, obs.get(b["processo"], [])))]
    C.completar_com_ob(achados)
    cob["universo_definicao"] = "parcerias pelos títulos + processos com OB paga a entidade sem fins lucrativos"
    return C.resultado(ID, cob.get("parcerias_avaliadas", 0), cob, achados, "data/sei_arquivo/*/manifest.json + texto; ob_orcamentaria_siafe (_ob_paga)")
