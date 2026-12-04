# -*- coding: utf-8 -*-
"""Freebuff no estilo `claude -p`: prompt pelo stdin, resposta no stdout (dono 30/11/2026: «da seu jeito de resolver o
freebuff»). O Freebuff 0.2.38 não tem modo não interativo, então isto pilota a interface de terminal numa sessão tmux
própria e troca arquivos numa pasta só dele (o mesmo método de `tools/bancada_freebuff.py`).

Travas (a conta é do dono e os termos punem uso automatizado — em 30/11 02h20 veio o «strike 1» por mensagem repetida):
  · uma chamada por vez (flock) e intervalo mínimo entre pedidos (`JFN_FREEBUFF_INTERVALO`, padrão 120 s);
    com `JFN_FREEBUFF_INTERVALO_MAX`, o intervalo é sorteado a cada pedido entre o mínimo e o máximo;
  · teto por dia (`JFN_FREEBUFF_TETO_DIA`, padrão 40);
  · cada pedido tem texto diferente (nomeia o rótulo e um arquivo novo por chamada);
  · aviso de política na tela ⇒ grava o desligador do dia e sai com código 3 — ninguém religa antes da meia-noite;
  · só CREDENCIAL sai do texto (`sem_credenciais`); o dado do JFN vai inteiro (dono 30/11: «não precisa mascarar cpf»).
Códigos de saída: 0 resposta; 2 sem resposta no prazo; 3 desligado (aviso de política); 4 teto/desligado do dia.

    echo "prompt" | python -m tools.freebuff_p --rotulo "SEI-490001/000203/2026"
    JFN_FREEBUFF_NO=vm3 python -m tools.freebuff_p --sombra 12   # semana de teste: responde sem aplicar
    python -m tools.freebuff_p --relatorio
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import random
import re
import json
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

LANCADOR = Path.home() / "freebuff-teste" / "node_modules" / "freebuff" / "index.js"
PASTA = Path.home() / "freebuff-teste" / "fila"
ESTADO = Path.home() / ".local" / "state" / "jfn-freebuff"
SESSAO = "jfn-freebuff"                        # a mesma da bancada: nunca duas sessões ao mesmo tempo
# 4/12/2026: casar só as FRASES do aviso real de 30/11 02h20 (a da política de uso e a da contagem de advertências),
# nunca a palavra solta — o agente leu ESTE arquivo, a tela casou e VM-2 e VM-3 ficaram desligadas o dia todo. As frases
# são montadas por partes para o texto deste arquivo nunca contê-las (teste: test_aviso_nao_casa_o_proprio_arquivo).
AVISO = ("breaks the " + "usage policy", "counts as " + "strike")
FILA = re.compile(r"Still in the queue: #(\d+)")
# 30/11 07h09: «Limited access without a subscription allows one session across CLI and Desktop. Take over…» — a conta
# grátis tem UMA sessão por vez. Nunca tomar a vez (derrubaria outro trabalhador nosso): devolve ocupado.
OCUPADA = ("allows one session", "Take over to stop the other session")
# 30/11 07h25: a sessão tmux da véspera ficou «released» (ociosa) — sem isto a chamada esperava até o prazo.
LIBERADA = ("This session was released",)
# 1/12 0h: o plano grátis encerra a sessão NO MEIO do trabalho; a resposta não vem e o prazo inteiro se perdia
ENCERRADA = ("Your free session ended",)
# 1/12 1h: o agente terminou (erro de ferramenta) e voltou ao prompt vazio SEM gravar a resposta
OCIOSA = ("Enter a coding task",)
ABERTURAS = ("Tenho uma tarefa nova", "Próximo item para analisar", "Mais uma leitura, por favor", "Agora outro caso",
             "Preciso da sua análise de mais um item", "Segue mais um pedido")


def _tmux(*a: str) -> str:
    return subprocess.run(["tmux", *a], capture_output=True, text=True).stdout


def _viva(sessao: str = SESSAO) -> bool:
    return subprocess.run(["tmux", "has-session", "-t", sessao], capture_output=True).returncode == 0


def lugar(conta: str = "") -> tuple[Path, Path, str, Path | None]:
    """(pasta, estado, sessão tmux, HOME do freebuff) de uma CONTA. Dono 30/11: «tem 4 credenciais do google no
    it-campo… abre um freebuff em cada máquina pra dar velocidade» — cada conta tem HOME próprio (~/fb-conta-<c>, onde
    o freebuff guarda a credencial em .config/manicode), sessão, trava e estado próprios. Conta vazia = a padrão."""
    if not conta:
        return PASTA, ESTADO, SESSAO, None
    c = re.sub(r"[^\w-]", "_", conta)[:20]
    return PASTA.parent / f"fila-{c}", ESTADO / c, f"{SESSAO}-{c}", Path.home() / f"fb-conta-{c}"


def _estado(estado: Path = ESTADO) -> dict:
    p = estado / "estado.json"
    hoje = date.today().isoformat()
    try:
        e = json.loads(p.read_text())
    except (OSError, ValueError):
        e = {}
    if e.get("dia") != hoje:
        e = {"dia": hoje, "chamadas": 0, "ultima": e.get("ultima", 0.0), "desligado": None}
    return e


def _gravar(e: dict, estado: Path = ESTADO) -> None:
    (estado / "estado.json").write_text(json.dumps(e, ensure_ascii=False))


def pedido(n: int, rotulo: str, arq: str) -> str:
    sobre = f" ({rotulo})" if rotulo else ""
    return (f"{ABERTURAS[n % len(ABERTURAS)]}{sobre}. O enunciado completo está em {arq}. Cumpra o que ele pede e grave "
            "só a resposta final, no formato pedido, em resposta.txt. Não mexa em outros arquivos nem rode comandos.")


def perguntar(prompt: str, rotulo: str = "", timeout: int = 600, ja_limpo: bool = False,
              conta: str = "") -> tuple[int, str]:
    """`ja_limpo`: o nó remoto (VM-3) não tem o .env do JFN — quem chama já tirou as credenciais."""
    if not ja_limpo:
        prompt = sem_credenciais(prompt)
    PASTA_, ESTADO_, SESSAO_, home = lugar(conta)
    ESTADO_.mkdir(parents=True, exist_ok=True)
    PASTA_.mkdir(parents=True, exist_ok=True)
    intervalo = int(os.environ.get("JFN_FREEBUFF_INTERVALO", "120"))
    teto_int = int(os.environ.get("JFN_FREEBUFF_INTERVALO_MAX", "0") or 0)
    if teto_int > intervalo:       # dono 30/11 noite: «usos randômicos entre 1–10 minutos pra ficar menos automatizado»
        intervalo = random.uniform(intervalo, teto_int)
    teto = int(os.environ.get("JFN_FREEBUFF_TETO_DIA", "40"))
    with open(ESTADO_ / "trava", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        e = _estado(ESTADO_)
        if e["desligado"]:
            return 4, f"freebuff desligado hoje: {e['desligado']}"
        if e["chamadas"] >= teto:
            return 4, f"teto do dia atingido ({teto})"
        espera = e["ultima"] + intervalo - time.time()
        if espera > 0:
            time.sleep(espera)
        if not _viva(SESSAO_):
            com_home = f"HOME={home} " if home else ""
            _tmux("new-session", "-d", "-s", SESSAO_, "-x", "200", "-y", "50",
                  f"cd {PASTA_} && {com_home}node {LANCADOR}")
            time.sleep(20)
        n = e["chamadas"]
        arq = f"tarefa_{int(time.time())}.txt"
        for velho in PASTA_.glob("tarefa_*.txt"):
            velho.unlink()
        (PASTA_ / "resposta.txt").unlink(missing_ok=True)
        (PASTA_ / arq).write_text(prompt, encoding="utf-8")
        _tmux("send-keys", "-t", SESSAO_, "/new", "Enter")
        time.sleep(3)
        _tmux("send-keys", "-t", SESSAO_, pedido(n, rotulo, arq), "Enter")
        e["chamadas"], e["ultima"] = n + 1, time.time()
        _gravar(e, ESTADO_)
        t0, tam, estavel = time.time(), -1, 0
        # 1/12: a fila do servidor («Still in the queue: #135 (about 250s)») comia o prazo antes de o modelo começar.
        # Enquanto a posição na fila muda, o tempo não conta no prazo — até JFN_FREEBUFF_FILA_MAX (padrão 40 min).
        fila_max = int(os.environ.get("JFN_FREEBUFF_FILA_MAX", "2400"))
        na_fila, pos_antes, t_antes = 0.0, None, t0
        reenvios, reenvios_ociosa, ociosas, t_envio = 0, 0, 0, t0
        try:
            while time.time() - t0 - na_fila < timeout:
                time.sleep(3)
                tela = _tmux("capture-pane", "-t", SESSAO_, "-p")
                agora, pos = time.time(), FILA.findall(tela)[-1:] or None
                if pos and pos != pos_antes and na_fila < fila_max:
                    na_fila += agora - t_antes
                pos_antes, t_antes = pos, agora
                if any(a in tela for a in OCUPADA):
                    _tmux("kill-session", "-t", SESSAO_)
                    return 4, "conta em uso por outra sessão (freebuff grátis: 1 sessão por conta)"
                if any(a in tela for a in LIBERADA):
                    _tmux("kill-session", "-t", SESSAO_)
                    return 2, "sessão liberada pelo servidor (ociosa); a próxima chamada abre uma nova"
                if any(a in tela for a in ENCERRADA):
                    _tmux("kill-session", "-t", SESSAO_)
                    if reenvios >= 1:
                        return 2, "sessão grátis encerrada de novo no meio (liberada); a próxima chamada abre outra"
                    reenvios += 1                          # abre outra sessão e reenvia o MESMO pedido, uma vez
                    _tmux("new-session", "-d", "-s", SESSAO_, "-x", "200", "-y", "50",
                          f"cd {PASTA_} && {f'HOME={home} ' if home else ''}node {LANCADOR}")
                    time.sleep(20)
                    _tmux("send-keys", "-t", SESSAO_, pedido(n, rotulo, arq), "Enter")
                    t0, na_fila, pos_antes, t_antes, tam, estavel = time.time(), 0.0, None, time.time(), -1, 0
                    t_envio, ociosas = t0, 0
                    continue
                if any(a in tela for a in AVISO):
                    e["desligado"] = f"aviso de política às {time.strftime('%H:%M')}"
                    e["tela_aviso"] = tela[-4000:]          # 30/11: a do aviso da VM-2 se perdeu — real ou falso?
                    _gravar(e, ESTADO_)
                    _tmux("kill-session", "-t", SESSAO_)
                    return 3, tela[-600:]
                r = PASTA_ / "resposta.txt"
                sem_resp = not (r.exists() and r.stat().st_size > 0)
                ociosa = sem_resp and any(o in tela for o in OCIOSA) and agora - t_envio > 30
                ociosas = ociosas + 1 if ociosa else 0
                if ociosas >= 2:                           # parou sem responder: reenvia o mesmo pedido, uma vez
                    if reenvios_ociosa >= 1:
                        return 2, "agente parou sem gravar a resposta (liberada); a próxima chamada tenta de novo"
                    reenvios_ociosa += 1
                    _tmux("send-keys", "-t", SESSAO_, "/new", "Enter")
                    time.sleep(3)
                    _tmux("send-keys", "-t", SESSAO_, pedido(n, rotulo, arq), "Enter")
                    t0, na_fila, pos_antes, ociosas = time.time(), 0.0, None, 0
                    t_antes = t_envio = t0
                    continue
                if r.exists() and r.stat().st_size > 0:
                    t = r.stat().st_size
                    estavel = estavel + 3 if t == tam else 0
                    tam = t
                    if estavel >= 6:
                        return 0, r.read_text(encoding="utf-8", errors="replace")
            # sem resposta: guarda o fim da tela — é como se descobre a mensagem do fim da cota diária (desconhecida)
            e["ultima_tela"] = _tmux("capture-pane", "-t", SESSAO_, "-p")[-1500:]
            return 2, ""
        finally:
            e["ultima"] = time.time()
            _gravar(e, ESTADO_)


MODELO = "freebuff:deepseek-v4.1-flash"

# Dono 30/11/2026: «não precisa mascarar cpf nem ocultar nenhum dado do jfn, apenas cuidado com nossas credenciais no
# freebuff». O dado do JFN vai inteiro; só credencial sai: valor literal de toda variável de segredo do .env + formatos.
_NOME_SEGREDO = re.compile(r"KEY|TOKEN|SECRET|SENHA|PASSW|PWD|COOKIE|CREDENC|AUTH", re.I)
_FORMATOS = [
    re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]+)?"),                                       # JWT
    re.compile(r"\b(?:bearer|basic)\s+[\w.~+/=-]{12,}", re.I),
    re.compile(r"\b(?:sk|pk|rk|gsk|ghp|gho|ghu|ghs|github_pat|xox[abps]|hf|nvapi|csk|AIza|ya29)[-_][-_A-Za-z0-9]{12,}"),
    re.compile(r"\b(?:api[_-]?key|token|secret|senha|password|passwd)\b\s*[:=]\s*['\"]?[^\s'\"]{6,}", re.I),
]


def _segredos_do_env() -> list[str]:
    vals = []
    for arq in (Path(__file__).resolve().parents[1] / ".env", Path.home() / ".config" / "jfn" / "visao.env"):
        try:
            linhas = arq.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in linhas:
            k, sep, v = ln.strip().removeprefix("export ").partition("=")
            v = v.strip().strip("'\"")
            if sep and _NOME_SEGREDO.search(k) and len(v) >= 8:
                vals.append(v)
    vals += [v for k, v in os.environ.items() if _NOME_SEGREDO.search(k) and len(v) >= 8]
    return sorted(set(vals), key=len, reverse=True)


def sem_credenciais(texto: str) -> str:
    for v in _segredos_do_env():
        texto = texto.replace(v, "[credencial]")
    for rx in _FORMATOS:
        texto = rx.sub("[credencial]", texto)
    return texto


def _folga_remota() -> int:
    """Além do prazo do modelo: a fila do servidor (até FILA_MAX), o intervalo sorteado e a espera pela trava da conta."""
    return int(os.environ.get("JFN_FREEBUFF_FILA_MAX", "2400")) + int(os.environ.get("JFN_FREEBUFF_INTERVALO_MAX", "0") or 0) + 1200


COPIA_REMOTA = "~/freebuff-teste/freebuff_p.py"   # nós Linux sem o repo: a cópia deste arquivo que o ssh roda
RC_COPIA_VELHA = 9


def perguntar_remoto(no: str, prompt: str, rotulo: str = "", timeout: int = 600, rodar=subprocess.run,
                     conta: str = "") -> tuple[int, str]:
    """O mesmo `perguntar`, rodando em `no`. Credenciais tiradas já aqui, antes de sair da VM-1.
    Nó Linux (VM-3, ociosa — dono 30/11: «melhor na vm3»): este arquivo copiado para ~/freebuff-teste/, prompt pelo
    stdin, resposta pelo stdout. it-campo (Windows+WSL): prompt e resposta por arquivo (scp) — o stdout passando por
    ssh → PowerShell → WSL perde acento."""
    import tempfile
    if no != "it-campo":
        amb = " ".join(f"{k}={int(os.environ[k])}" for k in ("JFN_FREEBUFF_INTERVALO", "JFN_FREEBUFF_INTERVALO_MAX", "JFN_FREEBUFF_TETO_DIA", "JFN_FREEBUFF_FILA_MAX")
                       if os.environ.get(k, "").isdigit())        # o ambiente não atravessa o ssh
        md5 = hashlib.md5(Path(__file__).read_bytes()).hexdigest()
        cmd = (f'[ "$(md5sum < {COPIA_REMOTA} 2>/dev/null | cut -c1-32)" = {md5} ] || exit {RC_COPIA_VELHA}; '
               f"{amb} python3 {COPIA_REMOTA} --ja-limpo "
               f"--rotulo '{re.sub(r'[^\w./-]', '_', rotulo)[:80]}' --timeout {timeout}"
               + (f" --conta {re.sub(r'[^\w-]', '_', conta)[:20]}" if conta else ""))
        for _ in range(2):
            try:
                r = rodar(["ssh", "-o", "BatchMode=yes", no, cmd], input=sem_credenciais(prompt), capture_output=True,
                          text=True, errors="replace", timeout=timeout + _folga_remota())
            except subprocess.TimeoutExpired:
                return 2, f"{no} não respondeu no prazo"
            if r.returncode != RC_COPIA_VELHA:
                break
            # 4/12/2026: a cópia do nó é ESTE arquivo — divergiu (deploy esquecido, VM-3 sem o repo), vai a versão daqui
            tmp = f"{COPIA_REMOTA}.novo"
            if rodar(["scp", "-q", "-o", "BatchMode=yes", __file__, f"{no}:{tmp.replace('~/', '')}"], timeout=120).returncode \
                    or rodar(["ssh", "-o", "BatchMode=yes", no, f"mkdir -p ~/freebuff-teste && mv {tmp} {COPIA_REMOTA}"],
                             capture_output=True, text=True, timeout=60).returncode:
                return 2, f"{no}: cópia do freebuff_p.py velha e não deu para atualizar"
        else:
            return 2, f"{no}: cópia do freebuff_p.py segue diferente depois de atualizada"
        return (r.returncode if r.returncode in (0, 2, 3, 4) else 2), (r.stdout if r.returncode == 0 else r.stderr)
    tag = f"{os.getpid()}_{int(time.time())}"
    rot = re.sub(r"[^\w./-]", "_", rotulo)[:80]
    with tempfile.TemporaryDirectory() as d:
        q, r = Path(d) / "q.txt", Path(d) / "r.txt"
        q.write_text(sem_credenciais(prompt), encoding="utf-8")
        if rodar(["scp", "-q", "-o", "BatchMode=yes", str(q), f"{no}:fbq_{tag}.txt"], timeout=120).returncode:
            return 2, f"scp para {no} falhou"
        win = "/mnt/c/Users/iterj"
        cmd = (f'wsl -e bash -lc "cd ~/JFN-worker && .venv/bin/python -m tools.freebuff_p --rotulo \'{rot}\' '
               f'--timeout {timeout}{" --conta " + re.sub(r"[^\w-]", "_", conta)[:20] if conta else ""} < {win}/fbq_{tag}.txt > {win}/fbr_{tag}.txt 2>&1; echo RC=$?; rm -f {win}/fbq_{tag}.txt"')
        try:
            out = rodar(["ssh", "-o", "BatchMode=yes", no, cmd], capture_output=True, text=True, errors="replace",
                        timeout=timeout + _folga_remota()).stdout
        except subprocess.TimeoutExpired:
            return 2, f"{no} não respondeu no prazo"
        rodar(["scp", "-q", "-o", "BatchMode=yes", f"{no}:fbr_{tag}.txt", str(r)], timeout=120)
        rodar(["ssh", "-o", "BatchMode=yes", no, f"Remove-Item -ErrorAction SilentlyContinue fbr_{tag}.txt"],
              capture_output=True, timeout=60)
        m = re.search(r"RC=(\d+)", out or "")
        texto = r.read_text(encoding="utf-8", errors="replace") if r.exists() else ""
        return (int(m.group(1)) if m else 2), texto


# Dono 30/11 ~10h: «vamos calibrando e ensinando ele». Medido em 32 perícias de execução × Opus (bancadas de 30/11): o
# freebuff acha os MESMOS indícios, mas dá nota 2–3 pontos acima (Opus 5 → freebuff 7–8): 0/12 não-graves iguais, 8/8
# graves mantidos. A lição abaixo é o critério que o Opus aplicou nesses 32 (resumos lidos um a um); só vale no prompt
# DEPOIS da bancada com × sem em casos que não a geraram (memória prompt-mais-especifico-piorou-recall).
LICOES = {"pericia_execucao": """
CALIBRAÇÃO DA NOTA (aprendida com o auditor sênior que revisa este trabalho — siga-a à risca):
Você tende a dar nota 2 a 3 pontos acima do revisor para indícios FRACOS, mas acerta quando há indício FORTE. Os
indícios que você encontra estão certos; o que muda é o PESO. Decida em DOIS passos, nesta ordem:
PASSO 1 — GATILHOS FORTES. Gatilho forte é uma CONTRADIÇÃO entre o que foi PAGO/FATURADO e o que foi ENTREGUE, provada
por DOIS números ou documentos que você cita lado a lado. Se não consegue citar os dois, NÃO é gatilho. Presente
qualquer um, a nota é 7 ou mais, MESMO com explicação regular plausível (que vira diligência, nunca desconto):
 (a) impossibilidade física CALCULADA: quantidade ÷ prazo, pessoas ÷ postos ou locais ÷ dias que não cabe (ex.: 480
     projetos «concluídos» em 22 dias);
 (e) pagamento DESPROPORCIONAL: um mês/medição pago com valor muito acima do valor periódico do contrato (ex.: R$ 16
     mi num mês de contrato de R$ 3,8 mi/mês), ou uma medição equivalente a todo o histórico anterior; ou pagamento
     INTEGRAL de escopo com vários itens sem medição/planilha que ligue quantidade entregue a valor pago, quando a
     evidência só cobre parte do escopo. Aqui o atesto genérico AGRAVA (vulto sem lastro) — não atenua;
 (b) pagamento ANTES da execução: NF/OB com data anterior ao evento ou à entrega, «atestado provisório», atesto de
     serviço que «será executado», pagamento integral de contrato longo numa medição só;
 (c) o valor FATURADO contradiz o objeto ENTREGUE: NF cuja soma não fecha com preço × quantidade; período inteiro
     cobrado por fração dele (ex.: mês cheio por 8 dias); atesto de região/local/objeto diferente do faturado;
 (d) DUPLICIDADE: duas OBs iguais; OBs somando o dobro (ou múltiplo) do liquidado ou do líquido da NF; a MESMA NF em
     duas liquidações; duas NLs idênticas (mesmo valor, mesmas NFs, mesma NE). SEMPRE some as OBs e compare com o
     liquidado e com o líquido das NFs — conta que muitas vezes só aparece somando.
