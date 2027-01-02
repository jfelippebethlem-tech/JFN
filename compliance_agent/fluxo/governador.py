# -*- coding: utf-8 -*-
"""Governador de capacidade (plano mestre v2 §3.4): quantos jobs de cada recurso este nó pode reservar AGORA.

Mede pressão, não carga: `/proc/pressure/{cpu,memory,io}` (PSI, conferido nas 3 máquinas), disco livre e swap. O
load average não entra — 2 vCPU com load 6 em espera de rede não é máquina cheia, e a VM-1 já caiu com load baixo e
swap em 100%. As decisões são funções PURAS (recebem o texto do /proc): o teste fixa o cenário sem depender da máquina.

| condição (avg10)                                   | estado    | efeito                                     |
|----------------------------------------------------|-----------|--------------------------------------------|
| cpu some < 40 e mem full < 1                       | folga     | reserva tudo o que o slot permitir         |
| entre os dois                                      | neutro    | leve sim, pesado novo não                  |
| cpu some > 60 ou mem some > 10                     | contido   | só o que não gasta CPU (llm, materializar) |
| contido por N leituras seguidas                    | (ação)    | suspender o maior job (SIGSTOP)            |
| mem full > 5                                       | (ação)    | matar o maior job (SIGKILL) se ≥ 512 MB    |
| disco livre < 10 %                                 | (recurso) | nada de pesado nem disco                   |
"""
from __future__ import annotations

import glob
import os
import shutil
import sys
import time
from dataclasses import asdict, dataclass, field
from statistics import median
from typing import Mapping

