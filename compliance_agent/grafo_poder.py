# -*- coding: utf-8 -*-
"""Grafo de Poder — JFN 2.0, Onda 4. Une sócios+OB+doações+folha+co-endereço num grafo único.

Constrói a vizinhança de um alvo por EXPANSÃO LOCAL (BFS limitado em saltos e fanout) —
não carrega o grafo inteiro (1,1M OBs) em memória. Arestas vêm das tabelas reais:
  cnpj —[socio]→ pessoa (QSA, socios_fornecedor)
  cnpj —[pago_por]→ ug (OB paga do SIAFE, régua `_ob_paga` — nunca o espelho TFE)
  pessoa —[doou]→ candidato (doacoes_eleitorais)
  cnpj —[co_endereco]→ cnpj (endereco_fornecedor)
  pessoa —[servidor]→ ug (registros_folha)
  cnpj —[disputou_junto]→ cnpj (2+ certames em comum no PNCP; só ao redor do alvo — 23/12/2026)

CADA ARESTA DE VÍNCULO CARREGA FORÇA (2026-07-29). Antes não carregava, e o efeito era medido:
sócio ligado por NOME puro valia o mesmo que sócio ligado por documento, e co-endereço não separava
sala de prédio — **76% das arestas de co-endereço do acervo são de prédio** (435 de 570), e valiam
0,75 quando valem 0,05. Sobrepeso de 15× em três quartos das arestas.

A régua é a de `osint/vinculos.TIPOS_ARESTA`, calibrada nas lições que a casa pagou (por prédio, o
topo do acervo é um endereço com 318 CNPJs; por sala, o mesmo dado dá grupos que significam algo).
Ela existia e não estava aqui — que é justamente onde o usuário olha o grafo.

`pago_por` NÃO recebe força: pagamento é FATO (a Ordem Bancária existe), não inferência de
proximidade. Dar-lhe força de vínculo misturaria duas coisas e inflaria o grau de qualquer
fornecedor grande.

Honestidade: vínculo é INDÍCIO de relação (presunção de legitimidade); CPF mascarado (LGPD).
"""
from __future__ import annotations

import re
import sqlite3
from compliance_agent.database.models import _resolver_db
from compliance_agent.osint.vinculos import TIPOS_ARESTA, classificar_endereco

_FANOUT = 12  # teto de vizinhos por nó (evita explosão em UG/sócio de alto grau)

# Relações que são FATO registrado, não inferência de proximidade — não recebem força de aresta.
_RELACOES_FACTUAIS = ("pago_por", "disputou_junto")

# Como cada relação do grafo se traduz na régua fechada de `osint/vinculos`.
_REL_PARA_TIPO = {"doou": "doou_para", "servidor": "servidor_de"}


def _TEM_COLUNA(con, tabela: str, coluna: str) -> bool:
    try:
        return coluna in {r[1] for r in con.execute(f"PRAGMA table_info({tabela})")}
    except Exception:  # noqa: BLE001
        return False


def _COL_CPF_RESOLVIDO(con) -> str:
    """`cpf_resolvido` se a coluna existir, senão o literal vazio.

    A coluna vem do enriquecimento e falta em base sintética e em cópia antiga. Referenciá-la sem
    checar derrubava a consulta inteira — e um grafo que não abre é pior que um grafo com a
    graduação um degrau abaixo.
    """
    return "cpf_resolvido" if _TEM_COLUNA(con, "socios_fornecedor", "cpf_resolvido") else "''"


def forca_da_relacao(rel: str) -> tuple[float | None, str | None]:
    """`(forca, tipo_calibrado)` de uma relação simples. `(None, None)` para relação factual."""
    if rel in _RELACOES_FACTUAIS:
        return None, None
    tipo = _REL_PARA_TIPO.get(rel, rel)
    t = TIPOS_ARESTA.get(tipo)
    return (t.forca, t.id) if t else (None, None)


