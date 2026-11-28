"""Extrai os números de processo (padrão CNJ) de um PDF, planilha ou texto.

O ponto de partida do robô é o relatório de processos exportado do software jurídico do escritório,
em PDF. Este módulo acha os números CNJ no texto (tolerando espaços e quebras que a extração de PDF
costuma inserir), tira as repetições mantendo a ordem e identifica o tribunal pelo segmento J.TR.

Uso:
  python extrair_processos.py exemplos/processos_exemplo.pdf            (lista na tela)
  python extrair_processos.py relatorio.pdf --saida processos.xlsx      (gera a planilha de entrada)
"""
import argparse
import re

# NNNNNNN-DD.AAAA.J.TR.OOOO, aceitando espaços soltos entre as partes ("0800101 - 00 . 2021 ...").
RE_CNJ = re.compile(r"(?<!\d)(\d{7})\s*-\s*(\d{2})\s*\.\s*(\d{4})\s*\.\s*(\d)\s*\.\s*(\d{2})\s*\.\s*(\d{4})(?!\d)")

# Ordem oficial dos códigos TR da Justiça Estadual (Res. CNJ 65/2008).
UFS = ["AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA",
       "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SE", "SP", "TO"]


def formatar(partes):
    n, dd, a, j, tr, o = partes
    return f"{n}-{dd}.{a}.{j}.{tr}.{o}"


def extrair_cnjs(texto):
    """Números CNJ distintos, na ordem em que aparecem, já com a máscara padrão."""
    vistos, saida = set(), []
    for m in RE_CNJ.finditer(texto or ""):
        numero = formatar(m.groups())
        if numero not in vistos:
            vistos.add(numero)
            saida.append(numero)
    return saida


def tribunal_do_cnj(numero):
    """Sigla do tribunal pelo segmento J.TR (8.18 -> TJPI, 4.01 -> TRF1...)."""
    d = re.sub(r"\D", "", numero or "")
    if len(d) != 20:
        return None
    j, tr = d[13], int(d[14:16])
    uf = UFS[tr - 1] if 1 <= tr <= len(UFS) else None
    return {
        "1": "STF", "2": "CNJ", "3": "STJ", "7": "STM",
        "4": f"TRF{tr}",
        "5": "TST" if tr == 0 else f"TRT{tr}",
        "6": f"TRE-{uf}" if uf else "TSE",
        "8": ("TJDFT" if uf == "DF" else f"TJ{uf}") if uf else None,
        "9": f"TJM{uf}" if uf else None,
    }.get(j)


def texto_do_pdf(caminho):
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(caminho).pages)


def extrair_de_arquivo(caminho):
    """PDF ou texto -> lista de números CNJ."""
    if caminho.lower().endswith(".pdf"):
        return extrair_cnjs(texto_do_pdf(caminho))
    with open(caminho, encoding="utf-8") as f:
        return extrair_cnjs(f.read())


def salvar_planilha(numeros, destino):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Processos"
    ws.append(["Número do processo (CNJ)", "Tribunal"])
    for n in numeros:
        ws.append([n, tribunal_do_cnj(n) or ""])
    ws.column_dimensions["A"].width = 28
    wb.save(destino)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("arquivo")
    ap.add_argument("--saida", help="grava uma planilha .xlsx com os números e o tribunal")
    args = ap.parse_args()
    numeros = extrair_de_arquivo(args.arquivo)
    for n in numeros:
        print(f"{n}  {tribunal_do_cnj(n) or '?'}")
    print(f"\n{len(numeros)} processo(s) distinto(s).")
    if args.saida:
        salvar_planilha(numeros, args.saida)
        print("planilha gravada:", args.saida)


if __name__ == "__main__":
    main()
