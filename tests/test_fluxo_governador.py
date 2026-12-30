# -*- coding: utf-8 -*-
"""Governador de capacidade (plano mestre v2 §3.4): funções puras sobre o texto do /proc — cada limiar da tabela
com o cenário dos dois lados."""
from compliance_agent.fluxo import governador as G

PSI_CPU = "some avg10=1.68 avg60=2.79 avg300=8.72 total=240958465129\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n"
PSI_MEM = "some avg10=12.50 avg60=0.00 avg300=0.00 total=339080866\nfull avg10=6.20 avg60=0.00 avg300=0.00 total=1\n"
MEMINFO = "MemTotal: 12000000 kB\nSwapTotal:       4194300 kB\nSwapFree:        1048575 kB\n"
BASE = {"cpu_leve": 2, "cpu_pesado": 1, "navegador": 1, "llm": 3, "materializar": 1, "disco": 1}


def test_ler_psi_pega_o_avg10_de_some_e_full():
    assert G.ler_psi(PSI_CPU) == {"some": 1.68, "full": 0.0}
    assert G.ler_psi(PSI_MEM) == {"some": 12.5, "full": 6.2}


def test_psi_ausente_vale_zero():
    assert G.ler_psi("") == {"some": 0.0, "full": 0.0}
    assert G.ler_psi("some avg10=3.00 avg60=0 avg300=0 total=0") == {"some": 3.0, "full": 0.0}   # kernel sem `full`


def test_swap_percentual_e_sem_swap():
    assert G.ler_swap_pct(MEMINFO) == 75.0
    assert G.ler_swap_pct("SwapTotal: 0 kB\nSwapFree: 0 kB\n") == 0.0


def test_montar_medida_junta_as_fontes():
    m = G.montar_medida(PSI_CPU, PSI_MEM, "", MEMINFO, 42.0)
    assert (m.cpu_some, m.mem_some, m.mem_full, m.io_some, m.swap_pct, m.disco_livre_pct) == (
        1.68, 12.5, 6.2, 0.0, 75.0, 42.0)


def test_folga_libera_o_que_sobra_do_slot():
    d = G.decidir(G.Medida(cpu_some=10, mem_full=0.2), BASE, {"cpu_leve": 1})
    assert d.estado == "folga" and d.acao is None
    assert d.livres == {**BASE, "cpu_leve": 1}


def test_limiar_da_folga_e_estrito():
    assert G.classificar(G.Medida(cpu_some=39.9, mem_full=0.9))[0] == "folga"
    assert G.classificar(G.Medida(cpu_some=40.0))[0] == "neutro"
    assert G.classificar(G.Medida(cpu_some=10, mem_full=1.0))[0] == "neutro"


def test_neutro_nao_reserva_pesado_novo():
    d = G.decidir(G.Medida(cpu_some=50), BASE)
    assert d.estado == "neutro"
    assert d.livres["cpu_pesado"] == d.livres["navegador"] == d.livres["disco"] == 0
    assert d.livres["cpu_leve"] == 2 and d.livres["llm"] == 3


def test_contido_por_cpu_ou_mem_so_deixa_o_que_nao_gasta_cpu():
    for m in (G.Medida(cpu_some=60.1), G.Medida(mem_some=10.1)):
        d = G.decidir(m, BASE)
        assert d.estado == "contido", m
        assert {r for r, n in d.livres.items() if n} == {"llm", "materializar"}
    assert G.classificar(G.Medida(cpu_some=60.0, mem_some=10.0))[0] == "neutro"   # o limite é "maior que"


def test_disco_baixo_corta_pesado_mesmo_com_folga():
    d = G.decidir(G.Medida(disco_livre_pct=8), BASE)
    # 2/12/2026: a vaga `disco` (quem LIBERA espaço) segue aberta; o resto do pesado fecha
    assert d.estado == "folga" and d.livres["cpu_pesado"] == 0 and d.livres["disco"] == 1 and d.livres["cpu_leve"] == 2
    assert any("disco" in m for m in d.motivos)


