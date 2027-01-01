# -*- coding: utf-8 -*-
"""Triagem automática da quarentena — o remédio `quarentena` do E18 (fluxo/remedios.REMEDIOS, SLO fila_quarentena).

Gabarito: a triagem manual de 4/12/2026 (1.255 jobs presos, um por um — vault/refatoracao/UNTANGLE-2026-12-04.md).
Só as classes que lá se mostraram MECÂNICAS viram regra; o resto continua «só por gente» e a saúde as nomeia.

  R1 superado        rotina da AGENDA ou do religar (chave `…:agenda:…`/`…:religar:…`) com execução POSTERIOR do mesmo tipo em `feito`
                     ⇒ cancelado (o horário seguinte já fez o trabalho; a linha antiga só sujava a saúde); vale também para `falhou_efeito`
  R2 trava_ocupada   «trava … ocupada (a rotina já roda fora deste job)» ⇒ cancelado (correto: rodou fora)
  R3 transitorio     tempo estourado, SIGTERM/SIGKILL (também o do governador), rede caída, WSL sem instância, 5xx do provedor, GPU em falha
                     (CUDA), lease vencido (nó caiu), e o que o próprio código marca «tento de novo» ⇒ volta à fila,
                     no MÁXIMO `MAX_REABERTURAS` vezes por chave (contador em payload.triagem) e só depois de `ESPERA_S`
                     na quarentena — nunca laço

  R4 binario_achado  «… não é a versão …» ou «… não está no disco …» de um sha que o índice `binario_onde` SABE onde está ⇒ volta à fila (mesmo teto). 22/12/2026:
                     ~240 presos do dia em que a VM-3 não estava nas rotas; o arquivo certo estava lá
  R5 conferencia     estado `falhou_efeito` de texto/ocr/capturar/arvore: a conferência leu o arquivo enquanto outro job do mesmo
                     sha o regravava, ou faltou 1 documento que o SEI não entregou naquela hora ⇒ volta à fila após 6 h (mesmo teto)

  R6 binario_perdido o mesmo erro com o binário fora do índice E do arquivo frio, sem outra versão binária do documento ⇒ pede a
                     RECAPTURA uma vez (`recaptura_pedida`) e reabre a árvore; o job fica preso até o binário voltar (R4)
  R7 versao_superada trabalho de texto/ocr/conferência sobre um PDF que o SEI já reentregou em outra versão, e o texto da versão ATUAL
                     está feito ou na fila ⇒ cancelado (23/12/2026: 82 de 222; a peça segue pela versão nova); ou sobre uma cópia
                     perdida, com outra cópia do mesmo documento localizada e lida

  R9 outra_copia     a cópia pedida se perdeu, mas há OUTRA do mesmo documento guardada e que ninguém mandou ler ⇒ pede a leitura dela
                     (24/12/2026: 902 documentos de 12 processos; a R7 fecha o trabalho da cópia perdida quando a outra for lida)

  R8 rotina_unica    rotina de linha única (chave = tipo, disparada por evento) ⇒ volta à fila (mesmo teto): não há «próximo
                     horário» que a refaça

  R10 sem_anexo      texto de um arquivo perdido cujo documento o SEI diz não ter anexo (`capturar.SEM_ANEXO`), sem cópia dele em lugar
                     nenhum ⇒ cancelado com esse motivo; a ficha o declara indisponível (`fatos.acervo_do_estagio`)
  R11 word_antigo    .doc que só o LibreOffice lê, numa máquina que não o tem ⇒ volta à fila só para a VM-1 (mesmo teto)

  R12 leitor_novo    texto/confirmar_ocr que falhou por defeito do LEITOR já consertado (PDF com índice de páginas quebrado
                     ou cortado, RTF, ZIP cortado, CSV que estourava o tempo, lateral que já chegou, correção repetida
                     na folha) ⇒ volta UMA vez por versão `LEITOR` (mudou o leitor, mudar a data). Word antigo vai só à VM-1
  R13 com_senha      arquivo com senha gravado antes de o código o declarar ⇒ ganha a marca [fora_de_alcance] (segue na
                     quarentena, na lista do dono)
  R14 recaptura_logada  original que veio pela via logada, perdido, com o pedido dado por atendido pela cópia pública ⇒
                     reabre a árvore UMA vez

  R15 regra_nova     leitura FEITA que a regra anterior de «inválido» descartou ⇒ relida UMA vez por `texto.REGRA_INVALIDO`. 30/12/2026:
                     a regra foi corrigida em 23/12 e os documentos reprovados por ela (propostas de 54 e 166 folhas) seguiam fora

  (à parte)          processo que a pesquisa pública NÃO ENCONTRA: `reconsultar_publica`, uma vez por noite e com teto, chamada
                     pela rotina `crc_pares_sei_rj` (tools/sei_rj_crc_pares --reconsultar)

NÃO toca (fica para gente): `fora_de_alcance` (SEI RESTRITO etc.), ErroPermanente de conteúdo («não é a versão»,
«sha256 diferente») sem o binário no índice, decisão do dono (calibrar sem fonte), rotina de agenda sem execução posterior boa (defeito vivo:
a folha do Estado ficou 8 dias assim — reabrir esconderia). Nunca apaga linha (runbook do SLO).

    python -m compliance_agent.fluxo.triagem_quarentena            # simula: o que faria e por quê
    python -m compliance_agent.fluxo.triagem_quarentena --aplicar
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter

SO_NA_VM1 = "só a VM-1 lê"            # o fim de `texto.SO_NA_VM1`
MAX_REABERTURAS = 2
# O teto vale por janela: ~60 mortos por falta de memória em 17/12 gastaram as 2 vezes no mesmo dia ruim e ficaram presos
# para sempre, com a causa já consertada (22/12/2026).
JANELA_REABERTURAS_D = 5
CONFERENCIA_ESPERA_S = 6 * 3600
_TIPOS_CONFERENCIA = ("texto", "ocr", "capturar", "arvore", "arquivar")
LEITOR = "2027-01-01a"
_TIPOS_LEITOR = ("texto", "confirmar_ocr", "capturar")
_RX_RELER = re.compile(r"não abre como documento|Invalid number of pages|cycle in page tree|nesting too deep|sem texto legível"
                       r"|sem lateral do E5|correção ambígua|\Arc=124\s*\Z|fila de login: \d+ s sem vez")
_RX_SENHA = re.compile(r"com senha; só abre com a senha")
ESPERA_S = 3600
_RX_TRAVA = re.compile(r"trava \S+ ocupada \(a rotina já roda fora deste job\)")
_RX_TRANSITORIO = re.compile(
    r"rc=(?:124|-15|-9)\b|tempo estourado|timed out after|Connection timed out|not responding|Connection reset"
    r"|E_ILLEGAL_STATE_CHANGE|Internal Server Error|\b50[234]\b|chrome-error://"
    r"|ERR_CONNECTION_(?:CLOSED|RESET|REFUSED)|ERR_TIMED_OUT|UNEXPECTED_EOF_WHILE_READING|Broken pipe"  # 9/12: rajada SEI
    r"|\[Errno 19\] No such device"  # 9/12: HD2 (/mnt/f) obsoleto após reinício do it-campo — 643 OCR presos
    # 11/12: queda da GPU do it-campo (TDR 09/12) — o próprio código já declara o transitório na mensagem
    r"|tento de novo|HD desligado\?|CUDA error\(\d+\)|cudaError|lease vencido"
    # 16/12: SIGKILL do governador por pressão de memória do NÓ (31 confirmar_ocr presos; a causa — 1,5 GB de páginas
    # por job — saiu em 6e1409c8). A morte diz da máquina naquela hora, não do documento
    r"|morto pelo governador"
    # 21/12: VM-2 caiu à tarde de 20/12 — o texto não puxou o binário dela (rsync rc=12 «connection unexpectedly
    # closed», rc=255 ssh). ~570 presos. É a rede daquela hora; rc=23 (arquivo ausente na origem) NÃO entra
    r"|rsync falhou: \S+ rc=(?:12|255)\b"
    # 22/12: a consulta pública do SEI devolveu página vazia no lugar do JSON da árvore (28 presos)
    r"|JSONDecodeError: Expecting value: line 1 column 1 \(char 0\)"
    # 23/12: navegador sem rede no it-campo e disco cheio por minutos (o alívio de disco já libera)
    r"|ERR_SOCKET_NOT_CONNECTED|No space left on device"
    # 29/12/2026: índice do armazenamento ocupado além dos 60 s de espera; e o recorte temporário do índice central apagado
    # por outro trabalhador no meio da listagem (consertado no mesmo dia)
    r"|database is locked|jfn-frio/central/tmp\w+\.db")
# 25/12/2026: «nenhuma cópia com o sha certo» é o mesmo arquivo perdido, dito pela conferência do OCR
_RX_VERSAO = re.compile(r"não é a versão|não está no disco \(procurei|nenhuma cópia com o sha certo"
                        # 01/01/2027: o mesmo arquivo perdido, dito pelo arquivamento (140001/004232/2026)
                        r"|não está no disco e não há arquivamento")
# 23/12/2026: 37 textos de arquivo que NÃO existe mais na origem (rc=23) voltavam à fila como «queda de rede»
_RX_SUMIU = re.compile(r"não está no disco \(procurei.*rsync falhou: \S+ rc=23\b", re.S)
_RX_NUNCA = re.compile(r"\[fora_de_alcance\]|não é a versão|sha256 diferente|não está no config/fluxo\.yaml"
                       r"|fonte de conferidos inexistente")


def classificar(tipo: str, chave: str, erro: str, reaberturas: int, feito_depois: bool,
                 binario_achado: bool = False, estado: str = "quarentena", ultima: bool = False) -> str | None:
    """A regra que vale para o job, ou None (fica para gente). Puro."""
    erro = erro or ""
    if estado == "quarentena" and _RX_SENHA.search(erro) and "[fora_de_alcance]" not in erro:
        return "R13_com_senha"
    if estado == "falhou_efeito":
        if ":agenda:" in chave and feito_depois:         # 01/01/2027: a falha já superada ficava no sensor do motor para sempre
            return "R1_superado"
        return "R5_conferencia" if tipo in _TIPOS_CONFERENCIA and reaberturas < MAX_REABERTURAS else None
    if binario_achado and _RX_VERSAO.search(erro) and reaberturas < MAX_REABERTURAS:
        return "R4_binario_achado"
    if _RX_NUNCA.search(erro):
        return None
    if tipo == "texto" and SO_NA_VM1 in erro:
        return "R11_word_antigo" if reaberturas < MAX_REABERTURAS else None
    if (":agenda:" in chave or ":religar:" in chave) and feito_depois:      # religar = disparo único (O9.0)
        return "R1_superado"
    if _RX_TRAVA.search(erro):
        return "R2_trava_ocupada"
    if _RX_SUMIU.search(erro):
        return None                        # o «Broken pipe» que vem junto é o eco do rsync; quem resolve é a R6 (recaptura)
    if _RX_TRANSITORIO.search(erro) and reaberturas < MAX_REABERTURAS and ":agenda:" not in chave:
        return "R3_transitorio"            # rotina de agenda transitória espera o próximo horário (R1 a encerra)
    # …menos a que perdeu o lease (a máquina parou, não a rotina) sem outro disparo depois: volta UMA vez. 23/12/2026: o
    # backup diário do compliance.db morreu às 4h38 e o dia ficaria sem cópia, calado.
    if ultima and reaberturas == 0 and ":agenda:" in chave and "lease vencido" in erro:
        return "R3_transitorio"
    # Rotina de linha ÚNICA (chave = tipo, disparada por evento): sem horário seguinte, uma quarentena a matava para sempre
    # (a releitura das OBs do SIAFE ficou calada de 18 a 24/12/2026). O teto por janela impede laço.
    if chave == tipo and tipo.startswith("legado:") and reaberturas < MAX_REABERTURAS:
        return "R8_rotina_unica"
    return None


# 21/12/2026: o EXISTS por linha varria 1,3 milhão de jobs para CADA um dos 4 mil em quarentena (> 3 min com o PG
# ocupado, toda rodada). «Feito depois» só decide agenda/religar (`classificar`): um máximo por tipo, só desses tipos.
_SQL_CANDIDATOS = """
WITH q AS MATERIALIZED (
  SELECT id, tipo, chave, estado, erro_resumo, payload, concluido_em, (chave LIKE '%%:agenda:%%' OR chave LIKE '%%:religar:%%') AS unico
  FROM jobs WHERE (estado = 'quarentena' AND concluido_em < now() - make_interval(secs => %(espera)s))
     OR (estado = 'falhou_efeito' AND chave LIKE '%%:agenda:%%')
     OR (estado = 'falhou_efeito' AND tipo = ANY(%(tipos)s) AND concluido_em < now() - make_interval(secs => %(conf)s))),
