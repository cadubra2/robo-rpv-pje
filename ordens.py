"""Ordens de expedição de RPV/precatório sem ofício na planilha, e ofícios novos desde a última rodada do robô.
Só lê o PJe. Grava no banco de estado (tabelas `ordens` e `novos_oficios`) e o texto de cada decisão na
pasta `[arquivos] ordens_textos`.

  python ordens.py coletar     # 1 consulta por processo (+ derivados no 2º grau): movimentos e documentos
  python ordens.py resumo      # aplica as decisões e mostra as contagens

Classificação (coluna `situacao` de `ordens`, decidida por uma pessoa lendo a decisão e o processo e
gravada no JSON `[arquivos] ordens_decisoes`, por id do documento):
  expedida      ofício existe e entrou na planilha
  cumprida      ordem já atendida por ofício que está na planilha (mesmo crédito)
  aguardando    RPV/precatório determinado e ainda sem ofício no PJe -> aba "Determinadas, sem ofício"
  sem_efeito    ordem revogada/substituída, ou o movimento não é ordem de expedição de crédito do cliente
"""
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from baixar_rpv import MOV_EXPEDICAO, NAO_E, OFICIO, SUSPEITO
from comum import banco, caminho, cliente_mni, config, configurar_velocidade
from leitura import ler_requisitorio, texto
from mni import ErroMNI, SemAcesso, so_digitos