def test_pressao_com_memoria_sobrando_nao_mata_job():
    """26/11/2026: o governador da VM-2 matou 3 jobs do E6 (5× cada, até a quarentena) com 9 GB DISPONÍVEIS: a pressão
    vinha do brain-index (2,5 GB a cada 10 min, fora do motor) — 8 s depois da morte a pressão seguia. Matar job só
    alivia quando a memória está de fato acabando; com folga, só para de reservar pesado."""
    d = G.decidir(G.Medida(mem_full=9.5, mem_disp_pct=78.0), BASE)
    assert d.acao is None and any("disponível" in x for x in d.motivos)
    assert d.livres.get("cpu_pesado", 0) == 0                     # não reserva pesado sob pressão
    assert G.decidir(G.Medida(mem_full=9.5, mem_disp_pct=12.0), BASE).acao == "matar"
    m = G.montar_medida("", "full avg10=6.00 avg60=0 avg300=0 total=0",  "",
                        "MemTotal: 1000 kB\nMemAvailable: 250 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n", 50.0)
    assert m.mem_disp_pct == 25.0


def test_quem_manda_matar_por_memoria_nao_lanca_nada():
    """26/12/2026, it-campo 01h35: 10 textos e uma perícia lançados com 12% de memória e ordem de matar; o nó congelou."""
    d = G.decidir(G.Medida(mem_full=8.3, mem_some=9.0, mem_disp_pct=12.6), BASE)
    assert d.acao == "matar" and not any(d.livres.values())


def test_memoria_full_acima_de_5_pede_matar():
    assert G.decidir(G.Medida(mem_full=5.1), BASE).acao == "matar"
    assert G.decidir(G.Medida(mem_full=5.0), BASE).acao is None


def test_pressao_sustentada_pede_suspender_na_terceira_leitura():
    m = G.Medida(cpu_some=80)
    assert G.decidir(m, BASE, contido_seguidas=0).acao is None
    assert G.decidir(m, BASE, contido_seguidas=1).acao is None
    assert G.decidir(m, BASE, contido_seguidas=2).acao == "suspender"


def test_ocupado_acima_do_slot_nao_vira_negativo():
    assert G.decidir(G.Medida(), {"cpu_leve": 1}, {"cpu_leve": 3}).livres == {"cpu_leve": 0}


def test_slots_iniciais_da_secao_3_4():
    """A §3.4 segue dando 0 navegador à VM-1; o único navegador lá é o TRANSITÓRIO declarado no yaml (D1, 24/11),
    restrito às rotinas listadas e com prazo (O3.3)."""
    from compliance_agent.fluxo import grafo
    assert G.SLOTS_INICIAIS["vm1"]["materializar"] == 1 and "navegador" not in G.SLOTS_INICIAIS["vm1"]
    g = grafo.carregar()
    assert g.slots_do_no("vm1")["navegador"] == 1
    assert {k: (t.maquina, t.recurso, t.slots) for k, t in g.transitorios.items()} == {
        "navegador_vm1": ("vm1", "navegador", 1)}
    assert {k: v for k, v in g.slots_do_no("vm1").items() if k != "navegador"} == G.SLOTS_INICIAIS["vm1"]
    assert g.slots_do_no("vm2") == G.SLOTS_INICIAIS["vm2"] and g.slots_do_no("itcampo") == G.SLOTS_INICIAIS["itcampo"]
    assert G.SLOTS_INICIAIS["vm2"]["navegador"] == 1 and "gpu" not in G.SLOTS_INICIAIS["vm2"]
    # gpu 1→2 (2/12/2026): o vLLM do Surya junta dois documentos em lote (ocr._trava_gpu com 2 vagas)
    assert G.SLOTS_INICIAIS["itcampo"]["gpu"] == 8 and G.SLOTS_INICIAIS["itcampo"]["navegador"] == 8   # 17/12: gpu 2→4; 18/12: navegador 2→6; 19/12: 6→8 (dono: todo poder na captura)


def test_medir_le_a_maquina_sem_quebrar(tmp_path):
    (tmp_path / "pressure").mkdir()
    (tmp_path / "pressure" / "cpu").write_text(PSI_CPU)
    (tmp_path / "meminfo").write_text(MEMINFO)
    m = G.medir(proc=str(tmp_path), disco=str(tmp_path))
    assert m.cpu_some == 1.68 and m.mem_some == 0.0 and m.swap_pct == 75.0 and 0 < m.disco_livre_pct <= 100


