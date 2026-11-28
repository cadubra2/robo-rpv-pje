"""Robô que baixa as RPVs e os precatórios dos processos do TJPI pelo MNI do PJe.

No TJPI os cartórios costumam lançar a RPV com o tipo genérico "Ofício". Por isso o robô
abre cada documento do tipo Ofício (e os tipos próprios de RPV/precatório), lê o texto e
só guarda os que são de fato ofício requisitório, extraindo valor, credor, devedor etc.

Uso:
  python baixar_rpv.py --teste 0800101-00.2021.8.18.0001   (1 processo, mostra tudo na tela)
  python baixar_rpv.py --so-cumprimento                    (só os que estão em cumprimento, pela triagem)
  python baixar_rpv.py                                     (todos os que faltam)
Opções: --limite N, --refazer (consulta de novo os que já foram feitos)

A senha do PJe é pedida no terminal, ou lida da variável de ambiente PJE_SENHA (nunca vai para arquivo).
Pode parar a qualquer momento (Ctrl+C): na próxima vez ele continua de onde parou.
Sem acesso ao PJe:  python demo.py  (mesmo código, com respostas do MNI gravadas e fictícias).
"""
import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from comum import banco, caminho, cliente_mni, codigos, config, configurar_velocidade, ler_processos
from leitura import ler_requisitorio, texto
from mni import ErroLogin, ErroMNI, SemAcesso, so_digitos

OFICIO = re.compile(r"(?i)of[íi]cio|requisi[çc][ãa]o\s+de\s+pequeno|\bRPV\b|precat[óo]rio")
NAO_E = re.compile(r"(?i)carta\s+precat|compensa[çc][ãa]o")
SUSPEITO = re.compile(r"(?i)\bRPV\b|pequeno\s+valor|requisit[óo]ri|requisi[çc][ãa]o\s+de\s+precat|of[íi]cio\s+precat")
ANOTAR_NOME = re.compile(r"(?i)alvar[áa]\s+(de\s+)?(levantamento|transfer|pagamento)|^alvar[áa]$|dep[óo]sito\s+judicial|quita[çc][ãa]o")
EXT = {"application/pdf": ".pdf", "text/html": ".html", "text/plain": ".txt"}
COLS = ("numero, grau, numero_doc, id, tipo, tipo_nome, descricao, data, sigilo, acao, arquivo, erro, "
        "especie, oficio_num, valor, credor, cpf_credor, devedor, data_base, honorarios, local_data")


def limpar(t, n=40):
    t = re.sub(r"[^\w\- ]+", "", t or "", flags=re.UNICODE).strip().replace(" ", "_")
    return t[:n] or "documento"


def data_doc(d):
    d = so_digitos(d or "")
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else "sem-data"