NÃO SÃO GATILHO (são fragilidade «a verificar», nota 4 a 6 — ou menos, se a execução está bem documentada):
problemas de EMPENHO e ORÇAMENTO (NE de valor ínfimo ou menor que o liquidado, saldo de dotação negativo, empenho
posterior ao serviço — pode ser NE estimativa, reforço ou captura parcial); horário da autorização posterior ao da
PD/OB; atesto genérico para valor PROPORCIONAL ao período (mensalidade normal do contrato); aditivo ou termo citado e não juntado; NF emitida por filial com pagamento à matriz; TAC ou
parecer jurídico com ressalvas; documento de outra empresa juntado por engano.
PASSO 2 — SÓ SE NENHUM GATILHO FORTE estiver presente, pese a hipótese inocente: «existe explicação regular plausível
(erro de digitação, aditivo/apostilamento não juntado, novo período contratual, captura parcial, imprecisão de
referência)?» Se existe, o indício é «a verificar» e a nota fica em 4 a 6, no máximo.
Nota 4 a 6: documentação existe e fecha aritmeticamente (bruto − retenções = OB), mas há fragilidade relevante a verificar.
Nota 0 a 3: medição detalhada, atesto da comissão/fiscal, valores que fecham entre NF, NL e OB, volume fisicamente
plausível — as divergências restantes são formais ou orçamentárias.
Exemplos do revisor: e-mails @gmail na tramitação + medição detalhada que fecha com a NF e a OB → 5. Acumulado das OBs
68% acima do contrato, sem aditivo juntado, mas medições detalhadas → 5. CNPJ do contrato diferente do da NF numa só
posição (provável digitação) + descontos por indisponibilidade aplicados → 5. Atesto único e genérico para 4 meses de
serviço + TAC com parecer jurídico de ressalvas → 5. Atestos genéricos para R$ 513 mil de material gráfico + NE menor
que o liquidado → 5. NE de R$ 1,00 sustentando NLs de R$ 3,1 milhões + autorização da PD posterior à OB, com atesto
e NFs que fecham com a OB → 3. NL de R$ 16,4 mi num mês de contrato de R$ 3,8 mi/mês, fiscalização genérica → 7.
Pagamento integral de R$ 25,7 mi (carnaval: câmeras, drones, bombeiros, equipe) com relatório que só descreve as
câmeras e sem medição → 7. Soma das 3 OBs = 2 × líquido da NF + saldo de outro evento → 7. OBs somando exatamente o DOBRO do liquidado, ainda que possa ser outra competência → 7.
Mesma NF usada em duas liquidações → 7. Valor mensal integral para 8 dias de serviço → 7. Pagamento integral antes do
evento → 7–8. 480 projetos «concluídos» em 22 dias → 7.
""",
"conferencia_e12": """
COMO LER O ITEM (aprendido comparando seus vereditos com os do auditor sênior — siga à risca):
1. O que você confere é o ESTADO do item (`estado`: INDICIO, INCERTO…; no laudo, `grau_global`/`estado_global`). O
   campo `inferencia` é a DESCRIÇÃO GERAL DA REGRA — o mesmo texto vale para todos os disparos dela, inclusive os que
   terminam em INCERTO. Ele NÃO afirma que ESTE caso é indício. Nunca rebaixe nem divirja por causa da `inferencia`.