# Slots iniciais da §3.4 (o O1.6/O1.10 ajusta). Recurso ausente vale 0 no nó. `disco` (E7/E17) não estava na
# tabela: 1 por nó para o arquivamento e a manutenção não ficarem sem lugar.
SLOTS_INICIAIS: dict[str, dict[str, int]] = {
    # remoto (27/12/2026): rotina que daqui só comanda e espera outra máquina. `padroes` pedia a vaga única de cpu_pesado para
    # trabalhar no it-campo e ficava horas atrás de 20 cálculos locais (MEDIDO 14h), segurando-a depois por até 2 h
    "vm1": {"cpu_leve": 2, "cpu_pesado": 1, "llm": 3, "materializar": 1, "disco": 1, "remoto": 1},
    # disco vm2 1→2, itcampo 6→8 (15/12/2026, dono: «podemos aumentar vagas de envio pras vm2 e 3, bem como it campo»):
    # fila do E7 em 6.525 e crescendo; o envio é rede (HD2/Drive), não CPU.
    "vm2": {"cpu_leve": 2, "cpu_pesado": 1, "navegador": 1, "llm": 8, "disco": 2},
    # disco 1→4 (27/11): E7 arquivar levava ~40 s/job, limitado pela VAGA (entravam ~590/h, saíam ~175/h, fila
    # 7.906→9.031); o trabalho é rede (Drive) e o índice é SQLite WAL com timeout 60 s. A VM-2 fica com 1 (PG).
    # disco 4→6 (27/11, dono: «use todo o poder de todas as máquinas»): fila do E7 com 4.070 elegíveis.
    # llm vm1 2→3, vm2 3→4, itcampo 4→8 (4/12/2026, dono: «força máxima», assinatura liberada até 85%)
    # gpu 1→2 (2/12/2026): um PDF longo segurava a fila de OCR inteira; o vLLM junta os dois em lote (ocr._trava_gpu)
    # 16/12/2026: navegador 6→8 — o teto do SEI ficou no máximo (7) com 0,0% de falha por 1h30 e a árvore tinha 15 mil
    # na fila; a memória livre do WSL segura o pesado antes do navegador (MEM_DISP_*), o teto adaptativo corta se falhar
    # gpu 2→4 (17/12/2026, dono: «resolve o ocr pra tocar as pericias direito. temos a virada da api dia 19/12»): MEDIDO
    # 174 OCR em 3 h com 1,1 min/job e as 2 vagas sempre cheias — teto ~110/h para 11.967 na fila (~4,5 dias). O servidor
    # PP-OCRv6 serializa a inferência (_trava); o resto do job (baixar, renderizar) é CPU (24 núcleos) e passa a sobrepor.
    # navegador itcampo 8→2 e vm3 1→2 (17/12/2026, dono: «organiza tudo pra ir priorizando e abrindo espaco no it campo
    # pra fazer os ocrs… se quiser parar os sei pra abrir espaco pode fazer. e use todo o poder computacional das vms»):
    # 12 mil OCR na fila seguram E8→E11 antes da virada da API (19/12); o navegador come RAM/CPU que o OCR usa para baixar
    # e renderizar. A VM-3 (load 1,5, 7 GB livres) assume parte da captura do SEI.
    # navegador itcampo 2→6 (18/12/2026, dono: «use todo poder computacional para adiantar o ocr. a fila toda tem que
    # andar de maneira equilibrada»): MEDIDO 00h09 — GPU 57% com a VRAM cheia (7,6/8,1 GB; o servidor serializa) e a CPU
    # ociosa (load 3,8 em 24 núcleos, 12 GB livres): o corte de 17/12 não deu nada ao OCR e parou a captura (6.896 E3 na
    # fila, 2 rodando; 23 das 36 perícias novas sem E3). PP-OCRv6 na CPU: 38 s/página × 1,2 na GPU — não compensa.
    # 19/12 20h50 dono: «usar todo poder computacional pra capturar tudo» (IA parada): load 5,6/24 e 9 GB livres com
    # cpu_leve e navegador cheios → cpu_leve 16→22, navegador 6→8 (sei_navegador_fixo do it-campo junto, 6→8). GPU fica 4 (VRAM 7,9/8 GB)
    # llm 12→16 (22/12, dono: «pode soltar todo o ritmo até 98%»): o interruptor `vagas_claude` já dava 16 e as 12 daqui viviam
    # cheias com a máquina em folga. Não passar disso: o `claude` roda no Windows (~0,35 GB cada; 0,4 GB de RAM livre)
    # gpu 4→8 (23/12, dono: «use todo poder computacional das 4 maquinas»): MEDIDO 0h12 — placa entre 0 e 68% (média ~30%)
    # com as 4 vagas cheias e documento curto a ~30 s, quase todo de baixar e renderizar. O servidor lê uma página por vez:
    # vaga a mais não gasta VRAM nem muda a leitura.
    # cpu_leve 22→14 (24/12, dono: «continua ate terminar o ocr gratuito»): MEDIDO 23h28 — a memória disponível oscilava entre
    # 12 e 28% e fechava as vagas do E6 (22,9 mil na fila, ~280/h); 58 processos leves (texto) somavam 4,6 GB. Voltar a 22
    # quando a fila do `confirmar_ocr` acabar.
    # llm 16→24 (26/12/2026, dono: «pode fazer tudo pra até 17:00 gastarmos 95% da cota»): MEDIDO com vagas_pct 35 — io_full
    # 52%→5%, load 15→3,6, 4,8 GB livres no WSL e 4,3 GB no Windows; cada `claude` ocupa ~0,1 GB. Quem ajusta é `vagas_claude`
    "itcampo": {"cpu_leve": 14, "cpu_pesado": 8, "navegador": 8, "gpu": 8, "llm": 24, "disco": 8},
    # vm3 (15/12/2026, dono: «use todo poder computacional da vm1, 2 e 3»): 2 vCPU que dividem com AIDEA/AICOACH/corvo
    # navegador 0→1 (16/12/2026, dono autorizou a credencial do SEI na VM-3): login real ok pela VM-3, 8 GB livres
    # cpu_pesado 0→1 (25/12/2026): só o OCR (E5) a usa, e só com o it-campo fora; nenhum outro estágio ou rotina pesada lista a vm3
    # llm 0→5 (26/12/2026, dono: «usar todo poder computacional das 4 maquinas pra preparar as perícias»): só a leitura do E8;
    # MEDIDO 10h20 — 8,9 GB disponíveis na VM-3 enquanto o it-campo trocava memória (io_full 66%) e a VM-1 usava o swap todo
    # llm vm2 4→8 e vm3 5→10 (01/01/2027, dono: «100% até 21:00 do dia 3»): este número é o TETO; quem ajusta é `vagas_claude`.
    # MEDIDO 21h35: cada `claude` ocupa ~0,08 GB; VM-2 com 5,0 GB e VM-3 com 8,4 GB disponíveis
    "vm3": {"cpu_leve": 3, "cpu_pesado": 1, "navegador": 2, "disco": 1, "llm": 10},   # 19/12: 2→3 (load 0,24, 8 GB livres)
}
PESADOS = frozenset({"cpu_pesado", "navegador", "gpu", "disco"})
SEM_CPU = frozenset({"llm", "materializar"})        # espera de rede / painel: seguem mesmo contido

