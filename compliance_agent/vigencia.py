# -*- coding: utf-8 -*-
"""VIGÊNCIA dos contratos do Estado — régua ÚNICA para a ficha do processo (`acervo`) e para a lente
`contratos_vigentes` (`fluxo/lentes`), para as duas nunca divergirem.

Por que existe (4/12/2026, dono: «não é possível ter tantos contratos atualmente vigentes. verifica todos que estão
vigentes ou já encerrados antes. isso deve constar das fichas dos processos»). A 1ª conta (status «Ativo» do SIGA +
datas) deu 6.966 «vigentes»; medido, ela inflava:
  · o status do SIGA é o do REGISTRO da contratação — «Encerrado» quase nunca é marcado (6.512 de 131 mil);
  · 2.693 eram «Solicitação de Compra» (compra pontual com prazo de entrega, não contrato de execução continuada);
  · 70 tinham fim de vigência impossível (2102, 3014, 9201… — digitação) ou fim antes do início.
A régua abaixo dá 4.189 contratos vigentes pelo prazo (3.264 processos); o TCE-RJ confirma 3.911 (93%). O 2º sinal
é a EXECUÇÃO: OB paga do SIAFE ao MESMO CNPJ pela MESMA UG nos últimos `JANELA_EXECUCAO_DIAS` — pelo nº do processo
não serve (a OB sai em processo de PAGAMENTO, outro nº SEI). 2.808 têm; 1.381 não (vigente no papel sem execução
recente: contrato novo, ata sem demanda… — vai declarado, nunca vira «encerrado» nem achado sozinho).

Classes (uma por contrato):
  CANCELADO · ENCERRADO_STATUS · NAO_FORMALIZADO · COMPRA_PONTUAL · INDETERMINADO_SEM_VIGENCIA ·
  INDETERMINADO_DATA_INVALIDA · ENCERRADO_PRAZO · A_INICIAR · VIGENTE_COM_EXECUCAO · VIGENTE_SEM_EXECUCAO_RECENTE
O TCE-RJ entra como conferência (mesma contratação pelo nº): divergência vai DECLARADA ao lado, não troca a classe.
Datas do TCE vêm `dd/mm/aaaa` — normalizadas aqui (comparar como texto já produziu divergência falsa em 4/12).
"""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta

STATUS_VIGENTE = ("Ativo", "Em Aberto", "Em Alteração")
STATUS_FORA = {"Cancelado": "CANCELADO", "Encerrado": "ENCERRADO_STATUS"}
COMPRA_PONTUAL = ("Solicitação de Compra", "Pequenas Compras")
JANELA_EXECUCAO_DIAS = 180
HORIZONTE_MAX_ANOS = 10            # fim de vigência além disto = digitação (2102, 3014, 9201…), INDETERMINADO
VIGENTES = ("VIGENTE_COM_EXECUCAO", "VIGENTE_SEM_EXECUCAO_RECENTE")


@dataclass(frozen=True)
class Contrato:
    contratacao: str
    status: str
    tipo: str
    inicio: str                    # AAAA-MM-DD ou ''
    fim: str
    cnpj: str
    ug: str
    fornecedor: str = ""
    valor: float = 0.0
    objeto: str = ""


def iso(d) -> str:
    """AAAA-MM-DD de `AAAA-MM-DD…` ou `dd/mm/aaaa…`; '' se vazio/ilegível."""
    d = str(d or "").strip()
    if len(d) >= 10 and d[2] == "/" and d[5] == "/":
        return f"{d[6:10]}-{d[3:5]}-{d[0:2]}"
    return d[:10] if len(d) >= 10 and d[4] == "-" else ""


def so_digitos(x) -> str:
    return "".join(ch for ch in str(x or "") if ch.isdigit())


def classificar(c: Contrato, hoje: str, ultima_ob: str | None) -> str:
    """Puro. `ultima_ob` = data (AAAA-MM-DD) da última OB paga ao CNPJ do contrato pela UG dele, ou None."""
    if c.status in STATUS_FORA:
        return STATUS_FORA[c.status]
    if c.status not in STATUS_VIGENTE:
        return "NAO_FORMALIZADO"
    if c.tipo in COMPRA_PONTUAL:
        return "COMPRA_PONTUAL"
    if not c.inicio or not c.fim:
        return "INDETERMINADO_SEM_VIGENCIA"
    lim = (date.fromisoformat(hoje) + timedelta(days=365 * HORIZONTE_MAX_ANOS)).isoformat()
    if c.fim < c.inicio or c.fim > lim:
        return "INDETERMINADO_DATA_INVALIDA"
    if c.fim < hoje:
        return "ENCERRADO_PRAZO"
    if c.inicio > hoje:
        return "A_INICIAR"
    rec = (date.fromisoformat(hoje) - timedelta(days=JANELA_EXECUCAO_DIAS)).isoformat()
    return "VIGENTE_COM_EXECUCAO" if (ultima_ob or "") >= rec else "VIGENTE_SEM_EXECUCAO_RECENTE"


def situacao_do_processo(classes: list[str]) -> str:
    """Resumo do processo a partir das classes dos seus contratos (precedência: vigente > a iniciar > encerrado)."""
    s = set(classes)
    if "VIGENTE_COM_EXECUCAO" in s:
        return "VIGENTE"
    if "VIGENTE_SEM_EXECUCAO_RECENTE" in s:
        return "VIGENTE_SEM_EXECUCAO_RECENTE"
    if "A_INICIAR" in s:
        return "A_INICIAR"
    if s & {"ENCERRADO_PRAZO", "ENCERRADO_STATUS"}:
        return "ENCERRADO"
    if s and s <= {"COMPRA_PONTUAL", "CANCELADO", "NAO_FORMALIZADO"}:
        return "SEM_CONTRATO_CONTINUADO"
    return "INDETERMINADO" if s else "SEM_CONTRATO_NO_SIGA"