def tipos(cli, cfg):
    arq = os.path.join(os.path.dirname(caminho(cfg, "estado")), "tipos.json")
    if os.path.exists(arq):
        return json.load(open(arq, encoding="utf-8"))
    t = {}
    for g in ("2g", "1g"):
        t.update(cli.tipos_documento(g))
    json.dump(t, open(arq, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return t


# No TJPI a RPV é lançada como documento "Ofício" genérico, mas o cartório lança junto o movimento
# "Expedição de documento" com complemento "Expedição de RPV." / "Expedição de Precatório.", e esse movimento
# aponta (idDocumentoVinculado) para o próprio ofício. É o sinal principal.
MOV_EXPEDICAO = re.compile(
    r"(?i)expedi[çc][ãa]o\s+de\s+(?:rpv|precat[óo]rio|requisi[çc][ãa]o|of[íi]cio\s+requisit|requisit[óo]rio)")
MOV_MENCIONA = re.compile(r"(?i)\bRPV\b|precat[óo]rio|pequeno\s+valor|requisit[óo]rio")


def sinais(movs):
    """(ids de documentos ligados a 'Expedição de RPV/Precatório', data do 1º movimento que fala de RPV)."""
    ligados, desde = set(), ""
    for m in movs or []:
        txt = f"{m.get('descricao', '')} {m.get('complementos', '')}"
        if MOV_EXPEDICAO.search(txt):
            ligados.update(i for i in (m.get("documentos") or "").split(",") if i)
        if MOV_MENCIONA.search(txt) and (not desde or m["data"] < desde):
            desde = m["data"]
    return ligados, desde


def classificar(doc, nome_tipo, baixar, anotar, ligados=None, desde="", abrir_oficios=False):
    """abrir = baixar e ler o texto; anotar = só registrar (indício de pagamento)."""
    if ligados and doc["id"] in ligados:                 # ligado ao movimento "Expedição de RPV/Precatório"
        return "abrir"
    if doc["tipo"] in baixar:                            # tipos próprios de RPV/precatório
        return "abrir"
    if OFICIO.search(nome_tipo or "") and not NAO_E.search(nome_tipo or ""):
        # ofício genérico: sempre (abrir_oficios) ou a partir do 1º movimento que fala de RPV/precatório
        if abrir_oficios or (desde and (doc["data"] or "") >= desde[:8]):
            return "abrir"
    if doc["tipo"] in anotar or ANOTAR_NOME.search(nome_tipo or ""):
        return "anotar"
    if SUSPEITO.search(doc["descricao"] or "") and not NAO_E.search(doc["descricao"] or ""):
        return "abrir"                                   # ex.: "SEI_TJPI - ... Ofício Requisitório de RPV"
    return None


def gravar(con, linha):
    con.execute(f"INSERT OR REPLACE INTO documentos ({COLS}) VALUES ({','.join('?' * 21)})", linha)


def processar(cli, con, cfg, proc, mapa, baixar, anotar, pausa_doc=0.5, verboso=False):
    numero = proc["numero"]
    pasta = os.path.join(caminho(cfg, "pasta_documentos"), numero)
    # número com órgão de origem 0000 nasceu no 2º grau (agravo, embargos, precatório autuado no tribunal)
    grau_principal = "2g" if so_digitos(numero).endswith("0000") else "1g"
    # 1 chamada traz documentos + movimentos (o movimento "Expedição de RPV." aponta para o ofício)
    try:
        cab, docs, movs = cli.consultar_completo(numero, grau_principal)
    except SemAcesso:
        # não achou no grau esperado (ex.: Turma Recursal, processo do tribunal): tenta o outro grau
        grau_principal = "1g" if grau_principal == "2g" else "2g"
        cab, docs, movs = cli.consultar_completo(numero, grau_principal)
    cab = {"classeProcessual": cab.get("atributos", {}).get("classeProcessual", ""),
           "orgaoJulgador": (cab.get("orgaoJulgador") or {}).get("nomeOrgao", "")}
    alvos = [(grau_principal, numero, docs, movs)]
    if verboso:
        print("Cabeçalho:", cab)
        print(f"{len(docs)} documentos no {grau_principal[0]}º grau")

    derivados = []
    try:
        derivados = [n for n in cli.processos_derivados(numero, "2g") if so_digitos(n) != so_digitos(numero)]
    except Exception as e:
        if verboso:
            print("aviso: busca de derivados no 2º grau falhou:", e)
    for n2 in derivados:
        try:
            _, d2, m2 = cli.consultar_completo(n2, "2g")
            alvos.append(("2g", n2, d2, m2))
        except ErroMNI as e:
            gravar(con, (numero, "2g", n2, "-", "", "", "", "", "", "derivado-sem-acesso", "", str(e)) + ("",) * 9)

    achados = 0
    for grau, num_doc, lista, movs_ in alvos:
        # Validado em 100 processos (03/11/2026): o movimento sozinho acha só 62% das RPVs, porque muitas vêm
        # como "Expedição de Ofício." genérico. Por isso continua abrindo todo Ofício (abrir_oficios=True)
        # e o movimento entra como fonte EXTRA (documento ligado a "Expedição de RPV/Precatório" de outro tipo).
        ligados, _ = sinais(movs_)
        for d in lista:
            nome_tipo = mapa.get(d["tipo"], d["tipo"])
            acao = classificar(d, nome_tipo, baixar, anotar, ligados=ligados, abrir_oficios=True)
            if not acao:
                continue
            base = (numero, grau, num_doc, d["id"], d["tipo"], nome_tipo, d["descricao"], d["data"], d["sigilo"])
            if acao == "anotar":
                gravar(con, base + ("anotar", "", "") + ("",) * 9)
                continue
            try:
                res = cli.baixar_documento(num_doc, d["id"], grau)
            except ErroMNI as e:
                gravar(con, base + ("erro", "", str(e)[:300]) + ("",) * 9)
                continue
            finally:
                time.sleep(pausa_doc)
            if not res:
                gravar(con, base + ("erro", "", "conteúdo não veio na resposta") + ("",) * 9)
                continue
            dados, mime = res
            # documento do tipo Ofício (ou ligado ao movimento de expedição) não precisa do cabeçalho
            # "PODER JUDICIÁRIO" no início: a conferência de 04/11/2026 achou ofícios sem esse cabeçalho e
            # precatórios do SAPRe (impressão do formulário web) descartados por isso. Petições continuam exigindo.
            explicito = d["tipo"] in baixar or d["id"] in ligados or (
                bool(OFICIO.search(nome_tipo or "")) and not NAO_E.search(nome_tipo or ""))
            req = ler_requisitorio(texto(dados), tipo_explicito=explicito)
            if not req:
                gravar(con, base + ("oficio-outro", "", "") + ("",) * 9)
                if verboso:
                    print(f"  {data_doc(d['data'])} {nome_tipo[:30]:30} id={d['id']}: não é requisitório")
                continue
            destino = pasta if num_doc == numero else os.path.join(pasta, f"2g_{num_doc}")
            os.makedirs(destino, exist_ok=True)
            ext = ".pdf" if dados[:4] == b"%PDF" else EXT.get((mime or d["mimetype"] or "").lower(), ".html")
            nome = (f"{data_doc(d['data'])}_{req['especie']}_oficio{limpar(req['oficio_num'] or 'sn', 10)}_"
                    f"{limpar(req['credor'], 30)}_{d['id']}{ext}")
            arq = os.path.join(destino, nome)
            with open(arq, "wb") as f:
                f.write(dados)
            gravar(con, base + (req["especie"].lower(), arq, "", req["especie"], req["oficio_num"], req["valor"],
                                req["credor"], req["cpf_credor"], req["devedor"], req["data_base"],
                                req["honorarios"], req["local_data"]))
            achados += 1
            if verboso:
                v = f"R$ {req['valor']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if req["valor"] else "?"
                print(f"  {data_doc(d['data'])} {req['especie']} ofício nº {req['oficio_num'] or '?'} | credor: "
                      f"{req['credor']} | {v} | devedor: {req['devedor']} | honorários: {req['honorarios']}\n    -> {arq}")
    con.execute("INSERT OR REPLACE INTO processos VALUES (?,?,?,?,?,?,?)",
                (numero, "ok", f"{achados} requisitório(s)", cab.get("classeProcessual", ""),
                 cab.get("orgaoJulgador", ""), ", ".join(derivados), datetime.now().isoformat(timespec="seconds")))
    con.commit()
    return achados


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--teste")
    ap.add_argument("--so-cumprimento", action="store_true")
    ap.add_argument("--refazer", action="store_true")
    ap.add_argument("--com-transito", action="store_true",
                    help="processos com trânsito em julgado (ou fora do DataJud), pela triagem")
    ap.add_argument("--trabalhadores", type=int, help="consultas em paralelo (padrão: config.ini)")
    ap.add_argument("--segundo-grau", action="store_true",
                    help="só processos que nasceram no 2º grau (final .0000)")
    ap.add_argument("--refazer-sem-acesso", action="store_true",
                    help="consulta de novo os que deram 'sem acesso' / 'não encontrado'")
    ap.add_argument("--limite", type=int)
    args = ap.parse_args(argv)

    cfg = config()
    configurar_velocidade(cfg)
    cli = cliente_mni(cfg)
    con = banco(cfg)
    mapa = tipos(cli, cfg)
    baixar = set(codigos(cfg["documentos"]["baixar"]))
    anotar = set(codigos(cfg["documentos"]["anotar"]))
    pausa = float(cfg["pje"].get("pausa", "1.5"))

    procs = [p for p in ler_processos(cfg) if p["tribunal"] == "TJPI"]
    if args.teste:
        alvo = [p for p in procs if so_digitos(p["numero"]) == so_digitos(args.teste)]
        proc = alvo[0] if alvo else {"numero": args.teste, "tribunal": "TJPI"}
        try:
            n = processar(cli, con, cfg, proc, mapa, baixar, anotar, verboso=True)
            print(f"\nOK: {n} requisitório(s) encontrado(s) e salvo(s).")
        except ErroLogin as e:
            print("\nLOGIN RECUSADO pelo MNI do TJPI:", e)
            sys.exit(2)
        return

    if args.segundo_grau or args.refazer_sem_acesso:
        sem_acesso = {r[0] for r in con.execute("SELECT numero FROM processos WHERE situacao='sem acesso'")}
        procs = [p for p in procs if (args.segundo_grau and p["digitos"].endswith("0000"))
                 or (args.refazer_sem_acesso and p["numero"] in sem_acesso)]
        args.refazer = True
    if args.so_cumprimento or args.com_transito:
        tri = json.load(open(caminho(cfg, "triagem"), encoding="utf-8"))
        def entra(p):
            t = tri.get(p["numero"], {})
            if args.so_cumprimento and t.get("cumprimento"):
                return True
            # sem trânsito em julgado não há RPV; quem não está no DataJud entra por segurança
            return bool(args.com_transito and ("erro" in t or not t or t.get("transito")))
        procs = [p for p in procs if entra(p)]
    if not args.refazer:
        feitos = {r[0] for r in con.execute("SELECT numero FROM processos WHERE situacao IN ('ok','sem acesso')")}
        procs = [p for p in procs if p["numero"] not in feitos]
    if args.limite:
        procs = procs[:args.limite]

    n_trab = args.trabalhadores or int(cfg["pje"].get("trabalhadores", "3"))
    pausa_doc = float(cfg["pje"].get("pausa_documento", "0.2"))
    print(f"{len(procs)} processo(s) para consultar, {n_trab} consulta(s) em paralelo.", flush=True)
    trava = threading.Lock()
    parar = threading.Event()
    estado = {"feitos": 0, "total": 0, "erros_login": 0, "ok_alguma_vez": False}
    local = threading.local()
    inicio = time.time()

    def recursos():
        if not hasattr(local, "cli"):
            local.cli = cliente_mni(cfg)
            local.con = banco(cfg)
        return local.cli, local.con

    def tarefa(p):
        if parar.is_set():
            return
        cli_t, con_t = recursos()
        agora = lambda: datetime.now().isoformat(timespec="seconds")
        try:
            n = processar(cli_t, con_t, cfg, p, mapa, baixar, anotar, pausa_doc=pausa_doc)
            situacao = f"{n} requisitório(s)"
            with trava:
                estado["total"] += n
                estado["erros_login"] = 0
                estado["ok_alguma_vez"] = True
        except ErroLogin as e:
            situacao = f"login recusado: {e}"
            with trava:
                estado["erros_login"] += 1
                if not estado["ok_alguma_vez"] or estado["erros_login"] >= 3:
                    parar.set()
        except SemAcesso as e:
            situacao = f"sem acesso: {e}"
            con_t.execute("INSERT OR REPLACE INTO processos (numero, situacao, mensagem, atualizado) VALUES (?,?,?,?)",
                          (p["numero"], "sem acesso", str(e), agora()))
            con_t.commit()
        except Exception as e:
            situacao = f"erro: {e}"
            con_t.execute("INSERT OR REPLACE INTO processos (numero, situacao, mensagem, atualizado) VALUES (?,?,?,?)",
                          (p["numero"], "erro", str(e)[:500], agora()))
            con_t.commit()
        with trava:
            estado["feitos"] += 1
            i = estado["feitos"]
            rest = (time.time() - inicio) / i * (len(procs) - i) / 60
            print(f"[{i}/{len(procs)}] {p['numero']}  {situacao}   "
                  f"(requisitórios até agora: {estado['total']}, faltam ~{rest:.0f} min)", flush=True)
        time.sleep(pausa)

    try:
        with ThreadPoolExecutor(max_workers=n_trab) as ex:
            list(ex.map(tarefa, procs))
    except KeyboardInterrupt:
        parar.set()
        print("\nInterrompido. Na próxima execução ele continua de onde parou.")
        sys.exit(1)
    if parar.is_set():
        print("\nLogin recusado repetidas vezes: parei para não bloquear o login do advogado.")
        sys.exit(2)
    print(f"\nFim. {estado['total']} requisitório(s). Rode  python relatorio.py  para gerar a planilha.")


if __name__ == "__main__":
    main()