u AS MATERIALIZED (
  SELECT tipo, max(concluido_em) AS em FROM jobs
  WHERE estado = 'feito' AND tipo = ANY(ARRAY(SELECT DISTINCT tipo FROM q WHERE unico)) GROUP BY tipo)
SELECT q.id, q.tipo, q.chave, coalesce(q.erro_resumo, ''), 
       CASE WHEN (q.payload->'triagem'->>'em')::timestamptz > now() - make_interval(days => %(janela)s)
            THEN coalesce((q.payload->'triagem'->>'n')::int, 0) ELSE 0 END,
       q.unico AND coalesce(u.em > q.concluido_em, false), q.payload->>'sha256', q.estado
FROM q LEFT JOIN u USING (tipo)"""


def candidatos(con, espera_s: int = ESPERA_S) -> list[tuple]:
    """(id, tipo, chave, erro, reaberturas na janela, feito depois, sha256, estado) do que já esperou o bastante."""
    return con.execute(_SQL_CANDIDATOS, {"espera": espera_s, "conf": max(espera_s, CONFERENCIA_ESPERA_S),
                                         "tipos": list(_TIPOS_CONFERENCIA), "janela": JANELA_REABERTURAS_D}).fetchall()


def _ultimos_disparos(con, linhas) -> set[int]:
    """Dos disparos de agenda que perderam o lease, os que não têm outro job do mesmo tipo criado depois."""
    ids = [x[0] for x in linhas if ":agenda:" in x[2] and "lease vencido" in x[3]]
    return {r[0] for r in con.execute(
        "SELECT j.id FROM jobs j WHERE j.id = ANY(%s) AND NOT EXISTS (SELECT 1 FROM jobs n WHERE n.tipo = j.tipo "
        "AND n.criado_em > j.criado_em)", (ids,))} if ids else set()


def _achados(con, linhas) -> set[str]:
    """Dos sha256 dos jobs «não é a versão», os que o índice de binários sabe onde estão (sem o índice: nenhum)."""
    shas = sorted({x[6] for x in linhas if x[6] and _RX_VERSAO.search(x[3])})
    if not shas or con.execute("SELECT to_regclass('public.binario_onde')").fetchone()[0] is None:
        return set()
    achados = {x[0] for x in con.execute("SELECT DISTINCT sha256 FROM public.binario_onde WHERE sha256 = ANY(%s)", (shas,))}
    # o que o E7 arquivou também se sabe onde está; a R6 o pula (tem arquivamento), e sem isto ele ficava preso
    if con.execute("SELECT to_regclass('public.arquivamento')").fetchone()[0]:
        achados |= {x[0] for x in con.execute("SELECT DISTINCT sha256 FROM public.arquivamento WHERE sha256 = ANY(%s)", (shas,))}
    return achados


_SQL_PERDIDOS = """
SELECT DISTINCT x.processo, x.doc_id FROM unnest(%(p)s::text[], %(d)s::text[], %(s)s::text[]) x(processo, doc_id, sha)
WHERE EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = x.processo AND v.doc_id = x.doc_id AND v.sha256 = x.sha
              AND v.hash_de = 'binario')
  AND NOT EXISTS (SELECT 1 FROM {e}.versoes v JOIN {e}.versoes eu ON eu.processo = v.processo AND eu.doc_id = v.doc_id
                  AND eu.sha256 = x.sha AND eu.hash_de = 'binario' WHERE v.processo = x.processo AND v.doc_id = x.doc_id
                  AND v.sha256 <> x.sha AND v.hash_de = 'binario' AND v.vista_em > eu.vista_em)
  AND NOT EXISTS (SELECT 1 FROM {e}.binario_onde b WHERE b.sha256 = x.sha)
  AND NOT EXISTS (SELECT 1 FROM {e}.arquivamento a WHERE a.sha256 = x.sha)
  AND NOT EXISTS (SELECT 1 FROM {e}.recaptura_pedida r WHERE r.processo = x.processo AND r.doc_id = x.doc_id)"""


# ↑ só versão mais NOVA dispensa o pedido (dela cuida a R7). 23/12/2026: qualquer outra versão dispensava, e 116 documentos
#   cuja versão atual se perdeu, com uma antiga no registro, ficaram presos sem ninguém pedir de novo ao SEI.
def pedir_recapturas(con, linhas, reabrir_arvore, esquema: str = "public") -> int:
    """R6: pede ao SEI, UMA vez por documento, o binário que não existe em lugar nenhum. Devolve quantos pediu. Vale para
    qualquer trabalho da versão: até 25/12/2026 o original perdido só no arquivamento ou na conferência ninguém pedia (25 presos)."""
    from compliance_agent.aplicacao.estagios.arvore import MOTIVO_PERDIDO
    alvo = [(*x[2].split(":", 1)[1].split("|")[:2], x[6]) for x in linhas
            if x[1] in _TIPOS_DA_VERSAO and x[6] and x[2].count("|") == 2 and _RX_VERSAO.search(x[3])]
    if not alvo or con.execute("SELECT to_regclass(%s)", (f"{esquema}.recaptura_pedida",)).fetchone()[0] is None:
        return 0
    p, d, s = (list(z) for z in zip(*alvo))
    faltam = con.execute(_SQL_PERDIDOS.format(e=esquema), {"p": p, "d": d, "s": s}).fetchall()
    with con.transaction():
        for proc, doc in faltam:
            con.execute(f"INSERT INTO {esquema}.recaptura_pedida(processo, doc_id, motivo) VALUES (%s,%s,%s) "
                        "ON CONFLICT DO NOTHING", (proc, doc, MOTIVO_PERDIDO))
        for proc in sorted({x[0] for x in faltam}):
            reabrir_arvore(con, proc)
    return len(faltam)


_TIPOS_DA_VERSAO = ("texto", "ocr", "confirmar_ocr", "arquivar")
_SQL_LOGADA_PERDIDA = """
SELECT x.id, x.processo FROM unnest(%(i)s::bigint[], %(p)s::text[], %(d)s::text[]) x(id, processo, doc_id)
JOIN jobs j ON j.id = x.id AND NOT jsonb_exists(j.payload, 'recaptura_logada')
JOIN {e}.recaptura_pedida r ON r.processo = x.processo AND r.doc_id = x.doc_id AND r.motivo = %(motivo)s
WHERE EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = x.processo AND v.doc_id = x.doc_id AND v.hash_de = 'binario'
              AND v.id_documento NOT LIKE 'p%%')
  AND NOT EXISTS (SELECT 1 FROM {e}.versoes v JOIN {e}.binario_onde b ON b.sha256 = v.sha256 WHERE v.processo = x.processo
                  AND v.doc_id = x.doc_id AND v.hash_de = 'binario' AND v.id_documento NOT LIKE 'p%%')"""


def recapturar_logada(con, linhas, reabrir_arvore, esquema: str = "public") -> int:
    """R14: o pedido de recaptura já existe (a R6 não o repete) e a árvore o deu por atendido com a cópia pública. Reabre a
    árvore uma vez por trabalho. Devolve quantos documentos."""
    from compliance_agent.aplicacao.estagios.arvore import MOTIVO_PERDIDO
    alvo = [(x[0], *x[2].split(":", 1)[1].split("|")[:2]) for x in linhas
            if x[1] in _TIPOS_DA_VERSAO and x[2].count("|") == 2 and _RX_VERSAO.search(x[3])]
    if not alvo or not all(con.execute("SELECT to_regclass(%s)", (f"{esquema}.{t}",)).fetchone()[0]
                           for t in ("recaptura_pedida", "versoes", "binario_onde")):
        return 0
    i, p, d = (list(z) for z in zip(*alvo))
    presos = con.execute(_SQL_LOGADA_PERDIDA.format(e=esquema), {"i": i, "p": p, "d": d, "motivo": MOTIVO_PERDIDO}).fetchall()
    with con.transaction():
        for proc in sorted({x[1] for x in presos}):
            reabrir_arvore(con, proc)
        con.execute("UPDATE jobs SET payload = payload || '{\"recaptura_logada\": true}'::jsonb WHERE id = ANY(%s)",
                    ([x[0] for x in presos],))
    return len(presos)


_SQL_INVALIDO_ANTIGO = """
UPDATE jobs j SET estado = 'fila', tentativas = 0, dono = NULL, prazo = NULL, concluido_em = NULL, disponivel_em = now(),
       erro_tipo = 'reaberto'
