"""Demonstração inteira (PDF -> MNI gravado -> conferência -> ordens -> planilha) numa pasta temporária."""
import os

from conftest import RAIZ


def test_demo_de_ponta_a_ponta(tmp_path, monkeypatch):
    original = open(os.path.join(RAIZ, "config.demo.ini"), encoding="utf-8").read()
    saida = str(tmp_path).replace("\\", "/")
    cfg = tmp_path / "config.ini"
    cfg.write_text(original.replace("demo_saida/", f"{saida}/"), encoding="utf-8")
    monkeypatch.setenv("RPV_CONFIG", str(cfg))

    import demo
    assert demo.main() == 0

    from openpyxl import load_workbook
    wb = load_workbook(tmp_path / "RPV_resultado_demo.xlsx")
    resumo = {r[0]: r[1] for r in wb["Resumo"].iter_rows(values_only=True) if r[0]}
    assert resumo["Processos na lista"] == 8
    assert resumo["Consultados no PJe do TJPI"] == 6
    assert resumo["Não encontrados no PJe (sem acesso)"] == 1
    assert resumo["Fora do TJPI (busca manual)"] == 1
    # 5.000,00 + 3.150,75 (a reexpedição não soma) + 2.400,00 (decisão manual)
    assert resumo["Valor total das RPVs (R$)"] == 10550.75
    assert resumo["Valor total dos precatórios (R$)"] == 48750.30
    assert resumo["   PENDENTES de conferência"] == 0
    assert resumo["Valor determinado nas decisões (R$)"] == 3200
    assert resumo["Estado do Piaui (R$)"] == 56150.30

    rpvs = list(wb["RPVs"].iter_rows(min_row=2, values_only=True))
    assert sum(1 for r in rpvs if r[15] == "Não") == 1
