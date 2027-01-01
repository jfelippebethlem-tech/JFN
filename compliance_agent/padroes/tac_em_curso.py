# -*- coding: utf-8 -*-
"""Termo de ajuste de contas (TAC) assinado nos autos que o sinal `pago_por_tac` não alcança.

ORIGEM (01/01/2027): `pago_por_tac` (sinais_regras.do_tac) parte do extrato no Diário Oficial e da OB com o número do processo. De 4.706 processos do acervo com
«Termo de Ajuste de Contas» no título de um documento, 219 ficavam sem ele, e a perícia relia tudo para redescobrir. Aqui a prova é o próprio termo.

O QUE CONTA: o termo ASSINADO pelas partes (duas assinaturas no SEI, a da empresa como «Usuário Externo», ou termo escaneado com selo de assinatura digital).
FORA, por código: minuta (pelo título; ou pelo cabeçalho, quando falta a assinatura da empresa), extrato, publicação, checklist e o que só cita o termo; cópia do termo de
outro processo; ajustamento de conduta; termo que só repassa o complemento federal do piso da enfermagem; processo que já tem `pago_por_tac`.

GRAUS: `pago_sem_extrato_no_diario` (forte): a OB do processo bate com o valor do termo (de 78%, por causa das retenções, a 102%; mesma régua de `tac_pago`); pagar
serviço sem contrato por TAC é sempre grave (regra do dono). `assinado_sem_ob` (medio): ainda não há pagamento localizado, e o texto diz até que dia se olhou.
`ob_de_outro_valor` e `ob_sem_valor_do_termo` (medio): há OB no processo, mas ela não bate com o termo, ou o valor dele não se leu.
Norma: Lei 14.133/2021, arts. 95, §2º, e 149; Lei 8.666/1993, arts. 59 e 60; Enunciado 8 da PGE-RJ.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from compliance_agent import tac_pago as P
from compliance_agent.padroes import _pagamento_comum as C

ID = "tac_em_curso"
_TIT = re.compile(r"^\W*(?:anexo\W*)?(?:contrato\b.{0,20}?)?termo de ajuste de contas\b(?!.*(?:minuta|\bsiga\b|publica|extrato|check))", re.I)
_MINUTA = re.compile(r"\bminuta\b", re.I)
_EXTERNO = re.compile(r"usu[aá]rio\s+externo", re.I)
_SELO = re.compile(r"\b[a-z]{0,3}s[a-z]{2,6}[dt]o\s+(?:d\S{1,2}\s+(?:forma\s+|fi\s+))?dig|validar\.?\s?iti|Dados:\s*20\d\d\.\d\d\.\d\d", re.I)
_PISO = re.compile(r"assist[eê]ncia\s+financeira\s+complementar", re.I)
_PROC = re.compile(r"(\d{6})/(\d{6})/{1,2}(\d{4})")
_NUMERO = re.compile(r"(?:termo de ajuste de contas|\bTAC\b)[^\d]{0,25}?\b(\d{1,4})\s*[./]\s*(20\d\d)\b", re.I)
# 1.085.199.96, 6.819,220,49 e 532.35781: o separador trocado ou comido pelo OCR não esconde o valor
_R = r"R\s?\$\s*(?=\d+\s?[.,])(\d{1,3}(?:\s?[.,]?\s?\d{3})*\s?[.,]?\s?\d{2})(?!\d)"
_POR_EXTENSO = re.compile(_R + r"\s*\(\s*[a-zç]", re.I)                      # o valor do termo vem sempre escrito também por extenso
_TOTAL = re.compile(r"(?:valor|total|import[aâ]ncia|montante|quantia)[^$]{0,80}?" + _R, re.I)
_FORMA = r"(?:LTDA|LIDA|S\s?[./]\s?A|S\.\s?A|EIRELI|EPP|ME)\b"
_SO_ELA = r"(?:(?!\sE\sA\s|\bCNPJ\b|CL[AÁ]USULA).)"                          # o nome não atravessa para a outra parte
_A_EMPRESA = r"\bA\s+(?:EMPRESA|PESSOA JUR[IÍ]DICA|SOCIEDADE EMPRES[AÁ]RIA)\W+(?:[AÀ] EMPRESA\W+)?"
_EMPRESA = (re.compile(rf"{_A_EMPRESA}({_SO_ELA}{{3,120}}?(?:\s{_FORMA}|LTDA\b))", re.I), re.compile(rf"{_A_EMPRESA}({_SO_ELA}{{3,120}}?)\W+NA FORMA", re.I),
            re.compile(rf"{_A_EMPRESA}({_SO_ELA}{{3,110}}?)(?:\s*[,;:]|\s*\.\s+[A-Z]|\s+(?:situad|inscrit|estabelec|COMO\b))", re.I),
            re.compile(rf"\b[Ee]\s+(?:[Aa]\s+)?([A-ZÀ-Ú0-9](?:(?!\s[Ee]\s[Aa]\s)[^,;:]){{3,90}}?\s{_FORMA})"))
_DIA = r"(\d\s?\d\s?/\s?\d\s?\d\s?/\s?2\s?0\s?\d\s?\d)"                            # a coluna estreita do quadro parte a data: «30/06/202 6»
_INTERVALO = re.compile(rf"(?<!\d){_DIA}\s*(?:a|à|á|at[eé]|e|-|–)\s*{_DIA}(?!\d)", re.I)
ANO_COM_PROCESSO_NA_OB = 2024                 # até 2023 a OB da nossa cópia vem sem o número do processo (limites_de_fonte)


def _assinado(t: str) -> bool:
    n = len(C._RE_ASS.findall(t))
    if _EXTERNO.search(t) and n:
        return True
    return not _MINUTA.search(t[:600]) and (n >= 2 or bool(_SELO.search(t)))


def _do_processo_certo(t: str, proc: str) -> bool:
    """O termo cita o próprio processo, ou não cita nenhum. Um dos três pedaços pode ter saído errado do OCR."""
    citados, meu = _PROC.findall(t), proc.split("/")
    return not citados or any(sum(a == b for a, b in zip(c, meu)) >= 2 and c[1] == meu[1] for c in citados)


def _valor(clausulas: str) -> float | None:
    vs = [int(re.sub(r"\D", "", x)) / 100 for x in _POR_EXTENSO.findall(clausulas) or _TOTAL.findall(clausulas)]
    return max(vs) if vs else None


def _periodo(objeto: str) -> str | None:
    """«11/2026» ou «03/2026 a 05/2026». Os intervalos de datas escritos mandam; sem eles, a leitura dos extratos (`tac_pago`)."""
    ds = [(a, b) for x, y in _INTERVALO.findall(objeto) if (a := C.data_br(x.replace(" ", ""))) and (b := C.data_br(y.replace(" ", ""))) and timedelta(0) <= b - a <= timedelta(days=366)]
    if ds:
        ini, fim = min(a for a, _ in ds), max(b for _, b in ds)
        ini, fim = ini.year * 12 + ini.month - 1, fim.year * 12 + fim.month - 1
    elif p := P._periodo(P._maiusculas(objeto)):
        ini, fim = p
    else:
        return None
    if fim // 12 > date.today().year:                                       # «06/2070»: ano estragado pelo OCR
        return None
    return P._mes(ini) + (f" a {P._mes(fim)}" if fim != ini else "")


def _empresa(cabeca: str) -> str | None:
    m = next((m for rx in _EMPRESA if (m := rx.search(cabeca))), None)
    return C.mascarar_cpf(re.sub(r"[\s|­]+", " ", m[1]).strip(" -–.")) if m else None


def ler_termo(titulo: str, texto: str, proc: str) -> dict | None:
    """Os dados do termo assinado deste processo, ou None. O que não se lê fica None. Função pura."""
    t = re.sub(r"\s+", " ", texto or "")
    if not _TIT.search(titulo or "") or not re.search(r"ajuste de contas|\bTAC\b", t, re.I) or not _assinado(t) or not _do_processo_certo(t, proc):
        return None
    ini = re.search(r"CL[AÁ]USULA\s+PRIMEIRA", t, re.I)
    clausulas = t[ini.start() if ini else 0:]
    fim = re.search(r"CL[AÁ]USULA\s+TERCEIRA", clausulas, re.I)
    objeto = clausulas[:fim.start() if fim else 3000]
    if _PISO.search(objeto):
        return None
    num = _NUMERO.search(titulo) or _NUMERO.search(t[:1200])
    return {"numero": f"{num[1]}/{num[2]}" if num else None, "valor": _valor(clausulas), "periodo": _periodo(objeto),
            "empresa": _empresa(t[:ini.start() if ini else 3000]), "assinado_em": C.data_do_atesto(t)}


def distintos(termos: list[dict]) -> list[dict]:
    """O termo refeito vale pela última versão; número diferente (sem número, empresa ou período diferente) é outro termo."""
    return list({t["numero"] or (t["empresa"], t["periodo"]): t for t in termos}.values())


def achado(processo: str, termos: list[dict], obs: list[dict], ate: date | None) -> dict:
    """Um achado por processo; `ate` é o dia da última OB da base."""
    valor = round(sum(t["valor"] or 0 for t in termos), 2) or None
    partes = [f"{t['doc']}: termo de ajuste de contas{' nº ' + t['numero'] if t['numero'] else ''} assinado"
              + (f" em {t['assinado_em']:%d/%m/%Y}" if t["assinado_em"] else "") + (f" com {t['empresa']}" if t["empresa"] else "")
              + (f", R$ {C.fmt(t['valor'])}" if t["valor"] else ", valor não lido") + (f", serviço de {t['periodo']}" if t["periodo"] else ", período não lido") for t in termos]
    pago = C.pago(obs)
    if pago is None:
        grau, sinal = "medio", "assinado_sem_ob"
        antigo = any(t["assinado_em"] and t["assinado_em"].year < ANO_COM_PROCESSO_NA_OB for t in termos)
        fim = f"; sem OB localizada até {f'{ate:%d/%m/%Y}' if ate else 'a data da base'}" + (" (até 2023 a OB não traz o número do processo: a falta dela não diz nada)" if antigo else "")
    else:
        legivel = all(t["valor"] for t in termos)
        bate = bool(valor) and P.MINIMO <= pago / valor <= P.MAXIMO
        grau, sinal = ("forte", "pago_sem_extrato_no_diario") if bate else ("medio", "ob_de_outro_valor" if legivel else "ob_sem_valor_do_termo")
        fim = f"; R$ {C.fmt(pago)} em {len(obs)} OB deste processo" + (
            (", o valor do termo menos retenções" if pago < valor else "") if bate else ", que não bate com o termo: conferir o que ela pagou" if legivel
            else "; o valor do termo não se leu, falta comparar")
    return {"processo": processo, "grau": grau, "sinal": sinal, "valor_do_termo": valor, "valor_pago_ob": pago, "credor": termos[0]["empresa"] or C.credor_nome(obs),
            "termos": [t["numero"] for t in termos], "prova": "; ".join(partes[:3]) + (f"; e mais {len(partes) - 3} termos" if len(partes) > 3 else "") + fim,
            "porque": ("o termo de ajuste de contas indeniza serviço prestado sem contrato que o cobrisse. Inocentes não excluídas: serviço essencial que não podia parar enquanto a "
                       "licitação corria (conferir a causa do atraso); despesa reembolsada entre órgãos públicos"),
            "fonte": "termo assinado nos autos (data/sei_arquivo) × OB do SIAFE"}


def ja_apontados(con) -> set[str]:
    """Dígitos dos processos que `pago_por_tac` já cobre, pela mesma conta que enche `tac_alvo`."""
    from compliance_agent.pessoas_tac import alvos
    return {re.sub(r"\D", "", a[0]) for a in alvos(con)}


def _ultima_ob(con) -> date | None:
    from compliance_agent.cruzamentos_intel import _ob_paga
    d = con.execute("SELECT max(substr(data_emissao, 7, 4) || substr(data_emissao, 4, 2) || substr(data_emissao, 1, 2)) FROM ob_orcamentaria_siafe "
                    f"WHERE data_emissao LIKE '__/__/____' AND {_ob_paga(con)}").fetchone()[0]
    return C.data_ymd(d[:4], d[4:6], d[6:]) if d else None


def _do_processo(pasta, man, sel) -> tuple[list[dict], dict]:
    proc = C.processo(pasta.name)
    termos = [{**r, "doc": C.numero_doc(d)} for d in sel if (r := ler_termo(str(d.get("titulo") or ""), C.ler(pasta, man, d) or "", proc.removeprefix("SEI-")))]
    return ([{"processo": proc, "termos": distintos(termos)}] if termos else []), {"processos_com_termo_assinado": int(bool(termos)), "so_minuta_ou_sem_assinatura": int(not termos)}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(_TIT, _do_processo, so, limite)
    con = C.con_ro()
    try:
        ja = ja_apontados(con)
        novos = [b for b in brutos if re.sub(r"\D", "", b["processo"]) not in ja]
        cob["ja_em_pago_por_tac"] = len(brutos) - len(novos)
        ate, obs = _ultima_ob(con), C.obs_pagas(con, [b["processo"] for b in novos]) if novos else {}
    finally:
        con.close()
    achados = [achado(b["processo"], b["termos"], obs.get(b["processo"]) or [], ate) for b in novos]
    return C.resultado(ID, cob.get("processos_com_termo_assinado", 0), cob, achados, "data/sei_arquivo × SIAFE")