def test_swap_ocupado_sem_pressao_nao_contem():
    """Religação O9.0 (25/11/2026): swap 96% de páginas velhas com 8,7 GB de RAM livre e PSI 0 segurou a fila >1 h.
    Swap ocupado não é pressão; a pressão de memória real é o PSI (mem some/full), que já decide."""
    d = G.decidir(G.Medida(swap_pct=96), BASE)
    assert d.estado == "folga" and d.livres["cpu_leve"] == 2
    assert G.decidir(G.Medida(swap_pct=96, mem_some=10.1), BASE).estado == "contido"


def test_so_mata_job_que_pesa():
    """25/11: com a pressão vinda de fora dos jobs, o SIGKILL caía em jobs de 15 MB, um atrás do outro (12 em 3 min),
    sem aliviar nada. Abaixo do piso, matar não alivia: o governador não mata."""
    assert G.vale_matar(G.MATAR_MIN_KB) and not G.vale_matar(G.MATAR_MIN_KB - 1) and not G.vale_matar(0)



def test_cpu_mede_a_pressao_dos_jobs_do_motor_nao_a_do_sistema(tmp_path):
    """26/11/2026: VM-2 contida com 0 job do motor rodando — sistema «cpu some 79,5» (o brain-index, fora do motor,
    freado pela cota, conta como pressão) contra 0,5 % na fatia dos jobs. A proteção do painel/PG é por peso de cgroup
    (§3.4); o governador pergunta se O TRABALHO DO MOTOR está sofrendo. Sem a fatia legível, vale o sistema (antigo)."""
    proc = tmp_path / "proc"
    (proc / "pressure").mkdir(parents=True)
    (proc / "pressure" / "cpu").write_text("some avg10=79.50 avg60=0 avg300=0 total=0\n")
    for n in ("memory", "io"):
        (proc / "pressure" / n).write_text("some avg10=0.00 avg60=0 avg300=0 total=0\nfull avg10=0.00 avg60=0 avg300=0 total=0\n")
    (proc / "meminfo").write_text("MemTotal: 100 kB\nMemAvailable: 80 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
    cg = tmp_path / "jfn.slice"
    cg.mkdir()
    (cg / "cpu.pressure").write_text("some avg10=0.53 avg60=0 avg300=0 total=0\nfull avg10=0.00 avg60=0 avg300=0 total=0\n")
    m = G.medir(str(proc), str(tmp_path), cgroup=str(cg))
    assert m.cpu_some == 0.53 and m.cpu_some_sistema == 79.5
    assert G.decidir(m, BASE).estado == "folga"
    m2 = G.medir(str(proc), str(tmp_path), cgroup=str(tmp_path / "nao_existe"))
    assert m2.cpu_some == 79.5                                    # sem a fatia: a regra antiga


def test_disco_baixo_mantem_a_vaga_de_quem_libera_disco():
    """2/12/2026: com o disco da VM-1 < 10% o governador zerava TODO pesado — inclusive `disco` (zelador, E7 arquivar,
    compactação), que é justamente quem libera espaço: a máquina ficava presa no disco cheio. `disco` só fecha com a
    máquina contida por CPU/memória."""
    base = {"cpu_pesado": 1, "disco": 1, "cpu_leve": 2}
    d = G.decidir(G.Medida(cpu_some=10, disco_livre_pct=8), base)
    assert d.livres["disco"] == 1 and d.livres["cpu_pesado"] == 0
    d = G.decidir(G.Medida(cpu_some=45, disco_livre_pct=8), base)            # neutro: disco segue aberto
    assert d.livres["disco"] == 1 and d.livres["cpu_pesado"] == 0
    d = G.decidir(G.Medida(cpu_some=70, disco_livre_pct=8), base)            # contido: fecha
    assert d.livres["disco"] == 0


def test_memoria_livre_baixa_segura_o_pesado_antes_do_navegador():
    """16/12/2026 (medido no it-campo): 8 confirmar_ocr com 0,9–1,8 GB cada (~11 GB) deixavam 3 GB livres no WSL e
    0,2 GB no Windows com o PSI ainda em folga — o governador seguia lançando pesado. Abaixo de 15% livre não entra
    cpu_pesado/gpu novo (o navegador do SEI segue); abaixo de 8%, nenhum pesado. Disponível 0 = não mediu."""
    base = {"cpu_leve": 2, "cpu_pesado": 2, "navegador": 2, "gpu": 1, "llm": 1}
    d = G.decidir(G.Medida(cpu_some=5, mem_disp_pct=12.5), base)
    assert d.estado == "folga" and d.livres["cpu_pesado"] == 0 and d.livres["gpu"] == 0
    assert d.livres["navegador"] == 2 and d.livres["cpu_leve"] == 2 and any("15%" in x for x in d.motivos)
    d = G.decidir(G.Medida(cpu_some=5, mem_disp_pct=6.0), base)
    assert d.livres["navegador"] == 0 and d.livres["cpu_pesado"] == 0 and d.livres["cpu_leve"] == 2
    assert G.decidir(G.Medida(cpu_some=5, mem_disp_pct=40.0), base).livres["cpu_pesado"] == 2
    assert G.decidir(G.Medida(cpu_some=5, mem_disp_pct=0.0), base).livres["cpu_pesado"] == 2   # não mediu: regra antiga


def test_adaptar_cresce_so_em_folga_sustentada_com_recurso_cheio():
    base = {"cpu_leve": 4, "gpu": 2, "navegador": 3}
    cheio = {"cpu_leve": 4, "gpu": 2, "navegador": 3}
    assert G.adaptar({}, base, cheio, "folga", G.FOLGA_PARA_CRESCER, True) == {"cpu_leve": 1}   # gpu e navegador nunca
    assert G.adaptar({}, base, cheio, "folga", G.FOLGA_PARA_CRESCER - 1, True) == {}            # folga recente: espera
    assert G.adaptar({}, base, cheio, "folga", G.FOLGA_PARA_CRESCER, False) == {}               # relógio: 1 passo/min
    assert G.adaptar({}, base, {"cpu_leve": 3}, "folga", 9, True) == {}                         # vaga sobrando: sem demanda
    assert G.adaptar({"cpu_leve": 1}, base, {"cpu_leve": 5}, "folga", 9, True) == {"cpu_leve": 2}


def test_adaptar_tem_teto_e_devolve_sob_pressao():
    base = {"cpu_leve": 4}
    teto = {"cpu_leve": 4 * (G.TETO_ADAPTA - 1)}
    assert G.adaptar(teto, base, {"cpu_leve": 8}, "folga", 9, True) == teto                     # nunca passa de 2×
    assert G.adaptar({"cpu_leve": 3}, base, {"cpu_leve": 7}, "neutro", 0, True) == {"cpu_leve": 2}
    assert G.adaptar({"cpu_leve": 3}, base, {"cpu_leve": 7}, "contido", 0, True) == {}


def test_disco_real_no_wsl_conta_o_c_e_a_folga_do_vhdx(tmp_path, monkeypatch):
    from types import SimpleNamespace as N

    from compliance_agent.fluxo import governador as G
    gb, v = 1 << 30, tmp_path / "ext4.vhdx"
    discos = {"/": N(total=1000 * gb, used=580 * gb, free=420 * gb), "/mnt/c": N(free=0)}
    monkeypatch.setattr(G.shutil, "disk_usage", lambda p: discos[p])
    assert G.disco_real(vhdx=str(v)) == (420 * gb, 1000 * gb)          # fora do WSL: o próprio disco
    with v.open("wb") as f:
        f.truncate(586 * gb)
    assert G.disco_real(vhdx=str(v)) == (0, 1000 * gb)                 # o caso de 21/12: 0 no C:, e a folga interna não salva
    discos["/mnt/c"] = N(free=900 * gb)
    assert G.disco_real(vhdx=str(v))[0] == 420 * gb                    # C: folgado: manda o ext4


def test_navegador_no_proprio_teto_nao_fecha_o_no_com_memoria_sobrando(tmp_path):
    """23/12/2026: um Chrome do SEI preso no MemoryMax dele fazia «mem full 8» na máquina com 47% livre, e a placa e o
    pesado do it-campo ficavam fechados. Com memória acabando, segue valendo a pressão da máquina."""
    proc, cg = tmp_path / "proc", tmp_path / "jfn.slice"
    (proc / "pressure").mkdir(parents=True)
    cg.mkdir()
    psi = "some avg10={0} avg60=0 avg300=0 total=0\nfull avg10={0} avg60=0 avg300=0 total=0\n"
    for n in ("cpu", "io"):
        (proc / "pressure" / n).write_text(psi.format("0.00"))
    (proc / "pressure" / "memory").write_text(psi.format("8.64"))
    (cg / "cpu.pressure").write_text(psi.format("1.00"))
    (cg / "memory.pressure").write_text(psi.format("0.20"))
    def medida(livre):
        (proc / "meminfo").write_text(f"MemTotal: 100 kB\nMemAvailable: {livre} kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        return G.medir(str(proc), str(tmp_path), cgroup=str(cg))
    assert medida(47).mem_full == 0.2 and G.classificar(medida(47))[0] == "folga"
    assert medida(12).mem_full == 8.64
    (cg / "memory.pressure").write_text(psi.format("7.00"))                    # os jobs sofrem: não é de fora
    assert medida(47).mem_full == 7.0


def test_job_no_proprio_teto_nao_fecha_o_ocr_com_memoria_sobrando(tmp_path):
    """25/12/2026: a pressão vinha de jobs no próprio MemoryMax; com a máquina apertada de verdade, todos sentem."""
    def psi(v):
        return f"some avg10={v} avg60=0 avg300=0 total=0\nfull avg10={v} avg60=0 avg300=0 total=0\n"
    (tmp_path / "proc/pressure").mkdir(parents=True)
    for r, v in (("cpu", 0), ("memory", 19.9), ("io", 0)):
        (tmp_path / "proc/pressure" / r).write_text(psi(v))
    (tmp_path / "proc/meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 310 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
    cg = tmp_path / "jfn.slice"

    def job(n, usa, teto, v):
        d = cg / "jfn-coletor.slice" / f"jfn-job-{n}.scope"
        d.mkdir(parents=True, exist_ok=True)
        (d / "memory.current").write_text(str(usa))
        (d / "memory.max").write_text(str(teto))
        (d / "memory.pressure").write_text(psi(v))
    job(1, 999, 1000, 60)
    (cg / "cpu.pressure").write_text(psi(0))
    (cg / "memory.pressure").write_text(psi(19.9))
    base = {"cpu_pesado": 8}

    def livres():
        m = G.medir(str(tmp_path / "proc"), str(tmp_path), cgroup=str(cg))
        return G.decidir(m, base).livres["cpu_pesado"]
    assert livres() == 0                                      # sem 3 jobs para comparar, vale a regra antiga
    for n in (2, 3, 4):
        job(n, 100, 1000, 0)
    assert livres() == 8
    for n in (2, 3, 4):
        job(n, 100, "max", 15)
    assert livres() == 0                                      # todos sentem: é a máquina


def test_porta_das_rotinas_em_shell_olha_pressao_e_nao_carga():
    """25/12/2026: `sweep_dados` adiou 13 vezes por carga ≥ 4 com a vaga já dada pelo governador."""
    assert G.porta(G.Medida(cpu_some=20, io_some=80, mem_disp_pct=50, cpu_some_sistema=99))[0] == 0
    rc, motivo = G.porta(G.Medida(cpu_some=79, mem_disp_pct=50))
    assert rc == 75 and "cpu some 79.0" in motivo
    assert G.porta(G.Medida(cpu_some=5, mem_disp_pct=9))[0] == 75            # memória acabando


def test_rotina_que_so_comanda_outra_maquina_nao_disputa_a_vaga_pesada():
    from compliance_agent.fluxo import grafo
    from compliance_agent.fluxo.supervisor import LIMITES
    assert grafo.carregar().contrato_da_rotina("padroes")["recursos"] == ["remoto"]
    assert set().union(*G.SLOTS_INICIAIS.values()) <= set(LIMITES)                          # toda vaga tem teto de memória
    livres = G.decidir(G.Medida(cpu_some=50.0), G.SLOTS_INICIAIS["vm1"]).livres             # máquina sem folga
    assert livres["remoto"] == 1 and livres["cpu_pesado"] == 0


def test_disco_critico_so_deixa_quem_libera_disco():
    """27/12/2026: VM-2 a 1,3% livre com `texto` (cpu_leve) trazendo pastas; a 8% o leve ainda entra."""
    d = G.decidir(G.Medida(cpu_some=10, disco_livre_pct=4), BASE)
    assert d.livres["cpu_leve"] == 0 and d.livres["disco"] == 1 and d.livres["llm"] == 3
    assert G.decidir(G.Medida(cpu_some=10, disco_livre_pct=8), BASE).livres["cpu_leve"] == 2