2. Item já INCERTO (contexto) cujos fatos mostram exatamente o que a regra manda tratar como INCERTO → «confirma».
   Ex.: sede real suspeita + foto `casa_residencial`/`predio_residencial`, item INCERTO e a observação dizendo «só
   fecha com sinal RESIDENCIAL — fica como contexto» → confirma (o detector já rebaixou; não há o que rebaixar).
3. «rebaixa» só quando o item afirma MAIS do que os fatos sustentam (INDICIO que deveria ser INCERTO/contexto).
   «diverge» só quando os fatos CONTRADIZEM o item ou uma hipótese inocente explica melhor com base nos fatos.
   Falta de dado não é divergência: se o item é INCERTO justamente porque falta dado, ele se sustenta → confirma.
4. Releia o `estado` antes de responder: a justificativa tem de citar o estado do item e dizer por que ele se
   sustenta ou não. Se você escreveu «o item já se declara INCERTO», o veredito é «confirma».
"""}


# MEMÓRIA DO FREEBUFF (dono 30/11: «ve se consegue ir colocando na memória dele essas lições»): o freebuff carrega
# sozinho o AGENTS.md da pasta em que roda («Follow them for the rest of the session» — lido no binário 0.2.38). As
# lições vão para lá, versionadas; a sombra grava em cada resposta a versão da memória que estava instalada, e o
# `--relatorio` compara versões contra o Opus. Versão nova só se instala depois da bancada com × sem.
MEMORIA_VERSAO = "fb-4"   # fb-1 (30/11): reduziu alarme mas rebaixou 3/6 graves — gatilho cedia à hipótese inocente
# fb-2 (30/11): 0/5 graves perdidos, mas alarme 5/7 — os gatilhos «atesto genérico» e «NE de R$ 1,00» eram largos
# fb-3 (30/11): rebaixou 3/6 graves — «atesto genérico não é gatilho» tirou pagamento DESPROPORCIONAL; não somava OBs
# Tarefas cuja memória leva os CASOS CALIBRADOS do banco do co-motor (renovados todo dia por `--memoria renovar`).
# Entra uma tarefa só depois da bancada com × sem âncoras (integral: exemplos não ajudaram a cascata — A/B 16/11).
ANCORAS_NA_MEMORIA: tuple[str, ...] = ()
MEMORIA_ESTADO = Path(__file__).resolve().parents[1] / "data" / "freebuff_memoria.json"
_GATILHO = {"pericia_execucao": "avaliar se a EXECUÇÃO de um contrato foi comprovada (resposta JSON com "
                                "`nota_risco_execucao`)",
            "conferencia_e12": "conferir UM item como conferente independente (E12), com veredito "
                               "confirma/rebaixa/diverge"}


_NIVEL = {0: "sem sinal (0–3)", 1: "atenção (4–6)", 2: "grave (7–10)"}


def ancoras(tarefa: str, k: int = 8, con=None, semente: str | None = None) -> str:
    """Casos REAIS do banco do co-motor (`cruzamento.exemplo`: perito de referência × modelo que divergiu), metade
    onde o outro modelo EXAGEROU, metade onde SUBESTIMOU. Sorteio fixo por dia (`semente`); não mexe no rodízio
    (`usos`) do co-motor. Dono 1/12: «já temos muita calibração nos nossos bancos — use no freebuff também»."""
    proprio = con is None
    if proprio:
        from compliance_agent.llm import cruzamento
        con = cruzamento.conectar()
    try:
        rows = con.execute("SELECT id, entrada, referencia, nivel_claude, nivel_outro FROM exemplo WHERE tarefa=? "
                           "AND nivel_claude IS NOT NULL AND nivel_outro IS NOT NULL AND nivel_claude <> nivel_outro",
                           (tarefa,)).fetchall()
    finally:
        if proprio:
            con.close()
    rnd = random.Random(f"{tarefa}:{semente or time.strftime('%Y-%m-%d')}")
    exag = [r for r in rows if r[4] > r[3]]
    sub = [r for r in rows if r[4] < r[3]]
    escolha = rnd.sample(exag, min(len(exag), k - min(len(sub), k // 2))) + rnd.sample(sub, min(len(sub), k // 2))
    if not escolha:
        return ""
    linhas = [f"- [{'outro modelo exagerou' if r[4] > r[3] else 'outro modelo subestimou'}: deu "
              f"{_NIVEL.get(r[4], r[4])}] {' '.join(str(r[1]).split())[:480]} → perito: {str(r[2])[:80]}"
              for r in sorted(escolha, key=lambda r: r[0])]
    return ("CASOS CALIBRADOS (perito de referência × outro modelo que errou — aplique o CRITÉRIO do perito; os casos "
            "não são fonte de fatos do processo que você julga):\n" + "\n".join(linhas))


def memoria_md() -> str:
    partes = [f"# Memória de trabalho ({MEMORIA_VERSAO})\n\nVocê trabalha como perito de controle externo. Estas são "
              "lições aprendidas comparando seus pareceres com os de um auditor sênior. Aplique a seção da tarefa que "
              "receber; as demais não se aplicam a ela.\n"]
    if SKILLS_NA_MEMORIA:
        partes.append("Skills de conhecimento da casa (ferramenta `skill`; carregue quando a tarefa pedir): "
                      + "; ".join(f"`{n}` — {SKILLS_CONHECIMENTO[n][0]}" for n in SKILLS_NA_MEMORIA) + "\n")
    for t, lic in LICOES.items():
        sk = (f"\nANTES de responder, carregue a skill `{_skill(t)}` (ferramenta `skill`): casos reais calibrados pelo "
              "auditor sênior para esta tarefa.\n" if t in ANCORAS_NA_MEMORIA else "")
        partes.append(f"## Quando a tarefa for {_GATILHO.get(t, t)}\n{lic.strip()}\n{sk}")
    return "\n".join(partes)


# Skills de CONHECIMENTO (valem para todas as tarefas; o freebuff carrega sob demanda). Fonte: a metodologia da casa
# (docs/CLAUDE-REFERENCIA-COMPLETA.md §2 e «Ciclo Orçamentário») e as armadilhas medidas no SIAFE (memória da casa:
# ob-pagamento-complementar-e-grafias, duplicidade-competencia, pericia-execucao-negava-ob-do-siafe, instruir-ias-
# fracas-licoes). Entram na memória só as de SKILLS_NA_MEMORIA, depois da bancada.
SKILLS_CONHECIMENTO = {"jfn-leitura-siafe": ("Como ler NE, NL, PD e OB do SIAFE-Rio e somar pagamentos sem cair nas "
                                             "armadilhas que fabricam duplicidade e falso alarme. Carregue sempre que "
                                             "a tarefa citar empenho, liquidação, OB ou retenções.", """
