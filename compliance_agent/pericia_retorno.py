# -*- coding: utf-8 -*-
"""O retorno da perícia: o laudo do motor volta para as regras de código, para o vault e para o segundo cérebro. Sem IA.

01/01/2027, dono: «as pericias tem te mandado informacoes? escrito no vault ou algo assim? quero tudo automatizado» e «isso tem que calibrar tudo e
aplicar a todos os outros processos». Medido no dia: o caminho regra → perícia existia (`sinais_regras`), a volta não. `cerebro_ponte` só lê os laudos
antigos em arquivo; dos 351 processos com achado grave, 88 não tinham regra nenhuma acesa além da do TAC.

`rodar` lê os laudos vigentes (sem o que a conferência contestou), e para cada um:
  · escreve a nota no vault (`jfn/pericias-motor/`) e o fato no cérebro, se há achado grave com citação conferida;
  · cruza achado × regra pelo ASSUNTO (ponto da rubrica → regras que tratam dele): grave sem regra do assunto = regra que falta ou que calou;
  · cruza regra × achado: regra acesa num processo lido por inteiro em que a perícia nada viu do assunto = regra a conferir. Não é falso provado.
O resultado (`data/pericia_retorno.json`) alimenta o sensor `retorno` da automelhoria. Regra corrigida roda no acervo inteiro pela rotina `padroes`.

    python -m compliance_agent.pericia_retorno rodar
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from compliance_agent.cerebro_ponte import AVISO, DATA, VAULT, _escrever, limpar
from compliance_agent.rotina_base import gravar_json

RAIZ = Path(__file__).resolve().parents[1]
SAIDA = DATA / "pericia_retorno.json"
LIDO_INTEIRO = 0.9
TAC = ("pago_por_tac", "tac_em_curso", "tac_encomendado")
_TEMPO = ("atesto_antes_do_periodo", "atesto_depois_da_ob", "atesto_assinado_depois_da_ob", "liquidacao_antes_do_fim_do_periodo", "dezembro_pago_em_dobro", "autorizo_depois_da_ob", "ob_antes_da_entrega", "nota_de_entrega_futura_paga",
          "ratificacao_depois_da_ob")
_ENCARGO = ("darf_recolhido_com_multa_e_juros", "multa_de_tributo_recolhido_tarde", "juros_de_conta_paga_em_atraso")
# ponto da rubrica (`periciar.EIXOS`) → regras que tratam do mesmo assunto. Ponto fora daqui ainda não tem regra.
ASSUNTO = {
    "C3": ("contrato_assinado_depois_do_inicio", "ratificacao_depois_da_ob", "compra_fora_do_siafe", "contrato_acima_do_ato", "errata_sem_reabrir_prazo"),
    "C4": ("errata_sem_reabrir_prazo", "EDITAL-PRAZO", "e10.prazo_edital"),
    "C5": ("CLAUSULA-JULGADO", "fianca_de_quem_nao_e_banco"),
    "C6": ("e10.p4_fracionamento_objeto",),
    "F5": ("ato_durante_sancao",),
    "J1": ("inexigibilidade_bem_comum", "obra_dentro_da_manutencao", "carona_aderente_vedado", "carona_acima_do_limite", "contrato_acima_do_ato"),
    "J2": ("inexigibilidade_bem_comum",),
    "J3": ("emergencia_prorrogada_por_aditivo", "EMG-ESPEROU", "EMG-RECONTRATADA", "emergencia_seguida_de_tac", "emergencia_para_data_marcada", "e10.emergencia_esperou", "e10.emergencia_recontratada",
           "e10.tg_emergencial_incumbente"),
    "J4": ("aditivo_antes_do_parecer",),
    "J5": ("emergencia_prorrogada_por_aditivo", "prorrogacao_assinada_depois_do_fim", "aditivo_grande_no_primeiro_ano", "obra_renovada_como_continuo", "acrescimo_colado_no_teto", "aditivo_absorve_outro_lote", "retificacao_altera_valor", "fianca_de_quem_nao_e_banco"),
    "J7": ("conta_glosada_sem_devolucao", "parcela_paga_com_contas_em_atraso", "tac_irregularidade"),
    "O1": ("empenho_acima_do_credito",),
    "O2": ("despesa_sem_previo_empenho", "empenho_depois_da_medicao", "obra_iniciada_antes_do_empenho", "valor_empenhado_antes_de_medir",
           "empenho_acima_do_credito", "compra_fora_do_siafe"),
    "O3": ("mesma_conta_bancaria", *_TEMPO, "credor_sem_beneficiario", "e10.ob_paga_acima_liquidado"), "O4": ("prorrogacao_assinada_depois_do_fim", "contrato_assinado_depois_do_inicio", "tac_irregularidade", "emergencia_seguida_de_tac", "multa_de_tributo_recolhido_tarde", "darf_recolhido_com_multa_e_juros"), "O5": _TEMPO, "X6": _TEMPO,
    "O6": ("abatimento_fora_da_liquidacao", "nota_paga_em_dois_processos", "competencia_do_pagamento", "memoria_de_calculo_nao_fecha", "mesmo_link_cobrado_duas_vezes", "consorcio_reparte_diferente",
           "retificacao_altera_valor", "placa_cobrada_em_dois_contratos", "beneficio_para_conta_do_orgao", "e10.ob_paga_acima_liquidado",
           "conta_glosada_sem_devolucao", "icms_sobre_demanda_nao_usada", "agua_cobrada_pela_media", "custo_indevido_na_planilha_do_tac", *_ENCARGO),
    "O8": ("inss_da_nota_nao_retido", "ir_da_nota_nao_retido", "iss_declarado_retido_nao_retido", "encargo_patronal_cobrado_sem_recolher", "inss_socios", *_ENCARGO),
    "P1": ("cotacao_de_responsavel_tecnico_para_cargo_comum", "quem_recebe_cotou_na_pesquisa_do_pagamento", "pesquisa_de_precos_vencida_reusada", "preco_de_fonte_unica_interessada", "cotantes_ligados", "cotacoes_diferenca_fixa", "dupla_proporcional_em_varios_processos", "cobrado_igual_a_propria_cotacao"),
    "P2": ("item_acima_de_todas_as_cotacoes", "kit_acima_do_estimado_etp", "item_medido_acima_do_contratado", "reserva_tecnica_multiplicada", "icms_sobre_demanda_nao_usada", "custo_indevido_na_planilha_do_tac"),
    "P3": ("aditivo_grande_no_primeiro_ano", "acrescimo_colado_no_teto", "acrescimo_medido_pelo_objeto", "medicao_acima_da_ordem_de_servico", "execucao_acima_do_valor_antes_do_aditivo", "pago_acima_do_contrato", "aditivo_absorve_outro_lote",
           "faixa_de_volume_estendida"),
    "P5": ("repactuacao_acima_da_convencao", "reajuste_pedido_fora_do_prazo", "retificacao_altera_valor"),
    "S4": ("signatario_do_orgao_e_socio", "gestor_recebe_da_osc", "osc_contrata_empresa_do_dirigente", "diretor_socio", "atesta_e_recebe", "assina_pela_empresa", "diretor_na_escala", "inss_socios"),
    "S5": ("propostas_gemeas", "concorrentes_mesma_autoria", "concorrentes_mesmo_contato", "cotantes_ligados", "cotacoes_diferenca_fixa", "dupla_proporcional_em_varios_processos"),
    "X2": ("bem_pago_guardado_com_a_vendedora", "pago_inteiro_logo_apos_assinar", "servido_sempre_no_teto", "postos_pagos_acima_da_medicao", "medicao_acima_do_ritmo", "memoria_de_calculo_nao_fecha", "item_medido_acima_do_contratado", "memoria_de_outra_medicao",
           "municipio_medido_fora_do_diario", "boletim_rateado_por_igual", "reserva_tecnica_multiplicada", "mesma_equipe_em_dois_contratos",
           "marcacao_de_quadra_pela_area_cheia", "faixa_de_volume_estendida", "servico_de_obra_medido_duas_vezes", "medicao_acima_da_ordem_de_servico", "dias_medidos_acima_do_periodo",
           "atesto_antes_do_periodo", "liquidacao_antes_do_fim_do_periodo", "mrosc_atesto_contra_relatorio", "agua_cobrada_pela_media", "cobertura_cobrada_sem_data"),
    "X3": ("despesa_estranha_ao_objeto", "compra_fora_do_siafe"),
    "X4": ("mesma_pessoa_atesta_e_autoriza", "atesta_e_recebe", "atesto_sem_cargo", "assina_pela_empresa", "diretor_na_escala"),
    "X5": ("servido_sempre_no_teto", "diario_de_obra_copiado", "diario_gerado_antes_do_dia", "local_medido_sem_foto_nem_diario", "medicao_sem_verificacao_em_campo",
           "mesma_medicao_em_duas_unidades", "abastecimento_valor_repetido", "parceria_parcela_sem_prova_de_execucao", "parcela_paga_com_contas_em_atraso", "mrosc_atesto_contra_relatorio",
           "mrosc_execucao_igual_limiar", "boletim_rateado_por_igual", "despesa_estranha_ao_objeto", "mesmo_link_cobrado_duas_vezes", "memoria_de_calculo_nao_fecha",
           "marcacao_de_quadra_pela_area_cheia", "agua_cobrada_pela_media"),
    "X7": ("multa_devolvida_a_empresa", "abatimento_fora_da_liquidacao", "desconto_do_imr_nao_aplicado", "conta_glosada_sem_devolucao"),
}
# sinal da unidade ou do fornecedor, não do processo: o laudo de um processo não o confirma nem desmente
DA_UNIDADE = {"conta_da_parceria_para_a_propria_osc", "e10.c_concentracao_nicho", "e10.c_sede_fachada", "e10.p5_emergencia_recorrente", "e10.r052_pe_na_porta",
              "e10.tg_concentracao", "e10.tg_credor_estreante", "e10.tg_direta_salto", "e10.tg_ob_anulada", "e10.tg_pico_vespera", "e10.tg_tac_aceleracao"}


def regras_do_mapa() -> set[str]:
    return {r for rs in ASSUNTO.values() for r in rs} | set(TAC)


def _serio(a: dict) -> bool:
    return (a.get("grau") or 0) >= 2 and a.get("estado") == "VERIFICADO"


def assunto(a: dict) -> tuple[str, tuple[str, ...]]:
    """(assunto, regras que tratam dele). O fato «serviço sem contrato por ajuste de contas» tem regra própria, seja qual for o ponto."""
    from compliance_agent.aplicacao.estagios.periciar import empenho_tardio, fato_do_tac
    if fato_do_tac(a):
        return "TAC", TAC
    rs = ASSUNTO.get(str(a.get("ponto")), ())
    return str(a.get("ponto")), (*rs, *TAC) if empenho_tardio(a) else rs          # no TAC o empenho sai sempre depois: é o mesmo fato


def sem_rodar() -> set[str]:
    """Regras de arquivo sem resultado neste nó: a que não rodou não calou."""
    from tools.padroes_varrer import ids
    return {i for i in ids() if not (DATA / "padroes" / f"{i}.json").is_file()}


def cruzar(laudos: list[dict], acesos: dict[str, set[str]], fracos: set[tuple[str, str]] = frozenset(), sem_rodar: set[str] = frozenset()) -> dict:
    """Achado × regra nos dois sentidos. Um por processo e assunto. `fracos` = (processo, regra) em que o sinal só pede conferência: serve de
    cobertura, mas a perícia não o confirmar não diz nada contra a regra. Puro."""
    graves = cobertos = 0
    sem, regras, por = [], {}, Counter()
    for x in laudos:
        ac, vistos = acesos.get(x["processo"], set()), set()
        tocados = {r for a in x["achados"] if (a.get("grau") or 0) >= 1 for r in assunto(a)[1]}
        for a in x["achados"]:
            nome, rs = assunto(a)
            if not _serio(a) or nome in vistos:
                continue
            vistos.add(nome)
            graves += 1
            if ac & set(rs):
                cobertos += 1
                continue
            por[nome] += 1
            sem.append({"processo": x["processo"], "assunto": nome, "ponto": a.get("ponto"), "regra_existe": bool(rs), "sem_rodar": sorted(sem_rodar & set(rs)), "em": x.get("em"),
                        "doc_id": a.get("doc_id"), "descricao": limpar(a.get("descricao"))[:300], "citacao": limpar(a.get("citacao"))[:200]})
        for r in sorted(r for r in ac & regras_do_mapa() if (x["processo"], r) not in fracos):
            c = regras.setdefault(r, {"confirmou": 0, "nao_viu": 0, "lido_em_parte": 0, "conferir": []})
            if r in tocados:
                c["confirmou"] += 1
            elif (x.get("fracao") or 0) < LIDO_INTEIRO:
                c["lido_em_parte"] += 1
            else:
                c["nao_viu"] += 1
                c["conferir"].append(x["processo"])
    vistas = {r for ac in acesos.values() for r in ac}
    return {"sem_assunto": sorted(vistas - regras_do_mapa() - DA_UNIDADE), "laudos": len(laudos), "graves": graves, "cobertos": cobertos, "por_assunto": dict(por.most_common()), "sem_regra": sem, "regras": regras}


def _graves(x: dict) -> list[dict]:
    return [a for a in x["achados"] if _serio(a)]


def nota(x: dict, regras: set[str]) -> str:
    topo = ["---", "tipo: retrato", "tags: [jfn, pericia]", f"processo: {x['processo']}", "---", "", f"# Perícia {x['processo']}", "",
            f"> GERADO por `compliance_agent/pericia_retorno.py` — não editar à mão. {AVISO}", "",
            f"Laudo de {str(x['em'])[:10]}; {100 * (x.get('fracao') or 0):.0f}% do conteúdo lido. Regras de código acesas: {', '.join(sorted(regras)) or 'nenhuma'}.", ""]
    for a in _graves(x):
        topo += [f"## {a.get('ponto')} · {a.get('doc_id')}, p. {a.get('pagina')}", "", limpar(a.get("descricao")), "", f"> «{limpar(a.get('citacao'))}»", ""]
        if a.get("hipotese_inocente"):
            topo += [f"Explicação inocente a afastar: {limpar(a['hipotese_inocente'])}", ""]
    return "\n".join(topo)


def fato(x: dict) -> dict:
    g = {}
    for a in _graves(x):
        g.setdefault(a.get("ponto"), a)
    partes = "; ".join(f"{p}: {limpar(a.get('descricao'))[:220]} ({a.get('doc_id')})" for p, a in list(g.items())[:5])
    return {"chave": f"laudo-motor:{x['processo']}", "assunto": x["processo"],
            "texto": f"Perícia do motor JFN no processo {x['processo']} (laudo de {str(x['em'])[:10]}): achado grave com citação conferida nos autos. {partes}. {AVISO}"}


def ler(con) -> tuple[list[dict], dict[str, set[str]], set[tuple[str, str]]]:
    """Laudos vigentes que leram documento, sem os achados e laudos que a conferência tirou, as regras acesas em cada processo e quais só
    acenderam fraco."""
    from compliance_agent import laudos_painel as P
    from compliance_agent.aplicacao.estagios import detectar as D
    esq = D.esquema_vigente()
    fora = {p for p, (v, _) in P.vereditos(con, esq).items() if v in P.CONTRA}
    caiu, laudos = P.derrubados(con, esq), []
    for p, eixos, fr, em in con.execute(f'SELECT processo, laudo->\'eixos\', (cobertura->>\'fracao\')::float8, criado_em::text FROM "{esq}".laudos_v2 l '
                                        f"WHERE vigente AND {P._LIDO}").fetchall():
        if p not in fora:
            vivos = P.de_pe(p, eixos or {}, caiu)
            laudos.append({"processo": p, "fracao": fr, "em": em, "achados": [a for e in vivos.values() for a in (e or {}).get("achados") or []]})
    dig = {re.sub(r"\D", "", x["processo"]): x["processo"] for x in laudos}
    acesos: dict[str, set[str]] = {}
    fracos = set()
    for d, r, f in con.execute(f'SELECT processo_dig, regra, max(forca) FROM "{esq}".sinal_regra WHERE processo_dig = ANY(%s) GROUP BY 1, 2',
                               (list(dig),)).fetchall():
        acesos.setdefault(dig[d], set()).add(r)
        if f < 2:
            fracos.add((dig[d], r))
    # os detectores do E10 têm tabela própria; ligam-se pelo processo único ou pelo vínculo com vários
    for d, r, forte in con.execute(
            f'SELECT p.d, e.regra_id, bool_or(a.estado = \'INDICIO\') FROM "{esq}".execucao_regra e JOIN "{esq}".achado a ON a.execucao_regra_id = e.id '
            "CROSS JOIN LATERAL (SELECT regexp_replace(coalesce(e.processo, ''), '\\D', '', 'g') AS d UNION SELECT regexp_replace(coalesce(x->>'processo', ''), "
            "'\\D', '', 'g') FROM jsonb_array_elements(coalesce(e.resultado->'vinculo_processo'->'processos', '[]'::jsonb)) x) p "
            "WHERE a.status <> 'arquivado' AND a.estado IN ('INDICIO', 'INCERTO') AND p.d = ANY(%s) GROUP BY 1, 2", (list(dig),)).fetchall():
        acesos.setdefault(dig[d], set()).add(r)
        if not forte:
            fracos.add((dig[d], r))
    return laudos, acesos, fracos


def indice(r: dict) -> str:
    L = ["---", "tipo: retrato", "tags: [jfn, pericia, aprendizado]", "---", "", "# O que a perícia devolveu às regras", "",
         f"> GERADO por `compliance_agent/pericia_retorno.py` — não editar à mão. {AVISO}", "",
         f"{r['laudos']} laudos com leitura; {r['graves']} achados graves (um por processo e assunto); {r['cobertos']} já têm regra de código do mesmo assunto.", "",
         "## Achado grave que nenhuma regra do assunto pegou", "", "| Assunto | Processos | A regra existe? |", "|---|---:|---|"]
    existe = {x["assunto"]: "não" if not x["regra_existe"] else f"sim; sem resultado neste nó: {', '.join(x['sem_rodar'])}" if x["sem_rodar"] else "sim, e calou" for x in r["sem_regra"]}
    L += [f"| {a} | {n} | {existe[a]} |" for a, n in r["por_assunto"].items()]
    L += ["", "| Processo | Assunto | Achado |", "|---|---|---|"]
    L += [f"| [[jfn/pericias-motor/{x['processo'].replace('/', '_')}\\|{x['processo']}]] | {x['assunto']} | {' '.join(x['descricao'].split()).replace('|', '/')[:180]} |"
          for x in sorted(r["sem_regra"], key=lambda x: str(x["em"]), reverse=True) if x["assunto"] != "TAC"]
    L += ["", "## Regra acesa (médio ou forte) em processo já periciado", "", "«Não viu» = a perícia leu o processo por inteiro e nada apontou do assunto: conferir a regra; não é falso provado.", "",
          "| Regra | Confirmou | Não viu | Lido em parte |", "|---|---:|---:|---:|"]
    L += [f"| {k} | {c['confirmou']} | {c['nao_viu']} | {c['lido_em_parte']} |" for k, c in sorted(r["regras"].items(), key=lambda x: -x[1]["nao_viu"])]
    return "\n".join(L) + "\n"


def rodar(con=None) -> dict:
    from compliance_agent import cerebro_compartilhado as cerebro
    from compliance_agent.aplicacao.estagios import detectar as D
    proprio, con = con is None, con or D.conectar({})
    try:
        laudos, acesos, fracos = ler(con)
    finally:
        if proprio:
            con.close()
    if not laudos:
        raise RuntimeError("nenhum laudo lido: o que estava gravado fica como está")
    r = cruzar(laudos, acesos, fracos, sem_rodar())
    gravar_json(SAIDA, {"medido_em": datetime.now().isoformat(timespec="seconds"), **r})
    notas, fatos, reg = 0, Counter(), cerebro.conectar()
    try:
        for x in laudos:
            if not _graves(x):
                continue
            f = fato(x)
            fatos[cerebro.registrar(f["chave"], f["texto"], "semantica", f["assunto"], con=reg).split(":")[0]] += 1
            if VAULT.is_dir():
                notas += _escrever(VAULT / "jfn" / "pericias-motor" / f"{x['processo'].replace('/', '_')}.md", nota(x, acesos.get(x["processo"], set())))
        reg.commit()
    finally:
        reg.close()
    if VAULT.is_dir():
        notas += _escrever(VAULT / "jfn" / "pericia-retorno.md", indice(r))
    return {"laudos": r["laudos"], "graves": r["graves"], "cobertos": r["cobertos"], "sem_regra": len(r["sem_regra"]), "notas": notas, "cerebro": dict(fatos)}


def main(argv: list[str] | None = None) -> int:
    if (sys.argv[1:] if argv is None else argv) != ["rodar"]:
        print(__doc__, file=sys.stderr)
        return 2
    print("pericia_retorno: " + json.dumps(rodar(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