CPU_FOLGA, MEM_FULL_FOLGA = 40.0, 1.0
CPU_CONTIDO, MEM_SOME_CONTIDO = 60.0, 10.0
MEM_FULL_MATAR = 5.0
# 26/11/2026: matar job só alivia quando a memória está acabando. Com mais que isto disponível, a pressão vem de outra
# coisa (brain-index fora do motor, reclaim de cache): o governador para de reservar pesado, não mata.
MEM_DISP_MATAR_PCT = 20.0
DISCO_MIN_PCT = 10.0
# 27/12/2026: a VM-2 (onde mora o PG) foi a 1,3% livre com o freio ligado: `texto` é cpu_leve, não era freado, e cada um
# trazia a pasta inteira da captura. Abaixo disto só trabalha quem libera disco e quem não escreve arquivo.
DISCO_CRITICO_PCT = 6.0
# 16/12/2026 (medido no it-campo): 8 confirmar_ocr com 0,9–1,8 GB cada (~11 GB) deixavam 3 GB livres no WSL e 0,2 GB
# no Windows com o PSI ainda em folga (o kernel recupera cache antes de a pressão aparecer) — o governador seguia
# lançando pesado até a memória acabar. A admissão olha também a memória DISPONÍVEL: abaixo de MEM_DISP_PESADO_PCT não
# entra cpu_pesado/gpu novo (o navegador do SEI tem a preferência na memória que sobra); abaixo de MEM_DISP_NAVEGADOR_PCT,
# nenhum pesado. Quem já roda segue; a vaga reabre quando os jobs terminam.
MEM_DISP_PESADO_PCT = 15.0
MEM_DISP_NAVEGADOR_PCT = 8.0
LEITURAS_PARA_SUSPENDER = 3
NO_PROPRIO_TETO = 0.9            # uso ≥ 90% do MemoryMax: a pressão é do teto do job, não da máquina
# SIGKILL só vale num job que pesa (RSS do grupo de processos): com a pressão vinda de fora dos jobs, matar filho de
# 15 MB não alivia nada e virava uma fila de mortes (25/11/2026: 12 em 3 min).
MATAR_MIN_KB = 512 * 1024


def vale_matar(rss_kb: int) -> bool:
    return rss_kb >= MATAR_MIN_KB


@dataclass
class Medida:
    cpu_some: float = 0.0
    mem_some: float = 0.0
    mem_full: float = 0.0
    io_some: float = 0.0
    io_full: float = 0.0
    swap_pct: float = 0.0
    disco_livre_pct: float = 100.0
    mem_disp_pct: float = 0.0          # MemAvailable/MemTotal; 0 = desconhecido (vale a regra antiga: pode matar)
    cpu_some_sistema: float = 0.0      # o PSI de CPU da máquina inteira (registro); a decisão usa o dos jobs

    def como_dict(self) -> dict:
        return asdict(self)


@dataclass
class Decisao:
    estado: str                                    # folga | neutro | contido
    livres: dict[str, int]
    acao: str | None = None                        # None | 'suspender' | 'matar'
    motivos: list[str] = field(default_factory=list)