# Leitura do SIAFE-Rio — o que a casa já aprendeu (siga à risca)

## Ciclo da despesa (Lei 4.320/64)
EMPENHO (NE) → LIQUIDAÇÃO (NL, o ateste de entrega) → PROGRAMAÇÃO (PD) → PAGAMENTO (OB).
- **Só a OB é pagamento.** Empenho é reserva de dotação: pode ser anulado, reforçado ou ser estimativo.
- **NE de valor ínfimo** (ex.: R$ 1,00) sustentando liquidações grandes quase sempre é NE por estimativa, com
  reforços, ou captura parcial do espelho. É diligência («conferir reforços no SIAFE»), não indício de fraude.
- **Saldo de dotação negativo** no espelho da NE é dado orçamentário. Não prova nada sobre a entrega.
- **DEA** (despesa de exercícios anteriores) e **restos a pagar**: pagar em um ano o serviço do ano anterior é o
  rito normal. Não é pagamento sem cobertura.
- Pagamento registrado no SIAFE **não pode ser negado**: avalie a ENTREGA, não a existência da OB.

## Somar OBs sem fabricar duplicidade
Some as OBs do processo e compare com o liquidado e com o líquido das NFs. Antes de chamar de duplicidade:
1. **Retenções:** bruto − retenções (INSS, IR, ISS) = líquido. As retenções saem em OBs PRÓPRIAS. OB do líquido
   mais OBs de retenção = bruto, e isso NÃO é pagar duas vezes.
