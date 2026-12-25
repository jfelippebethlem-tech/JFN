"""27/11/2026 — folha do TJRJ (Anexo VIII). Três defeitos medidos: (1) o GED passou a entregar o HTML direto e o
coletor só aceitava ZIP → 06 e 08/2026 viravam «sem publicação»; (2) a deduplicação não tinha o mês → quem já
aparecera nunca era gravado nos meses seguintes; (3) títulos e legendas da planilha entravam como servidores."""
import io
import sqlite3
import zipfile

from compliance_agent.collectors import folha_tjrj as T

HTML = ("<html><table>"
        "<tr><td>TRIBUNAL DE JUSTIÇA DO ESTADO DO RIO DE JANEIRO</td><td></td><td></td><td></td></tr>"
        "<tr><td>MAGISTRADOS</td><td></td><td></td><td></td></tr>"
        "<tr><td>Nome</td><td>Lotação</td><td>Cargo</td><td>Total</td></tr>"
        "<tr><td>FULANA DE TAL</td><td>GAB. DES X</td><td>ANALISTA JUDICIARIO B-8</td><td>36.374,09</td></tr>"
        "</table></html>")


def test_arquivo_em_zip_ou_html_direto():
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("a.html", HTML.encode("latin-1"))
    texto = lambda blob: "".join(T._pedacos_do_arquivo(blob))               # noqa: E731
    assert "FULANA" in texto(z.getvalue())
    assert "FULANA" in texto(HTML.encode("latin-1"))                        # o formato de 2026
    assert texto(b"%PDF-1.4 ...") == ""


def test_titulos_da_planilha_nao_viram_servidor():
    regs = T.parsear(HTML, "2026-08")
    assert [(r["nome"], r["cargo"], r["bruto"]) for r in regs] == [("FULANA DE TAL", "ANALISTA JUDICIARIO B-8", 36374.09)]