def ler_psi(texto: str) -> dict[str, float]:
    """'some avg10=1.68 avg60=…\\nfull avg10=0.00 …' → {'some': 1.68, 'full': 0.0} (só o avg10, que é o que decide).
    O /proc/pressure/cpu de kernel antigo não tem a linha `full`: vale 0."""
    out = {"some": 0.0, "full": 0.0}
    for ln in texto.splitlines():
        partes = ln.split()
        if not partes or partes[0] not in out:
            continue
        for p in partes[1:]:
            if p.startswith("avg10="):
                out[partes[0]] = float(p.split("=", 1)[1])
    return out


def ler_swap_pct(meminfo: str) -> float:
    v = {}
    for ln in meminfo.splitlines():
        nome, _, resto = ln.partition(":")
        if nome in ("SwapTotal", "SwapFree"):
            v[nome] = float(resto.split()[0])
    total = v.get("SwapTotal", 0.0)
    return 0.0 if total <= 0 else round(100.0 * (total - v.get("SwapFree", total)) / total, 1)


def montar_medida(psi_cpu: str, psi_mem: str, psi_io: str, meminfo: str, disco_livre_pct: float) -> Medida:
    c, m, i = ler_psi(psi_cpu), ler_psi(psi_mem), ler_psi(psi_io)
    return Medida(cpu_some=c["some"], mem_some=m["some"], mem_full=m["full"], io_some=i["some"], io_full=i["full"],
                  swap_pct=ler_swap_pct(meminfo), disco_livre_pct=disco_livre_pct, mem_disp_pct=ler_disp_pct(meminfo))


def ler_disp_pct(meminfo: str) -> float:
    v = {}
    for ln in meminfo.splitlines():
        k, _, resto = ln.partition(":")
        if resto.strip():
            v[k.strip()] = float(resto.split()[0])
    tot = v.get("MemTotal", 0.0)
    return round(100.0 * v.get("MemAvailable", 0.0) / tot, 1) if tot else 0.0


def fatia_dos_jobs() -> str:
    """A fatia systemd (do usuário) onde o supervisor põe os jobs: jfn.slice ⊃ jfn-coletor.slice/jfn-jobs.slice."""
    uid = os.getuid()
    return f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/jfn.slice"


# 21/12/2026: o C: do it-campo chegou a 0 byte com o nó publicando «40% livre» — o WSL mede o ext4 VIRTUAL (1 TB), mas
# o ext4.vhdx (586 GB) só cresce se houver espaço no C:. O WSL inteiro parou em «Input/output error».
VHDX_WSL = "/mnt/c/Users/*/AppData/Local/wsl/*/ext4.vhdx"


_VHDX_VISTO: dict[str, tuple[float, list[str]]] = {}


def _vhdx(padrao: str) -> list[str]:
    """Onde está o vhdx: varrer C:\\Users pelo 9p a cada volta custava ~10% do laço do it-campo (23/12/2026). Guarda por
    10 min só o caminho único que ainda existe; «não achei» nunca é guardado."""
    t, visto = _VHDX_VISTO.get(padrao, (0.0, []))
    if len(visto) != 1 or time.monotonic() - t >= 600 or not os.path.exists(visto[0]):
        visto = glob.glob(padrao)
        _VHDX_VISTO[padrao] = (time.monotonic(), visto)
    return visto


PISO_HOSPEDEIRO = 15 * 10**9       # abaixo disto no C:, a folga de dentro do vhdx não conta


def disco_real(disco: str = "/", hospedeiro: str = "/mnt/c", vhdx: str = VHDX_WSL) -> tuple[int, int]:
    """(livre, total) que o nó consegue MESMO gravar. No WSL: o menor entre o livre do ext4 e o livre do C: mais a folga
    que o vhdx já tem por dentro. Fora do WSL (sem um único vhdx visível), o do próprio disco.

    30/12/2026: a folga nem sempre serve. Com 189 GB vazios por dentro, o vhdx cresceu 74 GB enquanto os dados cresciam
    54, e o C: foi a 97%. Perto do fim vale só o que o C: tem, para o nó parar antes de o WSL cair."""
    u = shutil.disk_usage(disco)
    arquivos = _vhdx(vhdx)
    if len(arquivos) != 1:
        return u.free, u.total
    folga = max(0, os.stat(arquivos[0]).st_size - u.used)
    c_livre = shutil.disk_usage(hospedeiro).free
    return min(u.free, c_livre + (folga if c_livre >= PISO_HOSPEDEIRO else 0)), u.total


