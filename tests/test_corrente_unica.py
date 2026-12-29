"""29/12/2026: duas correntes do mesmo tipo na mesma máquina dobraram os leitores e encheram a memória do it-campo."""
from compliance_agent.fluxo import corrente


def test_segunda_corrente_do_mesmo_tipo_e_recusada_e_a_trava_sai_com_a_primeira(tmp_path):
    a = corrente.unica("ocr", "itcampo", tmp_path)
    assert a is not None
    assert corrente.unica("ocr", "itcampo", tmp_path) is None
    outra = corrente.unica("confirmar_ocr", "itcampo", tmp_path)      # outro tipo segue livre
    assert outra is not None
    a.close()
    assert corrente.unica("ocr", "itcampo", tmp_path) is not None


def test_main_recusado_nao_abre_leitor(monkeypatch, capsys):
    monkeypatch.setattr(corrente, "unica", lambda *_: None)
    monkeypatch.setattr(corrente, "correr", lambda *_: (_ for _ in ()).throw(AssertionError("abriu leitor")))
    assert corrente.main(["--tipo", "ocr", "--no", "itcampo"]) == 0
    assert "recusada" in capsys.readouterr().out