2. **«Pagamento Complementar»:** a OB principal paga o código de barras inteiro e lista as complementares no
   espelho. Somar as duas dá o DOBRO sem ter havido dois pagamentos.
3. **OB anulada, devolvida ou excluída** não é pagamento. OB reemitida (mesmo credor, UG, valor e processo em até
   10 dias, a primeira não confirmada) também não conta duas vezes. OB com status de envio **«Erro no
   Pagamento»** foi RECUSADA pelo banco: o órgão emite outra OB (outra PD) para a MESMA NL. Só a segunda pagou —
   medido 1/12: 5 de 35 «duplicidades» graves vinham de somar a OB recusada.
4. **Duplicidade só FECHA com a MESMA NF (ou o mesmo documento de cobrança) em duas OBs/NLs.** Em serviço
   continuado, «mês pago 2×» costuma ser retroativo de repactuação (CCT), ciclo de renovação diferente do ano civil,
   pagamento dividido (mesmo RE) ou atraso de um mês pago junto com o seguinte. Valor mensal igual é o esperado.
Se depois desses filtros a soma ainda dá o dobro, é gatilho forte (e você cita as OBs e a NF).

## Armadilhas de leitura
- **Data:** a certidão ou o documento se avalia na DATA DO ATO, não hoje. Vencida hoje e válida no ato = regular.
- **Mesmo CNPJ = mesma empresa**, mesmo com razão social diferente. Filial e matriz (mesma raiz de 8 dígitos) são a
  mesma pessoa jurídica.