FROM {e}.transformacao t
WHERE t.tipo = 'texto_nativo' AND t.parametros->>'perfil' = 'invalida' AND j.tipo = 'texto' AND j.estado = 'feito'
  AND j.chave = 'texto:' || t.processo || '|' || t.doc_id || '|' || left(t.entrada_sha, 16)
  AND coalesce(t.parametros->>'regra_invalido', '') <> %(regra)s
  AND EXISTS (SELECT 1 FROM {e}.binario_onde b WHERE b.sha256 = t.entrada_sha)
  AND NOT EXISTS (SELECT 1 FROM {e}.transformacao n WHERE n.processo = t.processo AND n.doc_id = t.doc_id AND n.tipo = t.tipo
                  AND n.entrada_sha = t.entrada_sha AND n.id > t.id)"""


def reler_invalidos(con, esquema: str = "public") -> int:
    """R15: devolve à fila a leitura que a regra anterior descartou. Só o que está guardado. Quem lê carimba a
    regra que usou: o nó que ainda não recebeu o código novo não encerra o assunto."""
    from compliance_agent.aplicacao.estagios.texto import REGRA_INVALIDO
    if not all(con.execute("SELECT to_regclass(%s)", (f"{esquema}.{t}",)).fetchone()[0] for t in ("transformacao", "binario_onde")):
        return 0
    return con.execute(_SQL_INVALIDO_ANTIGO.format(e=esquema), {"regra": REGRA_INVALIDO}).rowcount


def _rotina_fora_do_yaml(linhas) -> set[int]:
    """R1: disparo que morreu com «não está no config/fluxo.yaml» (o nó ainda tinha o yaml velho, ou a rotina saiu) — já
    rodou depois, ou a rotina não existe mais. Sem isto `_RX_NUNCA` o prendia para sempre."""
    alvo = [x for x in linhas if ":agenda:" in x[2] and "não está no config/fluxo.yaml" in x[3]]
    if not alvo:
        return set()
    from compliance_agent.fluxo import grafo as G
    rotinas = G.carregar().rotinas
    return {x[0] for x in alvo if x[5] or x[1].split(":", 1)[-1] not in rotinas}


def _para_reler(con, linhas) -> set[int]:
    """R12: os presos por erro de leitura que ainda não voltaram com o leitor atual."""
    ids = [x[0] for x in linhas if x[1] in _TIPOS_LEITOR and x[7] == "quarentena" and "[fora_de_alcance]" not in x[3]
           and _RX_RELER.search(x[3])]
    return {r[0] for r in con.execute("SELECT id FROM jobs WHERE id = ANY(%s) AND coalesce(payload->>'leitor', '') <> %s",
                                      (ids, LEITOR))} if ids else set()
_SQL_SUPERADAS = """
SELECT x.id FROM unnest(%(i)s::bigint[], %(p)s::text[], %(d)s::text[], %(s)s::text[]) x(id, processo, doc_id, sha)
CROSS JOIN LATERAL (SELECT left(v.sha256, 16) AS sha FROM {e}.versoes v WHERE v.processo = x.processo AND v.doc_id = x.doc_id
                    AND v.hash_de = 'binario' ORDER BY v.vista_em DESC, v.sha256 LIMIT 1) a
