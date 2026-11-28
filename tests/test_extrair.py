import os

from conftest import RAIZ
from extrair_processos import extrair_cnjs, extrair_de_arquivo, salvar_planilha, tribunal_do_cnj


def test_acha_numeros_com_espacos_e_tira_repeticoes():
    texto = ("Processo 0800101-00.2021.8.18.0001 e apenso 0800101-00.2021.8.18.0001;\n"
             "outro: 0800103 - 00 . 2019 . 8 . 18 . 0003 (quebrado pela extração do PDF)")
    assert extrair_cnjs(texto) == ["0800101-00.2021.8.18.0001", "0800103-00.2019.8.18.0003"]


def test_nao_confunde_numero_maior():
    assert extrair_cnjs("protocolo 10800101-00.2021.8.18.00015") == []


def test_tribunal_pelo_segmento_j_tr():
    assert tribunal_do_cnj("0800101-00.2021.8.18.0001") == "TJPI"
    assert tribunal_do_cnj("1000107-00.2023.4.01.4000") == "TRF1"
    assert tribunal_do_cnj("0000001-00.2026.8.07.0001") == "TJDFT"
    assert tribunal_do_cnj("0000001-00.2026.5.22.0001") == "TRT22"
    assert tribunal_do_cnj("123") is None


def test_le_o_pdf_de_exemplo():
    numeros = extrair_de_arquivo(os.path.join(RAIZ, "exemplos", "processos_exemplo.pdf"))
    assert len(numeros) == 8                      # o apenso repetido não entra duas vezes
    assert numeros[0] == "0800101-00.2021.8.18.0001"
    assert "0800103-00.2019.8.18.0003" in numeros  # estava com espaços no PDF


def test_grava_planilha(tmp_path):
    from openpyxl import load_workbook
    destino = tmp_path / "processos.xlsx"
    salvar_planilha(["0800101-00.2021.8.18.0001"], destino)
    linhas = list(load_workbook(destino).active.iter_rows(values_only=True))
    assert linhas == [("Número do processo (CNJ)", "Tribunal"), ("0800101-00.2021.8.18.0001", "TJPI")]
