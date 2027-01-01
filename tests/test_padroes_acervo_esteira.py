# -*- coding: utf-8 -*-
"""24/12/2026: os padrões não viam processo capturado pela esteira nova (o texto do E4/E5 não vai a data/sei_arquivo)."""
from __future__ import annotations

import errno
import json
import os
import re
import time
from pathlib import Path

from compliance_agent.padroes import _aditivos_comum as AD
from compliance_agent.padroes import _carona_comum as CA
from compliance_agent.padroes import _pagamento_comum as PG
from compliance_agent.sei import acervo_texto
from tools import padroes_acervo_esteira as E

TAG, SHA = "080001_000001_2026", "ab" * 8
RAIZ = Path(__file__).resolve().parents[1]


def _mundo(tmp_path):
    texto, cache, arq = (tmp_path / x for x in ("sei_texto", "sei_cache", "sei_arquivo"))
    (texto / TAG).mkdir(parents=True)
    (cache / f"integra_{TAG}").mkdir(parents=True)
    (arq / "080001_000009_2024").mkdir(parents=True)          # este a VM-1 arquivou
    (texto / "080001_000009_2024").mkdir()

    def lat(num, etapa, **k):
        (texto / TAG / f"sei_{num}.{SHA}.{etapa}.json").write_text(json.dumps(k, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    lat(1000001, "e4", chars=30, invalido="", paginas=[{"texto": "Termo Aditivo"}, {"texto": "reserva técnica de 5%"}])
    lat(1000002, "e4", chars=0, invalido="", paginas=[{"texto": ""}])
    lat(1000002, "e5", chars=20, texto_composto="NOTA FISCAL valor R$ 1.234,56")
    lat(1000003, "e4", chars=9, invalido="tela de WAF", paginas=[{"texto": "bloqueado"}])
    lat(1000004, "e4", chars=9, invalido="", paginas=[{"texto": "alheio"}])
    docs = [{"i": 0, "arquivo": "000.pdf", "titulo": "Termo Aditivo 1 (1000001)", "contexto": ""},
            {"i": 1, "arquivo": "001.pdf", "titulo": "Nota Fiscal 77 (1000002)"}, {"i": 2, "titulo": "Despacho (1000003)"},
            {"i": 3, "titulo": "Anexo (1000004)", "contexto": "Processo SEI-120001/000777/2020"}, {"i": 4, "titulo": "Sem texto (1000005)"}]
    (cache / f"integra_{TAG}" / "manifest.json").write_text(json.dumps({"docs": docs}), encoding="utf-8")
    return ["--texto", str(texto), "--cache", str(cache), "--arquivo", str(arq), "--lista", str(tmp_path / "lista")], texto, arq


def test_as_tres_familias_leem_o_processo_da_esteira(tmp_path, monkeypatch, capsys):
    args, texto, arq = _mundo(tmp_path)
    for m, nome in ((AD, "ARQUIVO"), (CA, "ARQUIVO"), (PG, "ACERVO"), (acervo_texto, "RAIZ")):
        monkeypatch.setattr(m, nome, arq)
    for m in (AD, CA, PG):
        monkeypatch.setattr(m, "CACHE", tmp_path / "nada")
    assert TAG not in AD.processos()
    assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["processos"] == 1
    assert (tmp_path / "lista").read_text().split() == [TAG]                      # só o que não é da VM-1
    # aditivos
    docs, _ = AD.documentos(TAG)
    assert TAG in AD.processos() and [d["titulo"][:4] for d in docs] == ["Term", "Nota"]
    assert AD.ler(docs[0]) == "Termo Aditivo\freserva técnica de 5%" and AD.eh_termo_aditivo(docs[0])
    # carona
    CA.refs.cache_clear()
    assert [d.texto for d in CA.docs(TAG)][1].startswith("NOTA FISCAL")
    # pagamento, inclusive a busca por grep e pelo nome do arquivo
    p = arq / TAG
    man = PG.manifesto(p)
    assert PG.ler(p, man, PG.docs(man)[1]) == "NOTA FISCAL valor R$ 1.234,56"
    achou = PG.grep_candidatos("nota fiscal", so=[TAG], nomes=["nota"])
    assert achou == {TAG: [Path(man["docs"][1]["texto"]).name]}
    # número só de OCR ainda não conferido não sustenta achado forte
    (a,) = AD.travar_ocr_ia([{"processo": "SEI-080001/000001/2026", "grau": "forte", "prova": "R$ 1.234,56"}])
    assert a["grau"] == "fraco" and a["ocr_ia_a_conferir"]
    # ligação física: nenhum byte de texto copiado; a 2ª rodada é igual e o texto novo entra
    lig = p / man["docs"][0]["texto"]
    assert lig.samefile(texto / TAG / f"sei_1000001.{SHA}.e4.json")
    novo = texto / TAG / f"sei_1000005.{SHA}.e4.json"
    novo.write_text('{"chars": 4, "invalido": "", "paginas": [{"texto": "novo"}]}', encoding="utf-8")
    assert E.main(args) == 0 and len(PG.docs(PG.manifesto(p))) == 3


def test_manifesto_que_ficou_em_outra_maquina(tmp_path, capsys):
    """27/12/2026: 1.894 processos (R$ 1,3 bi pagos) tinham o texto aqui e o manifesto só na VM-2: nenhum detector os via."""
    args, _, arq = _mundo(tmp_path)
    aqui, vm2 = tmp_path / "sei_cache", tmp_path / "manifestos" / "vm2"
    vm2.mkdir(parents=True)
    (aqui / f"integra_{TAG}").rename(vm2 / f"integra_{TAG}")
    assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["sem_manifesto"] == 1
    args.insert(args.index(str(aqui)) + 1, str(vm2))
    assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["processos"] == 1
    # captura velha e curta neste nó não esconde a completa da outra máquina
    curto = aqui / f"integra_{TAG}"
    curto.mkdir()
    (curto / "manifest.json").write_text('{"docs": [{"i": 0, "titulo": "Termo Aditivo 1 (1000001)"}]}', encoding="utf-8")
    assert E.main(args) == 0 and json.loads((arq / TAG / "manifest.json").read_text())["total_arvore"] == 5


def test_replica_nao_apaga_o_que_e_da_esteira_e_o_remoto_monta_antes_de_varrer():
    sync, rem = ((RAIZ / "deploy/itcampo/replica" / x).read_text(encoding="utf-8") for x in ("replica_sync.sh", "padroes_remoto.sh"))
    assert "--exclude-from" in sync and ".da_esteira" in sync
    assert rem.index("jfn-replica/manifestos/$no") < rem.index("-m tools.padroes_acervo_esteira")
    assert rem.index("tools.padroes_acervo_esteira") < rem.index("tools.padroes_varrer --paralelo")
    # sincronizar + varrer cabem no prazo do job
    chamada = (RAIZ / "tools/padroes_no_itcampo.sh").read_text(encoding="utf-8")
    prazo = int(re.search(r"\n  padroes:.*?timeout_s: (\d+)", (RAIZ / "config/fluxo.yaml").read_text(encoding="utf-8"), re.S)[1])
    assert sum(int(x) for x in re.findall(r"timeout -k 60 (\d+)", chamada)) < prazo


def test_textos_em_outro_disco_viram_atalho_e_a_busca_os_acha(tmp_path, monkeypatch, capsys):
    """31/12/2026: na VM-2 os textos foram para um volume próprio; vínculo físico não atravessa disco, e `grep -r` não segue atalho."""
    args, texto, arq = _mundo(tmp_path)
    monkeypatch.setattr(PG, "ACERVO", arq)

    def outro_disco(*_a, **_k):
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    monkeypatch.setattr(E.os, "link", outro_disco)
    assert E.main(args) == 0 and E.main(args) == 0
    man = PG.manifesto(arq / TAG)
    lig = arq / TAG / man["docs"][1]["texto"]
    assert lig.is_symlink() and PG.ler(arq / TAG, man, PG.docs(man)[1]) == "NOTA FISCAL valor R$ 1.234,56"
    assert PG.grep_candidatos("nota fiscal", so=[TAG]) == {TAG: [lig.name]}


def test_texto_lido_em_outra_maquina_entra(tmp_path, capsys):
    """31/12/2026: a planilha 74770162 (080002/002234/2024) fora lida só na VM-2, e a regra de cotações espelhadas não a via."""
    args, texto, arq = _mundo(tmp_path)
    fora = tmp_path / "texto_de_fora"
    (fora / TAG).mkdir(parents=True)
    (fora / TAG / f"sei_1000005.{SHA}.e4.json").write_text('{"chars": 4, "invalido": "", "paginas": [{"texto": "novo"}]}', encoding="utf-8")
    (fora / "080001_000777_2026").mkdir()                                   # sem manifesto em lugar nenhum: contado, não inventado
    args[1:2] = [str(texto), str(fora)]
    assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["sem_manifesto"] == 1
    assert [d["i"] for d in json.loads((arq / TAG / "manifest.json").read_text())["docs"]] == [0, 1, 4]
    rem = (RAIZ / "deploy/itcampo/replica/padroes_remoto.sh").read_text(encoding="utf-8")
    assert rem.index("-m tools.textos_de_fora") < rem.index("-m tools.padroes_acervo_esteira") and rem.count("jfn-replica/texto_de_fora") == 2


def test_so_vem_de_fora_o_documento_que_falta_e_nao_a_outra_captura():
    from tools.textos_de_fora import faltam
    aqui = ["9000 080002_002234_2024/sei_1.aaaa.e4.json\n", "525 080002_002234_2024/sei_2.aaaa.e4.json\n", "525 080002_002234_2024/sei_4.aaaa.e4.json\n"]
    la = ["9100 080002_002234_2024/sei_1.bbbb.e4.json\n",        # o mesmo documento, de outra captura: fica o daqui
          "80000 080002_002234_2024/sei_2.bbbb.e4.json\n",       # aqui é só a casca
          "70000 080002_002234_2024/sei_74770162.cccc.e5.json\n", "530 080002_002234_2024/sei_4.bbbb.e4.json\n", "10 lixo\n"]
    assert faltam(aqui, la) == ["080002_002234_2024/sei_2.bbbb.e4.json", "080002_002234_2024/sei_74770162.cccc.e5.json"]


def test_origem_do_arquivo_chega_ao_manifesto_dos_padroes(tmp_path, capsys):
    """31/12/2026: o E4 grava quem fez o arquivo (em código); o documento lido por OCR usa o E4 ao lado."""
    args, texto, arq = _mundo(tmp_path)
    o = [["a [1].pdf", "autor", "ab12", 2, "D:2026"]]
    for num in (1000001, 1000002):
        p = texto / TAG / f"sei_{num}.{SHA}.e4.json"
        p.write_text(json.dumps(json.loads(p.read_text(encoding="utf-8")) | {"origem": o}, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    assert E.main(args) == 0
    docs = json.loads((arq / TAG / "manifest.json").read_text(encoding="utf-8"))["docs"]
    assert [d.get("origem") for d in docs] == [o, o]


def test_so_remonta_o_processo_que_mudou(tmp_path, monkeypatch, capsys):
    """31/12/2026: a preparação relia os 25.516 processos a cada rodada."""
    args, texto, arq = _mundo(tmp_path)

    def rodar():
        assert E.main(args) == 0
        r = json.loads(capsys.readouterr().out)
        return r["iguais"], r["processos"]
    assert rodar() == (0, 1) and rodar() == (0, 1), "montado há pouco: refaz, pode ter chegado texto no meio"
    monkeypatch.setattr(E, "FOLGA_S", -0.001)
    monkeypatch.setattr(E, "__file__", str(tmp_path / "nada"))
    assert rodar() == (1, 0)
    time.sleep(0.05)
    novo = texto / TAG / f"sei_1000005.{SHA}.e4.json"
    novo.write_text(json.dumps({"chars": 5, "invalido": "", "paginas": [{"texto": "chegou"}]}, sort_keys=True), encoding="utf-8")
    os.utime(texto / TAG, (1, 1))                     # o rsync põe a data de origem, antiga
    assert rodar() == (0, 1) and "1000005" in (arq / TAG / "manifest.json").read_text()
    (arq / TAG / "manifest.json").unlink()
    assert rodar() == (0, 1), "sem manifesto na réplica, monta"


def test_pasta_vazia_ou_pela_metade_da_vm1_nao_esconde_o_processo_lido(tmp_path, capsys):
    """1º/01/2027: 1.662 processos lidos pela esteira ficavam atrás de pasta vazia ou incompleta da VM-1."""
    args, _, arq = _mundo(tmp_path)
    (arq / TAG).mkdir()

    def vm1(n):
        (arq / TAG / "manifest.json").write_text(json.dumps({"captura_vazia": not n, "docs": [{"titulo": f"d{i}", "texto": f"texto/{i}"} for i in range(n)]}))
    vm1(9)                                                                     # a VM-1 tem mais: fica a dela
    assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["trocados_da_vm1"] == 0
    assert len(json.loads((arq / TAG / "manifest.json").read_text())["docs"]) == 9
    for n in (0, 1):
        vm1(n)
        (tmp_path / "lista").write_text("")
        assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["trocados_da_vm1"] == 1
        man = json.loads((arq / TAG / "manifest.json").read_text())
        assert man["origem"] == "esteira" and len(man["docs"]) == 2 and (tmp_path / "lista").read_text().split() == [TAG]
    assert E.main(args) == 0 and json.loads(capsys.readouterr().out)["trocados_da_vm1"] == 0      # e continua sendo da esteira


def test_o_que_so_a_vm1_tem_continua_no_processo_montado(tmp_path):
    """1º/01/2027: a esteira tinha mais documentos, e trocar o manifesto inteiro escondia a NF 604 do 080002/000309/2025."""
    import json

    from tools import padroes_acervo_esteira as E
    pasta = tmp_path / TAG
    (pasta / "texto").mkdir(parents=True)
    for n in ("4.txt", "5.txt"):
        (pasta / "texto" / n).write_text("x")
    docs = [{"i": "4", "titulo": "Nota Fiscal - NF 604 (90541490)", "texto": "texto/4.txt"},
            {"i": "5", "titulo": "Despacho (111111)", "texto": "texto/5.txt"},
            {"i": "6", "titulo": "Sem arquivo (222222)", "texto": "texto/6.txt"}]
    (pasta / "manifest.json").write_text(json.dumps({"docs": docs}))
    da_esteira = [{"i": 0, "titulo": "Despacho (111111)"}]
    r = E.so_da_vm1(pasta, da_esteira)
    assert [(d["i"], d["titulo"]) for d in r] == [(200004, "Nota Fiscal - NF 604 (90541490)")]
    (pasta / "manifest.json").write_text(json.dumps({"origem": "esteira", "docs": da_esteira + r}))      # montagem seguinte
    assert E.so_da_vm1(pasta, da_esteira) == r
    assert E.so_da_vm1(tmp_path / "nada", da_esteira) == []