def tabelas(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ordens (
        numero TEXT, grau TEXT, numero_doc TEXT, mov_data TEXT, movimento TEXT, id TEXT, tipo_nome TEXT,
        descricao TEXT, chars INTEGER, req_hoje INTEGER,
        situacao TEXT, valor REAL, credor TEXT, justificativa TEXT, trecho TEXT,
        PRIMARY KEY (numero_doc, grau, mov_data, id))""")
    con.execute("""CREATE TABLE IF NOT EXISTS novos_oficios (
        numero TEXT, grau TEXT, numero_doc TEXT, id TEXT, tipo_nome TEXT, descricao TEXT, data TEXT,
        chars INTEGER, req TEXT, PRIMARY KEY (numero_doc, grau, id))""")
    return con


def coletar(cfg):
    con = tabelas(banco(cfg))
    configurar_velocidade(cfg)
    local = threading.local()
    trava = threading.Lock()
    pasta_txt = caminho(cfg, "ordens_textos")
    os.makedirs(pasta_txt, exist_ok=True)
    # tipos.json é gravado por baixar_rpv.py ao lado do banco de estado
    mapa = json.load(open(os.path.join(os.path.dirname(caminho(cfg, "estado")), "tipos.json"), encoding="utf-8"))

    def cli():
        if not hasattr(local, "c"):
            local.c = cliente_mni(cfg)
        return local.c

    na_planilha = {r[0] for r in con.execute("SELECT id FROM documentos WHERE acao IN ('rpv','precatório')")}
    vistos = {r[0] for r in con.execute("SELECT id FROM documentos")}
    procs = [r[0] for r in con.execute("SELECT numero FROM processos WHERE situacao='ok'")]
    deriv = {r[0]: [x.strip() for x in (r[1] or "").split(",") if x.strip()]
             for r in con.execute("SELECT numero, derivados FROM processos")}
    ordens, novos, erros, cont = [], [], [], {"n": 0, "ok": 0}

    def baixar_txt(grau, nd, i):
        arq = os.path.join(pasta_txt, f"{i}.txt")
        if os.path.exists(arq):
            return open(arq, encoding="utf-8").read()
        r = cli().baixar_documento(nd, i, grau)
        t = texto(r[0]) if r else ""
        with open(arq, "w", encoding="utf-8") as f:
            f.write(t)
        return t

    def um(numero):
        g = "2g" if so_digitos(numero).endswith("0000") else "1g"
        alvos = []
        try:
            try:
                _, docs, movs = cli().consultar_completo(numero, g)
            except SemAcesso:
                g = "1g" if g == "2g" else "2g"
                _, docs, movs = cli().consultar_completo(numero, g)
            alvos.append((g, numero, docs, movs))
            for n2 in deriv.get(numero, []):
                try:
                    _, d2, m2 = cli().consultar_completo(n2, "2g")
                    alvos.append(("2g", n2, d2, m2))
                except ErroMNI:
                    pass
        except Exception as e:
            with trava:
                erros.append((numero, str(e)[:150]))
            return
        o_loc, n_loc = [], []
        for grau, nd, docs, movs in alvos:
            por_id = {d["id"]: d for d in docs}
            for m in movs:
                txt = f"{m['descricao']} {m['complementos']}".strip()
                if not MOV_EXPEDICAO.search(txt):
                    continue
                ids = [x for x in (m["documentos"] or "").split(",") if x] or [""]
                for i in ids:
                    if i in na_planilha:
                        with trava:
                            cont["ok"] += 1
                        continue
                    d = por_id.get(i, {})
                    t = ""
                    if i:
                        try:
                            t = baixar_txt(grau, nd, i)
                        except Exception as e:
                            t = f"[erro: {e}]"[:200]
                    o_loc.append((numero, grau, nd, m["data"], txt, i, mapa.get(d.get("tipo", ""), d.get("tipo", "")),
                                  d.get("descricao", ""), len(t), int(bool(t and ler_requisitorio(t)))))
            for d in docs:
                if d["id"] in vistos or d["id"] in na_planilha:
                    continue
                nome = mapa.get(d["tipo"], d["tipo"])
                if not ((OFICIO.search(nome or "") and not NAO_E.search(nome or ""))
                        or (SUSPEITO.search(d["descricao"] or "") and not NAO_E.search(d["descricao"] or ""))):
                    continue
                try:
                    t = baixar_txt(grau, nd, d["id"])
                except Exception:
                    t = ""
                req = ler_requisitorio(t) if t else None
                n_loc.append((numero, grau, nd, d["id"], nome, d["descricao"], d["data"], len(t),
                              json.dumps(req, ensure_ascii=False, default=str) if req else ""))
        with trava:
            ordens.extend(o_loc)
            novos.extend(n_loc)
            cont["n"] += 1
            if cont["n"] % 100 == 0:
                print(f"  coletar: {cont['n']}/{len(procs)} processos", flush=True)

    print(f"coletar: {len(procs)} processos", flush=True)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(um, procs))
    antigas = {(r[0], r[1], r[2], r[3]): r[4:] for r in con.execute(
        "SELECT numero_doc, grau, mov_data, id, situacao, valor, credor, justificativa, trecho FROM ordens")}
    con.execute("DELETE FROM ordens")
    for o in ordens:
        dec = antigas.get((o[2], o[1], o[3], o[5]), (None,) * 5)
        con.execute("INSERT OR REPLACE INTO ordens VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", o + tuple(dec))
    con.execute("DELETE FROM novos_oficios")
    con.executemany("INSERT OR REPLACE INTO novos_oficios VALUES (?,?,?,?,?,?,?,?,?)", novos)
    con.commit()
    print(f"Fim. movimentos ligados a ofício da planilha: {cont['ok']}; ordens sem ofício: {len(ordens)}; "
          f"ofícios novos (nunca vistos): {len(novos)}; erros: {len(erros)} {erros[:3]}", flush=True)


def aplicar_decisoes(cfg):
    con = tabelas(banco(cfg))
    arq = caminho(cfg, "ordens_decisoes") if cfg["arquivos"].get("ordens_decisoes") else ""
    if not arq or not os.path.exists(arq):
        return
    dec = json.load(open(arq, encoding="utf-8"))
    for chave, d in dec.items():           # chave = "<id do documento>" ou "<numero_doc>|<mov_data>" (movimento sem doc)
        if chave.startswith("_"):          # comentários no JSON
            continue
        if "|" in chave:
            nd, md = chave.split("|")
            where, par = "numero_doc=? AND mov_data=? AND id=''", (nd, md)
        else:
            where, par = "id=?", (chave,)
        con.execute(f"UPDATE ordens SET situacao=?, valor=?, credor=?, justificativa=?, trecho=? WHERE {where}",
                    (d["situacao"], d.get("valor"), d.get("credor", ""), d.get("justificativa", ""),
                     d.get("trecho", ""), *par))
    con.commit()


def resumo(cfg):
    aplicar_decisoes(cfg)
    con = tabelas(banco(cfg))
    print("ordens por situação:", con.execute("SELECT COALESCE(situacao,'(sem classificação)'), COUNT(*) "
                                              "FROM ordens GROUP BY 1").fetchall())
    print("aguardando expedição:", con.execute("SELECT COUNT(DISTINCT numero), ROUND(SUM(valor),2) FROM ordens "
                                               "WHERE situacao='aguardando'").fetchone())
    print("ofícios novos:", con.execute("SELECT COUNT(*), SUM(req<>'') FROM novos_oficios").fetchone())


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("coletar", "resumo"):
        raise SystemExit("Uso: python ordens.py coletar | resumo")
    {"coletar": coletar, "resumo": resumo}[sys.argv[1]](config())
