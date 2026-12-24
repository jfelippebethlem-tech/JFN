"""Atualização automática dos leitores de OCR (24/12/2026): só troca o que não piora, e volta se o serviço não responder."""
import re
from datetime import datetime, timezone

import pytest

from tools import atualizar_ocr as A

GAB = [{"img": "1", "tipo": "valor", "certo": "1.234,56"}, {"img": "2", "tipo": "data", "certo": "13/02/2024"},
       {"img": "3", "tipo": "cnpj", "certo": "11.222.333/0001-81"}]


def test_nota_separa_acerto_silencio_e_invencao():
    n = A.nota({"1": "R$ 1.234.56", "2": "13/12/2024", "3": "ilegível"}, GAB)      # vírgula lida como ponto é acerto
    assert n == {"certo": 1, "inventou": 1, "n": 3}


@pytest.mark.parametrize("certo,inventou,n,passa", [(9, 1, 10, True), (10, 0, 10, True), (8, 1, 10, False), (10, 2, 10, False), (9, 1, 9, False)])
def test_so_aprova_quem_nao_piora_em_nada(certo, inventou, n, passa):
    assert A.aprova({"certo": 9, "inventou": 1, "n": 10}, {"certo": certo, "inventou": inventou, "n": n}) is passa


def test_prova_vazia_nunca_aprova():
    assert A.aprova({"certo": 0, "inventou": 0, "n": 0}, {"certo": 0, "inventou": 0, "n": 0}) is False


def test_modelo_novo_da_mesma_linha_depois_de_uma_semana():
    achados = [{"id": f"P/{n}", "createdAt": f"{d}T00:00:00.000Z"} for n, d in (
        ("PaddleOCR-VL-1.5", "2026-01-28"), ("PaddleOCR-VL-1.6", "2026-05-27"), ("PaddleOCR-VL-1.8", "2026-08-31"),
        ("PaddleOCR-VL-1.8-GGUF", "2026-09-07"), ("PaddleOCR-VL-2.0", "2026-12-22"))]
    rx, agora = A.LINHA["paddleocr-vl"][2], datetime(2026, 12, 24, tzinfo=timezone.utc)
    assert A.candidatos(achados, "PaddleOCR-VL-1.6", rx, agora) == ["P/PaddleOCR-VL-1.8"]
    assert A.candidatos(achados, "PaddleOCR-VL-1.8", rx, agora) == []
    with pytest.raises(ValueError):                      # o que está em uso sumiu da lista: não adivinha
        A.candidatos(achados, "PaddleOCR-VL-9", rx, agora)


def _venvs(tmp_path):
    velho, novo = tmp_path / "amb", tmp_path / "amb.prova"
    for p, t in ((velho, "velho"), (novo, "novo")):
        p.mkdir()
        (p / "v").write_text(t)
    return velho, novo


def test_troca_guarda_a_volta_e_desfaz_se_o_servico_nao_responde(tmp_path):
    velho, novo = _venvs(tmp_path)
    assert A.trocar(velho, novo, lambda: True) is True
    assert (velho / "v").read_text() == "novo" and (tmp_path / "amb.volta" / "v").read_text() == "velho"
    b = tmp_path / "b"
    b.mkdir()
    velho, novo = _venvs(b)
    chamadas = []
    assert A.trocar(velho, novo, lambda: bool(chamadas.append(1))) is False
    assert (velho / "v").read_text() == "velho" and len(chamadas) == 2 and not (b / "amb.volta").exists()


def test_so_descarta_copia_da_propria_rotina(tmp_path):
    p = tmp_path / "ocr-ppocrv6"
    p.mkdir()
    A._descartar(p)
    assert p.is_dir()


def _leitor(tmp_path):
    v, _ = _venvs(tmp_path)
    A._descartar(tmp_path / "amb.prova")
    return A.Leitor("ppocrv6", v, ("paddleocr",), "s", "u")


@pytest.mark.parametrize("depois,notas,fim", [
    ({"paddleocr": "3.7"}, None, "em_dia"),
    ({"paddleocr": "3.8", "torch": "3"}, None, "recusada"),
    ({"paddleocr": "3.8"}, (9, 8), "recusada"),
    ({"paddleocr": "3.8"}, (9, 9), "trocada")])
def test_pacote_novo_so_entra_pela_prova(tmp_path, monkeypatch, depois, notas, fim):
    le, cmds = _leitor(tmp_path), []

    def rodar(cmd, timeout=0, **env):
        cmds.append([str(c) for c in cmd])
        if cmd[0] == "cp":
            (tmp_path / "amb.prova").mkdir()
            (tmp_path / "amb.prova" / "v").write_text("novo")
        return ""
    monkeypatch.setattr(A, "_rodar", rodar)
    monkeypatch.setattr(A, "_versoes", lambda v: depois if v.name.endswith(".prova") else {"paddleocr": "3.7"})
    monkeypatch.setattr(A, "provar", lambda v, m: {"certo": notas[v.name.endswith(".prova")], "inventou": 0, "n": 10})
    monkeypatch.setattr(A, "no_ar", lambda u: True)
    r = A.atualizar_pacotes((le,), simular=False)
    assert r["resultado"] == fim and not (tmp_path / "amb.prova").exists()
    assert (le.venv / "v").read_text() == ("novo" if fim == "trocada" else "velho")
    assert any("--exclude-newer" in c and "paddleocr>=3.7" in c for c in cmds)


def test_um_leitor_com_erro_nao_impede_os_outros(monkeypatch, capsys):
    monkeypatch.setattr(A, "atualizar_pacotes", lambda ls, s: (_ for _ in ()).throw(RuntimeError("sem rede")))
    monkeypatch.setattr(A, "atualizar_modelo", lambda le, s: {"resultado": "em_dia"})
    monkeypatch.setattr(A, "outros_modelos", list)
    assert A.main(["--simular"]) == 1
    fim = capsys.readouterr().out.strip().splitlines()[-1]
    assert re.match(r'atualizar_ocr: \{"simular": true, "erros": \["ppocrv6", "paddleocr-vl\+glm-ocr"\]', fim)