- **Número do documento e posição na árvore do SEI não provam ordem.** Ordem entre atos só com as DATAS citadas.
- **Documento que não está nos autos lidos é lacuna**, nunca achado.
"""),
}
SKILLS_NA_MEMORIA: tuple[str, ...] = ()


def _skill(tarefa: str) -> str:
    return "jfn-" + tarefa.replace("_", "-")


def skills_md() -> dict[str, str]:
    """1/12: o freebuff tem skills nativas (`.agents/skills/<nome>/SKILL.md`, frontmatter YAML, carregadas sob demanda
    pela ferramenta `skill`). Os casos calibrados do banco vão numa skill POR TAREFA — mais casos (16) sem pesar nas
    outras tarefas; o AGENTS.md só manda carregá-la."""
    out = {f".agents/skills/{nome}/SKILL.md": f"---\nname: {nome}\ndescription: {json.dumps(desc, ensure_ascii=False)}\n---\n{corpo}"
           for nome, (desc, corpo) in SKILLS_CONHECIMENTO.items() if nome in SKILLS_NA_MEMORIA}
    for t in ANCORAS_NA_MEMORIA:
        anc = ancoras(t, k=16)
        if anc:
            out[f".agents/skills/{_skill(t)}/SKILL.md"] = (
                f"---\nname: {_skill(t)}\ndescription: " + json.dumps(
                    f"Casos reais calibrados (perito de referência × modelo que errou) para {_GATILHO.get(t, t)}. "
                    "Carregue antes de dar a nota.", ensure_ascii=False) + f"\n---\n\n{anc}\n")
    return out


def memoria_instalada() -> str:
    try:
        return json.loads(MEMORIA_ESTADO.read_text()).get("versao") or ""
    except (OSError, ValueError):
        return ""


def instalar_memoria(nos: tuple[str, ...] = ("local", "vm3", "vm2"), conta: str = "1", rodar=subprocess.run,
                     remover: bool = False) -> dict:
    """Grava (ou tira, `remover`) o AGENTS.md e as skills `jfn-*` na pasta da conta em cada nó. Devolve {nó: ok}.
    Os arquivos vão como JSON {caminho: conteúdo} pelo stdin (um só ssh por nó); gravar troca as skills jfn-* todas."""
    pasta = f"~/freebuff-teste/fila-{re.sub(r'[^\w-]', '_', conta)[:20]}" if conta else "~/freebuff-teste/fila"
    limpar = f"rm -rf {pasta}/AGENTS.md {pasta}/.agents/skills/jfn-*"
    cmd = limpar if remover else (
        f"{limpar}; mkdir -p {pasta} && cd {pasta} && python3 -c \"import json, os, sys\n"
        "for c, t in json.load(sys.stdin).items():\n"
        "    os.makedirs(os.path.dirname(c) or '.', exist_ok=True); open(c, 'w', encoding='utf-8').write(t)\"")
    md = "" if remover else json.dumps({"AGENTS.md": memoria_md(), **skills_md()}, ensure_ascii=False)
    ok = {no: rodar(["bash", "-c", cmd] if no == "local" else ["ssh", "-o", "BatchMode=yes", no, cmd], input=md,
                    capture_output=True, text=True, timeout=60).returncode == 0 for no in nos}   # local = VM-1 (1/12)
    if all(ok.values()):
        MEMORIA_ESTADO.write_text(json.dumps({"versao": "" if remover else MEMORIA_VERSAO, "nos": list(nos),
                                              "em": time.strftime("%Y-%m-%d %H:%M")}))
    return ok


def com_licao(tarefa: str, prompt: str, com_ancoras: bool = False) -> str:
    """O prompt com a lição da tarefa (antes do pedido final). Sem lição para a tarefa: o prompt inalterado.
    `com_ancoras`: + casos calibrados do banco do co-motor (braço B da bancada)."""
    lic = LICOES.get(tarefa)
    anc = ancoras(tarefa) if com_ancoras else ""
    return "\n".join(x for x in (prompt, lic, anc) if x) if (lic or anc) else prompt


LOCKS_POOL = Path(__file__).resolve().parents[1] / "data" / "locks"


def _membros_pool() -> list[str]:
    return [m.strip() for m in os.environ.get("JFN_FREEBUFF_POOL", "").split(",") if m.strip()]


RESFRIAR_S, RESFRIAR_TETO_S = 600, 3600


def _arq_pool(m: str, ext: str) -> Path:
    return LOCKS_POOL / f"freebuff_pool_{re.sub(r'[^\w-]', '_', m)}.{ext}"


def _resfriar(m: str, rc: int) -> None:
    """Conta que falhou sai do pool por um tempo (2/12/2026: a VM-3 recusou ssh e, sempre «livre», atraiu 508 jobs
    em rajada — a falha instantânea faz a conta parecer a mais desocupada). Teto do dia (rc 4): 1 h."""
    _arq_pool(m, "fora").write_text(str(time.time() + (RESFRIAR_TETO_S if rc == 4 else RESFRIAR_S)))


def _fora(m: str) -> bool:
    try:
        return float(_arq_pool(m, "fora").read_text() or 0) > time.time()
    except (OSError, ValueError):
        return False


def _reservar_membro(membros: list[str]):
    """(membro, trava aberta) — a 1ª conta livre em ordem sorteada; todas ocupadas ⇒ espera numa sorteada; todas em
    resfriamento ⇒ (None, None). Dono 2/12/2026: «use 100% dos freebuffs» — uma chamada por conta de cada vez."""
    LOCKS_POOL.mkdir(parents=True, exist_ok=True)
    ordem = [m for m in membros if not _fora(m)]
    if not ordem:
        return None, None
    random.shuffle(ordem)
    for m in ordem:
        fh = open(_arq_pool(m, "lock"), "w")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return m, fh
        except BlockingIOError:
            fh.close()
    m = ordem[0]
    fh = open(_arq_pool(m, "lock"), "w")
    fcntl.flock(fh, fcntl.LOCK_EX)
    return m, fh


def pensar(tarefa: str, entrada: str, *, sistema: str = "", timeout: float = 600, **_kw):
    """Mesmo contrato de `claude_motor.pensar` (dono 30/11/2026: «o freebuff entrará substituindo o opus em tudo» +
    «só não use a conferência ou perícia integral do opus»): o freebuff NÃO escreve na fila do Opus nem faz perícia
    integral — só o modo sombra (`sombra`) o usa. Qualquer falha devolve None e para a rodada."""
    from types import SimpleNamespace
    from compliance_agent.llm import claude_motor
    prompt = f"{sistema}\n\n{entrada}" if sistema else entrada
    no, conta = os.environ.get("JFN_FREEBUFF_NO", ""), os.environ.get("JFN_FREEBUFF_CONTA", "")
    trava = m = None
    if (membros := _membros_pool()) and not no:
        m, trava = _reservar_membro(membros)
        if m is None:
            claude_motor.ultimo_motivo = "freebuff parado: todas as contas do pool em resfriamento"
            return None
        no = "" if m == "local" else m
    try:
        rc, texto = (perguntar_remoto(no, prompt, tarefa, int(timeout), conta=conta) if no
                     else perguntar(prompt, tarefa, int(timeout), conta=conta))
    finally:
        if trava is not None:
            trava.close()
    if m is not None and not (rc == 0 and texto.strip()):
        _resfriar(m, rc)
    if rc == 0 and texto.strip():
        return SimpleNamespace(texto=texto, modelo=MODELO)
    # sem resposta pode ser a cota diária acabando (o texto do aviso de fim de cota não é conhecido): para a rodada
    # em vez de gastar tentativa do item — por isso não usa «passou do prazo» (que o `conferir` conta como falha do item)
    claude_motor.ultimo_motivo = f"freebuff parado (rc {rc}): {texto[:200]}"
    return None


# ── FREEBUFF NO LUGAR DO OPUS NA PERÍCIA E NA CONFERÊNCIA (dono 30/11 ~10h30: «religue com o freebuff pra testar e
# sem opus» + «só quero que evite o opus nas perícias e conferência, de resto pode o claude se precisar»).
# Só a esteira nova (E11 pelo gateway, E12), que grava no esquema `sombra` do PG — nenhuma rota lê. Fora dela, o Opus
# nessas tarefas só é BARRADO (`opus_fora`, em `claude_motor.pensar`): cai na cascata/contingência que já existia.
TAREFAS_SEM_OPUS = ("pericia_integral", "pericia_execucao", "pericia_fornecedor", "conferencia_e12",
                    "conferencia_opus", "verificacao_opus")
TAREFAS_JUIZ_FREEBUFF = ("pericia_integral", "conferencia_e12")       # as da esteira nova (esquema sombra)
MODELO_JUIZ = "freebuff:deepseek-v4.1-flash@teste"


# Dono 2/12/2026: «não é pra colocar assinatura no fluxo do JFN agora, e sim fazer ele rodar bem com o freebuff».
# JFN_SEM_ASSINATURA=1 (drop-in do serviço do FLUXO; painel/Yoda seguem como estão): nenhuma tarefa chega ao CLI/API
# do Claude; no nó com freebuff (JFN_FREEBUFF_JUIZ=1) ele atende toda tarefa de LLM menos estas — a conferência do
# Opus espera o Opus (nunca VERIFICADO sem ele) e o canário mede a assinatura, não o freebuff.
ENV_SEM_ASSINATURA = "JFN_SEM_ASSINATURA"
MOTIVO_SEM_ASSINATURA = "assinatura fora do fluxo do JFN (dono 2/12: só freebuff)"
TAREFAS_SO_OPUS = ("conferencia_opus", "verificacao_opus", "canario")


def sem_assinatura() -> bool:
    return os.environ.get(ENV_SEM_ASSINATURA, "").strip() == "1"


def opus_fora(tarefa: str, modelo: str) -> str | None:
    """Motivo para NÃO chamar o Opus (None = pode). Chave: JFN_OPUS_FORA_PERICIA=1. Com JFN_SEM_ASSINATURA=1, nenhum
    modelo do Claude (o motivo vale para todos)."""
    if sem_assinatura():
        return MOTIVO_SEM_ASSINATURA
    if os.environ.get("JFN_OPUS_FORA_PERICIA", "").strip() != "1" or "opus" not in (modelo or "").lower():
        return None
    return "Opus fora da perícia e da conferência (dono 30/11)" if tarefa in TAREFAS_SEM_OPUS else None


def juiz_ligado(tarefa: str) -> bool:
    """O freebuff julga esta tarefa no lugar do Opus? Chave: JFN_FREEBUFF_JUIZ=1 (só no nó com conta do freebuff)."""
    if os.environ.get("JFN_FREEBUFF_JUIZ", "").strip() != "1":
        return False
    if sem_assinatura():
        return tarefa not in TAREFAS_SO_OPUS
    # dono 4/12/2026: «coloca os opus e assinaturas pra rodarem» — o freebuff só julga NO LUGAR do Opus quando o Opus
    # está barrado (JFN_OPUS_FORA_PERICIA=1); com o Opus liberado ele sai da produção e fica na sombra (calibração)
    return tarefa in TAREFAS_JUIZ_FREEBUFF and bool(opus_fora(tarefa, "opus"))


def julgar(tarefa: str, prompt: str, *, sistema: str = "", schema=None, timeout: float = 900) -> tuple[str, str] | None:
    """(texto, modelo) do freebuff, ou None. Com `schema`, a instrução de formato vai no fim do prompt."""
    if schema is not None:
        from compliance_agent.llm.json_resposta import instrucao_schema
        prompt = prompt + instrucao_schema(schema)
    p = pensar(tarefa, prompt, sistema=sistema, timeout=timeout)
    return (p.texto, MODELO_JUIZ) if p is not None else None


SOMBRA = Path(__file__).resolve().parents[1] / "data" / "conferencia_freebuff.db"


def _sombra_con():
    import sqlite3
    con = sqlite3.connect(f"file:{SOMBRA}", uri=True, timeout=60)   # uri: o relatório anexa a fila (leitura)
    con.execute("CREATE TABLE IF NOT EXISTS sombra (fila_id INTEGER PRIMARY KEY, tarefa TEXT, item TEXT, "
                "nivel_cascata INTEGER, veredito_cascata TEXT, nivel_freebuff INTEGER, veredito_freebuff TEXT, "
                "resposta TEXT, segundos REAL, no TEXT, em TEXT, estado TEXT DEFAULT 'feito')")
    con.execute("CREATE TABLE IF NOT EXISTS sombra_integral (processo TEXT PRIMARY KEY, graus_opus TEXT, "
                "graus_freebuff TEXT, resposta TEXT, segundos REAL, no TEXT, em TEXT, estado TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS chamada (em TEXT, no TEXT, rc INTEGER, segundos REAL, item TEXT)")
    for tab in ("sombra", "sombra_integral"):
        try:
            con.execute(f"ALTER TABLE {tab} ADD COLUMN memoria TEXT DEFAULT ''")
        except sqlite3.OperationalError:          # a coluna já existe (banco criado depois de 30/11)
            continue
    return con


# dono 30/11 madrugada: «só não use a conferência ou perícia integral do opus»; dono 30/11 ~9h: «pode fazer todas as
# perícias integrais nele pra comparar também» — liberadas, SEMPRE em sombra (nada aplicado).
NUNCA_NO_FREEBUFF: tuple[str, ...] = ()
_OPUS = "(modelo LIKE '%opus%' OR modelo LIKE '%Opus%')"


def integrais_do_opus(con) -> list[tuple[str, dict, float]]:
    """(processo, {eixo: grau do Opus}, valor pago) — a rodada pi-3 MAIS RECENTE do Opus em cada processo, por valor."""
    from compliance_agent import pericia_integral as PI
    ult = con.execute(f"SELECT processo, max(criado_em) FROM pericia_integral WHERE versao_prompt = ? AND {_OPUS} "
                      "AND eixo = '_global' GROUP BY processo", (PI.VERSAO_PROMPT,)).fetchall()
    out = []
    for proc, em in ult:
        linhas = con.execute(f"SELECT eixo, grau, coalesce(valor_pago, 0) FROM pericia_integral WHERE processo = ? "
                             f"AND criado_em = ? AND versao_prompt = ? AND {_OPUS}", (proc, em, PI.VERSAO_PROMPT)).fetchall()
        out.append((proc, {e: g for e, g, _ in linhas}, max((v for *_, v in linhas), default=0.0)))
    return sorted(out, key=lambda x: -x[2])


def _integral(sb, proc: str, graus_opus: dict, no: str, pensar_fn) -> dict | None:
    """Uma perícia integral em sombra: o MESMO prompt da perícia (remontado agora — os autos podem ter crescido desde o
    Opus), resposta interpretada pela MESMA régua (`interpretar`, citação literal conferida). Nada vai ao compliance.db.
    Devolve None quando o freebuff parou (a rodada para); {} quando o processo não tem pasta/texto."""
    from compliance_agent import pericia_integral as PI
    pasta = PI.ACERVO / proc.removeprefix("SEI-").replace("/", "_")
    if not pasta.is_dir():
        sb.execute("UPDATE sombra_integral SET estado='sem_pasta' WHERE processo=?", (proc,))
        sb.commit()
        return {}
    entrada = PI.montar_entrada(pasta)
    if entrada.get("status") != "OK":
        sb.execute("UPDATE sombra_integral SET estado='sem_texto' WHERE processo=?", (proc,))
        sb.commit()
        return {}
    sistema, prompt = PI.montar_prompt(entrada)
    t0 = time.time()
    # 1/12: com 900 s, 12 acertos (média 878 s, máx 1.680 s) × 30 cortes = 10,2 h de cota jogadas fora
    p = pensar_fn(PI.TAREFA, prompt, sistema=sistema, timeout=1800)
    seg = time.time() - t0
    sb.execute("INSERT INTO chamada VALUES (datetime('now','localtime'),?,?,?,?)", (no, 0 if p else 1, seg, proc))
    if p is None:
        sb.execute("DELETE FROM sombra_integral WHERE processo=? AND estado='em_curso'", (proc,))
        sb.commit()
        return None
    eixos = PI.interpretar(p.texto, PI._fonte_do_prompt(prompt))
    graus_fb = {n: eixos[n]["grau"] for n in PI.NOMES_EIXOS} if eixos else {}
    if eixos:
        graus_fb["_global"] = PI.grau_global(eixos)
    sb.execute("UPDATE sombra_integral SET graus_freebuff=?, resposta=?, segundos=?, em=datetime('now','localtime'), "
               "estado=? WHERE processo=?", (json.dumps(graus_fb), p.texto[:120000], seg,
                                              "feito" if eixos else "fora_do_formato", proc))
    sb.commit()
    return {"item": proc, "opus": graus_opus.get("_global"), "freebuff": graus_fb.get("_global"), "segundos": round(seg)}


def sombra(n: int, tarefa: str = "", pensar_fn=None) -> list[dict]:
    """Semana de teste (dono 30/11: «vamos testando durante a semana quanto ele consegue produzir com suas 5 horas
    diárias» + «testando tudo»: todas as tarefas pendentes da fila, menos `NUNCA_NO_FREEBUFF`). O E12 (conferência)
    segue SEGURADO: o freebuff responde itens PENDENTES da fila do Opus e o resultado vai só para `data/conferencia_freebuff.db` — nada é aplicado. Comparação: com a cascata agora; com o Opus quando
    o Opus conferir o mesmo item (`--relatorio`)."""
    import sqlite3
    import zlib
    from compliance_agent.llm import conferencia_opus as CO
    pensar_fn = pensar_fn or pensar
    fila = sqlite3.connect(f"file:{CO.caminho()}?mode=ro", uri=True)
    sb = _sombra_con()
    # reserva antes de chamar: vários freebuffs (contas/máquinas) em paralelo nunca pegam o mesmo item; reserva de
    # rodada que morreu (mais de 1 h) volta a valer
    sb.execute("DELETE FROM sombra WHERE estado='em_curso' AND em < datetime('now','localtime','-1 hour')")
    sb.commit()
    no = f"{os.environ.get('JFN_FREEBUFF_NO', 'local')}/{os.environ.get('JFN_FREEBUFF_CONTA', '')}".rstrip("/")
    out = []
    mem = memoria_instalada()
    sb.execute("DELETE FROM sombra_integral WHERE estado='em_curso' AND em < datetime('now','localtime','-1 hour')")
    sb.commit()
    integrais = iter(())
    if not tarefa or tarefa == "pericia_integral":
        cpi = sqlite3.connect(f"file:{Path(__file__).resolve().parents[1] / 'data' / 'compliance.db'}?mode=ro", uri=True)
        feitos = {r[0] for r in sb.execute("SELECT processo FROM sombra_integral")}
        integrais = iter([x for x in integrais_do_opus(cpi) if x[0] not in feitos])
        cpi.close()

    def _vez_integral() -> bool | None:
        """Alterna integral × fila (1:1). True = fez uma; False = acabaram; None = freebuff parou."""
        for proc, graus, _v in integrais:
            try:
                sb.execute("INSERT INTO sombra_integral (processo, graus_opus, no, em, estado, memoria) "
                           "VALUES (?,?,?,datetime('now','localtime'),'em_curso',?)", (proc, json.dumps(graus), no, mem))
                sb.commit()
            except sqlite3.IntegrityError:
                continue
            r = _integral(sb, proc, graus, no, pensar_fn)
            if r is None:
                return None
            if r:
                out.append(r)
                return True
        return False
    if tarefa == "pericia_integral":
        while len(out) < n and (v := _vez_integral()):
            pass
        return out
    filtro, args = ("AND tarefa = ?", (tarefa,)) if tarefa else (
        f"AND tarefa NOT IN ({','.join('?' * len(NUNCA_NO_FREEBUFF))})", NUNCA_NO_FREEBUFF)
    for fid, tarefa_i, item, blob, sistema, ver, niv in fila.execute(
            f"SELECT id, tarefa, item, entrada, sistema, veredito, nivel FROM fila WHERE status='pendente' {filtro} "
            f"{CO._ORDEM}", args):
        if tarefa_i in NUNCA_NO_FREEBUFF:
            continue
        if len(out) >= n:
            break
        if _vez_integral() is None or len(out) >= n:
            break
        if not blob:
            continue
        try:                                    # a reserva É a chave primária: quem inserir primeiro leva o item
            sb.execute("INSERT INTO sombra (fila_id, tarefa, item, no, em, estado, memoria) "
                       "VALUES (?,?,?,?,datetime('now','localtime'),'em_curso',?)", (fid, tarefa_i, item, no, mem))
            sb.commit()
        except sqlite3.IntegrityError:
            continue
        entrada = zlib.decompress(blob).decode("utf-8", "replace")
        t0 = time.time()
        p = pensar_fn(tarefa_i, entrada, sistema=sistema or "", timeout=1200)   # 1/12: com a lição ele raciocina 10–15 min; 600 s cortava
        seg = time.time() - t0
        sb.execute("INSERT INTO chamada VALUES (datetime('now','localtime'),?,?,?,?)", (no, 0 if p else 1, seg, item))
        if p is None:
            sb.execute("DELETE FROM sombra WHERE fila_id=? AND estado='em_curso'", (fid,))
            sb.commit()
            break
        v, nv = CO._normalizar(tarefa_i, p.texto)
        sb.execute("UPDATE sombra SET nivel_cascata=?, veredito_cascata=?, nivel_freebuff=?, veredito_freebuff=?, "
                   "resposta=?, segundos=?, em=datetime('now','localtime'), estado='feito' WHERE fila_id=?",
                   (niv, ver, nv, (v or None) and str(v)[:80], p.texto[:60000], seg, fid))
        sb.commit()
        out.append({"item": item, "cascata": niv, "freebuff": nv, "segundos": round(seg)})
    return out


def relatorio() -> dict:
    from compliance_agent.llm import conferencia_opus as CO
    sb = _sombra_con()
    sb.execute(f"ATTACH DATABASE 'file:{CO.caminho()}?mode=ro' AS f")
    dias = [dict(zip(("dia", "respostas", "segundos_medio", "fora_do_formato", "igual_cascata", "graves"), r)) for r in sb.execute(
        "SELECT substr(em,1,10), count(*), round(avg(segundos)), sum(nivel_freebuff IS NULL), "
        "sum(nivel_freebuff = nivel_cascata), sum(nivel_freebuff = 2) FROM sombra WHERE estado='feito' GROUP BY 1 ORDER BY 1")]
    falhas = dict(sb.execute("SELECT substr(em,1,10), sum(rc != 0) FROM chamada GROUP BY 1").fetchall())
    for d in dias:
        d["chamadas_sem_resposta"] = falhas.get(d["dia"], 0)
    op = {(m or "sem memória"): dict(zip(("com_opus", "igual", "graves_opus", "graves_perdidos", "alarmes_falsos"), r))
          for m, *r in sb.execute(
              "SELECT coalesce(s.memoria, ''), count(*), sum(s.nivel_freebuff = q.nivel_opus), sum(q.nivel_opus = 2), "
              "sum(q.nivel_opus = 2 AND coalesce(s.nivel_freebuff, 0) < 2), "
              "sum(coalesce(q.nivel_opus, 0) < 2 AND s.nivel_freebuff = 2) "
              "FROM sombra s JOIN f.fila q ON q.id = s.fila_id WHERE q.nivel_opus IS NOT NULL AND s.estado='feito' "
              "GROUP BY 1")}
    return {"por_dia": dias, "memoria_instalada": memoria_instalada() or "nenhuma",
            "contra_o_opus_por_memoria": op, "integral_contra_o_opus": _rel_integral(sb)}


def _rel_integral(sb) -> dict:
    """Perícia integral, eixo a eixo (null = indeterminado conta como grau próprio): concordância, grave do Opus
    rebaixado, grave que o Opus não deu."""
    est = dict(sb.execute("SELECT estado, count(*) FROM sombra_integral GROUP BY 1").fetchall())
    eixos: dict[str, list[int]] = {}
    for go, gf in sb.execute("SELECT graus_opus, graus_freebuff FROM sombra_integral WHERE estado='feito'"):
        go, gf = json.loads(go or "{}"), json.loads(gf or "{}")
        for e, g in go.items():
            c = eixos.setdefault(e, [0, 0, 0, 0, 0])
            f = gf.get(e)
            c[0] += 1
            c[1] += f == g
            c[2] += g == 2
            c[3] += g == 2 and f != 2
            c[4] += g != 2 and f == 2
    return {"estados": est, "por_eixo": {e: dict(zip(("n", "igual", "graves_opus", "graves_perdidos", "alarmes_falsos"), c))
                                          for e, c in sorted(eixos.items())}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="freebuff_p")
    ap.add_argument("--rotulo", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--conta", default="", help="conta do freebuff (HOME próprio em ~/fb-conta-<c>)")
    ap.add_argument("--ja-limpo", action="store_true", help="nó remoto sem o .env: quem chamou já tirou as credenciais")
    ap.add_argument("--sombra", type=int, metavar="N", help="responde até N pendentes SEM aplicar (semana de teste)")
    ap.add_argument("--ate", default="", help="com --sombra: não roda depois desta data (AAAA-MM-DD)")
    ap.add_argument("--relatorio", action="store_true", help="produção por dia e concordância com cascata e Opus")
    ap.add_argument("--memoria", choices=("instalar", "tirar", "ver", "renovar"),
                    help="AGENTS.md das lições nas pastas do freebuff (VM-3 e VM-2) — só depois da bancada com × sem")
    a = ap.parse_args(argv)
    if a.memoria == "renovar":       # cron diário: a versão INSTALADA, com casos novos do banco (nunca instala versão nova)
        if memoria_instalada() != MEMORIA_VERSAO:
            print(json.dumps({"renovado": False, "motivo": f"instalada {memoria_instalada()!r} ≠ código {MEMORIA_VERSAO!r}"}))
            return 0
        print(json.dumps({"renovado": instalar_memoria()}))
        return 0
    if a.memoria:
        print(memoria_md() if a.memoria == "ver" else json.dumps(instalar_memoria(remover=a.memoria == "tirar")))
        return 0
    if a.relatorio:
        print(json.dumps(relatorio(), ensure_ascii=False, indent=1))
        return 0
    if a.sombra:
        # 4/12/2026: o log só tinha «[]» — sem hora, nó nem motivo, 22 rodadas mortas da VM-2/VM-3 passaram caladas
        linha = {"em": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "no": f"{os.environ.get('JFN_FREEBUFF_NO', 'local')}/{os.environ.get('JFN_FREEBUFF_CONTA', '')}".rstrip("/")}
        if a.ate and date.today().isoformat() > a.ate:
            print(json.dumps({**linha, "feitos": [], "motivo": f"--ate {a.ate} vencido: rodada não sai"}, ensure_ascii=False))
            return 0
        feitos = sombra(a.sombra)
        if not feitos:
            from compliance_agent.llm import claude_motor
            linha["motivo"] = getattr(claude_motor, "ultimo_motivo", "") or "nada pendente"
        print(json.dumps({**linha, "feitos": feitos}, ensure_ascii=False))
        return 0
    rc, texto = perguntar(sys.stdin.read(), a.rotulo, a.timeout, a.ja_limpo, a.conta)
    (sys.stdout if rc == 0 else sys.stderr).write(texto)
    return rc


if __name__ == "__main__":
    sys.exit(main())
