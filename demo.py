"""Demonstração de ponta a ponta, sem acesso ao PJe.

Roda o MESMO código do uso real, com a configuração config.demo.ini: a lista de processos sai de um PDF
fictício e o MNI responde com respostas SOAP gravadas (exemplos/mni/). No fim, gera a planilha
demo_saida/RPV_resultado_demo.xlsx.

Uso:  python demo.py
"""
import os
import shutil
import sys

os.environ.setdefault("RPV_CONFIG", "config.demo.ini")

import baixar_rpv  # noqa: E402
import conferir  # noqa: E402
import ordens  # noqa: E402
import relatorio  # noqa: E402
from comum import banco, caminho, config, eh_demo, ler_processos  # noqa: E402


def limpar_saida(cfg):
    """Apaga só o que a demonstração gera, para cada rodada começar do zero."""
    estado = caminho(cfg, "estado")
    for arq in (estado, estado + "-wal", estado + "-shm", caminho(cfg, "resultado"),
                os.path.join(os.path.dirname(estado), "tipos.json")):
        if os.path.exists(arq):
            os.remove(arq)
    for pasta in (caminho(cfg, "pasta_documentos"), caminho(cfg, "ordens_textos")):
        shutil.rmtree(pasta, ignore_errors=True)


def brl(v):
    return f"R$ {v or 0:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def main():
    cfg = config()
    if not eh_demo(cfg):
        raise SystemExit("demo.py só roda com uma configuração em modo demo (config.demo.ini).")
    limpar_saida(cfg)

    print("== 1. Lista de processos extraída do PDF ==")
    for p in ler_processos(cfg):
        print(f"   {p['numero']}  {p['tribunal']}")

    print("\n== 2. Consulta ao MNI (respostas gravadas) ==")
    baixar_rpv.main([])

    print("\n== 3. Conferência dos ofícios (checagens C1-C6 + decisões manuais) ==")
    conferir.main([])

    print("\n== 4. Ordens de expedição sem ofício ==")
    ordens.coletar(cfg)
    ordens.resumo(cfg)

    print("\n== 5. Planilha ==")
    relatorio.main()

    con = banco(cfg)
    rpv, prec = con.execute(
        "SELECT SUM(CASE WHEN d.especie='RPV' THEN c.total END), SUM(CASE WHEN d.especie='Precatório' THEN c.total END) "
        "FROM conferencia c JOIN documentos d ON d.numero_doc=c.numero_doc AND d.grau=c.grau AND d.id=c.id "
        "WHERE c.conta='Sim'").fetchone()
    aguardando = con.execute("SELECT SUM(valor) FROM ordens WHERE situacao='aguardando'").fetchone()[0]
    print(f"\nResumo da demonstração: RPVs expedidas {brl(rpv)} | precatórios {brl(prec)} | "
          f"determinados sem ofício {brl(aguardando)}")
    print(f"Abra a planilha: {caminho(cfg, 'resultado')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