def medir(proc: str = "/proc", disco: str = "/", cgroup: str | None = None) -> Medida:
    """A única função que toca a máquina. PSI ausente (kernel sem CONFIG_PSI) cai em 0 — e o supervisor registra
    no nó que a medida não existe, em vez de fingir folga calado.

    CPU: a pressão sobre os JOBS DO MOTOR (PSI da fatia jfn.slice), não a da máquina — 26/11/2026: a VM-2 ficou
    contida com 0 job rodando (sistema 79,5 % por um processo de fora freado pela cota; fatia 0,5 %). Painel e PG se
    protegem por peso de cgroup (§3.4). Sem a fatia legível, vale o PSI do sistema (regra antiga)."""
    def ler(caminho: str) -> str:
        try:
            with open(caminho, encoding="ascii") as f:
                return f.read()
        except OSError:
            return ""
    livre, total = disco_real(disco)
    cpu_sis = ler(os.path.join(proc, "pressure", "cpu"))
    cg = cgroup or (fatia_dos_jobs() if proc == "/proc" else None)      # /proc de teste: não lê a fatia real
    cpu_jobs = ler(os.path.join(cg, "cpu.pressure")) if cg else ""
    m = montar_medida(cpu_jobs or cpu_sis, ler(os.path.join(proc, "pressure", "memory")),
                      ler(os.path.join(proc, "pressure", "io")), ler(os.path.join(proc, "meminfo")),
                      round(100.0 * livre / total, 1))
    m.cpu_some_sistema = ler_psi(cpu_sis)["some"]
    # 23/12/2026: um navegador do SEI no próprio teto (MemoryMax 3 GB) fazia «mem full 8» na máquina com 47% de memória
    # livre, e o it-campo fechava a placa e todo o pesado. Com memória sobrando, vale a pressão sobre os jobs, como na CPU
    mem_jobs = ler(os.path.join(cg, "memory.pressure")) if cg else ""
    if mem_jobs and m.mem_disp_pct >= MEM_DISP_MATAR_PCT:
        j = ler_psi(mem_jobs)
        t = pressao_tipica(cg) or j
        m.mem_some, m.mem_full = min(m.mem_some, j["some"], t["some"]), min(m.mem_full, j["full"], t["full"])
    return m


def pressao_tipica(cg: str) -> dict[str, float] | None:
    """Pressão de memória MEDIANA dos jobs que não estão no próprio MemoryMax; None = menos de 3 para comparar.

    25/12/2026, medido no it-campo: 1,6 milhão de batidas no teto do PRÓPRIO job (2 jobs de 1 GB e um de 3 GB) punham a
    fatia em «mem some 19,9» com 31% da memória livre, e as vagas do OCR ficavam fechadas (23,9 mil na fila, 1 rodando).
    Falta de memória da máquina aperta todos os jobs; o teto de um só aperta aquele."""
    vistos = []
    for pasta, filhas, _ in os.walk(cg):
        if filhas or not pasta.endswith(".scope"):
            continue
        try:
            with open(os.path.join(pasta, "memory.current"), encoding="ascii") as f:
                usa = int(f.read())
            with open(os.path.join(pasta, "memory.max"), encoding="ascii") as f:
                teto = f.read().strip()
            if teto != "max" and usa >= NO_PROPRIO_TETO * int(teto):
                continue
            with open(os.path.join(pasta, "memory.pressure"), encoding="ascii") as f:
                vistos.append(ler_psi(f.read()))
        except (OSError, ValueError):               # o job terminou no meio da leitura
            continue
    if len(vistos) < 3:
        return None
    return {k: median(v[k] for v in vistos) for k in ("some", "full")}


