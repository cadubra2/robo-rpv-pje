"""Gera RPV_resultado.xlsx a partir do cadastro (estado.sqlite) e da conferência (tabela `conferencia`,
gerada por conferir.py). Todos os totais são calculados aqui (não dependem de fórmula do Excel).

Abas:
  Resumo        totais por espécie e por devedor, situação da conferência e limites dos dados
  Por processo  uma linha por processo da lista de entrada
  RPVs          uma linha por ofício (RPV/precatório), com as parcelas, o total, se conta e a verificação
  Conferência   os ofícios conferidos um a um: decisão, justificativa, trecho e coluna para o escritório validar
  Determinadas, sem ofício   ordens de expedição sem ofício no PJe (ordens.py), que NÃO entram nos totais

Uso:  python conferir.py && python relatorio.py
"""
import collections
import json
import os
import re
import unicodedata
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from comum import banco, caminho, config, ler_processos

F = "Arial"
AZUL = "1F3864"
MOEDA = '#,##0.00;(#,##0.00);"-"'
VERDE = PatternFill("solid", fgColor="E2EFDA")
CINZA = PatternFill("solid", fgColor="EDEDED")
AMARELO = PatternFill("solid", fgColor="FFF2CC")


def br(d):
    d = "".join(c for c in (d or "") if c.isdigit())
    return f"{d[6:8]}/{d[4:6]}/{d[:4]}" if len(d) >= 8 else ""


def cabecalho(ws, cols):
    for i, (h, w) in enumerate(cols, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = Font(name=F, bold=True, color="FFFFFF", size=10)
        c.fill = PatternFill("solid", fgColor=AZUL)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[1].height = 40


def escrever(ws, k, valores, moeda=(), fundo=None):
    for i, v in enumerate(valores, 1):
        c = ws.cell(row=k, column=i, value=v)
        c.font = Font(name=F, size=10)
        c.alignment = Alignment(vertical="top", wrap_text=isinstance(v, str) and len(v) > 60)
        if i in moeda:
            c.number_format = MOEDA
        if fundo:
            c.fill = fundo


def tabela(ws, nome, ncols, last):
    t = Table(displayName=nome, ref=f"A1:{get_column_letter(ncols)}{max(last, 2)}")
    t.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=False)
    ws.add_table(t)


def link(cell, alvo, texto):
    cell.value = texto
    cell.hyperlink = alvo
    cell.font = Font(name=F, size=10, color="0563C1", underline="single")


def devedor_normal(dev, especie=None):
    """Agrupa as grafias do mesmo devedor ("Estado do Piauí", "ESTADO DO PIAUI - PGE"...) pelo nome sem acento."""
    s = unicodedata.normalize("NFKD", dev or "").encode("ascii", "ignore").decode().upper()
    s = " ".join(re.sub(r"[^A-Z0-9/ ]", " ", s).split())
    s = re.split(r"\s+(?:CNPJ|PGE|PROCURADORIA)\b", s)[0].strip()
    if not s:
        return "(devedor não identificado)"
    return " ".join(w.lower() if w in ("DE", "DO", "DA", "DOS", "DAS", "E") else w.capitalize() for w in s.split())