WHERE a.sha <> x.sha AND EXISTS (SELECT 1 FROM jobs j WHERE j.tipo = 'texto' AND j.estado IN ('feito', 'fila', 'reservado')
      AND j.chave = 'texto:' || x.processo || '|' || x.doc_id || '|' || a.sha)"""


def _titulo(t: str) -> str:
    """O título sem o número «(131247590)». Igual em dois documentos = o mesmo papel juntado duas vezes, não conteúdo trocado
    (`tools.versoes_trocadas`: 3.183 casos); sem isto a cópia boa de um anexo de 260001/000012/2026 ficou sem leitura
    (30/12/2026). Documento feito no SEI traz o número sem parênteses e segue diferente; sem título, vale o doc_id."""
    return (f"lower(coalesce(nullif(regexp_replace(coalesce({t}.titulo, ''), '[[:space:]]*[(][0-9]{{{{6,}}}}[)][[:space:]]*$', ''), ''), "
            f"{t}.doc_id))")


# 23/12/2026: 40 documentos baixados duas vezes no mesmo dia, a 2ª cópia perdida e a 1ª localizada e lida (40/40 conferidas pelo
#   título). A árvore via a 1ª e respondia «nada falta»; o trabalho da 2ª ficava preso para sempre. Exige o mesmo id_documento
#   (entre a pesquisa pública, que usa «p<nº SEI>», e a via logada ele sempre difere: aí vale o doc_id) e que o arquivo não esteja ligado a outro documento do processo (conteúdo trocado).
_SQL_OUTRA_COPIA_LIDA = """
SELECT x.id FROM unnest(%(i)s::bigint[], %(p)s::text[], %(d)s::text[], %(s)s::text[]) x(id, processo, doc_id, sha)
JOIN {e}.versoes eu ON eu.processo = x.processo AND eu.doc_id = x.doc_id AND eu.hash_de = 'binario' AND left(eu.sha256, 16) = x.sha
WHERE NOT EXISTS (SELECT 1 FROM {e}.binario_onde b WHERE b.sha256 = eu.sha256)
  AND NOT EXISTS (SELECT 1 FROM {e}.arquivamento a WHERE a.sha256 = eu.sha256)
  AND EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = x.processo AND v.doc_id = x.doc_id AND v.hash_de = 'binario'
              AND v.sha256 <> eu.sha256
              AND (v.id_documento = eu.id_documento OR (v.id_documento LIKE 'p%%') <> (eu.id_documento LIKE 'p%%'))
              AND EXISTS (SELECT 1 FROM {e}.binario_onde b WHERE b.sha256 = v.sha256)
              AND NOT EXISTS (SELECT 1 FROM {e}.versoes o WHERE o.processo = v.processo AND o.sha256 = v.sha256 AND o.doc_id <> v.doc_id
                  AND """ + _titulo("o") + " <> """ + _titulo("v") + """)
              AND EXISTS (SELECT 1 FROM jobs j WHERE j.estado = 'feito'
                          AND j.chave = 'texto:' || x.processo || '|' || x.doc_id || '|' || left(v.sha256, 16)))"""


# 24/12/2026: a página pública do SEI muda um código a cada visita; cada visita virava versão nova e gravava por cima do arquivo da
#   anterior. A última cópia sumia e o PDF do mesmo documento, guardado, ficava sem ninguém mandar ler. Mesmas exigências da R7;
#   entre as guardadas, a da via logada (PDF, id sem «p») antes da página pública, e a mais nova.
_SQL_OUTRA_COPIA_POR_LER = """
SELECT DISTINCT ON (x.processo, x.doc_id) x.processo, x.doc_id, v.sha256
FROM unnest(%(p)s::text[], %(d)s::text[], %(s)s::text[]) x(processo, doc_id, sha)
JOIN {e}.versoes eu ON eu.processo = x.processo AND eu.doc_id = x.doc_id AND eu.hash_de = 'binario' AND eu.sha256 = x.sha
JOIN {e}.versoes v ON v.processo = x.processo AND v.doc_id = x.doc_id AND v.hash_de = 'binario' AND v.sha256 <> x.sha
     AND (v.id_documento = eu.id_documento OR (v.id_documento LIKE 'p%%') <> (eu.id_documento LIKE 'p%%'))
WHERE NOT EXISTS (SELECT 1 FROM {e}.binario_onde b WHERE b.sha256 = eu.sha256)
  AND NOT EXISTS (SELECT 1 FROM {e}.arquivamento a WHERE a.sha256 = eu.sha256)
  AND EXISTS (SELECT 1 FROM {e}.binario_onde b WHERE b.sha256 = v.sha256)
  AND NOT EXISTS (SELECT 1 FROM {e}.versoes o WHERE o.processo = v.processo AND o.sha256 = v.sha256 AND o.doc_id <> v.doc_id
                  AND """ + _titulo("o") + " <> """ + _titulo("v") + """)
  AND NOT EXISTS (SELECT 1 FROM {e}.versoes w JOIN jobs j ON j.tipo = 'texto' AND j.chave = 'texto:' || w.processo || '|' ||
                  w.doc_id || '|' || left(w.sha256, 16) WHERE w.processo = x.processo AND w.doc_id = x.doc_id
                  AND w.hash_de = 'binario' AND w.sha256 <> x.sha AND j.estado IN ('fila', 'reservado', 'feito'))
  AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.tipo = 'texto' AND j.chave = 'texto:' || v.processo || '|' || v.doc_id || '|' ||
                  left(v.sha256, 16))
ORDER BY x.processo, x.doc_id, (v.id_documento LIKE 'p%%'), v.vista_em DESC, v.sha256"""


def ler_outra_copia(con, linhas, pedir, esquema: str = "public") -> int:
    """R9: manda ler a cópia guardada do documento cuja cópia pedida se perdeu. Devolve quantas pediu."""
    alvo = [(*x[2].split(":", 1)[1].split("|")[:2], x[6]) for x in linhas
            if x[1] in _TIPOS_DA_VERSAO and x[7] == "quarentena" and x[6] and x[2].count("|") == 2 and _RX_VERSAO.search(x[3])]
    if not alvo or not all(con.execute("SELECT to_regclass(%s)", (f"{esquema}.{t}",)).fetchone()[0]
                           for t in ("versoes", "binario_onde", "arquivamento")):
        return 0
    p, d, s = (list(z) for z in zip(*alvo))
    achadas = con.execute(_SQL_OUTRA_COPIA_POR_LER.format(e=esquema), {"p": p, "d": d, "s": s}).fetchall()
    with con.transaction():
        for proc, doc, sha in achadas:
            pedir(con, proc, doc, sha)
    return len(achadas)


# 23/12/2026: `separar` desfaz a ligação da peça gravada sob o documento errado, e o pedido já na fila para aquela ligação
#   morria com «sem aquisição no PG» (23 cópias de 260001/000010/2026). Exige a peça ligada a outro documento do processo.
_SQL_LIGACAO_DESFEITA = """
SELECT x.id FROM unnest(%(i)s::bigint[], %(p)s::text[], %(d)s::text[], %(s)s::text[]) x(id, processo, doc_id, sha)
JOIN {e}.versoes_trocadas t ON t.processo = x.processo AND t.doc_id = x.doc_id AND left(t.sha256, 16) = x.sha
WHERE NOT EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = x.processo AND v.doc_id = x.doc_id AND v.sha256 = t.sha256)
  AND EXISTS (SELECT 1 FROM {e}.versoes v WHERE v.processo = x.processo AND v.doc_id <> x.doc_id AND v.sha256 = t.sha256)"""


def _sem_anexo(con, linhas, esquema: str = "public") -> set[int]:
    """R10: ids dos textos de arquivo perdido cujo documento o SEI declara sem anexo."""
    alvo = [(x[0], *x[2].split(":", 1)[1].split("|")[:2], x[6]) for x in linhas
            if x[1] == "texto" and x[7] == "quarentena" and x[6] and x[2].count("|") == 2 and _RX_VERSAO.search(x[3])]
    if not alvo or not all(con.execute("SELECT to_regclass(%s)", (f"{esquema}.{t}",)).fetchone()[0]
                           for t in ("aquisicao", "binario_onde", "arquivamento")):
        return set()
    from compliance_agent.aplicacao.estagios.capturar import SEM_ANEXO, motivos_irrecuperaveis
    guardados = {r[0] for t in ("binario_onde", "arquivamento") for r in con.execute(
        f"SELECT sha256 FROM {esquema}.{t} WHERE sha256 = ANY(%s)", ([x[3] for x in alvo],))}
    alvo = [x for x in alvo if x[3] not in guardados]
    sem = {(p, d) for p in {x[1] for x in alvo} for d, m in motivos_irrecuperaveis(
        con, p, {x[2] for x in alvo if x[1] == p}, esquema).items() if m == SEM_ANEXO}
    return {x[0] for x in alvo if (x[1], x[2]) in sem}


def _superadas(con, linhas, esquema: str = "public") -> set[int]:
    """R7: ids dos trabalhos sobre uma versão antiga do documento cuja versão atual já tem caminho, sobre uma cópia perdida de
    documento que tem outra cópia localizada e lida, ou sobre uma ligação peça × documento já desfeita."""
    alvo = [(x[0], *x[2].split(":", 1)[1].split("|")) for x in linhas
            if x[1] in _TIPOS_DA_VERSAO and x[7] == "quarentena" and x[2].count("|") == 2]
    if not alvo or con.execute("SELECT to_regclass(%s)", (f"{esquema}.versoes",)).fetchone()[0] is None:
        return set()
    i, p, d, s = (list(z) for z in zip(*alvo))
    sqls = [_SQL_SUPERADAS]
    if all(con.execute("SELECT to_regclass(%s)", (f"{esquema}.{t}",)).fetchone()[0] for t in ("binario_onde", "arquivamento")):
        sqls.append(_SQL_OUTRA_COPIA_LIDA)
    if con.execute("SELECT to_regclass(%s)", (f"{esquema}.versoes_trocadas",)).fetchone()[0]:
        sqls.append(_SQL_LIGACAO_DESFEITA)
    return {r[0] for q in sqls for r in con.execute(q.format(e=esquema), {"i": i, "p": p, "d": d, "s": s})}


PRIORIDADE_PERDIDO = 25      # 23/12/2026: na prioridade comum, 85 recapturas ficaram atrás de 13 mil árvores


def _reabrir_arvore(con, processo: str, origem: str = "binario_perdido") -> None:
    from compliance_agent.fluxo import grafo as G
    from compliance_agent.fluxo.fila import enfileirar
    g = G.carregar_grafo_cache()
    c = g.contrato_do_estagio("E2")
    enfileirar(con, "arvore", f"arvore:{processo}",
               {**g.payload_do_estagio("E2"), "processo": processo, "origem": origem},
               prioridade=min(PRIORIDADE_PERDIDO, c["prioridade"]), recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
               correlation_id=origem, reabrir=True)


def _pedir_leitura(con, processo: str, doc_id: str, sha: str) -> None:
    from compliance_agent.fluxo import grafo as G
    from compliance_agent.fluxo.fila import enfileirar
    g = G.carregar_grafo_cache()
    c = g.contrato_do_estagio("E4")
    enfileirar(con, "texto", f"texto:{processo}|{doc_id}|{sha[:16]}",
               {**g.payload_do_estagio("E4"), "processo": processo, "doc_id": doc_id, "sha256": sha, "origem": "outra_copia"},
               prioridade=40, recursos=c["recursos"], volta=c["volta"], no_preferido=c["no_preferido"],
               correlation_id="outra_copia")      # 40: na prioridade da E4 ficavam atrás de 590 mil textos (24/12/2026)


PRIORIDADE_RECONSULTA = 28   # nunca < 26 a volume (faixa das rotinas)
_SQL_NAO_ACHADOS = """
WITH parcial AS (SELECT l.processo FROM {e}.arvore_leitura l WHERE l.via = %(via)s
                 AND NOT EXISTS (SELECT 1 FROM {e}.arvore_leitura n WHERE n.processo = l.processo AND n.id > l.id)),
alvo AS (SELECT j.id, split_part(j.chave, ':', 2) AS processo, j.concluido_em, (j.payload->'reconsulta'->>'em')::timestamptz AS em
         FROM jobs j WHERE j.tipo = 'arvore' AND ((j.estado = 'quarentena' AND j.erro_resumo LIKE '%%pública não o encontra%%')
              OR (j.estado = 'feito' AND split_part(j.chave, ':', 2) IN (SELECT processo FROM parcial))))
SELECT id, processo, EXISTS (SELECT 1 FROM {e}.crc_par p WHERE p.processo = alvo.processo
                             AND p.colhido_em > coalesce(alvo.em, alvo.concluido_em, '-infinity')) AS par_novo,
       em IS NULL AND EXISTS (SELECT 1 FROM {e}.crc_par p WHERE p.processo = alvo.processo
                              AND NOT EXISTS (SELECT 1 FROM {e}.documentos d WHERE d.processo = p.processo
                                              AND d.doc_id = 'sei:' || p.verificador)) AS par_parado
FROM alvo ORDER BY em NULLS FIRST, concluido_em, id"""


def reconsultar_publica(con, maximo: int, consultar, esquema: str = "public") -> dict:
    """24/12/2026: ~1.100 processos presos porque a pesquisa pública não os achava; 1 de 40 relidos já estava público e ninguém
    perguntava de novo. Reabre a árvore do que ganhou par verificador + CRC (sem gastar consulta) e pergunta à pesquisa
    pública por até `maximo` dos outros, do que espera há mais tempo; o de árvore PARCIAL entra também. A data da
    pergunta fica em payload.reconsulta: o mesmo par ou a mesma resposta não reabre duas vezes."""
    from compliance_agent.sei.pesquisa_publica import PUBLICO_COM_DOCS, VIA_CONFERENCIA
    linhas = con.execute(_SQL_NAO_ACHADOS.format(e=esquema), {"via": VIA_CONFERENCIA}).fetchall()
    r = {"com_par": 0, "consultados": 0, "reabertos": 0, "falhas": 0}

    def marcar(jid: int, classe: str, reabrir: bool) -> None:
        con.execute("UPDATE jobs SET payload = jsonb_set(payload, '{reconsulta}', jsonb_build_object('em', now()::text, 'classe', "
                    "%s::text)) WHERE id = %s", (classe, jid))
        if reabrir:
            r["reabertos"] += con.execute(
                "UPDATE jobs SET estado = 'fila', tentativas = 0, dono = NULL, prazo = NULL, concluido_em = NULL, efeito = NULL, "
                "disponivel_em = now(), erro_tipo = 'reaberto', erro_resumo = 'reconsulta: ' || %s, "
                "prioridade = least(prioridade, %s) WHERE id = %s AND estado IN ('quarentena', 'feito')",
                (classe, PRIORIDADE_RECONSULTA, jid)).rowcount
    com_par = [x for x in linhas if x[2] or x[3]]
    for jid, _proc, _n, _p in com_par[:maximo]:
        marcar(jid, "COM_PAR", True)
        r["com_par"] += 1
    for jid, proc, _n, _p in [x for x in linhas if x not in com_par][:maximo]:
        r["consultados"] += 1
        try:
            classe = consultar(proc)
        except (RuntimeError, OSError, ValueError) as e:
            r["falhas"] += 1
            marcar(jid, f"ERRO {type(e).__name__}", False)
            if r["falhas"] >= 5:                          # a pesquisa está fora do ar: a próxima noite continua
                break
            continue
        marcar(jid, classe, classe == PUBLICO_COM_DOCS)
    return r


def triar(con, aplicar: bool = False, espera_s: int = ESPERA_S) -> dict:
    regras: dict[int, tuple[str, str, str]] = {}
    linhas = candidatos(con, espera_s)
    vezes = {x[0]: x[4] for x in linhas}
    achados = _achados(con, linhas)
    superadas = _superadas(con, linhas)
    sem_anexo = _sem_anexo(con, linhas) - superadas
    ultimos = _ultimos_disparos(con, linhas)
    reler = _para_reler(con, linhas)
    fora = _rotina_fora_do_yaml(linhas)
    erros = {x[0]: x[3] for x in linhas}
    for jid, tipo, chave, erro, n, depois, sha, estado in linhas:
        r = ("R7_versao_superada" if jid in superadas else "R10_sem_anexo" if jid in sem_anexo
             # o Word antigo dentro do teto segue na R11; a R12 só devolve o que já o gastou (a publicação apagava a restrição)
             else "R12_leitor_novo" if jid in reler and not (SO_NA_VM1 in erro and n < MAX_REABERTURAS)
             else "R1_superado" if jid in fora
             else classificar(tipo, chave, erro, n, depois, sha in achados, estado, jid in ultimos))
        if r:
            regras[jid] = (r, tipo, chave)
    por = Counter(r for r, _, _ in regras.values())
    if aplicar and (n := pedir_recapturas(con, [x for x in linhas if x[0] not in superadas | sem_anexo], _reabrir_arvore)):
        por["R6_binario_perdido"] = n
    if aplicar and (n := ler_outra_copia(con, [x for x in linhas if x[0] not in superadas], _pedir_leitura)):
        por["R9_outra_copia"] = n
    if aplicar and (n := recapturar_logada(con, [x for x in linhas if x[0] not in superadas | sem_anexo], _reabrir_arvore)):
        por["R14_recaptura_logada"] = n
    if aplicar and (n := reler_invalidos(con)):
        por["R15_regra_nova"] = n
    from compliance_agent.aplicacao.estagios.capturar import SEM_ANEXO
    if aplicar and regras:
        with con.transaction():
            for jid, (r, _, _) in regras.items():
                nota = json.dumps({"regra": r})
                extra = {"leitor": LEITOR} if r == "R12_leitor_novo" else {}
                if r == "R11_word_antigo" or (r == "R12_leitor_novo" and SO_NA_VM1 in erros[jid]):
                    extra |= {"nos": ["vm1"], "so_nos": ["vm1"]}
                if r == "R13_com_senha":
                    con.execute("UPDATE jobs SET erro_resumo = '[fora_de_alcance] ' || erro_resumo "
                                "WHERE id = %s AND estado = 'quarentena'", (jid,))
                elif r in ("R3_transitorio", "R4_binario_achado", "R5_conferencia", "R8_rotina_unica", "R11_word_antigo",
                           "R12_leitor_novo"):
                    con.execute(
                        "UPDATE jobs SET estado = 'fila', tentativas = 0, dono = NULL, prazo = NULL, concluido_em = NULL, "
                        "disponivel_em = now(), erro_tipo = 'reaberto', "
                        "payload = jsonb_set(payload || %s::jsonb, '{triagem}', jsonb_build_object('n', "
                        "%s::int, 'ultima', %s::jsonb, 'em', now()::text)), "
                        "erro_resumo = 'triagem_quarentena ' || %s || ': ' || left(coalesce(erro_resumo, ''), 300) "
                        "WHERE id = %s AND estado IN ('quarentena', 'falhou_efeito')", (json.dumps(extra), vezes[jid] + 1, nota, r, jid))
                else:
                    con.execute(
                        "UPDATE jobs SET estado = 'cancelado', erro_resumo = 'triagem_quarentena ' || %s || ': ' || "
                        "left(coalesce(erro_resumo, ''), 300) WHERE id = %s AND estado IN ('quarentena', 'falhou_efeito')",
                        (f"{r} — {SEM_ANEXO}" if r == "R10_sem_anexo" else r, jid))
    return {"aplicado": aplicar, "total": sum(por.values()), "por_regra": dict(por),
            "amostra": [{"regra": r, "tipo": t, "chave": c[:90]} for r, t, c in list(regras.values())[:10]]}


def remediar(_mundo=None, aplicar: bool = True) -> dict:
    """Assinatura de `remedios.REMEDIOS`: devolve {acao, motivo}. `curado` quando agiu, `nada` sem candidato."""
    from compliance_agent.fluxo.fila import conectar
    con = conectar()
    try:
        r = triar(con, aplicar=aplicar)
    finally:
        con.close()
    return {"acao": "curado" if r["total"] else "nada",
            "motivo": f"{r['total']} job(s) da quarentena triado(s) {r['por_regra']}" if r["total"]
            else "nenhum job da quarentena casa com R1–R15 (o resto é só por gente)"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m compliance_agent.fluxo.triagem_quarentena")
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)
    from compliance_agent.fluxo.fila import conectar
    con = conectar()
    try:
        print(json.dumps(triar(con, aplicar=a.aplicar), ensure_ascii=False, indent=1))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
