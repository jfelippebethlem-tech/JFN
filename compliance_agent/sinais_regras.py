# -*- coding: utf-8 -*-
"""O que as regras de código já acharam, por processo, no banco que a perícia lê.

31/12/2026, dono: «vc precisa integrar todo o aprendizado util ao sistema» e «precisamos muito economizar cota nas perícias».
Medido no dia: 44 regras de `data/padroes` com achado em 3.250 processos, e a perícia só via os 16 detectores do E10. O que uma
regra provava era procurado de novo pelo modelo, ou não era visto.

`publicar` (VM-1, onde os resultados chegam) lê `data/padroes/*.json`, `data/achados.db` e os cruzamentos com a folha (`_PESSOAS`) e troca o conteúdo da tabela numa
transação; `do_processo` (qualquer nó) devolve no formato dos sinais do E10. É contexto calculado: não é documento dos autos
e não pode ser citado. Regra que não se conseguiu ler mantém o que tinha publicado.

    python -m compliance_agent.sinais_regras publicar | processo <nº>
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MAX_POR_REGRA = 3               # a mesma regra repetida no processo: os mais fortes bastam para orientar a leitura
MAX_SINAIS = 12                # o prompt leva até 30 no total, com os do E10
_FORCA = {"forte": 3, "alto": 3, "vermelho": 3, "medio": 2, "médio": 2, "fraco": 1}
# Só dizem que houve termo de ajuste: não contam como «a regra já cobre este caso» nem adiantam a perícia (o grave já está provado)
SO_TAC = ("pago_por_tac", "tac_em_curso")
_RX_PROC = re.compile(r"\d{6}/\d{6}/\d{4}")
_RX_INOCENTE = re.compile(r"\binocentes?\b[^:]{0,40}:\s*(.+)", re.I | re.S)
_RX_INOCENTE_ANTES = re.compile(r"([^.;:]+?)\s+é a explicação inocente\b", re.I)      # a forma de `retificacao_altera_valor`
DDL = """CREATE TABLE IF NOT EXISTS {t}(
  processo_dig TEXT NOT NULL, regra TEXT NOT NULL, n INTEGER NOT NULL, forca SMALLINT NOT NULL,
  resumo TEXT NOT NULL, inocente TEXT, gerado_em TEXT, publicado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY(processo_dig, regra, n))"""


def _digitos(processo: str) -> str:
    return re.sub(r"\D", "", processo or "")


def _texto(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def ler_padroes(pasta: Path, nome: str = "*.json"):
    """(regra, arquivo lido) de cada resultado de `data/padroes`: leitor único do Lex e da perícia. O ilegível é dito e pulado."""
    for arq in sorted(pasta.glob(nome)):
        if arq.name.startswith("_"):
            continue
        try:
            d = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"sinais_regras: {arq.name} ilegível, fica o publicado antes: {e}", file=sys.stderr)
            continue
        if isinstance(d, dict) and isinstance(d.get("achados"), list):
            yield str(d.get("id") or arq.stem), d


def achados_lidos(d: dict):
    """(achado original, leitura) de cada achado de um resultado. A leitura é a mesma para o Lex e para a perícia: `processos` (chave canônica),
    `forca`, `prova`, `inocente` e `repete` (o outro processo em que o fato já foi apontado). Só o `processo` do próprio achado: número citado
    na prova pode ser de outro caso."""
    from compliance_agent.dominio.processo_id import chave_processo
    for a in d["achados"]:
        if not isinstance(a, dict):
            continue
        bruto, porque = str(a.get("processo") or ""), _texto(a.get("porque"))
        procs = _RX_PROC.findall(bruto) or [p for p in [chave_processo(bruto)] if p]
        m = _RX_INOCENTE.search(porque) or _RX_INOCENTE_ANTES.search(porque)
        ja = str(a.get("repete") or "")
        yield a, {"processos": procs, "forca": _FORCA.get(str(a.get("grau") or "").lower(), 1), "prova": _texto(a.get("prova") or a.get("evidencia") or porque),
                  "inocente": (m.group(1).strip() if m else "")[:300], "repete": "" if _digitos(ja) in map(_digitos, procs) else ja}


def dos_padroes(pasta: Path) -> tuple[list[tuple], set[str]]:
    """(linhas, regras lidas)."""
    linhas, lidas = [], set()
    for regra, d in ler_padroes(pasta):
        lidas.add(regra)
        for _, x in achados_lidos(d):
            # 31/12/2026: 1.080 de 5.653 alertas são fato já apontado em outro processo
            nota = (f" [mesmo fato já apontado em {x['repete']}: aqui, conferir só se ele vale para este pagamento]" if x["repete"] and x["prova"] else "")
            linhas += [(_digitos(p), regra, x["forca"], x["prova"][:600 - len(nota)] + nota, x["inocente"], str(d.get("gerado_em") or "")[:19])
                       for p in x["processos"]]
    return linhas, lidas


def dos_detectores(banco: Path) -> tuple[list[tuple], set[str]]:
    """Os confirmados de `achado_detector` (cláusula × julgado, julgamento, preço). `nao_avaliavel` e `descartado` não são sinal."""
    if not banco.is_file():
        return [], set()
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True, timeout=60)
    try:
        lidas = {r[0] for r in con.execute("SELECT DISTINCT detector FROM achado_detector")}
        rows = con.execute("SELECT processo, detector, score, motivo, explicacao_inocente, gerado_em FROM achado_detector "
                           "WHERE status='confirmado' AND processo <> ''").fetchall()
    finally:
        con.close()
    return [(_digitos(n), det, 3 if (s or 0) >= 0.7 else 2 if (s or 0) >= 0.4 else 1, _texto(mot)[:600], _texto(ino)[:300],
             str(em or "")[:19]) for p, det, s, mot, ino, em in rows for n in _RX_PROC.findall(p or "")], lidas


def _mes_br(d) -> str:
    """'2026-04-15' → '15/04/2026'; '2026-04' → '04/2026'."""
    return "/".join(reversed(str(d or "").split("-")))


def _diretor_socio(j: dict):
    for x in j["diretor_socio"]:
        resumo = (f"{x['cargo'].lower()} de {x['unidade']}, no cargo desde {_mes_br(x['cargo_de']) or 'data não localizada'}, é «{x['qualificacao']}» de "
                  f"{x['empresa']} desde {_mes_br(x['socio_de'])} (seis dígitos do CPF iguais na Receita e na folha do Estado). "
                  + ("A empresa atende a unidade que a pessoa dirige" if x["mesma_unidade"] else "A empresa atende outras unidades do mesmo órgão"))
        inocente = f"a empresa tem {x['socios']} sócios, {x['mesmo_dia']} com a mesma data de entrada: a cota pode ser só a forma de receber o plantão"
        for p in x["processos"]:
            yield p["processo"], "diretor_socio", 3 if x["mesma_unidade"] else 2, resumo, inocente


def _atesta_e_recebe(j: dict):
    for x in j["atesta_e_recebe"]:
        perto = x["distancia"] is not None and abs(x["distancia"]) <= PERTO_MESES
        forca = 1 if not x["cpf_confere"] else 3 if perto and "lista" in x["pecas"] else 2
        por: dict[str, list[str]] = {}
        for p, doc in x["docs_assina"]:
            por.setdefault(p, []).append(doc)
        meses = [_mes_br(m) for m in x["meses"]]
        for p, docs in por.items():
            yield p, "atesta_e_recebe", forca, (
                f"quem {' e '.join(x['papeis'])} ({x['cargo'].lower()}; {', '.join(sorted(docs)[:3])}) consta na relação de pessoal de {x['empresa']} "
                f"({', '.join(meses[:4]) or 'mês não lido'}; {x['docs'][0][1]} em {x['docs'][0][0]}); "
                + ("seis dígitos do CPF iguais aos da folha do Estado" if x["cpf_confere"] else "só o nome confere")), (
                f"assina para {x['empresas_que_assina']} empresa(s) de termo de ajuste; emprego antes ou depois do cargo não é emprego ao mesmo tempo")


def _assina_pela_empresa(j: dict):
    from compliance_agent.padroes._pagamento_comum import fmt
    for x in j["itens"]:
        if x["sem_fim_comercial"]:
            continue
        # cooperativa e fundação: quem assina é dirigente eleito, não dono
        dono = not re.search(r"\bCOOPERATIVA\b|\bFUNDA[CÇ][AÃ]O\b|\bASSOCIA[CÇ][AÃ]O\b|\bINSTITUTO\b", x["empresa"] or "", re.I)
        forca = 1 if not x["mesmo_orgao"] else 3 if dono and x["assinou_no_sei"] else 2
        por: dict[str, list[dict]] = {}
        for d in x["docs"]:
            por.setdefault(d["processo"], []).append(d)
        for p, ds in por.items():
            yield p, "assina_pela_empresa", forca, (
                f"quem representa {x['empresa']} no contrato ({ds[0]['doc_id']}, {_mes_br(ds[0]['em'])}) está na folha do Estado: {x['cargo']}, {x['orgao']} "
                f"({x['folha_de']} a {x['folha_ate']}; seis dígitos do CPF iguais). Pago à empresa pelo mesmo órgão: R$ {fmt(x['pago_pelo_orgao'])}"), (
                "licença, aposentadoria não publicada ou autorização"
                + ("" if x["provado_na_data"] else "; a folha coletada não cobre a data da assinatura: conferir na ficha funcional"))


def _inss_socios(j: dict):
    from compliance_agent.padroes._pagamento_comum import fmt
    for x in j["inss_socios"]:
        yield x["processo"], "inss_socios", 3 if x["nivel"] == "forte" else 1, (
            f"{x['texto']} Quadro na Receita: {x['quadro']} sócio(s). Peças: {', '.join(x['docs'][:3])}. Teto da retenção de 11%: R$ {fmt(x['teto_retencao'])}"), (
            "a empresa pode ter recolhido o INSS por conta própria" + ("; sócio participante de conta de participação não entra no quadro" if x["scp"] else "")
            + ("" if x["presenca"] else "; a peça é escala, que é previsão: a folha mostra a presença"))


def _atesto_depois(j: dict):
    from compliance_agent.padroes._pagamento_comum import fmt
    for x in j["atesto_depois"]:
        quem = " e ".join(f"{q['cargo'].lower()} em {_dia_br(q['em'])}" for q in x["quem"][:2])
        yield x["processo"], "atesto_depois_da_ob", 3 if not x["outros_antes"] else 1, (
            f"pago em {_dia_br(x['pago_em'])} ({x['ob']}, R$ {fmt(x['pago'])} a {x['empresa']}) e atestado {x['dias']} dias depois: {quem} ({x['doc_id']})"
            + (f". Conferir o número: {x['ligacao']}" if x.get("ligacao") else "")), (
            "atesto anterior que não foi juntado ou que não se leu; segunda assinatura de um atesto já feito; ordem bancária de outro processo, com o número "
            "digitado errado no SIAFE (conferir se ela é posterior ao serviço)")


def _atesto_sem_cargo(j: dict):
    for x in j["atesto_sem_cargo"]:
        for d in x["docs"]:
            yield d["processo"], "atesto_sem_cargo", 2, (
                f"o serviço ({d['doc_id']}, até {_mes_br(d['servico_ate'])}) foi atestado por {x['cargo'].lower()} nomeado(a) em {_dia_br(x['nomeado_em'])}, "
                f"depois do serviço; assinou em {_dia_br(d['assinou_em'])}"), "atesto com base em relatório de quem estava no cargo; designação anterior não publicada"


def _diretor_na_escala(j: dict):
    for x in j["diretor_na_escala"]:
        for p in x["processos"]:
            yield p["processo"], "diretor_na_escala", 3 if p["mesma_unidade"] else 2, (
                f"{x['cargo'].lower()} de {x['unidade']} aparece em {p['plantoes']} plantão(ões) na escala da contratada {x['empresa']} em {_mes_br(p['de'])} "
                f"({p['doc_id']})"), "acumulação permitida em lei e em horário compatível; homônimo"


def _tac_irregularidade(j: dict):
    """O apontamento é do conjunto de termos: cada processo recebe o mesmo texto e a indicação dos outros."""
    from compliance_agent.padroes._pagamento_comum import fmt
    for x in j["achados"]:
        por = {t["processo"]: t for t in x["termos"]}
        for p, d in por.items():
            outros = [q for q in por if q != p]
            yield p, "tac_irregularidade", {"forte": 3, "medio": 2}.get(x["nivel"], 1), (
                f"{x['texto']} Termo publicado em {_dia_br(d['doe'])}, R$ {fmt(d['valor'] or 0)}, {x['empresa']}"
                + (f"; mesmo apontamento em {', '.join(outros[:4])}" + (f" e mais {len(outros) - 4}" if len(outros) > 4 else "") if outros else "")), x["conferir"]


def _credor_sem_beneficiario(j: dict):
    from compliance_agent.padroes._pagamento_comum import fmt
    for x in j["indicios"]:
        setor = x.get("suprimento")
        yield x["processo"], "credor_sem_beneficiario", 1 if setor else 2, (
            f"R$ {fmt(x['valor'])} em {x['ordens']} ordem(ns) bancária(s) de {_dia_br(x['de'])} a {_dia_br(x['ate'])}, com "
            + ("a conta de um setor do próprio órgão" if setor else "rubrica genérica") + f" como credor ({x['credores'][0]}); nas {x['pecas_lidas']} peças lidas, "
            + ("não está a prestação de contas do suprimento, que mostra quem recebeu" if setor else "nenhuma tem título de relação ou folha de quem recebeu")), (
            "a prestação de contas do suprimento corre em processo próprio" if setor else "a relação pode estar fora dos autos ou em peça de outro título")


def _dia_br(d: str | None) -> str:
    return "/".join(reversed(str(d)[:10].split("-"))) if d else "data não lida"


PERTO_MESES = 3
# Cruzamentos com a folha do Estado que gravam JSON próprio. 31/12/2026: rodavam e iam só ao painel; seis casos do vault (diretor
# sócio, atesto de ex-empregado, médico da SES que assina pela clínica) contavam como «sem regra» com o achado já gravado.
_PESSOAS = {"pessoas_tac.json": {"diretor_socio": _diretor_socio, "atesta_e_recebe": _atesta_e_recebe, "inss_socios": _inss_socios,
                                 "atesto_depois_da_ob": _atesto_depois, "atesto_sem_cargo": _atesto_sem_cargo, "diretor_na_escala": _diretor_na_escala},
            "assina_pela_empresa.json": {"assina_pela_empresa": _assina_pela_empresa},
            "tac_irregularidades.json": {"tac_irregularidade": _tac_irregularidade},
            "credor_sem_beneficiario.json": {"credor_sem_beneficiario": _credor_sem_beneficiario}}


def de_pessoas(pasta: Path) -> tuple[list[tuple], set[str]]:
    """O resumo leva cargo, empresa e documento, nunca o nome da pessoa."""
    linhas, lidas = [], set()
    for nome, regras in _PESSOAS.items():
        try:
            j = json.loads((pasta / nome).read_text(encoding="utf-8"))
            em = str(j.get("em") or j.get("gerado_em") or "")[:19]
            novas = {regra: [(_digitos(p), regra, f, _texto(r)[:600], _texto(i)[:300], em) for p, regra, f, r, i in ler(j)] for regra, ler in regras.items()}
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"sinais_regras: {nome} ilegível, fica o publicado antes: {type(e).__name__} {e}", file=sys.stderr)
            continue
        for regra, ls in novas.items():
            lidas.add(regra)
            linhas += ls
    return linhas, lidas


_RX_PISO = re.compile(r"assist[eê]ncia\s+financeira\s+complementar", re.I)


def so_do_piso(banco: Path) -> set[str]:
    """Processos cujo termo só repassa o complemento federal do piso da enfermagem: usa o papel do TAC, mas não paga serviço sem contrato
    (080002/036988/2026; 127 processos em 31/12/2026)."""
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True, timeout=60)
    try:
        por: dict[str, list[bool]] = {}
        for p, objeto in con.execute("SELECT processo, objeto FROM doerj_tac WHERE processo <> ''"):
            por.setdefault(_digitos(p), []).append(bool(_RX_PISO.search(_texto(objeto))))
    finally:
        con.close()
    return {p for p, v in por.items() if all(v)}


def ligacoes_das_obs(banco: Path) -> dict[str, str]:
    """{dígitos do processo: aviso} onde uma OB paga traz um processo e a liquidação dela traz outro (`processo_da_ob`)."""
    from compliance_agent.dominio.pagamento import ob_paga_sql
    from compliance_agent.processo_da_ob import divergencias
    con = sqlite3.connect(f"file:{banco}?mode=ro", uri=True, timeout=60)
    try:
        div, paga, avisos = divergencias(con), ob_paga_sql(con), {}
        for i, d in div.items():
            if con.execute(f"SELECT 1 FROM ob_orcamentaria_siafe WHERE rowid = ? AND {paga}", (i,)).fetchone():
                avisos.setdefault(_digitos(d.vale), d.texto)
    finally:
        con.close()
    return avisos


def do_tac(con, piso: set[str] = frozenset(), avisos: dict[str, str] = {}) -> tuple[list[tuple], set[str]]:
    """Pago por termo de ajuste (TAC), com empresa, período e valor da ordem bancária. 31/12/2026 MEDIDO: `tac_alvo` já trazia 154 dos
    164 processos em que a perícia deu grave por TAC, e ela relia tudo para redescobrir (5.838 fatias em 169 processos; 158 graves)."""
    from compliance_agent.padroes._pagamento_comum import fmt
    if con.execute("SELECT to_regclass('public.tac_alvo')").fetchone()[0] is None:
        print("sinais_regras: tac_alvo não existe neste banco, fica o publicado antes", file=sys.stderr)
        return [], set()
    rows = con.execute(
        "SELECT a.processo, a.empresa, a.de, a.ate, a.pago, count(*) OVER w, sum(a.pago) OVER w, "
        "EXISTS (SELECT 1 FROM public.tac_lido l WHERE l.processo = a.processo), "
        "EXISTS (SELECT 1 FROM public.tac_apuracao x WHERE x.processo = a.processo AND x.estado = 'instaurada') "
        "FROM public.tac_alvo a WHERE a.pago > 0 WINDOW w AS (PARTITION BY a.cnpj_raiz, left(a.processo, 6))").fetchall()
    if not rows:                                      # tabela em regravação ou vazia: não apagar o que estava publicado
        return [], set()
    linhas = []
    for p, empresa, de, ate, pago, n, soma, lido, instaurada in rows:
        if _digitos(p) in piso:
            continue
        periodo = f", serviço de {_mes_br(de)}" + (f" a {_mes_br(ate)}" if ate and ate != de else "") if de else ""
        resumo = (f"pago por termo de ajuste (TAC), sem contrato que cobrisse o serviço: R$ {fmt(pago)} em ordem bancária a {empresa}{periodo}"
                  + (f". A mesma empresa recebeu assim em {n} processos deste órgão (R$ {fmt(soma)})" if n > 1 else "")
                  + (". Os autos falam em apuração de responsabilidade instaurada" if instaurada else
                     ". Nos documentos lidos não se localizou apuração de responsabilidade instaurada" if lido else "")
                  + (f". Conferir o número: {avisos[_digitos(p)]}" if _digitos(p) in avisos else ""))
        linhas.append((_digitos(p), "pago_por_tac", 3, _texto(resumo)[:600],
                       "serviço essencial que não podia parar enquanto a licitação corria: conferir a causa do atraso", ""))
    return linhas, {"pago_por_tac"}


def sem_tac_repetido(linhas: list[tuple]) -> list[tuple]:
    """`tac_em_curso` sai onde `pago_por_tac` já fala do mesmo processo."""
    pagos = {x[0] for x in linhas if x[1] == "pago_por_tac"}
    return [x for x in linhas if x[1] != "tac_em_curso" or x[0] not in pagos]


def numerar(linhas: list[tuple]) -> list[tuple]:
    """Sem repetir texto, os mais fortes primeiro, até `MAX_POR_REGRA` por regra e processo."""
    vistos, conta, out = set(), {}, []
    for dig, regra, forca, resumo, ino, em in sorted(linhas, key=lambda x: (x[0], x[1], -x[2], x[3])):
        if not resumo or (dig, regra, resumo) in vistos:
            continue
        vistos.add((dig, regra, resumo))
        n = conta[(dig, regra)] = conta.get((dig, regra), 0) + 1
        if n <= MAX_POR_REGRA:
            out.append((dig, regra, n, forca, resumo, ino, em))
    return out


def _tabela() -> str:
    from compliance_agent.aplicacao.estagios import detectar as D
    return f'"{D.esquema_vigente()}".sinal_regra'


def publicar(con=None, raiz: Path = RAIZ) -> dict:
    from compliance_agent.aplicacao.estagios import detectar as D
    a, ra = dos_padroes(raiz / "data" / "padroes")
    b, rb = dos_detectores(raiz / "data" / "achados.db")
    c, rc = de_pessoas(raiz / "data")
    proprio, con, t = con is None, con or D.conectar({}), _tabela()
    try:
        e, re_ = do_tac(con, so_do_piso(raiz / "data" / "compliance.db"), ligacoes_das_obs(raiz / "data" / "compliance.db"))
        linhas, regras = numerar(sem_tac_repetido(a + b + c + e)), sorted(ra | rb | rc | re_)
        if not regras:
            raise RuntimeError("nenhuma regra lida: a tabela fica como está")
        with con.transaction():
            con.execute(DDL.format(t=t))
            con.execute(f"DELETE FROM {t} WHERE regra = ANY(%s)", (regras,))
            with con.cursor() as cur:
                cur.executemany(f"INSERT INTO {t}(processo_dig, regra, n, forca, resumo, inocente, gerado_em) "
                                "VALUES(%s,%s,%s,%s,%s,%s,%s)", linhas)
    finally:
        if proprio:
            con.close()
    return {"regras": len(regras), "processos": len({x[0] for x in linhas}), "sinais": len(linhas)}


def pedir_captura(pasta: Path, con=None) -> int:
    """Põe na fila do SEI os processos que as regras dizem faltar para saber a razão (`capturar` no resultado); quem já foi pedido fica como está.
    O que sustenta achado vai na frente; o resto espera a vez do estágio."""
    from compliance_agent.aplicacao.estagios import arvore as A
    from compliance_agent.fluxo import fila as F
    from compliance_agent.fluxo import grafo as G
    querem = {}
    for regra, d in ler_padroes(pasta):
        for k in d.get("capturar") or []:
            if re.fullmatch(r"\d{6}/\d{6}/\d{4}", n := re.sub(r"^SEI-", "", str(k.get("processo") or ""))):
                querem[n] = (querem.get(n, (False,))[0] or bool(k.get("achado")), regra)
    if not querem:
        return 0
    proprio, con = con is None, con or A.conectar()
    try:
        con.execute("SET search_path TO fluxo")
        ja = {c[7:] for c, in con.execute("SELECT chave FROM jobs WHERE tipo = 'arvore' AND chave = ANY(%s)", ([f"arvore:{n}" for n in querem],)).fetchall()}
        g, novos = G.carregar(), 0
        k, base = g.contrato_do_estagio("E2"), g.payload_do_estagio("E2")
        for n, (achado, regra) in querem.items():
            if n not in ja:
                novos += F.enfileirar(con, "arvore", f"arvore:{n}", {**base, "processo": n, "origem": f"regra:{regra}"}, prioridade=12 if achado else k["prioridade"],
                                      recursos=k["recursos"], volta=k["volta"], no_preferido=k["no_preferido"], correlation_id=f"regra:{regra}") is not None
        if not con.autocommit:
            con.commit()
        return novos
    finally:
        if proprio:
            con.close()


def do_processo(processo: str, con=None) -> list[dict]:
    """Os sinais do processo, os mais fortes primeiro, no formato de `pericia_ficha.sinais_e10`."""
    from compliance_agent.aplicacao.estagios import detectar as D
    dig = _digitos(processo)
    if not dig:
        return []
    proprio, con, t = con is None, con or D.conectar({}), _tabela()
    try:
        if con.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0] is None:
            print("sinais_regras: tabela ainda não publicada", file=sys.stderr)
            return []
        rows = con.execute(f"SELECT regra, forca, resumo, inocente FROM {t} WHERE processo_dig=%s ORDER BY forca DESC, regra, n "
                           "LIMIT %s", (dig, MAX_SINAIS)).fetchall()
    finally:
        if proprio:
            con.close()
    return [{"detector": f"regra.{r}", "estado": "INDICIO" if f >= 2 else "INCERTO", "resumo": s,
             "hipoteses_inocentes": [i] if i else []} for r, f, s, i in rows]


def acesos() -> dict[str, set[str]]:
    """Dígitos do processo → regras que acendem nele. `SO_TAC` fica fora: acende em 9 mil processos e daria por coberto um caso
    cujo achado é outro."""
    from compliance_agent.aplicacao.estagios import detectar as D
    con, out = D.conectar({}), {}
    try:
        for dig, regra in con.execute(f"SELECT DISTINCT processo_dig, regra FROM {_tabela()} WHERE regra <> ALL(%s)", (list(SO_TAC),)).fetchall():
            out.setdefault(dig, set()).add(regra)
    finally:
        con.close()
    return out


PUBLICA_ATE_H = 6               # a rotina publica de 3 em 3 horas: duas voltas perdidas é defeito


def publicadas() -> set[str]:
    from compliance_agent.aplicacao.estagios import detectar as D
    con = D.conectar({})
    try:
        return {r for r, in con.execute(f"SELECT DISTINCT regra FROM {_tabela()}").fetchall()}
    finally:
        con.close()


def sem_publicar(pasta: Path, no_banco: set[str], agora: float | None = None) -> dict[str, int]:
    """{regra: processos} com achado em arquivo há mais de `PUBLICA_ATE_H` e nenhum sinal no banco que a perícia lê."""
    out, agora = {}, agora or time.time()
    for arq in sorted(pasta.glob("*.json")):
        if arq.name.startswith("_") or arq.stem in no_banco or agora - arq.stat().st_mtime < PUBLICA_ATE_H * 3600:
            continue
        for regra, d in ler_padroes(pasta, arq.name):
            n = len({p for _, x in achados_lidos(d) for p in x["processos"]})
            if n and regra not in no_banco:
                out[regra] = n
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["publicar"]:
        print("sinais_regras: publicado " + json.dumps(publicar(), ensure_ascii=False))
        print(f"sinais_regras: {pedir_captura(RAIZ / 'data' / 'padroes')} processos pedidos ao SEI para saber a razão de um achado")
        return 0
    if len(args) == 2 and args[0] == "processo":
        print(json.dumps(do_processo(args[1]), ensure_ascii=False, indent=1))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
