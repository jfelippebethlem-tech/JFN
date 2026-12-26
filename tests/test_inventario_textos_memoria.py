"""26/12/2026: a fila de sigilo relia os textos de 16,6 mil pastas todo dia (4 → 15 min em uma semana) e passou do teto de 900 s;
cada nova tentativa recomeçava do zero. Agora só confere a pasta que mudou."""
import json
import os

from compliance_agent.sei import manifesto_norm
from tools import sei_inventario_captura as I


def _pasta(raiz, nome):
    p = raiz / nome
    (p / "texto").mkdir(parents=True)
    (p / "texto" / "a.txt").write_text("conteúdo do documento " * 20, encoding="utf-8")
    (p / "manifest.json").write_text("{}", encoding="utf-8")
    return p


def test_so_reconfere_a_pasta_que_mudou(tmp_path, monkeypatch):
    acervo = tmp_path / "acervo"
    a, b = _pasta(acervo, "080002_000001_2024"), _pasta(acervo, "080002_000002_2024")
    vistas, veredito = [], {a.name: 1, b.name: 0}
    monkeypatch.setattr(I, "ACERVO", acervo)
    monkeypatch.setattr(I, "MEMORIA_TEXTOS", tmp_path / "mem.json")
    monkeypatch.setattr(manifesto_norm, "conferir_documentos", lambda p: vistas.append(p.name) or {"com_texto": veredito[p.name]})
    assert I.textos_locais() == {"0800020000012024"}
    assert sorted(vistas) == [a.name, b.name]
    vistas.clear()
    assert I.textos_locais() == {"0800020000012024"} and vistas == []          # nada mudou: nada é relido
    veredito[b.name] = 1                                                        # chegou texto: a captura regrava o manifesto
    m = b / "manifest.json"
    os.utime(m, ns=(m.stat().st_atime_ns, m.stat().st_mtime_ns + 10**9))
    assert I.textos_locais() == {"0800020000012024", "0800020000022024"} and vistas == [b.name]


def test_memoria_estragada_nao_derruba_nem_inventa(tmp_path, monkeypatch):
    acervo = tmp_path / "acervo"
    _pasta(acervo, "080002_000001_2024")
    mem = tmp_path / "mem.json"
    mem.write_text("{quebrado", encoding="utf-8")
    monkeypatch.setattr(I, "ACERVO", acervo)
    monkeypatch.setattr(I, "MEMORIA_TEXTOS", mem)
    monkeypatch.setattr(manifesto_norm, "conferir_documentos", lambda p: {"com_texto": 0})
    assert I.textos_locais() == set()
    assert list(json.loads(mem.read_text(encoding="utf-8")).values())[0][1] is False