def calibrar_socio(doc_resolvido: str = "", doc_mascarado: str = "") -> tuple[str, float, str]:
    """Gradua a aresta de sócio pelo QUANTO a pessoa está identificada — três graus.

    O grau do meio é o que mais aparece: a Receita mascara o CPF de todo sócio, e 94,9% dos vínculos
    do acervo (29.837 de 31.449) só têm nome + seis dígitos centrais. Tratar isso como documento
    pleno inflaria; tratar como nome puro jogaria fora informação real.
    """
    if (doc_resolvido or "").strip():
        t = TIPOS_ARESTA["mesmo_socio"]
        return t.id, t.forca, ""
    if (doc_mascarado or "").strip():
        t = TIPOS_ARESTA["mesmo_socio_doc_parcial"]
        return t.id, t.forca, t.exculpatoria
    t = TIPOS_ARESTA["nome_igual_sem_documento"]
    return t.id, t.forca, t.exculpatoria


def calibrar_endereco(endereco: str, complemento: str = "") -> tuple[str, float, str]:
    """`mesma_sala` (0,75) × `mesmo_predio` (0,05) — a diferença de 15× que faltava aqui.

    Delega a `osint/vinculos.classificar_endereco`, que também trata endereço de natureza
    compartilhada (coworking, escritório virtual, caixa postal) como prédio mesmo havendo sala.
    """
    tipo, obs = classificar_endereco(endereco or "", complemento or "")
    t = TIPOS_ARESTA[tipo]
    return t.id, t.forca, "; ".join(obs) or t.exculpatoria


def _con() -> sqlite3.Connection:
    return sqlite3.connect(str(_resolver_db()))


from compliance_agent.cpf_cnpj import digitos as _digits  # noqa: E402