# ADAPTAÇÃO (dono 20/12/2026: «todas as maquinas devem se adaptar e sempre estar usando todo seu poder computacional»).
# A vaga declarada acima é o PISO: com a máquina em folga sustentada e o recurso todo ocupado (há trabalho para ele), o
# supervisor ganha +1 vaga a cada ADAPTAR_A_CADA_S, até TETO_ADAPTA × a declarada; a pressão devolve (neutro −1 por
# leitura, contido zera). Medido em 20/12: it-campo em load 9,6/24 com cpu_leve cheio — a vaga fixa era o limite.
# Fora da adaptação: gpu (VRAM 7,9/8 GB; OOM envenena o servidor de OCR, 5/12), navegador (logins simultâneos do SEI
# eram 100% das falhas de conexão, 14/12 — segue o `sei_navegador_fixo`), llm/materializar (cota e painel, não CPU).
ADAPTAVEIS = frozenset({"cpu_leve", "cpu_pesado", "disco"})
FOLGA_PARA_CRESCER = 3          # leituras seguidas em folga antes de crescer (o PSI avg10 é atrasado ~10 s)
ADAPTAR_A_CADA_S = 60.0         # no máximo +1 por recurso por minuto: o PSI vê o efeito antes do próximo passo
TETO_ADAPTA = 2                 # nunca mais que 2× a vaga declarada


def adaptar(extra: Mapping[str, int], base: Mapping[str, int], ocupados: Mapping[str, int], estado: str,
            folga_seguidas: int, pode_crescer: bool) -> dict[str, int]:
    """Vagas EXTRAS por recurso (função pura). Cresce +1 só em folga há FOLGA_PARA_CRESCER leituras, com o recurso todo
    ocupado (base + extra) e `pode_crescer` (o relógio do supervisor: uma vez por ADAPTAR_A_CADA_S). Neutro devolve 1;
    contido zera na hora."""
    novo = {}
    for r in ADAPTAVEIS & base.keys():
        b, e = int(base[r]), int(extra.get(r, 0))
        if estado == "contido":
            e = 0
        elif estado == "neutro":
            e = max(0, e - 1)
        elif pode_crescer and folga_seguidas >= FOLGA_PARA_CRESCER and int(ocupados.get(r, 0)) >= b + e:
            e = min(e + 1, b * (TETO_ADAPTA - 1))
        if e:
            novo[r] = e
    return novo


def classificar(m: Medida) -> tuple[str, list[str]]:
    motivos = []
    if m.cpu_some > CPU_CONTIDO:
        motivos.append(f"cpu some {m.cpu_some:.1f} > {CPU_CONTIDO:.0f}")
    if m.mem_some > MEM_SOME_CONTIDO:
        motivos.append(f"mem some {m.mem_some:.1f} > {MEM_SOME_CONTIDO:.0f}")
    # swap OCUPADO não contém (25/11/2026, religação O9.0): páginas velhas no swap com RAM livre e PSI 0 seguraram a
    # fila >1 h. A pressão real de memória é o PSI (mem some acima); swap_pct segue medido e exibido no nó.
    if motivos:
        return "contido", motivos
    if m.cpu_some < CPU_FOLGA and m.mem_full < MEM_FULL_FOLGA:
        return "folga", []
    return "neutro", [f"cpu some {m.cpu_some:.1f} / mem full {m.mem_full:.1f} acima da folga"]