def main():
    cfg = config()
    os.makedirs(os.path.dirname(caminho(cfg, "resultado")), exist_ok=True)
    procs = ler_processos(cfg)
    tri_arq = caminho(cfg, "triagem")
    tri = json.load(open(tri_arq, encoding="utf-8")) if os.path.exists(tri_arq) else {}
    con = banco(cfg)
    estado = {r[0]: r for r in con.execute("SELECT numero, situacao, mensagem, classe, orgao, derivados FROM processos")}
    cols_doc = ("numero", "grau", "numero_doc", "id", "tipo_nome", "data", "acao", "arquivo", "especie", "oficio_num",
                "credor", "cpf_credor", "devedor", "data_base", "honorarios")
    docs = collections.defaultdict(list)
    for r in con.execute(f"SELECT {', '.join(cols_doc)} FROM documentos"):
        docs[r[0]].append(dict(zip(cols_doc, r)))
    cols_conf = ("numero_doc", "grau", "id", "modelo", "valor_credor", "contrat_benef", "contrat_valor", "sucumb_benef",
                 "sucumb_valor", "total", "composicao", "conta", "conta_motivo", "verificacao", "motivos", "avisos",
                 "justificativa", "trecho", "credor")
    conf = {}
    for r in con.execute(f"SELECT {', '.join(cols_conf)} FROM conferencia"):
        x = dict(zip(cols_conf, r))
        conf[(x["numero_doc"], x["grau"], x["id"])] = x
    pasta_docs = caminho(cfg, "pasta_documentos")

    # ---------- linhas de ofício ----------
    linhas = []
    for p in procs:
        for d in sorted(docs.get(p["numero"], []), key=lambda x: x["data"] or ""):
            if d["acao"] not in ("rpv", "precatório"):
                continue
            c = conf.get((d["numero_doc"], d["grau"], d["id"]))
            if c is None:
                raise SystemExit(f"Ofício sem conferência: {p['numero']} doc {d['id']} — rode antes  python conferir.py")
            linhas.append((p, d, c))

    wb = Workbook()
    # ---------- aba RPVs ----------
    wr = wb.active
    wr.title = "RPVs"
    cols_r = [("Número do processo", 26), ("Espécie", 10), ("Data do ofício", 11), ("Nº do ofício", 10),
              ("Credor", 32), ("CPF/CNPJ do credor", 17), ("Devedor", 22), ("Devedor (como está no ofício)", 26),
              ("Valor do credor (R$)", 13), ("Honorários contratuais (R$)", 13), ("Beneficiário dos contratuais", 24),
              ("Honorários de sucumbência (R$)", 13), ("Beneficiário da sucumbência", 24),
              ("TOTAL do ofício (R$)", 14), ("Como o total foi apurado", 30), ("Conta no total?", 9),
              ("Por que não conta", 34), ("Verificação", 14), ("Avisos", 30), ("Justificativa da conferência", 50),
              ("Trecho do documento", 50), ("Data-base", 10), ("Grau", 6), ("Processo onde está", 26),
              ("Id do documento", 12), ("Arquivo", 9)]
    cabecalho(wr, cols_r)
    for k, (p, d, c) in enumerate(linhas, 2):
        fundo = None if c["conta"] == "Sim" else CINZA
        escrever(wr, k, [p["numero"], d["especie"], br(d["data"]), d["oficio_num"], c["credor"] or d["credor"],
                         d["cpf_credor"], devedor_normal(d["devedor"], d["especie"]), d["devedor"],
                         c["valor_credor"], c["contrat_valor"], c["contrat_benef"], c["sucumb_valor"], c["sucumb_benef"],
                         c["total"], c["composicao"], c["conta"], c["conta_motivo"], c["verificacao"], c["avisos"],
                         c["justificativa"], c["trecho"], d["data_base"], d["grau"], d["numero_doc"], d["id"], None],
                 moeda=(9, 10, 12, 14), fundo=fundo)
        if d["arquivo"]:
            link(wr.cell(row=k, column=26), d["arquivo"], "abrir")
        wr.cell(row=k, column=14).font = Font(name=F, size=10, bold=True)
    last_r = len(linhas) + 1
    tabela(wr, "RPVs", len(cols_r), last_r)
    wr.freeze_panes = "B2"

    # ---------- aba Conferência ----------
    wc = wb.create_sheet("Conferência")
    cols_c = [("Número do processo", 26), ("Id do documento", 12), ("Data do ofício", 11), ("Espécie", 10),
              ("Credor", 30), ("TOTAL considerado (R$)", 14), ("Conta no total?", 9), ("Por que não conta", 32),
              ("O que a checagem automática apontou", 45), ("Decisão / justificativa", 60), ("Trecho que sustenta", 55),
              ("Arquivo", 9), ("Validado por (escritório)", 18), ("Observação do escritório", 30)]
    cabecalho(wc, cols_c)
    k = 2
    for p, d, c in linhas:
        if c["verificacao"] != "Conferido manualmente":
            continue
        destaque = AMARELO if re.search(r"ATENÇÃO|PENDENTE", c["justificativa"] or "") else None
        escrever(wc, k, [p["numero"], d["id"], br(d["data"]), d["especie"], c["credor"] or d["credor"], c["total"],
                         c["conta"], c["conta_motivo"], c["motivos"] or "(incluído na conferência de cobertura)",
                         c["justificativa"], c["trecho"], None, None, None], moeda=(6,), fundo=destaque)
        if d["arquivo"]:
            link(wc.cell(row=k, column=12), d["arquivo"], "abrir")
        k += 1
    tabela(wc, "Conferencia", len(cols_c), k - 1)
    wc.freeze_panes = "B2"

    # ---------- aba Determinadas, sem ofício (ordens.py + ordens_decisoes.json) ----------
    try:
        ordens = con.execute("""SELECT numero, MIN(mov_data), id, MAX(tipo_nome), valor, credor, justificativa, trecho
            FROM ordens WHERE situacao='aguardando' GROUP BY numero, id ORDER BY numero""").fetchall()
        n_ordens = con.execute("SELECT COUNT(*), SUM(situacao IS NULL) FROM ordens").fetchone()
    except Exception:
        ordens, n_ordens = [], (0, 0)
    wd = wb.create_sheet("Determinadas, sem ofício")
    cols_d = [("Número do processo", 26), ("Data da decisão", 11), ("Tipo", 10),
              ("Credor(es) na decisão", 34), ("Valor determinado (R$)", 15), ("O que a decisão manda e situação", 70),
              ("Trecho da decisão", 60), ("Id da decisão", 12)]
    cabecalho(wd, cols_d)
    for k, (n, md, i, tn, v, cr, just, tr) in enumerate(ordens, 2):
        escrever(wd, k, [n, br(md), tn, cr, v, just, tr, i], moeda=(5,),
                 fundo=AMARELO if v is None else None)
    tabela(wd, "Determinadas", len(cols_d), len(ordens) + 1)
    wd.freeze_panes = "B2"
    ord_proc = collections.defaultdict(float)
    for n, md, i, tn, v, cr, just, tr in ordens:
        ord_proc[n] += v or 0

    # ---------- aba Por processo ----------
    por_proc = collections.defaultdict(list)
    for p, d, c in linhas:
        por_proc[p["numero"]].append((d, c))
    ws = wb.create_sheet("Por processo", 0)
    cols = [("Número do processo", 26), ("Tribunal", 9), ("Juízo", 30), ("Fase (DataJud)", 30),
            ("Trânsito em julgado", 11), ("Situação da consulta", 14), ("Qtd. RPV (que contam)", 9),
            ("Total RPV (R$)", 14), ("Qtd. precatório (que contam)", 10), ("Total precatório (R$)", 14),
            ("TOTAL do processo (R$)", 15), ("Ofícios que não contam (reexpedição, cancelado, substituído)", 13),
            ("Conferidos manualmente", 10), ("Devedor", 22), ("Depósito judicial?", 9), ("Alvará?", 8), ("Pasta", 8),
            ("Observação", 45), ("Determinado e ainda sem ofício (R$) — não soma", 15)]
    cabecalho(ws, cols)
    for k, p in enumerate(procs, 2):
        n = p["numero"]
        t = tri.get(n, {})
        e = estado.get(n)
        ofs = por_proc.get(n, [])
        contam = [(d, c) for d, c in ofs if c["conta"] == "Sim"]
        rpv = [c["total"] or 0 for d, c in contam if d["especie"] == "RPV"]
        prec = [c["total"] or 0 for d, c in contam if d["especie"] == "Precatório"]
        obs = []
        if p["tribunal"] != "TJPI":
            situacao = "busca manual"
            obs.append(f"Processo do {p['tribunal']}: fora do PJe do TJPI.")
        elif not e:
            situacao = "não consultado"
        else:
            situacao = e[1]
            if e[1] != "ok":
                obs.append(e[2] or "")
        for d, c in ofs:
            if re.search(r"ATENÇÃO|PENDENTE", c["justificativa"] or ""):
                obs.append(re.split(r"ATENÇÃO:|PENDENTE:", c["justificativa"])[-1].strip())
        anot = [d for d in docs.get(n, []) if d["acao"] == "anotar"]
        consultado = bool(e and e[1] == "ok")
        sn = lambda cond: ("Sim" if cond else "Não") if consultado else ""
        devs = sorted({devedor_normal(d["devedor"], d["especie"]) for d, c in contam})
        escrever(ws, k, [n, p["tribunal"], p["juizo"], "; ".join(t.get("classes", [])),
                         br(t.get("transito", "")), situacao, len(rpv) if consultado else None,
                         sum(rpv) if consultado else None, len(prec) if consultado else None,
                         sum(prec) if consultado else None, (sum(rpv) + sum(prec)) if consultado else None,
                         sum(1 for d, c in ofs if c["conta"] != "Sim") if consultado else None,
                         sum(1 for d, c in ofs if c["verificacao"] == "Conferido manualmente") if consultado else None,
                         " / ".join(devs), sn(any("dep" in (d["tipo_nome"] or "").lower() for d in anot)),
                         sn(any("alvar" in (d["tipo_nome"] or "").lower() for d in anot)), None,
                         " | ".join(x for x in obs if x),
                         (ord_proc[n] or "sim (sem valor)") if n in ord_proc else None],
                 moeda=(8, 10, 11, 19), fundo=VERDE if contam else (AMARELO if n in ord_proc else None))
        if any(d["arquivo"] for d, c in ofs):
            link(ws.cell(row=k, column=17), os.path.join(pasta_docs, n), "abrir")
    tabela(ws, "Processos", len(cols), len(procs) + 1)
    ws.freeze_panes = "B2"

    # ---------- Resumo ----------
    rs = wb.create_sheet("Resumo", 0)
    rs.column_dimensions["A"].width = 62
    rs.column_dimensions["B"].width = 18
    rs.column_dimensions["C"].width = 18
    rs["A1"] = "RPVs e precatórios — processos da lista (PJe TJPI)"
    rs["A1"].font = Font(name=F, bold=True, size=14, color=AZUL)
    rs["A2"] = (f"Gerado em {datetime.now():%d/%m/%Y %H:%M}. Fonte: PJe TJPI (MNI), ofícios lidos um a um e conferidos "
                "(checagens automáticas + conferência manual dos casos duvidosos, com o contexto do processo).")
    rs["A2"].font = Font(name=F, size=9, italic=True, color="595959")
    contam = [(p, d, c) for p, d, c in linhas if c["conta"] == "Sim"]
    def soma(f):
        return sum(c["total"] or 0 for p, d, c in contam if f(d, c))
    def qtd(f):
        return sum(1 for p, d, c in contam if f(d, c))
    procs_com = lambda esp: len({p["numero"] for p, d, c in contam if d["especie"] == esp})
    situ = collections.Counter((estado.get(p["numero"]) or [None, "não consultado"])[1] if p["tribunal"] == "TJPI"
                               else "busca manual" for p in procs)
    verif = collections.Counter(c["verificacao"] for p, d, c in linhas)
    nao = collections.Counter(re.split(r"\s|\(", (c["conta_motivo"] or "outro").strip())[0].lower()
                              for p, d, c in linhas if c["conta"] != "Sim")
    blocos = [
        ("PROCESSOS", None, None),
        ("Processos na lista", len(procs), "#,##0"),
        ("Consultados no PJe do TJPI", situ.get("ok", 0), "#,##0"),
        ("Não encontrados no PJe (sem acesso)", situ.get("sem acesso", 0), "#,##0"),
        ("Fora do TJPI (busca manual)", situ.get("busca manual", 0), "#,##0"),
        ("RPV", None, None),
        ("Processos com RPV", procs_com("RPV"), "#,##0"),
        ("Ofícios de RPV que contam", qtd(lambda d, c: d["especie"] == "RPV"), "#,##0"),
        ("Valor total das RPVs (R$)", soma(lambda d, c: d["especie"] == "RPV"), MOEDA),
        ("PRECATÓRIO", None, None),
        ("Processos com precatório", procs_com("Precatório"), "#,##0"),
        ("Ofícios de precatório que contam", qtd(lambda d, c: d["especie"] == "Precatório"), "#,##0"),
        ("Valor total dos precatórios (R$)", soma(lambda d, c: d["especie"] == "Precatório"), MOEDA),
        ("TOTAL (RPV + precatório) (R$)", soma(lambda d, c: True), MOEDA),
        ("POR DEVEDOR (o que está escrito no ofício)", None, None),
        *[(f"{dev} (R$)", soma(lambda d, c, dev=dev: devedor_normal(d["devedor"]) == dev), MOEDA)
          for dev in sorted({devedor_normal(d["devedor"]) for p, d, c in contam})],
        ("CONFERÊNCIA", None, None),
        ("Ofícios no cadastro", len(linhas), "#,##0"),
        ("   verificados automaticamente (passaram em todas as checagens)", verif.get("OK automático", 0), "#,##0"),
        ("   conferidos um a um (decisão + justificativa + trecho)", verif.get("Conferido manualmente", 0), "#,##0"),
        ("   PENDENTES de conferência", verif.get("CONFERIR", 0), "#,##0"),
        ("Ofícios que NÃO contam (reexpedição, cópia, cancelado, substituído, desmembrado)",
         sum(1 for p, d, c in linhas if c["conta"] != "Sim"), "#,##0"),
        ("DETERMINADAS PELO JUIZ E AINDA SEM OFÍCIO NO PJe (não entram nos totais acima)", None, None),
        ("Processos com RPV/precatório determinado e sem ofício", len({o[0] for o in ordens}), "#,##0"),
        ("Valor determinado nas decisões (R$)", sum(o[4] or 0 for o in ordens), MOEDA),
        ("   decisões sem valor escrito (ver aba)", sum(1 for o in ordens if o[4] is None), "#,##0"),
        ("Ordens de expedição conferidas (movimentos 'Determinada expedição' sem ofício na planilha)", n_ordens[0], "#,##0"),
        ("   sem classificação", n_ordens[1] or 0, "#,##0"),
    ]
    k = 4
    for a, b, fmt in blocos:
        ca = rs.cell(row=k, column=1, value=a)
        if b is None:
            ca.font = Font(name=F, size=10, bold=True, color=AZUL)
            k += 1 if k == 4 else 1
        else:
            ca.font = Font(name=F, size=10)
            cb = rs.cell(row=k, column=2, value=b)
            cb.font = Font(name=F, size=10, bold=True)
            cb.number_format = fmt
        k += 1
    k += 1
    rs.cell(row=k, column=1, value="LIMITES DOS DADOS").font = Font(name=F, size=10, bold=True, color=AZUL)
    for texto in (
        "RPV/precatório EXPEDIDO não quer dizer PAGO: pagamento aparece só como indício (alvará/depósito) na aba Por processo.",
        "Total do ofício = o que o ente devedor deve por aquele ofício: crédito + honorários lançados nele.",
        "Ofícios cancelados, reexpedidos, substituídos ou desmembrados ficam na aba RPVs (em cinza), mas não somam.",
        "RPV/precatório feito só no SEI/SAPRe e nunca juntado ao PJe não aparece como ofício; se houve decisão mandando "
        "expedir, ele está na aba 'Determinadas, sem ofício' (valor da decisão, que pode mudar com atualização/renúncia).",
        "Retrato da data de geração: RPVs posteriores exigem rodar de novo o robô.",
        "Aba Conferência: casos decididos na leitura do processo — conferir/validar e assinar na coluna 'Validado por'.",
    ):
        k += 1
        c = rs.cell(row=k, column=1, value="• " + texto)
        c.font = Font(name=F, size=9)
        c.alignment = Alignment(wrap_text=True)
        rs.row_dimensions[k].height = 26
    sem = [p["numero"] for p in procs if (estado.get(p["numero"]) or [None, ""])[1] == "sem acesso"]
    if sem:
        k += 2
        rs.cell(row=k, column=1, value="Não encontrados no PJe: " + ", ".join(sem)).font = Font(name=F, size=9)

    dest = caminho(cfg, "resultado")
    wb.save(dest)
    print("planilha gerada:", dest)
    print(f"RPV: {qtd(lambda d, c: d['especie'] == 'RPV')} ofícios em {procs_com('RPV')} processos, "
          f"R$ {soma(lambda d, c: d['especie'] == 'RPV'):,.2f} | Precatório: {qtd(lambda d, c: d['especie'] == 'Precatório')} "
          f"em {procs_com('Precatório')} processos, R$ {soma(lambda d, c: d['especie'] == 'Precatório'):,.2f} | "
          f"verificação: {dict(verif)}")


if __name__ == "__main__":
    main()