def _norm_nome(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").upper()).strip()


def _linhas(con, sql: str, params: tuple) -> list:
    """Consulta a fonte que pode faltar numa base parcial (cópia antiga, teste)."""
    try:
        return con.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such" not in str(exc):
            raise
        return []


def _cnpj_da_raiz(con, raiz: str) -> str | None:
    """O CNPJ inteiro de uma raiz de 8 dígitos: o que mais recebeu OB, senão o do PNCP, senão o do quadro de sócios."""
    from compliance_agent.cruzamentos_intel import _ob_paga
    faixa = (raiz, raiz + "~")
    for sql in (f"SELECT credor FROM ob_orcamentaria_siafe WHERE {_ob_paga(con)} AND credor>=? AND credor<? AND length(credor)=14 "
                "GROUP BY 1 ORDER BY SUM(valor) DESC LIMIT 1",
                "SELECT fornecedor_cnpj FROM pncp_resultado WHERE fornecedor_cnpj>=? AND fornecedor_cnpj<? AND length(fornecedor_cnpj)=14 "
                "GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1",
                "SELECT cnpj FROM socios_fornecedor WHERE cnpj>=? AND cnpj<? LIMIT 1"):
        if r := _linhas(con, sql, faixa):
            return r[0][0]
    return None


def _resolver_alvo(con, alvo: str) -> str | None:
    """Resolve o alvo num node-id: 'cnpj:<14>' | 'socio:<nome>' | 'cand:<nome>' | 'ug:<cod>'. Aceita 'emp:<raiz de 8>', o
    identificador da rede de comunidades (`grafo_comunidades`): por nome, «AMQ Baixada» não era achada e outra abria."""
    d = _digits(alvo)
    if len(d) == 8:
        c = _cnpj_da_raiz(con, d)
        return f"cnpj:{c}" if c else None
    if len(d) == 14:
        # só é nó se o CNPJ aparece em alguma fonte (senão = fora do universo de dados)
        existe = con.execute(
            "SELECT 1 FROM socios_fornecedor WHERE cnpj=? LIMIT 1", (d,)).fetchone() or \
            con.execute(
                "SELECT 1 FROM ordens_bancarias WHERE "
                "REPLACE(REPLACE(REPLACE(favorecido_cpf,'.',''),'/',''),'-','')=? LIMIT 1",
                (d,)).fetchone()
        return f"cnpj:{d}" if existe or _cnpj_da_raiz(con, d[:8]) == d else None
    if d and len(d) in (6, 7) and con.execute(
            "SELECT 1 FROM ordens_bancarias WHERE ug_codigo=? LIMIT 1", (d,)).fetchone():
        return f"ug:{d}"
    nome = _norm_nome(alvo)
    # empresa por nome?
    row = con.execute(
        "SELECT favorecido_cpf FROM ordens_bancarias WHERE UPPER(favorecido_nome) LIKE ? "
        "AND LENGTH(REPLACE(REPLACE(REPLACE(favorecido_cpf,'.',''),'/',''),'-',''))=14 LIMIT 1",
        (f"%{nome}%",)).fetchone()
    if row:
        return f"cnpj:{_digits(row[0])}"
    exatas = _linhas(con, "SELECT cnpj_basico FROM empresas_min WHERE razao_social=? LIMIT 2", (nome,))
    if len(exatas) == 1 and (c := _cnpj_da_raiz(con, exatas[0][0])):
        return f"cnpj:{c}"
    # candidato?
    if con.execute("SELECT 1 FROM doacoes_eleitorais WHERE UPPER(nome_candidato) LIKE ? LIMIT 1",
                   (f"%{nome}%",)).fetchone():
        return f"cand:{nome}"
    # sócio/doador por nome
    if con.execute("SELECT 1 FROM socios_fornecedor WHERE socio_nome_norm LIKE ? LIMIT 1",
                   (f"%{nome}%",)).fetchone():
        return f"socio:{nome}"
    return None


def _expandir(con, node: str, so_contrato: bool) -> list[tuple]:
    """Vizinhos de um nó: [(vizinho_id, tipo_aresta, attrs_no)]. Limitado a _FANOUT por classe."""
    tipo, _, val = node.partition(":")
    out: list[tuple] = []

    if tipo == "cnpj":
        cnpj = val
        # UGs que pagaram (pago_por)
        from compliance_agent.cruzamentos_intel import _ob_paga     # total_ob = OB PAGA do SIAFE
        for ug, ugn, tot in con.execute(
                f"SELECT ug_emitente, '', SUM(valor) FROM ob_orcamentaria_siafe WHERE credor=? AND {_ob_paga(con)} "
                "GROUP BY ug_emitente ORDER BY SUM(valor) DESC LIMIT ?", (cnpj, _FANOUT)):
            # nome CANÔNICO da UG (ITERJ p/ 133100), consistente com /relatorio e /orgao — não o
            # ug_nome cru da OB (que às vezes traz o órgão superior). Fallback ao nome cru.
            from compliance_agent import ugs as _ugs
            _lbl = _ugs.nome_canonico(str(ug), fallback="") or ugn or str(ug)
            out.append((f"ug:{ug}", "pago_por", {"label": _lbl, "total_ob": round(tot or 0, 2)}))
        if so_contrato:
            return out
        # sócios (QSA) — força graduada pelo quanto a pessoa está identificada.
        # `cpf_resolvido` é coluna de enriquecimento e pode não existir (base sintética, cópia
        # antiga): sem ela a graduação cai um degrau, para `mesmo_socio_doc_parcial`, que é o
        # honesto — e não quebra a consulta inteira.
        for nome, doc, doc_res in con.execute(
                f"SELECT socio_nome_norm, socio_doc, {_COL_CPF_RESOLVIDO(con)} "
                f"FROM socios_fornecedor WHERE cnpj=? LIMIT ?", (cnpj, _FANOUT)):
            if nome:
                tipo, forca, obs = calibrar_socio(doc_res or "", doc or "")
                out.append((f"socio:{nome}", "socio",
                            {"label": nome, "doc": doc, "forca": forca,
                             "tipo_calibrado": tipo, "ressalva": obs}))
        if not any(x[1] == "socio" for x in out):          # fora do quadro da casa: o quadro da Receita
            for nome, doc in _linhas(con, "SELECT nome_norm, doc_socio FROM socios_receita WHERE cnpj_basico=? AND nome_norm<>'' "
                                          "ORDER BY nome_norm LIMIT ?", (cnpj[:8], _FANOUT)):
                tipo, forca, obs = calibrar_socio("", doc or "")
                out.append((f"socio:{nome}", "socio", {"label": nome, "doc": doc, "forca": forca, "tipo_calibrado": tipo, "ressalva": obs}))
        # co-endereço — sala (0,75) × prédio (0,05); 76% do acervo é prédio.
        # `endereco` (o texto com complemento) é o que distingue sala de prédio, e pode não existir
        # em base reduzida; sem ele resta o `endereco_norm`, que já vem sem complemento — e aí a
        # aresta cai para `mesmo_predio`, que é o resultado honesto para quem não pode ver a sala.
        _col_end = "b.endereco" if _TEM_COLUNA(con, "endereco_fornecedor", "endereco") else "b.endereco_norm"
        for c2, end2 in con.execute(
                f"SELECT b.cnpj, {_col_end} FROM endereco_fornecedor a JOIN endereco_fornecedor b "
                f"ON a.endereco_norm=b.endereco_norm AND a.cnpj<>b.cnpj WHERE a.cnpj=? LIMIT ?",
                (cnpj, _FANOUT)):
            tipo, forca, obs = calibrar_endereco(end2 or "")
            out.append((f"cnpj:{_digits(c2)}", "co_endereco",
                        {"label": c2, "endereco": end2, "forca": forca,
                         "tipo_calibrado": tipo, "ressalva": obs}))

    elif tipo == "socio":
        nome = val
        # outras empresas do mesmo sócio — MESMA graduação: por nome puro isto vale 0,10
        for c2, doc, doc_res in con.execute(
                f"SELECT cnpj, MAX(socio_doc), MAX({_COL_CPF_RESOLVIDO(con)}) "
                f"FROM socios_fornecedor WHERE socio_nome_norm=? GROUP BY cnpj LIMIT ?",
                (nome, _FANOUT)):
            tipo, forca, obs = calibrar_socio(doc_res or "", doc or "")
            out.append((f"cnpj:{_digits(c2)}", "socio",
                        {"label": c2, "forca": forca, "tipo_calibrado": tipo, "ressalva": obs}))
        if so_contrato:
            return out
        # doações que esse nome fez
        for cand, partido, val_d in con.execute(
                "SELECT nome_candidato, MAX(partido), SUM(valor) FROM doacoes_eleitorais "
                "WHERE UPPER(nome_doador)=? GROUP BY nome_candidato ORDER BY SUM(valor) DESC LIMIT ?",
                (nome, _FANOUT)):
            _f, _t = forca_da_relacao("doou")
            out.append((f"cand:{_norm_nome(cand)}", "doou",
                        {"label": cand, "partido": partido, "valor": round(val_d or 0, 2),
                         "forca": _f, "tipo_calibrado": _t}))

    elif tipo == "ug":
        ug = val
        # top empresas pagas
        from compliance_agent.cruzamentos_intel import _ob_paga     # total_ob = OB PAGA do SIAFE
        for cpf, nm, tot in con.execute(
                "SELECT credor, MAX(nome_credor), SUM(valor) FROM ob_orcamentaria_siafe "
                f"WHERE ug_emitente=? AND {_ob_paga(con)} AND length(credor)=14 AND credor NOT GLOB '*[^0-9]*' "
                "GROUP BY credor ORDER BY SUM(valor) DESC LIMIT ?",
                (ug, _FANOUT)):
            if len(_digits(cpf)) == 14:
                out.append((f"cnpj:{_digits(cpf)}", "pago_por",
                            {"label": nm, "total_ob": round(tot or 0, 2)}))

    elif tipo == "cand":
        nome = val
        # doadores do candidato
        for doador, doc, val_d in con.execute(
                "SELECT nome_doador, MAX(cpf_cnpj_doador), SUM(valor) FROM doacoes_eleitorais "
                "WHERE UPPER(nome_candidato) LIKE ? GROUP BY nome_doador ORDER BY SUM(valor) DESC LIMIT ?",
                (f"%{nome}%", _FANOUT)):
            d = _digits(doc)
            vid = f"cnpj:{d}" if len(d) == 14 else f"socio:{_norm_nome(doador)}"
            _f, _t = forca_da_relacao("doou")
            out.append((vid, "doou", {"label": doador, "valor": round(val_d or 0, 2),
                                      "forca": _f, "tipo_calibrado": _t}))

    return out


def _disputas(con, cnpj: str) -> list[tuple]:
    """Quem disputou 2 ou mais certames junto com esta empresa (PNCP). Certame com mais de 20 empresas não diz nada."""
    raiz = cnpj[:8]
    return [(f"cnpj:{c}", "disputou_junto", {"label": nome or c, "certames": n}) for c, nome, n in _linhas(con, """
        WITH m AS (SELECT DISTINCT certame FROM pncp_resultado WHERE fornecedor_cnpj>=? AND fornecedor_cnpj<?),
             t AS (SELECT p.certame FROM pncp_resultado p JOIN m USING (certame) GROUP BY 1
                   HAVING COUNT(DISTINCT substr(p.fornecedor_cnpj,1,8)) BETWEEN 2 AND 20)
        SELECT MAX(fornecedor_cnpj), MAX(fornecedor_nome), COUNT(DISTINCT certame) n FROM pncp_resultado JOIN t USING (certame)
        WHERE length(fornecedor_cnpj)=14 AND substr(fornecedor_cnpj,1,8)<>? GROUP BY substr(fornecedor_cnpj,1,8) HAVING n>=2
        ORDER BY n DESC, 1 LIMIT ?""", (raiz, raiz + "~", raiz, _FANOUT))]


def _rotulo_raiz(con, raiz: str) -> str | None:
    """Nome legível do nó central (dono, 10/12/2026: «nomes de empresas, não códigos»). Os vizinhos já vêm com nome
    no atributo da aresta; a raiz não tinha. CNPJ → nome do favorecido na OB (ou razão social do QSA); UG → nome
    canônico; sócio/candidato → o próprio nome. Sem achado → None (a tela cai no código formatado)."""
    tipo, _, val = raiz.partition(":")
    if tipo == "cnpj":
        # as duas grafias em vez de REPLACE na coluna, que anulava o índice (23/12/2026: 11 a 16 s por desenho no painel)
        pontuado = f"{val[:2]}.{val[2:5]}.{val[5:8]}/{val[8:12]}-{val[12:]}"
        for sql, args in (
                ("SELECT favorecido_nome FROM ordens_bancarias WHERE favorecido_cpf IN (?,?) AND COALESCE(favorecido_nome,'')<>'' "
                 "LIMIT 1", (val, pontuado)),
                ("SELECT razao_social FROM socios_fornecedor WHERE cnpj=? AND COALESCE(razao_social,'')<>'' LIMIT 1", (val,)),
                ("SELECT razao_social FROM empresas_min WHERE cnpj_basico=?", (val[:8],))):
            try:
                r = con.execute(sql, args).fetchone()
            except sqlite3.OperationalError:            # coluna/tabela ausente numa base parcial: tenta a próxima fonte
                continue
            if r and r[0]:
                return str(r[0]).strip()
        return None
    if tipo == "ug":
        from compliance_agent import ugs as _ugs
        nome = _ugs.nome_canonico(val, fallback="")
        if not nome:
            r = con.execute("SELECT ug_nome FROM ordens_bancarias WHERE ug_codigo=? AND COALESCE(ug_nome,'')<>'' LIMIT 1", (val,)).fetchone()
            nome = r[0] if r else ""
        return nome or None
    return val or None


def vizinhanca(alvo: str, saltos: int = 2, so_contrato: bool = False) -> dict:
    """Subgrafo ao redor do alvo até `saltos` (BFS limitado). Retorna {ok, alvo, nos, arestas, n_nos}."""
    if not _resolver_db().exists():
        return {"ok": False, "erro": "compliance.db ausente"}
    saltos = max(1, min(int(saltos), 3))
    con = _con()
    try:
        raiz = _resolver_alvo(con, alvo)
        if not raiz:
            return {"ok": True, "alvo": alvo, "nos": [], "arestas": [],
                    "_nota": f"INDISPONÍVEL: alvo '{alvo}' não encontrado (CNPJ/UG/nome)."}
        nos: dict[str, dict] = {raiz: {"id": raiz, "tipo": raiz.split(":")[0], "salto": 0, "label": _rotulo_raiz(con, raiz)}}
        arestas: list[dict] = []
        vistas: set[tuple] = set()
        fronteira = [raiz]
        for nivel in range(1, saltos + 1):
            nova = []
            for node in fronteira:
                viz_do_no = _expandir(con, node, so_contrato)
                if node == raiz and raiz.startswith("cnpj:") and not so_contrato:
                    viz_do_no += _disputas(con, raiz[5:])
                for viz, rel, attrs in viz_do_no:
                    if viz not in nos:
                        nos[viz] = {"id": viz, "tipo": viz.split(":")[0], "salto": nivel,
                                    "label": attrs.get("label")}
                        if rel != "disputou_junto":          # concorrente é contexto: abrir a rede dele viraria novelo
                            nova.append(viz)
                    chave = tuple(sorted([node, viz])) + (rel,)
                    if chave not in vistas:
                        vistas.add(chave)
                        arestas.append({"de": node, "para": viz, "rel": rel, **{
                            k: v for k, v in attrs.items() if k != "label"}})
            fronteira = nova
            if not fronteira:
                break
        return {"ok": True, "alvo": alvo, "raiz": raiz, "n_nos": len(nos),
                "nos": list(nos.values()), "arestas": arestas,
                "_fonte": "QSA + OB + TSE + folha + co-endereço + disputas no PNCP (compliance.db)",
                "_regua": {
                    "o_que_e": ("Cada aresta de VÍNCULO traz `forca` (0-1) e `tipo_calibrado`. Força "
                                "é o quanto aquela aresta, SOZINHA, aproxima duas entidades."),
                    "graus": {tid: {"forca": tt.forca, "descricao": tt.descricao,
                                    "explicacao_inocente": tt.exculpatoria}
                              for tid, tt in TIPOS_ARESTA.items()
                              if tid in ("mesmo_socio", "mesmo_socio_doc_parcial",
                                         "nome_igual_sem_documento", "mesma_sala",
                                         "mesmo_predio", "doou_para")},
                    "pago_por": ("Sem força: pagamento é FATO registrado (a Ordem Bancária existe), "
                                 "não inferência de proximidade."),
                    "por_que_importa": ("76% das arestas de co-endereço do acervo são de PRÉDIO "
                                        "(435 de 570) e valem 0,05, não 0,75 — o topo do acervo por "
                                        "prédio é um endereço com 318 CNPJs. E só 3,8% dos vínculos "
                                        "de sócio têm CPF resolvido; 94,9% têm nome + máscara da "
                                        "Receita, cuja colisão medida é ~4%."),
                },
                "_corte": (f"De cada empresa ou pessoa aparecem até {_FANOUT} ligações de cada tipo: pagamentos e disputas pelos "
                           "maiores; sócios e endereços sem ordem de importância. Pode haver mais."),
                "_nota": ("Vínculo = indício de relação (presunção de legitimidade); CPF mascarado "
                          "(LGPD). Caminho FORTE vale mais que caminho curto: para afirmar vínculo "
                          "numa peça, suba a cadeia de sócios por documento (beneficiário final, na "
                          "ficha da empresa).")}
    finally:
        con.close()


def comunidades(ug: str | None = None, limite: int = 20) -> dict:
    """Detecta comunidades (sócios/co-endereço comuns) entre fornecedores — reusa grafo_cartel/rede."""
    try:
        from compliance_agent import grafo_cartel
        base = grafo_cartel.captura_orgaos(limite=limite) if not ug else \
            grafo_cartel.vizinhanca_cartel(ug, limite=limite)
        return {"ok": True, "comunidades": base,
                "_nota": "Indício de cluster (sócio/endereço/órgão comum), não prova de cartel."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "erro": str(e)}