def test_foto_por_mes(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE registros_folha (id INTEGER PRIMARY KEY, cpf, nome, orgao_codigo, orgao_nome, cargo, vinculo,"
                " competencia, remuneracao_bruta, remuneracao_liquida, abonos, descontos, fonte, created_at)")

    class _C:                                                                # ingerir fecha a conexão: não deixar
        def __getattr__(self, k):
            return (lambda: None) if k == "close" else getattr(con, k)
    monkeypatch.setattr(T, "abrir_banco", lambda: _C())
    r = T.parsear(HTML, "2026-05")[0]
    assert T.ingerir([r]) == 1
    assert T.ingerir([r]) == 0                                               # mesmo mês: não duplica
    assert T.ingerir([{**r, "competencia": "2026-08"}]) == 1                 # outro mês: grava (antes: 0)
    assert con.execute("SELECT count(*) FROM registros_folha").fetchone()[0] == 2


# ── 9/12/2026: 2024-07 em ZIP Deflate64 (o `zipfile` não lê) parava a coleta inteira; e o HTML dele tem 10,4 GB ─────
def test_zip_deflate64_sai_pelo_7z(tmp_path):
    import shutil
    import subprocess

    import pytest
    if not shutil.which("7z"):
        pytest.skip("sem 7z")
    (tmp_path / "a.htm").write_text(HTML, encoding="latin-1")
    subprocess.run(["7z", "a", "-tzip", "-mm=Deflate64", str(tmp_path / "a.zip"), str(tmp_path / "a.htm")],
                   check=True, capture_output=True)
    blob = (tmp_path / "a.zip").read_bytes()
    assert zipfile.ZipFile(io.BytesIO(blob)).infolist()[0].compress_type == 9
    regs = T.parsear(T._pedacos_do_arquivo(blob), "2024-07")
    assert [r["nome"] for r in regs] == ["FULANA DE TAL"]


def test_linha_preenchida_ate_a_coluna_16384_e_cortada_em_pedacos():
    vazio = "<td class=x></td>" * 16000
    html = ("<table><tr><td>FULANA DE TAL</td><td>GAB</td><td>ANALISTA</td><td>1.234,56</td>" + vazio + "</tr>"
            "<tr><td>BELTRANO DA SILVA</td><td>GAB</td><td>TECNICO</td><td>99,00</td>" + vazio + "</tr></table>")
    pedacos = [html[i:i + 997] for i in range(0, len(html), 997)]           # fronteiras no meio de tudo
    linhas = list(T._linhas(pedacos))
    assert len(linhas) == 2 and max(len(x) for x in linhas) < 2000          # a linha não carrega o preenchimento
    regs = T.parsear(iter(pedacos), "2024-07")
    assert [(r["nome"], r["bruto"]) for r in regs] == [("FULANA DE TAL", 1234.56), ("BELTRANO DA SILVA", 99.0)]


def test_mes_com_defeito_nao_para_os_outros(monkeypatch):
    class _Con:
        def execute(self, *a):
            return []

        def close(self):
            pass
    monkeypatch.setattr(T, "abrir_banco", lambda: _Con())
    monkeypatch.setattr(T, "ANO_INICIAL", 2026)
    monkeypatch.setattr(T, "date", type("D", (), {"today": staticmethod(lambda: __import__("datetime").date(2026, 3, 5))}))

    def baixar(y, m, cli):
        if m == 2:
            raise NotImplementedError("That compression method is not supported")
        return [{"nome": "X"}] if m == 1 else []
    monkeypatch.setattr(T, "baixar_mes", baixar)
    monkeypatch.setattr(T, "ingerir", lambda regs: len(regs))
    r = T.coletar()
    assert r["coletadas"] == ["2026-01:1"] and r["sem_publicacao"] == ["2026-03"] and not r["ok"]
    assert r["falhas"][0].startswith("2026-02: NotImplementedError")


def test_bruto_e_o_total_de_creditos_e_total_geral_nao_e_servidor():
    """9/12/2026: «TOTAL GERAL:» entrava como servidor (R$ 85–147 mi por mês, 25 meses) e o bruto era o maior valor da
    linha — que pega a Remuneração Paradigma (referência, não pagamento) quando ela passa do total de créditos."""
    html = ("<table><tr><td>Nome</td><td>Lotação</td><td>Cargo</td><td>RENDIMENTOS</td></tr>"
            "<tr><td>Remuneração Paradigma</td><td>Vantagens Pessoais (2)</td><td>Total de Créditos (5)</td>"
            "<td>Total de Débitos (10)</td></tr>"
            "<tr><td>FULANA DE TAL</td><td>GAB</td><td>JUIZ APOSENTADO</td><td>40.000,00</td><td>1.000,00</td>"
            "<td>35.000,00</td><td>9.000,00</td></tr>"
            "<tr><td>TOTA LIMA17</td><td>GAB</td><td>TECNICO</td><td>0,00</td><td>10,00</td><td>10,00</td><td>1,00</td></tr>"
            "<tr><td>TOTAL GERAL:</td><td>***</td><td>***</td><td>40.000,00</td><td>1.010,00</td><td>35.010,00</td>"
            "<td>9.001,00</td></tr></table>")
    regs = T.parsear(html, "2024-07")
    assert [(r["nome"], r["bruto"]) for r in regs] == [("FULANA DE TAL", 35000.0), ("TOTA LIMA", 10.0)]


def test_reconferir_bruto_so_atualiza_o_valor_e_nao_apaga(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE registros_folha (id INTEGER PRIMARY KEY, nome, cargo, competencia, remuneracao_bruta, fonte)")
    con.executemany("INSERT INTO registros_folha (nome,cargo,competencia,remuneracao_bruta,fonte) VALUES (?,?,?,?,?)",
                    [("FULANA", "JUIZ", "2025-01", 40000.0, T._FONTE), ("BELTRANO", "TECNICO", "2025-01", 99.0, T._FONTE),
                     ("SICRANO", "ANALISTA", "2025-01", 5.0, T._FONTE)])

    class _C:
        def __getattr__(self, k):
            return (lambda: None) if k == "close" else getattr(con, k)
    monkeypatch.setattr(T, "abrir_banco", lambda: _C())

    def baixar(y, m, cli):
        if m == 2:
            raise NotImplementedError("x")
        return [{"nome": "FULANA", "cargo": "JUIZ", "bruto": 35000.0}, {"nome": "BELTRANO", "cargo": "TECNICO", "bruto": 99.0}]
    r = T.reconferir_bruto(["2025-01", "2025-02"], baixar=baixar)
    assert r["meses"]["2025-01"] == {"linhas": 3, "corrigidas": 1, "sem_par_no_arquivo": 1}
    assert r["falhas"][0].startswith("2025-02")
    assert dict(con.execute("SELECT nome, remuneracao_bruta FROM registros_folha")) == {
        "FULANA": 35000.0, "BELTRANO": 99.0, "SICRANO": 5.0}
