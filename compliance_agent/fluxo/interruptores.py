# -*- coding: utf-8 -*-
"""Interruptores dos setups no PostgreSQL do fluxo (dono 4/12/2026: «crie interruptores pros nossos setups» / «assim
não precisa ficar colocando e tirando coisa dos nós. muito mais simples embutir seletores»).

Antes, cada setup era uma variável de ambiente posta à mão em cada nó (drop-in do jfn-fluxo@vm1/vm2, visao.env no
it-campo). Agora a tabela `interruptores` (deploy/vm2/postgres/fluxo_003.sql) guarda o valor; precedência:

    interruptor do nó  >  interruptor global (no NULL)  >  ambiente do nó (drop-in/.env)  >  padrão do código

Quem lê é o SUPERVISOR de cada nó (a cada `RELER_S`): `aplicar` põe o valor efetivo no `os.environ` dele, e os
filhos (estágios, rotinas legadas) herdam — os pontos de consumo (llm/porta_assinatura, armazenamento.configurar,
claude_motor.vagas_claude, ritmo_assinatura.teto_dono_local) seguem lendo a MESMA variável. Por quê assim e não uma
consulta ao PG em cada ponto: (1) `porta_assinatura.sem_assinatura` também roda no painel e no Yoda, onde o dono quer a
assinatura como está («drop-in do serviço do FLUXO; painel/Yoda seguem como estão», 2/12); (2) os pontos são
chamados a cada LLM/arquivo em processos curtos — uma conexão por processo; aqui é uma leitura por nó por minuto.
O env fixo de rotina no yaml (ex.: zelador `JFN_DESTINO_REOBTIVEL: hd2`) também perde para o interruptor: o
supervisor marca em `ENV_VINDOS_DO_PG` o que veio do PG e `legado.montar_env` reaplica por cima.

PG ilegível ⇒ vale o ambiente do boot/padrão e a origem DIZ «PG ilegível» (log + `ULTIMO_ERRO`) — nunca finge que
leu. O que cada supervisor aplicou vai a `metricas` (nome `METRICA`, só quando muda) — o `status` mostra por nó.

    python -m compliance_agent.fluxo interruptor status
    python -m compliance_agent.fluxo interruptor definir <chave> <valor> [--no X] [--motivo ...]
    python -m compliance_agent.fluxo interruptor limpar  <chave> [--no X]
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import psycopg

log = logging.getLogger("fluxo.interruptores")

RELER_S = 60.0
METRICA = "interruptores_aplicados"
ENV_VINDOS_DO_PG = "JFN_INTERRUPTORES"          # json {VARIÁVEL: valor} do que o supervisor tirou do PG
ULTIMO_ERRO: str | None = None
_RX_NO = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_NUVENS = Path(__file__).resolve().parents[2] / "config" / "armazenamento_nuvens.json"


@dataclass(frozen=True)
class Chave:
    env: str
    tipo: str                       # bool | pct | vagas | qtd | remoto | tarefas
    padrao: str | None              # None = quem consome decide (arquivo, tabela por nó, principal da config)
    descricao: str


CHAVES: dict[str, Chave] = {
    "sem_assinatura": Chave("JFN_SEM_ASSINATURA", "bool", "0",
                            "fluxo sem a assinatura do Claude (dono 2/12) — llm/porta_assinatura.sem_assinatura"),
    "assinatura_so_para": Chave("JFN_ASSINATURA_SO_PARA", "tarefas", None,
                                "com sem_assinatura=1, as únicas tarefas de IA que ainda usam a assinatura, separadas por vírgula "
                                "(dono 28/12: a leitura de fatos sim, a perícia não); sem valor = nenhuma"),
    "opus_fora_pericia": Chave("JFN_OPUS_FORA_PERICIA", "bool", "0",
                               "Opus fora da perícia e da conferência (dono 30/11) — llm/porta_assinatura.opus_fora"),
    "destino_reobtivel": Chave("JFN_DESTINO_REOBTIVEL", "remoto", None,
                               "destino do re-obtível (gdrive|hd2) ou lista em ordem de preferência (gdrive,hd2: o 1º acessível e com "
                               "espaço leva); sem valor = o principal da config das nuvens"),
    "faixa_assinatura_pct": Chave("JFN_ASSINATURA_FAIXA_PCT", "pct", None,
                                  "faixa da assinatura em % da semana (dono 4/12: até 85%); sem valor = "
                                  "data/claude_assinatura_teto_dono.json"),
    "vagas_claude": Chave("JFN_CLAUDE_VAGAS", "vagas", None,
                          "`claude` simultâneos no nó; sem valor = supervisor.VAGAS_CLAUDE"),
    "vagas_pct": Chave("JFN_VAGAS_PCT", "pct", None,
                       "% das vagas do nó em uso (dono 25/12: «trabalha o it campo até 50% dele», usando o PC); abaixo de 100 "
                       "não há vaga extra por folga; não mexe no Claude (`vagas_claude`); sem valor = todas — supervisor.vagas_do_no"),
    "freio_pausado_ate": Chave("JFN_ASSINATURA_FREIO_PAUSADO_ATE", "ts", None,
                               "AAAA-MM-DDTHH:MM (BRT): até essa hora a trava de VELOCIDADE do ritmo não segura "
                               "(dono 11/12: medir 1 h com o proxy); faixa e teto seguem valendo; no máximo 6 h à frente "
                               "— llm/ritmo_assinatura.freio_pausado"),
    "orcamento_diario_livre": Chave("JFN_CLAUDE_ORCAMENTO_LIVRE", "bool", "0",
                                    "1 = o orçamento DIÁRIO do motor por nó não trava; só a faixa semanal segura "
                                    "(dono 4/12: chegar a 85% hoje) — llm/orcamento.livre"),
    "pericia_indice_processo": Chave("JFN_PERICIA_INDICE", "bool", "0",
                                     "1 = o contexto do processo lista todas as peças lidas, para a fatia não registrar "
                                     "lacuna/diligência de peça que está em outra fatia (A/B 12/12: lacunas 131→10, "
                                     "graus iguais, achados 3→5) — estagios/periciar.indice_do_processo"),
    "pericia_sem_letra_espacada": Chave("JFN_PERICIA_SEM_LETRA_ESPACADA", "bool", "0",
                                        "1 = no envio da perícia o texto com um espaço entre cada letra (guia de "
                                        "INSS/FGTS, folha: 12,7% do texto dos maiores processos) vai juntado; a citação "
                                        "segue ancorada no original — estagios/periciar.sem_letra_espacada"),
    "pericia_api_lote": Chave("JFN_PERICIA_API_LOTE", "bool", "0",
                              "1 = com pericia_so_api, a perícia vai pela Batch API (metade do preço; job adiado até "
                              "o lote terminar; colhe o nó que enviou) (dono 17/12)"),
    "api_so_lote": Chave("JFN_API_SO_LOTE", "bool", "1",
                         "1 = a API paga só pela Batch API: chamada síncrona (pensar_api, ler_imagem, camada 3 do "
                         "gateway) é recusada (dono 18/12: «use somente batch na api»); 0 só com nova ordem dele"),
    "autorizacao_paga": Chave("JFN_LLM_AUTORIZACAO_PAGA", "aut", "",
                              "id de autorização do livro config/llm_autorizacoes_pagas.yaml no ambiente de todo job do nó: "
                              "passada a faixa da assinatura, as tarefas autorizadas seguem pela API (camada 3); vazio = "
                              "sem API paga (dono 17/12: «depois so api no sistema jfn»)"),
    "pericia_so_api": Chave("JFN_PERICIA_SO_API", "aut", "",
                            "id de autorização do livro config/llm_autorizacoes_pagas.yaml = a perícia julga SÓ pela "
                            "API paga (Sonnet; teto da autorização + ciclo mensal); vazio = assinatura (dono 17/12)"),
    "pericia_linha_repetida": Chave("JFN_PERICIA_LINHA_REPETIDA", "bool", "0",
                                    "1 = no envio da perícia a linha que repete (no documento ou entre os documentos "
                                    "da fatia) vai como marcador «[↑ repete a linha N]»; a repetição segue visível e a "
                                    "citação ancorada no original (A/B 17/12: −5% dos documentos, graus no ruído, 0 "
                                    "grave perdido) — estagios/periciar.sem_linha_repetida"),
    "pericia_tac_roteiro": Chave("JFN_PERICIA_TAC_ROTEIRO", "bool", "0",
                                 "1 = no processo de TAC a perícia recebe o roteiro próprio (preço, quantidade, cobrança repetida, origem, "
                                 "pago, verba sem fato) e os outros termos da empresa na unidade (dono 01/01/2027: «pode periciar os TACs "
                                 "melhor») — estagios/pericia_ficha.ROTEIRO_TAC"),
    "pericia_tac_regra": Chave("JFN_PERICIA_TAC_REGRA", "bool", "0",
                               "1 = serviço sem contrato pago por TAC é grave por regra (dono 24/12: «sempre é grave pagar "
                               "por tac») e não chama o Opus; ele relê só por fato diferente (24 de 35 releituras repetidas "
                               "evitadas) — estagios/periciar.fato_do_tac"),
    "pericia_planilha_inicio": Chave("JFN_PERICIA_PLANILHA_INICIO", "bool", "0",
                                     "1 = de pesquisa de preço, planilha e folha acima de 100 mil caracteres a perícia lê "
                                     "só o começo e declara o resto como não lido (medido 23/12: ~23% da cota da perícia, "
                                     "~30 de 6.959 apontamentos, nenhum grave) — estagios/periciar.so_o_comeco; espera "
                                     "a decisão do dono"),
    "e8_planilha_remontada": Chave("JFN_E8_PLANILHA_REMONTADA", "bool", "0",
                                   "1 = a leitura de fatos recebe a planilha grande remontada linha a linha por código (~42% do "
                                   "tamanho, todo valor de item) no lugar do texto cru inteiro — estagios/fatos.trocar_planilhas"),
    "pericia_planilha_remontada": Chave("JFN_PERICIA_PLANILHA_REMONTADA", "bool", "0",
                                        "1 = no lugar do começo cru da planilha grande vai ela remontada linha a linha por código, "
                                        "com as contas de todas as linhas conferidas (só vale com pericia_planilha_inicio=1) — "
                                        "sei/planilha_linhas.py"),
    "pericia_enxugar": Chave("JFN_PERICIA_ENXUGAR", "bool", "0",
                             "1 = o texto-modelo oficial (rodapé do SEI, texto fixo de certidão, campo nulo do SIAFE) sai "
                             "ANTES de fatiar: menos fatias do mesmo tamanho (medido 23/12: −20% das fatias; 0 fato "
                             "perdido em 22.571 citações de achados) — estagios/enxugar.py"),
    "pericia_dupla": Chave("JFN_PERICIA_DUPLA", "bool", "0",
                           "1 = o Sonnet 5.6 lê toda fatia e o Opus relê só a que tem fato de peso (nota 2, encargo de mora, "
                           "despesa sem contrato, pago a mais); o Opus prevalece (dono 23/12; medido: 41 de 41 graves, ~10% "
                           "das fatias relidas) — estagios/periciar.sobe_ao_revisor"),
    "pericia_repetidos_curtos": Chave("JFN_PERICIA_REPETIDOS_CURTOS", "bool", "0",
                                      "1 = do 4º achado do mesmo ponto em diante, o de grau 1 e do mesmo tipo vem só com a prova "
                                      "(71% dos achados repetem ponto já apontado no processo) — "
                                      "estagios/periciar.pontos_repetidos; ligar só depois do teste de qualidade"),
    "pericia_por_dia": Chave("JFN_PERICIA_POR_DIA", "qtd", None,
                             "no máximo N processos periciados por dia (hora do Rio); o resto espera o dia seguinte sem gastar cota; "
                             "sem valor = sem teto — estagios/periciar.teto_do_dia"),
    "pericia_lacunas_enxutas": Chave("JFN_PERICIA_LACUNAS_ENXUTAS", "bool", "0",
                                     "1 = a fatia é avisada do teto real de lacunas/diligências do laudo (73% das "
                                     "geradas eram descartadas na consolidação; 41–46% do texto da resposta) — "
                                     "estagios/periciar.LACUNAS_ENXUTAS (A/B 13/12: peso −8,3%, achados iguais)"),
    "pericia_lacunas_esgotadas": Chave("JFN_PERICIA_LACUNAS_ESGOTADAS", "bool", "0",
                                       "1 = a fatia é avisada dos eixos cujas lacunas/diligências JÁ encheram o laudo "
                                       "(as que vinham depois do teto eram descartadas: 72–77% do pago, ~35% da saída "
                                       "da perícia em 14/12) — estagios/periciar.esgotados"),
    "pericia_pontos_curtos": Chave("JFN_PERICIA_PONTOS_CURTOS", "bool", "0",
                                   "1 = o perito escreve cada ponto de controle como id + letra («X1c X2i»), DEPOIS dos "
                                   "achados; o bloco de pontos era 27% da saída com 80% «indeterminado» por extenso "
                                   "(14/12; 1ª versão, letras soltas antes dos achados, reprovada) — "
                                   "estagios/periciar.ler_pontos"),
    "pericia_linha_cache": Chave("JFN_PERICIA_LINHA_CACHE", "bool", "0",
                                 "1 = a linha do tempo do processo (igual em todas as fatias, ~18% da entrada de dados) "
                                 "vai num bloco de dados próprio antes da fatia, com ponto de cache: da 2ª fatia em "
                                 "diante é lida do cache. Liga só pelo A/B automático (ideia 2 da cota, 16/12/2026) — "
                                 "aplicacao/estagios/periciar.linha_no_prefixo"),
    "pericia_fatos_reserva": Chave("JFN_PERICIA_FATOS_RESERVA", "bool", "0",
                                   "1 = a linha do tempo do processo fica até 4.000 dos 6.000 caracteres do bloco de "
                                   "fatos e 2.000 são dos fatos dos documentos da fatia (em 39% das fatias nenhum "
                                   "entrava). Mesmo total. Liga só pelo A/B automático (ideia 6 da cota, 16/12/2026) — "
                                   "aplicacao/estagios/periciar.partes_fatos"),
    "ocr_visao_assinatura": Chave("JFN_OCR_VISAO_ASSINATURA", "bool", "0",
                                  "1 = a 4ª leitura do número de OCR (E6) é do Sonnet pela assinatura, vários recortes "
                                  "por chamada, no lugar da IA grátis (cota diária esgotada: 72% dos números pendentes "
                                  "sem 4ª leitura em 22/12). Piloto 22/12: 100/100 no controle, 55/63 pendentes — "
                                  "estagios/ocr_recorte.LeitorFolha"),
    "pericia_marca_curta": Chave("JFN_PERICIA_MARCA_CURTA", "bool", "0",
                                 "1 = na perícia o marcador de dados por linha tem 2 letras em vez de 10 (abertura e "
                                 "fecho do bloco seguem inteiros). A/B 12/12, 29 fatias × 2 tiragens: entrada −32%, "
                                 "peso −17,6%, graus 169 e 171/174 (ruído 169 e 168), achados 21 e 23 (ruído 23 e 23) "
                                 "— adaptadores/llm/prompt_seguro.compacta"),
    "sei_navegador_fixo": Chave("JFN_SEI_NAVEGADOR_FIXO", "vagas", None,
                                "N navegadores do SEI logados e reaproveitados entre processos no nó (um por vaga do "
                                "E2/E3); sem valor = um navegador e um login por processo. 14/12: os logins "
                                "simultâneos eram 100% das falhas de conexão — tools/sei_reader.navegador_sei"),
    "sei_arvore_http": Chave("JFN_SEI_ARVORE_HTTP", "bool", "0",
                             "1 = E2/E3 leem a árvore e pedem o PDF em lotes por requisição direta, na sessão do "
                             "navegador da casa; resposta fora do esperado cai no caminho do navegador "
                             "— sei/arvore_http.py"),
    "e3_espelhar": Chave("JFN_E3_ESPELHAR", "bool", "1",
                         "E3 copia a captura para a VM-2 (0 = fica no nó que capturou; texto/OCR/arquivo trazem da origem)"),
    "e8_planilha_inicio": Chave("JFN_E8_PLANILHA_INICIO", "bool", "0",
                                "1 = de pesquisa de preço, planilha e folha acima de 100 mil caracteres a leitura de fatos lê "
                                "só o começo e declara o resto como não lido (medido 24/12: ~36% do custo dos fatos em 140 "
                                "documentos) — estagios/fatos.aparar_planilhas"),
    "e8_a_conferir_coberto": Chave("JFN_E8_A_CONFERIR_COBERTO", "bool", "0",
                                   "1 = processo preso só por número de OCR não confirmado anda, na leitura de fatos e na perícia: o "
                                   "número vai coberto («[número ilegível, a conferir]») e a lacuna é declarada no laudo (dono, "
                                   "26/12/2026). Outro motivo continua prendendo — sei/numero_coberto.py"),
    "e8_telas_codigo": Chave("JFN_E8_TELAS_CODIGO", "bool", "0",
                             "1 = telas do SIAFE (OB, NL, PD, NE, NR, GD) lidas pelos rótulos, sem IA; o documento só de telas "
                             "completas não vai ao modelo. Medido 26/12: 1.768 telas contra a base do SIAFE, nenhuma "
                             "divergência; 4,1% do texto sai da IA — estagios/fatos.telas_por_codigo"),
    "e8_formato_compacto": Chave("JFN_E8_FORMATO_COMPACTO", "bool", "0",
                                 "1 = o E8 pede os fatos agrupados por documento, cada um em lista de 4 (sem repetir "
                                 "nomes de campo). Bancada 13/12, 10 fatias × 2 tiragens no Haiku: resposta −18,6%, "
                                 "verificados 780 × 571 — estagios/fatos.sistema"),
}


def _remotos() -> set[str]:
    try:
        return set(json.loads(_NUVENS.read_text(encoding="utf-8"))["remotos"])
    except (OSError, ValueError, KeyError):
        return set()


def normalizar(chave: str, valor) -> str:
    """O valor canônico (texto) ou ValueError — a CLI recusa antes de gravar; o leitor ignora linha inválida."""
    if chave not in CHAVES:
        raise ValueError(f"interruptor desconhecido: {chave!r} (conhecidos: {', '.join(CHAVES)})")
    t, v = CHAVES[chave].tipo, str(valor if valor is not None else "").strip()
    if t == "bool":
        if v not in ("0", "1"):
            raise ValueError(f"{chave}: use 0 ou 1 (veio {v!r})")
        return v
    if t == "pct":
        try:
            f = float(v)
        except ValueError:
            raise ValueError(f"{chave}: número de 1 a 100 (veio {v!r})") from None
        if not 1 <= f <= 100:
            raise ValueError(f"{chave}: número de 1 a 100 (veio {v!r})")
        return f"{f:g}"
    if t == "ts":
        try:
            time.strptime(v, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise ValueError(f"{chave}: data-hora AAAA-MM-DDTHH:MM (veio {v!r})") from None
        return v
    if t == "aut":                                       # id do livro de autorizações pagas; vazio = desligado
        if v and not re.fullmatch(r"AUT-\d{8}-\d{2}", v):
            raise ValueError(f"{chave}: id AUT-AAAAMMDD-NN do livro de autorizações, ou vazio (veio {v!r})")
        return v
    if t == "vagas":
        if not v.isdigit() or not 1 <= int(v) <= 32:
            raise ValueError(f"{chave}: inteiro de 1 a 32 (veio {v!r})")
        return str(int(v))
    if t == "qtd":
        if not v.isdigit() or not 1 <= int(v) <= 5000:
            raise ValueError(f"{chave}: inteiro de 1 a 5000 (veio {v!r})")
        return str(int(v))
    if t == "tarefas":
        if not re.fullmatch(r"[a-z0-9_]+(,[a-z0-9_]+)*", v):
            raise ValueError(f"{chave}: nomes de tarefa separados por vírgula (veio {v!r})")
        return v
    rem = _remotos()
    nomes = [n.strip() for n in v.split(",")]           # lista = ordem de preferência (o 1º com espaço leva)
    if not all(n in rem for n in nomes):
        raise ValueError(f"{chave}: remoto de config/armazenamento_nuvens.json (veio {v!r}; há {sorted(rem)})")
    return ",".join(nomes)


def _valido(chave: str, valor) -> str | None:
    try:
        return normalizar(chave, valor)
    except ValueError:
        return None


def resolver(chave: str, no: str, linhas: list[Mapping], ambiente: Mapping[str, str]) -> tuple[str | None, str]:
    """(valor, origem) pela precedência nó > global > ambiente > padrão. Linha com valor inválido é pulada (log)."""
    c = CHAVES[chave]
    for alvo, origem in ((no, f"interruptor do nó {no}"), (None, "interruptor global")):
        for ln in linhas:
            if ln["chave"] == chave and ln["no"] == alvo:
                v = _valido(chave, ln["valor"])
                if v is not None:
                    return v, origem
                log.warning("interruptor %s (%s) com valor inválido no PG: %r — ignorado", chave, origem, ln["valor"])
    amb = (ambiente.get(c.env) or "").strip()
    if amb:
        return amb, f"ambiente ({c.env})"
    return c.padrao, "padrão do código"


# ── leitura do PG ────────────────────────────────────────────────────────────────────────────────────
_CACHE: dict[tuple, tuple[float, list[dict]]] = {}


def limpar_cache() -> None:
    _CACHE.clear()


def linhas(con) -> list[dict]:
    cols = ("chave", "no", "valor", "por", "motivo", "em")
    return [dict(zip(cols, r)) for r in
            con.execute("SELECT chave, no, valor, por, motivo, em FROM interruptores ORDER BY chave, no NULLS FIRST")]


def _registrar_erro(exc: Exception | str) -> str:
    global ULTIMO_ERRO
    nome = exc if isinstance(exc, str) else type(exc).__name__
    ULTIMO_ERRO = f"PG ilegível ({nome}) em {time.strftime('%Y-%m-%d %H:%M:%S')}"
    log.warning("interruptores: %s — vale o ambiente do nó/padrão do código", ULTIMO_ERRO)
    return ULTIMO_ERRO


def _ler_linhas(con=None, dsn: str | None = None, esquema: str | None = None) -> tuple[list[dict] | None, str | None]:
    """(linhas, None) ou (None, erro). Cache de RELER_S por (dsn, esquema) quando a conexão é aberta aqui."""
    if con is not None:
        try:
            return linhas(con), None
        except psycopg.Error as exc:                 # qualquer falha do PG: cai no ambiente (e diz)
            return None, _registrar_erro(exc)
    from compliance_agent.evidencias import dsn_vigente
    from compliance_agent.fluxo import fila
    dsn = dsn_vigente() if dsn is None else dsn
    if not dsn:
        return None, _registrar_erro("sem DSN")
    try:
        esq = fila.esquema_vigente() if esquema is None else esquema
    except ValueError as exc:
        return None, _registrar_erro(exc)
    k = (dsn, esq)
    if k in _CACHE and time.monotonic() - _CACHE[k][0] < RELER_S:
        return _CACHE[k][1], None
    try:
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as c:
            c.execute(f'SET search_path TO "{esq}"')
            ls = linhas(c)
    except (psycopg.Error, OSError) as exc:
        return None, _registrar_erro(exc)
    _CACHE[k] = (time.monotonic(), ls)
    return ls, None


def ler(chave: str, no: str, *, con=None, dsn: str | None = None, esquema: str | None = None,
        ambiente: Mapping[str, str] | None = None) -> tuple[str | None, str]:
    """(valor efetivo, origem) desta chave neste nó. PG ilegível ⇒ ambiente/padrão com «PG ilegível» na origem."""
    if chave not in CHAVES:
        raise ValueError(f"interruptor desconhecido: {chave!r}")
    ls, erro = _ler_linhas(con, dsn, esquema)
    v, origem = resolver(chave, no, ls or [], os.environ if ambiente is None else ambiente)
    return v, (f"{origem} — {erro}" if erro else origem)


# ── escrita (só pela CLI) ────────────────────────────────────────────────────────────────────────────
def _no(no: str | None) -> str | None:
    if no is not None and not _RX_NO.match(no):
        raise ValueError(f"nome de nó inválido: {no!r}")
    return no


def definir(con, chave: str, valor, *, no: str | None = None, por: str | None = None, motivo: str | None = None) -> str:
    v = normalizar(chave, valor)
    con.execute("INSERT INTO interruptores(chave, no, valor, por, motivo) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (chave, (COALESCE(no, ''))) DO UPDATE SET valor = EXCLUDED.valor, por = EXCLUDED.por, "
                "motivo = EXCLUDED.motivo, em = now()", (chave, _no(no), v, por, motivo))
    limpar_cache()
    return v


def limpar(con, chave: str, *, no: str | None = None) -> int:
    if chave not in CHAVES:
        raise ValueError(f"interruptor desconhecido: {chave!r}")
    n = con.execute("DELETE FROM interruptores WHERE chave = %s AND COALESCE(no, '') = COALESCE(%s, '')",
                    (chave, _no(no))).rowcount
    limpar_cache()
    return n


# ── supervisor: PG → ambiente dos filhos ─────────────────────────────────────────────────────────────
def capturar_ambiente() -> dict[str, str]:
    """O ambiente do boot do supervisor (drop-in/.env) para as chaves: é o degrau «ambiente» da precedência e o que
    volta quando o interruptor é limpo."""
    return {c.env: os.environ[c.env] for c in CHAVES.values() if c.env in os.environ}


def aplicar(no: str, boot: Mapping[str, str], *, con=None, linhas: list[Mapping] | None = None,
            erro: str | None = None) -> dict[str, dict]:
    """Põe no `os.environ` o valor efetivo de cada chave e devolve {chave: {valor, origem}}. `linhas` None com
    `con` lê o PG; PG ilegível ⇒ só o ambiente do boot/padrão (e a origem diz que não leu)."""
    if linhas is None and con is not None and erro is None:
        linhas, erro = _ler_linhas(con)
    elif erro is not None:
        erro = _registrar_erro(erro)
    out: dict[str, dict] = {}
    vindos: dict[str, str] = {}
    for chave, c in CHAVES.items():
        v, origem = resolver(chave, no, linhas or [], boot)
        if origem.startswith("interruptor"):
            os.environ[c.env] = v
            vindos[c.env] = v
        elif c.env in boot:
            os.environ[c.env] = boot[c.env]
        else:
            os.environ.pop(c.env, None)
        out[chave] = {"valor": v, "origem": f"{origem} — {erro}" if erro else origem}
    os.environ[ENV_VINDOS_DO_PG] = json.dumps(vindos, sort_keys=True)
    return out


def vindos_do_pg(ambiente: Mapping[str, str] | None = None) -> dict[str, str]:
    """{VARIÁVEL: valor} que o supervisor tirou do PG (para reaplicar por cima do env fixo da rotina do yaml)."""
    try:
        d = json.loads((os.environ if ambiente is None else ambiente).get(ENV_VINDOS_DO_PG) or "{}")
    except ValueError:
        return {}
    return {k: str(v) for k, v in d.items() if k in {c.env for c in CHAVES.values()}} if isinstance(d, dict) else {}


def publicar(con, no: str, efetivos: Mapping[str, Mapping]) -> int:
    return con.execute("INSERT INTO metricas(no, nome, valor, rotulos) VALUES (%s, %s, %s, %s) RETURNING id",
                       (no, METRICA, float(len(efetivos)), json.dumps(efetivos))).fetchone()[0]


def status(con, nos: tuple[str, ...]) -> dict:
    """O que está definido no PG, o valor que cada nó TERIA pelo PG (sem PG/ambiente: o nó decide) e o que cada
    supervisor publicou que APLICOU (inclui o ambiente do nó, que daqui não se vê)."""
    ls = linhas(con)
    por_no = {}
    for no in nos:
        por_no[no] = {}
        for chave in CHAVES:
            v, origem = resolver(chave, no, ls, {})
            if not origem.startswith("interruptor"):
                v, origem = None, "sem interruptor — vale o ambiente do nó ou o padrão do código (ver `aplicado`)"
            por_no[no][chave] = {"valor": v, "origem": origem}
    aplicado = {}
    for no, rot, quando in con.execute(
            "SELECT DISTINCT ON (no) no, rotulos, quando FROM metricas WHERE nome = %s AND no = ANY(%s) "
            "ORDER BY no, quando DESC", (METRICA, list(nos))):
        aplicado[no] = {**dict(rot), "_em": quando.isoformat()}
    return {"definidos": [{**ln, "em": ln["em"].isoformat() if hasattr(ln["em"], "isoformat") else ln["em"]}
                          for ln in ls],
            "nos": por_no, "aplicado": aplicado,
            "chaves": {k: {"env": c.env, "padrao": c.padrao, "descricao": c.descricao} for k, c in CHAVES.items()}}
