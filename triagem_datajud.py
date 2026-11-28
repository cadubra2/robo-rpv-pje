"""Triagem pela API pública do DataJud (CNJ): fase de cada processo do TJPI, sem login.

Uso:  python triagem_datajud.py                  (todos)
      python triagem_datajud.py --refazer-falhas  (só os que deram falha na rodada anterior)
Gera triagem.json com, para cada número: classes, graus, se está em cumprimento/execução,
data do trânsito em julgado, se está baixado/arquivado e a última movimentação.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from comum import caminho, config, ler_processos

URL = "https://api-publica.datajud.cnj.jus.br/api_publica_tjpi/_search"
# Chave PÚBLICA divulgada pelo CNJ em https://datajud-wiki.cnj.jus.br/api-publica/acesso
# Fica na variável de ambiente DATAJUD_CHAVE (o CNJ troca a chave sem aviso; se der 401, copie a nova).
CHAVE = os.environ.get("DATAJUD_CHAVE", "")
LOTE = 20


def consultar(lote):
    corpo = {"size": 200, "query": {"terms": {"numeroProcesso": lote}}}
    for tentativa in range(4):
        try:
            r = requests.post(URL, json=corpo, timeout=120,
                              headers={"Authorization": "APIKey " + CHAVE})
            r.raise_for_status()
            return [h["_source"] for h in r.json()["hits"]["hits"]]
        except Exception as e:
            erro = e
            time.sleep(5 * (tentativa + 1))
    raise RuntimeError(f"lote falhou: {erro}")


def resumir(fontes):
    classes, graus, movs = [], set(), []
    for s in fontes:
        classes.append(f"{s.get('grau')}: {s['classe']['nome']}")
        graus.add(s.get("grau"))
        for m in s.get("movimentos", []):
            movs.append((m.get("dataHora", ""), m.get("codigo"), m.get("nome", "")))
    movs.sort()
    transito = max((d for d, c, _ in movs if c == 848), default="")
    baixa = [d for d, c, _ in movs if c == 22]
    reativ = [d for d, c, _ in movs if c in (849, 893)]
    baixado = bool(baixa) and (not reativ or max(baixa) > max(reativ))
    ult = movs[-1] if movs else ("", "", "")
    return {
        "classes": sorted(set(classes)),
        "graus": sorted(g for g in graus if g),
        "cumprimento": any(("Cumprimento" in c or "Execução" in c) for c in classes),
        "transito": transito[:10],
        "baixado": baixado,
        "ultima_mov": f"{ult[0][:10]} {ult[2]}".strip(),
    }


def main():
    if not CHAVE:
        raise SystemExit("Defina DATAJUD_CHAVE com a chave pública da wiki do DataJud (veja o README).")
    cfg = config()
    procs = [p for p in ler_processos(cfg) if p["tribunal"] == "TJPI"]
    anterior = {}
    if "--refazer-falhas" in sys.argv:
        anterior = json.load(open(caminho(cfg, "triagem"), encoding="utf-8"))
        procs = [p for p in procs if anterior.get(p["numero"], {}).get("erro") == "falha na consulta"]
        print(f"refazendo {len(procs)} processo(s) que falharam")
    nums = [p["digitos"] for p in procs]
    lotes = [nums[i:i + LOTE] for i in range(0, len(nums), LOTE)]
    achados, falhas = {}, []

    def tarefa(lote):
        try:
            return lote, consultar(lote)
        except Exception as e:
            return lote, e

    feitos = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        for lote, res in ex.map(tarefa, lotes):
            feitos += 1
            if isinstance(res, Exception):
                falhas.extend(lote)
            else:
                for s in res:
                    achados.setdefault(s["numeroProcesso"], []).append(s)
            print(f"\rlotes {feitos}/{len(lotes)}  encontrados {len(achados)}  falhas {len(falhas)}", end="", flush=True)
    print()

    saida = dict(anterior)
    for p in procs:
        fontes = achados.get(p["digitos"])
        if fontes:
            saida[p["numero"]] = resumir(fontes)
        else:
            saida[p["numero"]] = {"erro": "falha na consulta" if p["digitos"] in falhas else "não encontrado no DataJud"}
    with open(caminho(cfg, "triagem"), "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=1)
    em_cumpr = sum(1 for v in saida.values() if v.get("cumprimento"))
    print(f"processos TJPI: {len(procs)} | no DataJud: {len(achados)} | em cumprimento/execução: {em_cumpr}"
          f" | não encontrados/falhas: {sum(1 for v in saida.values() if 'erro' in v)}")


if __name__ == "__main__":
    main()