def _tem(con, t: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None


def _ultima_ob(con, cnpj: str, ug: str) -> str | None:
    """Última OB PAGA (régua `ob_paga_sql`) ao CNPJ pela UG — o 2º sinal de execução."""
    if not cnpj or not ug or not _tem(con, "ob_orcamentaria_siafe"):
        return None
    from compliance_agent.dominio.pagamento import ob_paga_sql
    data = "substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2)"
    r = con.execute(f"SELECT MAX({data}) FROM ob_orcamentaria_siafe WHERE credor = ? AND ug_emitente = ? AND "
                    f"{ob_paga_sql(con)}", (cnpj, ug)).fetchone()
    return r[0] if r and r[0] else None


def do_processo(con: sqlite3.Connection, sei_norm: str, hoje: str | None = None) -> dict:
    """Vigência de TODOS os contratos do SIGA do processo (`sei_norm` = só dígitos), com a conferência do TCE-RJ e o
    2º sinal de execução. Tabela ausente = INDISPONÍVEL declarado (nunca 'sem contrato')."""
    hoje = hoje or date.today().isoformat()
    if not _tem(con, "contratos_siga"):
        return {"situacao": "INDISPONIVEL", "motivo": "contratos_siga ausente nesta base", "contratos": []}
    linhas = con.execute("SELECT contratacao, status, tipo_aquisicao, vig_inicio, vig_fim, cnpj, cod_ug, fornecedor, "
                         "valor_contrato, objeto FROM contratos_siga WHERE sei_norm = ? ORDER BY vig_fim DESC",
                         (sei_norm,)).fetchall()
    tce = {}
    nums = sorted({str(r[0]) for r in linhas if r[0]})
    if nums and _tem(con, "contratos_tcerj"):
        # casa pelo nº da CONTRATAÇÃO (o sei_norm do TCE é gravado com outra grafia do processo — medido 4/12)
        tce = {str(r[0]): {"status": r[1], "fim": iso(r[2])} for r in con.execute(
            f"SELECT num_contratacao, status, vig_fim FROM contratos_tcerj WHERE num_contratacao IN "
            f"({','.join('?' * len(nums))})", nums)}
    out = []
    for r in linhas:
        c = Contrato(str(r[0] or ""), str(r[1] or ""), str(r[2] or ""), iso(r[3]), iso(r[4]), so_digitos(r[5]),
                     str(r[6] or ""), str(r[7] or ""), float(r[8] or 0.0), str(r[9] or "")[:200])
        ult = _ultima_ob(con, c.cnpj, c.ug) if c.status in STATUS_VIGENTE and c.tipo not in COMPRA_PONTUAL else None
        cls = classificar(c, hoje, ult)
        t = tce.get(c.contratacao)
        conf = None
        if t is not None:
            tce_vig = t["status"] in STATUS_VIGENTE and bool(t["fim"]) and t["fim"] >= hoje
            conf = {"tce_status": t["status"], "tce_fim": t["fim"],
                    "concorda": tce_vig == (cls in VIGENTES) if cls in VIGENTES or tce_vig else True}
        out.append({**asdict(c), "classe": cls, "ultima_ob_ao_contratado": ult, "tce": conf})
    return {"situacao": situacao_do_processo([x["classe"] for x in out]), "hoje": hoje,
            "janela_execucao_dias": JANELA_EXECUCAO_DIAS, "contratos": out,
            "fonte": "SIGA (contratos_siga) + conferência TCE-RJ (contratos_tcerj) + OB paga do SIAFE ao CNPJ pela UG"}


def vigentes(con: sqlite3.Connection, hoje: str | None = None) -> tuple[frozenset[str], dict]:
    """Em LOTE (a lente): chaves canônicas dos processos com ao menos um contrato VIGENTE pela régua acima (com ou sem
    execução recente — a perícia é que vai olhar), e a medida."""
    from collections import Counter

    from compliance_agent.dominio import processo_id as PI
    hoje = hoje or date.today().isoformat()
    from compliance_agent.dominio.pagamento import ob_paga_sql
    data = "substr(data_emissao,7,4)||'-'||substr(data_emissao,4,2)||'-'||substr(data_emissao,1,2)"
    ult: dict[tuple[str, str], str] = {}
    if _tem(con, "ob_orcamentaria_siafe"):
        for cr, ug, u in con.execute(f"SELECT credor, ug_emitente, MAX({data}) FROM ob_orcamentaria_siafe WHERE "
                                     f"{ob_paga_sql(con)} GROUP BY 1, 2"):
            ult[(so_digitos(cr), str(ug or ""))] = u
    marcas = ",".join("?" * len(STATUS_VIGENTE))
    procs: set[str] = set()
    cont: Counter = Counter()
    sem_chave = 0
    for proc, st, tipo, ini, fim, cnpj, ug in con.execute(
            f"SELECT processo, status, tipo_aquisicao, vig_inicio, vig_fim, cnpj, cod_ug FROM contratos_siga "
            f"WHERE status IN ({marcas})", STATUS_VIGENTE):
        c = Contrato("", str(st or ""), str(tipo or ""), iso(ini), iso(fim), so_digitos(cnpj), str(ug or ""))
        cls = classificar(c, hoje, ult.get((c.cnpj, c.ug)))
        cont[cls] += 1
        if cls in VIGENTES:
            k = PI.chave_processo(proc or "")
            if k:
                procs.add(k)
            else:
                sem_chave += 1
    return frozenset(procs), {"hoje": hoje, "por_classe": dict(cont), "processos": len(procs),
                              "vigentes_sem_processo_sei": sem_chave}
