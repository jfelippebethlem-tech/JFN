# -*- coding: utf-8 -*-
"""Perícia determinística de gastos PCRJ — detectores D7–D10.

Mesmo contrato dos detectores de emendas: risco 0–10 explícito, fonte citada,
"indício de" sempre (indício ≠ acusação), match por NOME = fraco (homônimo).
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime

logger = logging.getLogger(__name__)

# Lei 14.133/2021, art. 75, II (compras/serviços) — teto ATUALIZADO ANUALMENTE por decreto.
#
# Esta era a TERCEIRA cópia divergente do teto no projeto, e `limites_dispensa.py` avisa no
# topo: "NUNCA duplicar esta tabela em detector — importar daqui (as cópias divergentes em
# p4_fracionamento e cruzamentos_intel foram o motivo deste módulo)". A cópia tinha um único
# ano — `{2026: 62_725.68}`, comentado como "valor vigente conferido (2026)" — e estava
# errada nos dois sentidos, porque o fallback puxava esse mesmo número para TODO ano:
#
#   ano   teto usado    teto legal    efeito                      medido no acervo PCRJ
#   2024  62.725,68     59.906,02     teto ALTO  -> falso POSITIVO   46 contratos
#   2025  62.725,68     62.725,59     9 centavos a mais                0
#   2026  62.725,68     65.492,11     teto BAIXO -> falso NEGATIVO   35 contratos + 52 licitações
#
# Os alertas de fracionamento saem com severidade ALTA no painel; teto errado nos dois
# sentidos é acusar quem não devia e perder quem devia. Agora vem da fonte única, por ANO.
from compliance_agent.limites_aditivo import teto_acrescimo as _teto_acrescimo
from compliance_agent.limites_dispensa import limite_dispensa as _limite_dispensa
from compliance_agent.pcrj.formato import brl as _brl


def teto_dispensa(ano: int | None = None) -> float:
    """Teto de dispensa de COMPRAS do exercício, da fonte única `limites_dispensa`."""
    return _limite_dispensa(ano or date.today().year, "compras")


D7_JANELA_DIAS = 90
D7_MINIMO_REGISTROS = 3
D8_DIAS_RECEM_ABERTA = 180
D8_VALOR_MINIMO = 100_000.0
# art. 125: acréscimo até 25% (50% só reforma de edifício/equip.). O número vem da fonte única
# `limites_aditivo`; aqui fica como MULTIPLICADOR (1 + teto) porque a consulta compara global×inicial.
D10_LIMITE_ADITIVO = 1.0 + _teto_acrescimo(None)


def _sev(risco: int) -> str:
    return "alta" if risco >= 8 else ("media" if risco >= 5 else "baixa")


def _achado(detector: str, risco: int, titulo: str, descricao: str, evidencias: dict) -> dict:
    return {"detector": detector, "risco": max(0, min(10, risco)), "titulo": titulo,
            "descricao": descricao, "evidencias": evidencias}


def _data(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


# ── D7 — fracionamento de despesa ────────────────────────────────────────────
# ── ESFERA: a tabela `pcrj_contratos` NÃO é só da Prefeitura ─────────────────────────────────────────
# Medido em 20/11/2026: 82.461 contratos federais e 19.947 do Estado contra 2.588 da Prefeitura. O D11 já
# filtrava (19/11); D7, D8, D10 e D12 varriam a tabela inteira e gravavam o resultado como "perícia de
# gastos da Prefeitura" — 803 dos 1.010 alertas de fracionamento eram de órgão federal e 173 do Estado.
# A esfera vem da régua única (`esfera_orgao`, via `pcrj.esfera`), nunca do nome da tabela.
ESFERA_DA_PERICIA = "municipal-rio"
# Detectores cujo universo é a despesa/folha da PRÓPRIA Prefeitura (CGM + contracheque): municipais na fonte.
_DETECTORES_DE_FONTE_MUNICIPAL = frozenset({"d9_socio_na_folha"})


def _orgaos_da_esfera(con, esfera: str = ESFERA_DA_PERICIA) -> list[str]:
    """CNPJs de órgão de `pcrj_contratos` que a régua única classifica na esfera pedida."""
    from compliance_agent.pcrj.esfera import classificar_esfera
    orgaos = con.execute("select distinct orgao_cnpj, coalesce(orgao_nome,'') from pcrj_contratos "
                         "where orgao_cnpj is not null").fetchall()
    return sorted({o[0] for o in orgaos if classificar_esfera(o[1], o[0]) == esfera})


def _filtro_orgaos(con, coluna: str = "orgao_cnpj", esfera: str = ESFERA_DA_PERICIA) -> tuple[str, tuple]:
    """(trecho SQL, parâmetros) que restringe a consulta aos órgãos da esfera. Sem órgão da esfera na base
    o trecho é falso: zero linha, não a tabela inteira."""
    alvo = _orgaos_da_esfera(con, esfera)
    if not alvo:
        return "0", ()
    return f"{coluna} in ({','.join('?' * len(alvo))})", tuple(alvo)


def esfera_do_alerta(ev: dict) -> str:
    """Esfera do órgão de um alerta `pcrj_*` JÁ GRAVADO, pela evidência: `orgao_cnpj` (gravado desde
    20/11/2026), `orgao` do fracionamento ou o CNPJ que abre o número de controle do PNCP. "" quando a
    evidência não identifica o órgão (alerta antigo de rede societária/co-endereço) — sem prova não se afirma."""
    import re as _re
    from compliance_agent.pcrj.esfera import classificar_esfera
    ev = ev or {}
    controles = [ev.get("controle")] + list(ev.get("controles_pncp") or [])[:1]
    for bruto in (ev.get("orgao_cnpj"), ev.get("orgao"), *controles):
        d = _re.sub(r"\D", "", str(bruto or "").split("-")[0])
        if len(d) == 14:
            return classificar_esfera("", d)
    return ""


def alerta_e_da_prefeitura(detector: str, ev: dict) -> bool:
    """O alerta pode ser exibido como achado da Prefeitura do Rio? Detector de fonte municipal (D9) sim;
    os que leem `pcrj_contratos` só com órgão PROVADO municipal-rio — alerta sem órgão na evidência fica de
    fora até a próxima corrida regravá-lo com `orgao_cnpj`."""
    if detector in _DETECTORES_DE_FONTE_MUNICIPAL:
        return True
    return esfera_do_alerta(ev) == ESFERA_DA_PERICIA


# subtipo da evidência → detector de EXIBIÇÃO (corrige o histórico em que o aditivo estourado saía sob o
# código d10 — duas análises num rótulo, antes do split do D11)
_SUBTIPO_DETECTOR = {"fracionamento": "d7_fracionamento", "recem_aberta": "d8_credor_recem_aberto",
                     "socio_folha": "d9_socio_na_folha", "rede_socios": "d10_rede_concorrentes",
                     "aditivo_estourado": "d11_aditivo_estourado", "coendereco": "d12_coendereco_concorrentes"}


def agrupar_alertas(rows: list[dict], limite: int = 40) -> dict:
    """Alertas `pcrj_*` gravados → o que a aba da Prefeitura mostra. `rows`: {tipo, severidade, titulo,
    descricao, evidencias(JSON)} já deduplicados e ordenados.

    · só entra alerta de órgão PROVADO municipal do Rio (`alerta_e_da_prefeitura`); o resto é contado em
      `fora_da_esfera` por detector e esfera ("sem_prova" = evidência antiga sem órgão) — nada some calado;
    · `detectores` = TOTAL de alertas da Prefeitura por detector; `exibidos` = quantos vão na lista (≤ limite).
      Antes a contagem era o tamanho da lista cortada: 1.010 fracionamentos apareciam como "40".
    """
    import json as _json
    achados: dict[str, list] = {}
    total: dict[str, int] = {}
    fora: dict[str, dict[str, int]] = {}
    for r in rows:
        try:
            ev = _json.loads(r.get("evidencias") or "{}")
        except ValueError:
            ev = {}
        if not isinstance(ev, dict):
            ev = {}
        det = _SUBTIPO_DETECTOR.get(ev.get("subtipo") or "", str(r.get("tipo") or "").replace("pcrj_", ""))
        if not alerta_e_da_prefeitura(det, ev):
            esf = esfera_do_alerta(ev) or "sem_prova"
            fora.setdefault(det, {})[esf] = fora.setdefault(det, {}).get(esf, 0) + 1
            continue
        total[det] = total.get(det, 0) + 1
        if len(achados.setdefault(det, [])) < limite:
            achados[det].append({"detector": det, "severidade": r.get("severidade"), "titulo": r.get("titulo"),
                                 "descricao": r.get("descricao"), "evidencias": ev})
    n_fora = sum(n for d in fora.values() for n in d.values())
    return {"achados": achados, "detectores": total, "exibidos": {d: len(v) for d, v in achados.items()},
            "fora_da_esfera": fora,
            "nota_esfera": (f"{n_fora} alerta(s) gravado(s) ficaram FORA desta aba: órgão federal, do Estado ou "
                            "sem órgão identificado na evidência (corrida anterior a 20/11/2026). A tabela "
                            "pcrj_contratos guarda contratos de todas as esferas; aqui só entra órgão municipal "
                            "do Rio provado pelo CNPJ." if n_fora else "")}


def d7_fracionamento(con, teto: float | None = None,
                     janela_dias: int = D7_JANELA_DIAS,
                     minimo: int = D7_MINIMO_REGISTROS) -> list[dict]:
    """≥3 empenhos/contratos ABAIXO do teto de dispensa, mesmo credor+órgão,
    em janela de 90 dias, cuja SOMA ultrapassa o teto — o padrão clássico de
    fatiar para fugir de licitação (Lei 14.133, art. 75 §1º).

    O teto é o **do ano da contratação**, não um valor único. Antes um número só era
    aplicado a todos os exercícios, e ele era o de 2025 rotulado como 2026 — resultado
    medido: **46 contratos de 2024 entravam indevidamente** (teto alto demais) e **35
    contratos + 52 licitações de 2026 sumiam** (teto baixo demais). Trocar só a constante
    para a de 2026 teria PIORADO 2024, porque o teto sobe a cada ano — por isso a
    comparação é por exercício, com `limite_dispensa` (inclusive a regra de ano fora da tabela).

    `teto` explícito continua aceito e passa a valer para todos os anos (compatibilidade e
    cenário de teste); `None` = por ano, que é o correto em produção.
    """
    onde, alvo = _filtro_orgaos(con)          # só órgão municipal do Rio (a tabela guarda federal e Estado)
    rows = con.execute(f"""
        select orgao_cnpj, coalesce(orgao_nome,'') as orgao_nome,
               fornecedor_documento, coalesce(fornecedor_nome,'') as fornecedor_nome,
               data_assinatura, valor_global, numero_controle_pncp
        from pcrj_contratos
        where valor_global > 0 and data_assinatura is not null
          and {onde}
        order by orgao_cnpj, fornecedor_documento, data_assinatura""", alvo).fetchall()
    grupos: dict[tuple, list] = {}
    for r in rows:
        d = _data(r["data_assinatura"])
        if not d:
            continue
        teto_ano = teto if teto is not None else teto_dispensa(d.year)
        if r["valor_global"] < teto_ano:
            grupos.setdefault((r["orgao_cnpj"], r["fornecedor_documento"]), []).append((d, r, teto_ano))
    achados = []
    for (orgao, forn), itens in grupos.items():
        itens.sort(key=lambda x: x[0])
        ini = 0
        melhor: list | None = None
        for fim in range(len(itens)):
            while (itens[fim][0] - itens[ini][0]).days > janela_dias:
                ini += 1
            janela = itens[ini:fim + 1]
            if len(janela) >= minimo and (melhor is None or len(janela) > len(melhor)):
                melhor = janela
        if not melhor:
            continue
        soma = sum(r["valor_global"] for _, r, _ in melhor)
        # o teto da JANELA é o do exercício em que ela começa — comparar a soma contra um teto
        # de outro ano era parte do mesmo erro.
        teto_janela = melhor[0][2]
        if soma <= teto_janela:
            continue        # fatias que nem somadas passam do teto não indicam fuga
        r0 = melhor[0][1]
        # A severidade vinha SÓ da contagem: cinco contratações somando 1,05× o teto pesavam igual
        # a cinco somando 3×. Medido em 2026-08-09 nos 698 alertas com teto legível — mediana
        # 1,70×, p75 2,41×, máximo 16,56× (143 contratações) — o excesso separa bem e a contagem
        # sozinha não. Agora o quanto passou do teto também conta, e o caso RENTE ao teto não
        # ocupa a faixa ALTA: passar 4% do limite é fato jurídico, mas não é a fila do fiscal.
        excesso = soma / teto_janela if teto_janela else 1.0
        # O EXCESSO MANDA, a contagem acompanha. A fórmula anterior dava até +4 pela CONTAGEM de
        # contratos e só +1 pelo excesso: com mediana de 8 contratos o termo saturava e **451 dos
        # 451** alertas saíam com severidade alta, do rente ao teto ao 21×. Fila de uma coisa só
        # não é fila — é lista. Medido em 2026-08-10: soma mediana R$ 142.086,45 sobre teto de
        # R$ 65.492,11 (2,2×), com 186 alertas a menos de 2× e 32 acima de 5×.
        # Quem decide a gravidade é o quanto se passou do LIMITE LEGAL; a contagem de contratos
        # corrobora o desenho do fracionamento, mas 20 compras de R$ 3 mil não são mais graves que
        # 4 de R$ 60 mil.
        risco = 5
        # A curva do excesso vai até +4 porque o teste da casa (2026-08-09) fixa o caso que importa:
        # CINCO fatias somando 3× o teto TÊM de ocupar a faixa alta. A minha primeira curva parava
        # em +2 nesse ponto e devolvia 7 — conservadora demais para um fracionamento que triplica o
        # limite legal. Referência medida: mediana 1,70×, p75 2,41×, máximo 16,56×.
        risco += (4 if excesso >= 5 else 3 if excesso >= 3 else
                  2 if excesso >= 2 else 1 if excesso >= 1.5 else 0)
        risco += 2 if len(melhor) >= 12 else 1 if len(melhor) >= 6 else 0
        risco = min(9, risco)
        if excesso < 1.2:
            risco = min(risco, 7)          # 7 = média; nada é escondido, só reordenado
        achados.append(_achado(
            "d7_fracionamento", risco,
            f"Fracionamento — {r0['fornecedor_nome'] or forn} × {r0['orgao_nome'] or orgao}",
            f"Indício de fracionamento de despesa: {len(melhor)} contratações do credor "
            f"{r0['fornecedor_nome'] or forn} (doc. {forn}) pelo órgão "
            f"{r0['orgao_nome'] or orgao} em ≤{janela_dias} dias, todas abaixo do teto de "
            f"dispensa de {r0['data_assinatura'][:4]} (R$ {_brl(teto_janela)}), somando R$ {_brl(soma)} — soma acima do teto "
            f"sugere fuga de licitação (Lei 14.133/2021, art. 75 §1º). "
            f"(fonte: PNCP, contratos/empenhos publicados)",
            {"subtipo": "fracionamento", "orgao": orgao, "orgao_cnpj": orgao, "esfera": ESFERA_DA_PERICIA,
             "fornecedor": forn,
             "n_contratos": len(melhor), "soma": soma,
             "controles_pncp": [r["numero_controle_pncp"] for _, r, _ in melhor]}))
    return achados


# ── D8 — credor recém-aberto ganhando valor relevante ───────────────────────
def _consulta_minhareceita(cnpj: str) -> dict | None:
    import httpx
    try:
        r = httpx.get(f"https://minhareceita.org/{cnpj}", timeout=30)
        if r.status_code == 200:
            return r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("d8: minhareceita INDISPONÍVEL p/ %s: %s", cnpj, e)
    return None


def d8_credor_recem_aberto(con, consulta_cnpj=None, dias: int = D8_DIAS_RECEM_ABERTA,
                           valor_minimo: float = D8_VALOR_MINIMO, top: int = 60) -> list[dict]:
    """Todos os credores acima do mínimo. `top` limita só as consultas à internet de quem não está na base: como corte
    da lista, deixava 623 credores sem teste e sem aviso, e empresa nova costuma ser a pequena (25/12/2026)."""
    consulta_cnpj = consulta_cnpj or _consulta_minhareceita
    # "firmava contratação com a PCRJ": primeiro contrato, soma e contagem SÓ dos órgãos municipais do Rio.
    # Sem o filtro, contrato federal entrava na soma e na data (o alerta de maior valor, R$ 289,9 mi, era de
    # consórcio sem contrato municipal).
    onde, alvo = _filtro_orgaos(con)
    rows = con.execute(f"""
        select fornecedor_documento, coalesce(fornecedor_nome,'') as fornecedor_nome,
               min(data_assinatura) as primeiro, sum(valor_global) as total, count(*) as n,
               min(orgao_cnpj) as orgao_cnpj
        from pcrj_contratos
        where length(fornecedor_documento) = 14 and data_assinatura is not null and {onde}
        group by 1 having total >= ? order by total desc""",
        alvo + (valor_minimo,)).fetchall()
    # cadastro LOCAL primeiro (tabela empresas, backfill diário): quando a minhareceita cai,
    # o D8 inteiro zerava silenciosamente — 1.820 fornecedores têm data_abertura local
    from compliance_agent.receita_credor import data_receita

    def _abertura_local(doc: str) -> str | None:
        # `receita_credor` primeiro: traz a abertura da EMPRESA (filial nova de empresa antiga não é recém-aberta)
        for sql in ("SELECT abertura_empresa FROM receita_credor WHERE cnpj=? AND abertura_empresa IS NOT NULL",
                    "SELECT data_abertura FROM empresas WHERE cnpj=? AND data_abertura IS NOT NULL"):
            try:
                r = con.execute(sql, (doc,)).fetchone()
            except sqlite3.OperationalError:    # tabela pode não existir num banco parcial
                continue
            if r:                               # a Receita grava AAAAMMDD; `empresas`, AAAA-MM-DD
                d = data_receita(r[0])
                return d.isoformat() if d else None
        return None

    achados = []
    consultas = sem_data = 0
    for r in rows:
        local = _abertura_local(r["fornecedor_documento"])
        if local:
            info = {"data_inicio_atividade": local}
        else:
            info = consulta_cnpj(r["fornecedor_documento"]) if consultas < top else None
            consultas += 1
        if not info:
            sem_data += 1
            continue        # INDISPONÍVEL — contado na cobertura; não vira "limpo"
        abertura = _data(str(info.get("data_inicio_atividade") or ""))
        primeiro = _data(r["primeiro"])
        if not abertura or not primeiro:
            continue
        idade = (primeiro - abertura).days
        if idade < 0 or idade > dias:
            continue
        risco = 8 if idade <= 90 else 7
        achados.append(_achado(
            "d8_credor_recem_aberto", risco,
            f"Credor recém-aberto — {r['fornecedor_nome'] or r['fornecedor_documento']}",
            f"Indício de credor sem histórico: {r['fornecedor_nome']} "
            f"(CNPJ {r['fornecedor_documento']}) foi aberto em {abertura:%d/%m/%Y} e "
            f"{idade} dias depois já firmava contratação com a PCRJ "
            f"({primeiro:%d/%m/%Y}); soma R$ {_brl(r['total'])} em {r['n']} registro(s). "
            f"(fontes: PNCP + Receita Federal via minhareceita.org)",
            {"subtipo": "recem_aberta", "cnpj": r["fornecedor_documento"],
             "orgao_cnpj": r["orgao_cnpj"], "esfera": ESFERA_DA_PERICIA,
             "idade_dias": idade, "total": r["total"]}))
    d8_credor_recem_aberto.cobertura = f"{len(rows) - sem_data} de {len(rows)} credor(es) com data de abertura" + (
        f"; {sem_data} INDISPONÍVEL, não limpo" if sem_data else "")
    return achados


# ── D9 — sócio de credor ∈ folha municipal ──────────────────────────────────
def _folha_padrao() -> dict[str, dict]:
    """nome_norm → {orgao, cargo, fonte, cpf, tipo_folha, n_pessoas} da competência mais recente da folha PCRJ.

    A folha da Prefeitura (contracheque, ArquivoTC*.csv) NÃO publica CPF — só NOME, MATRÍCULA, SIGLA_UA,
    TIPO_FOLHA e valores (cabeçalho conferido em 20/11/2026). `cpf` vai vazio e a régua de identidade declara
    o INDETERMINADO. `n_pessoas` = matrículas distintas com o nome (teto: uma pessoa pode ter 2 vínculos)."""
    from compliance_agent.pcrj.db import conectar as conectar_folha
    from compliance_agent.pcrj.folha_pref import eh_ativo
    fol = conectar_folha()
    comp = fol.execute("select max(competencia) from pcrj_folha_pref").fetchone()[0]
    out: dict[str, dict] = {}
    for nn, orgao, mat, tipo in fol.execute("""select nome_norm, orgao, matricula, tipo_folha from pcrj_folha_pref
                                               where competencia = ?""", (comp,)):
        h = out.setdefault(nn, {"orgao": orgao, "cargo": "", "fonte": "pcrj_folha_pref", "cpf": "",
                                "competencia": comp, "tipo_folha": tipo, "_mats": set()})
        h["_mats"].add(mat)
        if not eh_ativo(tipo):      # algum vínculo de aposentado/pensionista: a faixa etária não descarta
            h["tipo_folha"] = tipo
    for h in out.values():
        h["n_pessoas"] = len(h.pop("_mats"))
    return out


def d9_socio_na_folha(con, folha_norm: dict[str, dict] | None = None) -> list[dict]:
    """QSA dos credores PCRJ × folha municipal por nome normalizado, com selo de `identidade_pessoa`:
    HOMÔNIMO → não alerta; VERIFICADO/PROVÁVEL → alerta mais forte; INDETERMINADO (folha sem CPF) →
    indício só-nome, declarando o dado que falta."""
    # O VÍNCULO TEM DE SER VIGENTE NO EXERCÍCIO. Sócio que entrou no quadro depois da despesa não
    # descreve a despesa — é a mesma lição do E.3.2 (`screen_coparticipacao_relacionados`), onde o
    # filtro de `data_entrada` derrubou os dois maiores pares da lista. Medido em 2026-08-10 sobre
    # 209.559 pares (despesa, sócio): **84.365 (40,3%) têm o sócio entrando DEPOIS** do exercício,
    # com vão de até 7 anos. `min(data_entrada)` contra `max(exercicio)`: basta ter sido sócio em
    # ALGUM exercício em que o credor recebeu — critério conservador, que não derruba o indício por
    # detalhe de data, mas separa quem não podia estar lá.
    # IDENTIDADE (20/11/2026): 189 de 506 vereditos da triagem = provável FP, quase todos "só o nome". O par
    # passa pela régua única `identidade_pessoa` (CPF posicional, prevalência, faixa etária). QSA sem as
    # colunas (base parcial) → SEM DADO, nunca erro.
    cols = {c[1] for c in con.execute("pragma table_info(socios_receita)")}
    rows = con.execute("""
        select s.nome_norm, s.nome_socio, s.cnpj_basico,
               d.credor_nome, d.credor_documento, sum(d.pago) as pago,
               max(cast(d.exercicio as integer)) as ultimo_exercicio,
               min(substr(coalesce(s.data_entrada,''), 1, 4)) as entrada_ano,
               {doc} as doc_socio, {faixa} as faixa_etaria
        from pcrj_despesa d
        join socios_receita s
          on length(d.credor_documento) = 14
         and s.cnpj_basico = substr(d.credor_documento, 1, 8)
        group by s.nome_norm, s.cnpj_basico, d.credor_documento""".format(
        doc="max(s.doc_socio)" if "doc_socio" in cols else "''",
        faixa="max(s.faixa_etaria)" if "faixa_etaria" in cols else "''")).fetchall()
    if not rows:
        return []                       # sem QSA×credor não há o que cruzar
    if folha_norm is None:
        folha_norm = _folha_padrao()    # 12M linhas → só carrega se precisar
    from compliance_agent import identidade_pessoa as IP
    from compliance_agent.pcrj.folha_pref import eh_ativo
    n_qsa: dict[str, int] = {}
    achados = []
    for r in rows:
        # guard anti-homônimo: nome com <3 tokens (JOAO SILVA) gera ruído em massa
        # na folha de ~200k servidores — só nome completo entra no match
        if len((r["nome_norm"] or "").split()) < 3:
            continue
        hit = folha_norm.get(r["nome_norm"])
        if not hit:
            continue
        if r["nome_norm"] not in n_qsa:
            n_qsa[r["nome_norm"]] = (con.execute("select count(distinct doc_socio) from socios_receita "
                                                 "where nome_norm=?", (r["nome_norm"],)).fetchone()[0] or 2
                                     if "doc_socio" in cols else 2)    # sem dado → "comum" (conservador)
        tipo = hit.get("tipo_folha") or ""
        sel = IP.classificar(doc_qsa=r["doc_socio"], cpf_folha=hit.get("cpf"),
                             fonte_folha=hit.get("fonte") or "pcrj_folha_pref",
                             n_folha_nome=hit.get("n_pessoas") or 2, n_qsa_nome=n_qsa[r["nome_norm"]],
                             faixa_etaria=r["faixa_etaria"], competencia=hit.get("competencia"),
                             vinculo=tipo if eh_ativo(tipo) else f"PENSIONISTA/APOSENTADO ({tipo})")
        if sel["selo"] == IP.HOMONIMO:
            continue                    # mesmo nome, outra pessoa (motivo na régua) — não é achado
        por_cpf = sel["selo"] in (IP.VERIFICADO, IP.PROVAVEL)
        ent, ult = str(r["entrada_ano"] or ""), r["ultimo_exercicio"]
        posterior = bool(ent.isdigit() and ult and int(ent) > int(ult))
        # 20/11/2026: 21 dos 189 FP da triagem eram credor com R$ 0,00 pago — sem dinheiro não há conflito na despesa
        sem_pago = not (r["pago"] or 0) > 0
        risco = 3 if (posterior or sem_pago) else (7 if sel["selo"] == IP.VERIFICADO else 6 if por_cpf else 5)
        vinculo_txt = (f"está na folha municipal com identidade {sel['selo']} — {sel['motivo']} "
                       f"(lotação {hit.get('orgao') or 'n/d'}). Confirmar matrícula e data do vínculo "
                       f"antes de qualquer uso." if por_cpf else
                       f"tem HOMÔNIMO na folha municipal (lotação {hit.get('orgao') or 'n/d'}). Match "
                       f"somente por nome normalizado — homônimo é possível. {sel['motivo']} Confirmar "
                       f"CPF/matrícula antes de qualquer uso.")
        achados.append(_achado(
            "d9_socio_na_folha", risco,
            # o CREDOR entra no título: o mesmo sócio em três credores distintos são três achados,
            # e com título só do nome eles colapsavam num só (dedup do gravador + poda por título)
            ("Sócio POSTERIOR de credor na folha — " if posterior else "Sócio de credor na folha — ")
            + f"{r['nome_socio']} × {(r['credor_nome'] or r['credor_documento'])[:44]}",
            (f"NÃO é acusação — não descreve a despesa: o vínculo societário começou em {ent}, depois do último "
             f"exercício com pagamento ({ult}). " if posterior else
             "NÃO é acusação — o credor não tem pagamento da PCRJ (R$ 0,00 pago). " if sem_pago else "")
            + f"Indício de conflito: {r['nome_socio']}, sócio do credor {r['credor_nome']} "
            f"(CNPJ {r['credor_documento']}, R$ {_brl(r['pago'])} pagos pela PCRJ), "
            + vinculo_txt + " (fontes: Open_Data_Empenhos CGM + QSA Receita + "
            "folha PCRJ via contracheque)",
            {"subtipo": "socio_folha", "socio": r["nome_socio"],
             "credor": r["credor_documento"], "lotacao": hit.get("orgao"),
             "match_tipo": "CPF" if por_cpf else "NOME", "identidade": sel["selo"],
             "identidade_motivo": sel["motivo"], "identidade_falta": sel["falta"],
             "entrada_socio_ano": ent or None,
             "ultimo_exercicio": ult, "vinculo_posterior": posterior}))
    return achados


# ── D10 — rede societária entre fornecedores do mesmo órgão ─────────────────
def d10_rede_concorrentes(con) -> list[dict]:
    achados = []
    onde, alvo = _filtro_orgaos(con, "c.orgao_cnpj")     # só órgão municipal do Rio
    # mesmo sócio (nome_norm ou CPF) em ≥2 fornecedores do MESMO órgão no ano
    rows = con.execute(f"""
        select c.orgao_cnpj, coalesce(c.orgao_nome,'') as orgao_nome, c.ano,
               s.nome_norm, s.nome_socio, s.doc_socio,
               group_concat(distinct c.fornecedor_documento) as fornecedores,
               group_concat(distinct c.fornecedor_nome) as nomes
        from pcrj_contratos c
        join socios_receita s
          on length(c.fornecedor_documento) = 14
         and s.cnpj_basico = substr(c.fornecedor_documento, 1, 8)
        -- O vínculo tem de existir NA ÉPOCA do contrato. O QSA é um retrato de hoje, e sem este
        -- corte o detector acusava rede societária que ainda não existia: medido em 2026-08-09,
        -- 54 dos 649 alertas (8,3%) apoiavam-se em sócio que entrou na empresa DEPOIS do ano do
        -- contrato — inclusive o par ROMA×MEDKA em 2024, cujo administrador comum só chegou em
        -- março de 2026. Mesma lição de `situacao-cadastral-vigencia-na-data`. O teto é o fim do
        -- ano (a tabela só tem o ano), o que é generoso de propósito: na dúvida, mantém o alerta.
         and (length(coalesce(s.data_entrada,'')) <> 8
              or s.data_entrada <= cast(c.ano as text) || '1231')
        where {onde}
        group by c.orgao_cnpj, c.ano, s.nome_norm,
                 case when s.doc_socio != '' then s.doc_socio else s.nome_norm end
        having count(distinct substr(c.fornecedor_documento, 1, 8)) >= 2""", alvo).fetchall()
    for r in rows:
        forte = bool(r["doc_socio"])
        # RAIZ ≠ ESTABELECIMENTO. O `having` conta raízes (grupos econômicos), mas a evidência
        # listava CNPJs de 14 dígitos — com filiais. Medido em 2026-08-10: um achado exibia
        # "30 fornecedores" para uma pessoa que está em DUAS raízes; eram 30 estabelecimentos de 2
        # grupos. Quem lê entende 30 empresas concorrentes, que é impressão falsa e muito mais
        # grave que o fato. A gravidade mora na RAIZ; o estabelecimento só diz por onde o contrato
        # entrou.
        cnpjs = [c for c in (r["fornecedores"] or "").split(",") if c]
        raizes = sorted({c[:8] for c in cnpjs})
        achados.append(_achado(
            "d10_rede_concorrentes", 7 if forte else 5,
            # O título é a IDENTIDADE do achado: é por ele que o gravador dedupa e a poda decide o
            # que morreu. Sem órgão e ano, catorze achados distintos do mesmo sócio colapsavam num
            # título só — a dedup nunca os separou e a poda não conseguia retirar o anacrônico de
            # 2024 sem levar junto o legítimo de 2026.
            f"Rede societária — {r['nome_socio']} em {len(raizes)} fornecedores de "
            f"{(r['orgao_nome'] or r['orgao_cnpj'])[:40]} ({r['ano']})",
            f"Indício de rede entre fornecedores: {r['nome_socio']} figura no QSA de "
            f"{len(raizes)} grupo(s) econômico(s) distinto(s)"
            + (f" — {len(cnpjs)} estabelecimentos, contando filiais" if len(cnpjs) > len(raizes)
               else "")
            + f" ({r['nomes']}) contratados pelo mesmo órgão "
            f"({r['orgao_nome'] or r['orgao_cnpj']}) em {r['ano']} — padrão compatível com "
            f"concorrência fictícia (checar se disputaram os mesmos certames)."
            + ("" if forte else " Match por NOME normalizado — homônimo possível.")
            + " (fontes: PNCP + QSA Receita local)",
            {"subtipo": "rede_socios", "socio": r["nome_socio"], "ano": r["ano"],
             "orgao_cnpj": r["orgao_cnpj"], "esfera": ESFERA_DA_PERICIA,
             "n_grupos": len(raizes), "grupos": raizes,
             "n_estabelecimentos": len(cnpjs),
             "fornecedores": cnpjs,
             "match_tipo": "CPF" if forte else "NOME"}))
    return achados


# ── D11 — aditivo acima do limite do art. 125 ────────────────────────────────
# (vivia DENTRO do d10 sob o MESMO código de detector — duas análises num rótulo só
# confundiam contagem, KPI e ficha; split 2026-07-18, subtipo preservado p/ compat)
#
# REFEITO 2026-11-19 (pedido do dono: "verifique o pcrj d11 aditivo estourado"). Medido antes:
# 28 achados, NENHUM da Prefeitura — o detector varria a `pcrj_contratos` inteira, que guarda
# federal (Fiocruz, MPT da Paraíba, de Alagoas, do Paraná…) e Estado; 25 dos 28 eram
# `valor_global − valor_inicial` sem termo nenhum (no PNCP o global é o valor do período, e
# empenho anual estimado sai com global 10× o inicial) e os 3 "confirmados" eram falsos (termo de
# outro contrato; termo que declara 25%; 26,4% pelo inicial cru contra 25% sobre o atualizado).
# E a Prefeitura não tinha UM termo coletado: a fase de termos do coletor só olhava o Estado, e o
# feed municipal nunca atualiza o global — o pré-filtro `global > inicial × 1,25` era cego para ela.
# Agora: universo = esfera municipal-Rio; a decisão vem de `limites_aditivo.avaliar_contrato`
# (fonte única, a mesma do intel do Estado); alerta só sai VERIFICADO (prova no termo).
_ESFERA_D11 = "municipal-rio"


def _contratos_da_esfera(con, esfera: str) -> list:
    alvo = _orgaos_da_esfera(con, esfera)
    if not alvo:
        return []
    cols = {r[1] for r in con.execute("PRAGMA table_info(pcrj_contratos)")}
    chk = "coalesce(aditivos_checados,0)" if "aditivos_checados" in cols else "0"
    marcas = ",".join("?" * len(alvo))
    return con.execute(f"""
        select numero_controle_pncp, ano, orgao_cnpj, coalesce(orgao_nome,'') as orgao_nome,
               coalesce(unidade,'') as unidade, fornecedor_documento,
               coalesce(fornecedor_nome,'') as fornecedor_nome, coalesce(objeto,'') as objeto,
               coalesce(tipo,'') as tipo, valor_inicial, valor_global, data_assinatura,
               vigencia_fim, coalesce(num_aditivos,0) as num_aditivos, {chk} as termos_checados
        from pcrj_contratos where orgao_cnpj in ({marcas})""", alvo).fetchall()


def d11_avaliacao(con, esfera: str = _ESFERA_D11,
                  limite_aditivo: float = D10_LIMITE_ADITIVO) -> dict:
    """Avaliação contrato a contrato (VERIFICADO / PENDENTE) + cobertura dos termos — alimenta o
    alerta (só VERIFICADO) e a tela do D11 (`/api/pcrj/aditivos`)."""
    from compliance_agent.limites_aditivo import avaliar_contrato

    contratos = _contratos_da_esfera(con, esfera)
    por_contrato: dict[str, list[dict]] = {}
    try:
        for a in con.execute("select * from contrato_aditivo"):
            por_contrato.setdefault(a["numero_controle_pncp"], []).append(dict(a))
    except Exception as exc:  # noqa: BLE001 — sem a tabela, termos viram INDISPONÍVEL (não zero)
        logger.debug("contrato_aditivo indisponível no d11: %s", exc)
        por_contrato = None

    itens, cont = [], {"VERIFICADO": 0, "PENDENTE": 0, "DENTRO_DO_LIMITE": 0, "INDISPONIVEL": 0}
    n_decl = n_chk = n_com_termo = 0
    for r in contratos:
        ads = (por_contrato or {}).get(r["numero_controle_pncp"]) or []
        n_decl += r["num_aditivos"] > 0
        n_chk += bool(r["termos_checados"] or ads)
        n_com_termo += bool(ads)
        vi, vg = r["valor_inicial"] or 0, r["valor_global"] or 0
        if not ads and not (vi > 0 and vg > vi * limite_aditivo):
            continue
        av = avaliar_contrato(vi, ads, r["objeto"], valor_global=vg,
                              termos_coletados=bool(r["termos_checados"]))
        cont[av["estado"]] += 1
        if av["estado"] in ("VERIFICADO", "PENDENTE"):
            itens.append({"controle": r["numero_controle_pncp"], "ano": r["ano"],
                          "orgao": r["unidade"] or r["orgao_nome"] or r["orgao_cnpj"],
                          "orgao_cnpj": r["orgao_cnpj"],
                          "fornecedor": r["fornecedor_nome"] or r["fornecedor_documento"],
                          "fornecedor_documento": r["fornecedor_documento"],
                          "objeto": r["objeto"][:300], "tipo_instrumento": r["tipo"],
                          "data_assinatura": r["data_assinatura"], "vigencia_fim": r["vigencia_fim"],
                          "valor_inicial": vi, "valor_global": vg, "num_aditivos": r["num_aditivos"],
                          # pagamento POR CONTRATO não tem fonte: a despesa CGM é por credor e
                          # para em 2023; o PNCP não liga contrato a pagamento. Declarado, não zero.
                          "pago": None, "pago_estado": "INDISPONIVEL",
                          "pago_motivo": "sem fonte de pagamento por contrato na Prefeitura "
                                         "(despesa CGM é por credor e cobre 2019–2023)",
                          "prova": (f"PNCP — contrato {r['numero_controle_pncp']}"
                                    + (f", {len(ads)} termo(s) aditivo(s)" if ads else
                                       ", sem termo aditivo coletado")),
                          **{k: av[k] for k in ("estado", "motivos", "resumo", "pct", "pct_global",
                                                "teto", "teto_pct", "tipo_objeto", "ato",
                                                "acrescimo", "supressao", "pct_supressao",
                                                "termos", "lacunas", "base_do_percentual")}})
    itens.sort(key=lambda x: (x["estado"] != "VERIFICADO", -(x["pct"] or x["pct_global"] or 0)))
    return {"esfera": esfera, "itens": itens, "contagem": cont,
            "cobertura": {"contratos": len(contratos), "com_aditivo_declarado": n_decl,
                          "termos_consultados": n_chk, "com_termo": n_com_termo,
                          "termos_disponiveis": por_contrato is not None}}


def d11_aditivo_estourado(con, limite_aditivo: float = D10_LIMITE_ADITIVO) -> list[dict]:
    """Acréscimo por aditivo acima do teto do art. 125 — SÓ o que o termo prova (VERIFICADO).

    PENDENTE (termo não coletado, percentual declarado no termo dentro do teto, base do termo
    incompatível, excesso que a atualização do inicial explica) não vira alerta: 🟡/🔴 exigem
    prova primária. Esses ficam na tela do D11 com o motivo, para a coleta ou a leitura fecharem.
    """
    av = d11_avaliacao(con, limite_aditivo=limite_aditivo)
    achados = []
    for x in av["itens"]:
        if x["estado"] != "VERIFICADO":
            continue
        pct, teto = x["pct"], x["teto"]
        pct_txt = f"{pct * 100:.1f}".replace(".", ",")
        termos_teto = [t for t in x["termos"] if t["conta_no_teto"]]
        lista = "; ".join(
            f"termo {t['seq'] or '?'} ({t['data'] or 's/d'}) +R$ {_brl(t['valor'])} "
            f"= {t['pct_sobre_inicial']:.1%}".replace(".", ",") for t in termos_teto)
        achados.append(_achado(
            "d11_aditivo_estourado", 7 + (pct > 2 * teto) + (pct > 4 * teto),
            f"Aditivos acima do limite — {x['fornecedor']} ({x['controle']})",
            f"Indício de acréscimo contratual acima do limite: contrato {x['controle']} "
            f"({x['orgao']}, {x['ano']}) com valor inicial de R$ {_brl(x['valor_inicial'])} recebeu "
            f"R$ {_brl(x['acrescimo'])} de acréscimo quantitativo nos termos aditivos "
            f"({pct_txt}%), acima do teto de {teto:.0%} do {x['ato']}"
            f"{' (reforma de edifício/equipamento)' if x['tipo_objeto'] == 'reforma' else ''}. "
            f"Termos computados: {lista}. Reajuste, repactuação, reequilíbrio e prorrogação ficam "
            f"fora do teto. Base: valor inicial publicado (não atualizado). "
            f"(fonte: PNCP — termos aditivos)",
            {"subtipo": "aditivo_estourado", "controle": x["controle"], "estado": "VERIFICADO",
             "pct_acrescimo": round(pct * 100, 1), "teto_pct": x["teto_pct"],
             "acrescimo_confirmado": True, "lacunas_aditivo": x["lacunas"],
             "valor_inicial": x["valor_inicial"], "acrescimo": x["acrescimo"],
             "termos_resumo": [f"termo {t['seq']}: {t['natureza']} R$ {_brl(t['valor'])}"
                               for t in x["termos"]]}))
    return achados


# ── D12 — co-endereço entre fornecedores do mesmo órgão (OCDE 2025) ──────────
D12_CEP_POPULAR = 5   # CEP em mais empresas que isto na base = edifício/galeria comercial → guard


def d12_coendereco_concorrentes(con, cep_popular: int = D12_CEP_POPULAR) -> list[dict]:
    """Fornecedores CONTRATADOS pelo mesmo órgão/ano compartilhando o MESMO CEP — red flag
    clássica da lista OCDE 2025 de bid rigging ("bidders sharing the same address").
    Guards de honestidade: (a) CEP no Rio cobre um trecho de logradouro, não um imóvel —
    risco médio, nunca alto sozinho; (b) CEP presente em > cep_popular empresas da base é
    endereço comercial popular (coworking/galeria) e sai do detector."""
    try:
        onde, alvo = _filtro_orgaos(con, "c.orgao_cnpj")     # só órgão municipal do Rio
        rows = con.execute(f"""
            select c.orgao_cnpj, coalesce(c.orgao_nome,'') as orgao_nome, c.ano, e.cep,
                   group_concat(distinct c.fornecedor_documento) as docs,
                   group_concat(distinct coalesce(c.fornecedor_nome, c.fornecedor_documento)) as nomes
            from pcrj_contratos c
            join empresas e on e.cnpj = c.fornecedor_documento
            where length(c.fornecedor_documento) = 14
              and e.cep is not null and trim(e.cep) != '' and {onde}
            group by c.orgao_cnpj, c.ano, e.cep
            having count(distinct c.fornecedor_documento) >= 2""", alvo).fetchall()
    except Exception as e:  # noqa: BLE001 — tabela empresas ausente = INDISPONÍVEL, não zero
        logger.warning("d12: cadastro local indisponível (%s) — detector não avaliável", e)
        return []
    # dedup por (cep, conjunto de fornecedores): o MESMO par em anos distintos é UM indício
    # (recorrente até fortalece) — sem isso o leitor via o par repetido por ano
    grupos: dict[tuple, dict] = {}
    for r in rows:
        docs = tuple(sorted((r["docs"] or "").split(",")))
        g = grupos.setdefault((r["cep"], docs), {"anos": set(), "r": r})
        g["anos"].add(r["ano"])
    achados = []
    # O CEP É O DE HOJE. A tabela `empresas` guarda o cadastro ATUAL (com `updated_at`) e não tem
    # histórico de endereço: não há como saber onde a empresa estava no ano do contrato. Isso não
    # invalida o indício — mudança de sede é menos comum que sanção nova —, mas afirmar
    # "compartilhavam endereço quando concorreram" seria afirmar o que a fonte não diz. A data da
    # foto viaja com o achado, como já fazem o dossiê (sanção) e o d3 (vigência).
    try:
        foto = con.execute("SELECT MAX(updated_at) FROM empresas").fetchone()[0]
    except sqlite3.Error:      # base sem a coluna: o achado sai sem a data, e diz que saiu
        foto = None
    quando_foto = str(foto)[:10] if foto else "data não registrada"
    for (cep, docs), g in grupos.items():
        n_no_cep = con.execute("SELECT COUNT(*) FROM empresas WHERE cep=?", (cep,)).fetchone()[0]
        if n_no_cep > cep_popular:
            continue  # endereço comercial popular — co-localização não indicia nada
        r = g["r"]
        anos = ", ".join(str(a) for a in sorted(g["anos"]))
        recorrente = len(g["anos"]) > 1
        achados.append(_achado(
            "d12_coendereco_concorrentes", 7 if recorrente else 6,
            f"Co-endereço — {len(docs)} fornecedores do mesmo órgão no CEP {cep}",
            f"Indício de vínculo entre fornecedores: {r['nomes']} compartilham o CEP "
            f"{cep} e foram contratados pelo mesmo órgão "
            f"({r['orgao_nome'] or r['orgao_cnpj']}) em {anos}"
            + (" — padrão RECORRENTE em múltiplos exercícios" if recorrente else "")
            + ". Empresas concorrentes no mesmo endereço é red flag da lista OCDE 2025 de "
            "combinação de propostas (bid rigging). CEP cobre trecho de logradouro (não um "
            "imóvel) — corroborar com QSA, telefone/e-mail de cadastro e participação nos "
            "mesmos certames. ATENÇÃO À DATA: o CEP é o do cadastro ATUAL (foto de "
            f"{quando_foto}); a base não guarda histórico de endereço, então co-localização NA "
            "ÉPOCA do certame não está estabelecida — é o que se pede conferir. "
            "(fontes: PNCP + cadastro local RFB)",
            {"subtipo": "coendereco", "cep": cep, "fornecedores": list(docs), "anos": sorted(g["anos"]),
             "orgao_cnpj": r["orgao_cnpj"], "esfera": ESFERA_DA_PERICIA,
             "n_empresas_no_cep_base": n_no_cep,
             "cep_e_de": quando_foto, "coendereco_na_epoca": "nao_apurado"}))
    return achados


# ── orquestração ─────────────────────────────────────────────────────────────
_DETECTORES = {
    "d7": d7_fracionamento,
    "d8": d8_credor_recem_aberto,
    "d9": d9_socio_na_folha,
    "d10": d10_rede_concorrentes,
    "d11": d11_aditivo_estourado,
    "d12": d12_coendereco_concorrentes,
}


def retirar_alertas_de_outra_esfera(con) -> str:
    """Apaga alerta `pcrj_*` SEM triagem cuja evidência PROVA órgão de outra esfera (federal, Estado, outro
    município). A poda comum poupa o detector que zera (pode ser falha de fonte); aqui não há dúvida a
    preservar — contrato do Exército nunca foi achado da Prefeitura — e sem isto os 21 "aditivos acima do
    limite" federais ficariam para sempre em Transversal › Alertas. Alerta triado e alerta sem órgão na
    evidência ficam (o primeiro é decisão humana; o segundo não tem prova de nada)."""
    import json as _json
    apagar, por_esfera = [], {}
    for _id, ev in con.execute("select id, evidencias from alertas where tipo like 'pcrj_d%' "
                               "and coalesce(status,'novo') = 'novo'").fetchall():
        try:
            d = _json.loads(ev or "{}")
        except ValueError:
            continue
        esf = esfera_do_alerta(d if isinstance(d, dict) else {})
        if esf and esf not in (ESFERA_DA_PERICIA, "indefinido"):
            apagar.append(_id)
            por_esfera[esf] = por_esfera.get(esf, 0) + 1
    for i in range(0, len(apagar), 500):
        lote = apagar[i:i + 500]
        con.execute(f"delete from alertas where id in ({','.join('?' * len(lote))})", lote)
    con.commit()
    aviso = (f"{len(apagar)} alerta(s) de órgão de outra esfera retirado(s)"
             + (f" ({', '.join(f'{k}: {v}' for k, v in sorted(por_esfera.items()))})" if apagar else ""))
    logger.info("perícia PCRJ: %s", aviso)
    return aviso


def rodar_todas(con, gravar_alertas: bool = False) -> dict:
    achados: list[dict] = []
    cobertura: dict[str, str] = {}
    for nome, fn in _DETECTORES.items():
        try:
            res = fn(con)
            extra = getattr(fn, "cobertura", "")
            cobertura[nome] = f"ok: {len(res)} achado(s)" + (f" — {extra}" if extra else "")
            achados.extend(res)
        except Exception as e:
            logger.exception("detector %s falhou", nome)
            cobertura[nome] = f"ERRO (INDISPONÍVEL ≠ 0): {e}"
    achados.sort(key=lambda a: -a["risco"])
    if gravar_alertas:
        # Persistência ÚNICA (dedup + poda + as três regras) em `alertas_persistencia`: havia dois
        # gravadores e só este estava correto — o das emendas inseria cru e nunca removia nada,
        # e 81,3% das linhas de alerta de emendas eram cópias de reexecução.
        from compliance_agent.alertas_persistencia import gravar as _gravar
        poda = _gravar(con, achados, cobertura, prefixo="pcrj",
                       detectores=_DETECTORES, severidade=_sev)
        poda += "; " + retirar_alertas_de_outra_esfera(con)
        return {"achados": achados, "cobertura": cobertura, "poda": poda}
    return {"achados": achados, "cobertura": cobertura}