def decidir(m: Medida, base: Mapping[str, int], ocupados: Mapping[str, int] | None = None,
            contido_seguidas: int = 0) -> Decisao:
    """Slots livres por recurso = base − ocupados, cortados conforme o estado. `contido_seguidas` = quantas leituras
    anteriores já foram 'contido' (o supervisor conta): pressão sustentada pede suspender o maior job."""
    ocupados = ocupados or {}
    estado, motivos = classificar(m)
    livres = {r: max(0, int(n) - int(ocupados.get(r, 0))) for r, n in base.items()}
    # 2/12/2026: disco baixo NÃO fecha a vaga de quem libera disco (zelador, E7 arquivar, compactação) — fechava, e a
    # VM-1 ficava presa no disco cheio; só a máquina contida por CPU/memória a fecha
    libera_disco = {"disco"} if m.disco_livre_pct < DISCO_MIN_PCT and estado != "contido" else set()
    if estado != "folga":
        for r in (PESADOS - libera_disco) & livres.keys():
            livres[r] = 0
    if estado == "contido":
        for r in livres:
            if r not in SEM_CPU:
                livres[r] = 0
    if m.mem_disp_pct and m.mem_disp_pct < MEM_DISP_PESADO_PCT:       # 0 = não mediu: vale a regra antiga
        fecha = PESADOS - {"disco"} if m.mem_disp_pct < MEM_DISP_NAVEGADOR_PCT else {"cpu_pesado", "gpu"}
        motivos.append(f"memória disponível {m.mem_disp_pct:.1f}% < "
                       f"{MEM_DISP_NAVEGADOR_PCT if 'navegador' in fecha else MEM_DISP_PESADO_PCT:.0f}%: "
                       f"sem {'/'.join(sorted(fecha))} novo")
        for r in fecha & livres.keys():
            livres[r] = 0
    if m.disco_livre_pct < DISCO_MIN_PCT:
        motivos.append(f"disco livre {m.disco_livre_pct:.0f}% < {DISCO_MIN_PCT:.0f}%")
        fecha = PESADOS if m.disco_livre_pct >= DISCO_CRITICO_PCT else livres.keys() - SEM_CPU
        for r in (fecha - libera_disco) & livres.keys():
            livres[r] = 0
    acao = None
    if m.mem_full > MEM_FULL_MATAR and m.mem_disp_pct and m.mem_disp_pct >= MEM_DISP_MATAR_PCT:
        motivos.append(f"mem full {m.mem_full:.1f} > {MEM_FULL_MATAR:.0f} com {m.mem_disp_pct:.0f}% disponível: "
                       "pressão de fora dos jobs — não mata, só segura pesado")
        for r in PESADOS & livres.keys():
            livres[r] = 0
    elif m.mem_full > MEM_FULL_MATAR:
        acao = "matar"
        motivos.append(f"mem full {m.mem_full:.1f} > {MEM_FULL_MATAR:.0f}")
        # 26/12/2026, it-campo 01h35: com 12% de memória e esta mesma decisão, 10 textos e uma perícia foram lançados em 5 s
        # (só o pesado estava fechado); 1 min depois restavam 2,7% e o nó congelou por 3 min. Quem manda matar não lança
        livres = dict.fromkeys(livres, 0)
    elif estado == "contido" and contido_seguidas + 1 >= LEITURAS_PARA_SUSPENDER:
        acao = "suspender"
    return Decisao(estado=estado, livres=livres, acao=acao, motivos=motivos)


RC_ADIA = 75                     # EX_TEMPFAIL: o estágio legado devolve à fila sem gastar tentativa


def porta(m: Medida) -> tuple[int, str]:
    """A pergunta das rotinas em shell antes de começar (`python -m compliance_agent.fluxo.governador`): 0 = pode, RC_ADIA =
    máquina apertada. 25/12/2026: elas olhavam a carga (≥ 4), que o motor já não usa, e a VM-1 passa o dia acima
    disso: o `sweep_dados` foi lançado 13 vezes no dia, com vaga dada pelo governador, e adiou as 13."""
    estado, motivos = classificar(m)
    if m.mem_disp_pct and m.mem_disp_pct < MEM_DISP_PESADO_PCT:
        estado, motivos = "contido", [*motivos, f"memória disponível {m.mem_disp_pct:.0f}% < {MEM_DISP_PESADO_PCT:.0f}%"]
    return (RC_ADIA if estado == "contido" else 0), " · ".join([estado, *motivos])


if __name__ == "__main__":
    rc_, texto_ = porta(medir())
    print(texto_)
    sys.exit(rc_)
