"""Confere, linha a linha, cada ofício de RPV/precatório já baixado e grava o resultado na tabela `conferencia`.

Para cada ofício:
  C1  coerência interna: o "Valor bruto" tem de fechar com os campos (credor, honorários contratuais,
      sucumbência; no modelo SEI de precatório, principal + juros + despesas). A regra que fechar define
      o TOTAL do ofício (o que o ente devedor deve pagar por ele).
  C2  número = valor por extenso (quando o ofício traz o extenso).
  C3  o total aparece escrito no texto do ofício.
  C4  credor, devedor e total presentes; nº do ofício, data-base e CPF: aviso só se o documento tem o campo
      preenchido e a leitura não pegou.
  C5  espécie coerente com o modelo (precatório do SEI x RPV com prazo de 2 meses).
Depois, por processo + credor:
  cópia (mesmo texto), reexpedição (mesmo valor) e valor diferente para o mesmo credor (CONFERIR,
  salvo quando o ofício posterior diz que substitui/retifica o anterior).

Decisões tomadas na conferência manual (humano no circuito) ficam num JSON por id do documento
(`[arquivos] decisoes_conferencia` no config) e são aplicadas por cima do automático.

Uso:  python conferir.py            (grava a tabela `conferencia` no banco de estado e mostra o resumo)
"""
import collections
import hashlib
import json
import os
import re
import sys
import unicodedata

from comum import banco, caminho, config
from leitura import ler_detalhes, texto

TOL = 0.02
# maior benefício do RGPS (teto da RPV estadual do Piauí pela Lei 6.009/2010), por ano
TETO_RGPS = {"2019": 5839.45, "2020": 6101.06, "2021": 6433.57, "2022": 7087.22, "2023": 7507.49,
             "2024": 7786.02, "2025": 8157.41, "2026": 8475.55}
SUBSTITUI = re.compile(r"(?i)reexpedi|retifica|substitu|cancelamento|cancela\s+o\s+of|em\s+substitui|"
                       r"Lei\s+Complementar\s+(?:Estadual\s+)?n?[ºo°]?\s*319|LC\s*n?[ºo°]?\s*319")


def igual(a, b):
    return a is not None and b is not None and abs(a - b) <= TOL


def brl(v):
    return "—" if v is None else f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def norm_nome(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z ]", " ", s).split())


def total_e_composicao(d):
    """(total, composição, problema|None)."""
    vb, vc, hc, hs = d["valor_bruto"], d["valor_credor"], d["contrat_valor"], d["sucumb_valor"]
    if d["modelo"] == "sapre":
        if d["principal"] is None:
            return None, "", "SAPRe sem valor principal (item 13.2)"
        if d.get("total_17_1") is not None and not igual(d["total_17_1"], vb):
            return vb, "", f"SAPRe: principal + juros + despesas {brl(vb)} ≠ valor total requisitado (17.1) {brl(d['total_17_1'])}"
        return vb, "total = principal + juros + despesas (itens 13.2, 13.3 e 13.6 do SAPRe)", None
    if d["modelo"] == "sei_bp":
        partes = [d["principal"], d["juros_mora"], d["juros_comp"], d["despesas"]]
        soma = round(sum(x or 0 for x in partes), 2)
        if vb is None:
            return None, "", "precatório SEI sem valor bruto (item 7.1)"
        if igual(vb, soma):
            return vb, "bruto = principal + juros + despesas (itens 7.1 a 7.7)", None
        return vb, "", f"valor bruto {brl(vb)} ≠ principal + juros + despesas {brl(soma)} (itens 7.2 a 7.7)"
    if vb is None or d["bruto_bem"] is False:
        # sem valor bruto (ou mal escrito): só aceita se houver um único valor no ofício
        valores = [x for x in (vc, hc, hs) if x is not None]
        motivo_vb = "valor bruto em branco" if vb is None else f"valor bruto mal escrito ({d['trechos'].get('valor_bruto', '').strip()[:30]})"
        if len(valores) == 1:
            return valores[0], f"{motivo_vb}; total = único valor do ofício", None
        if not valores:
            return None, "", "ofício sem nenhum valor preenchido"
        return None, "", f"{motivo_vb} e há mais de um valor no ofício"
    opc = [("bruto = credor", vc), ("bruto = sucumbência (ofício só de honorários)", hs),
           ("bruto = honorários contratuais (ofício só de honorários)", hc if vc is None else None),
           ("bruto = credor + honorários contratuais", (vc + hc) if vc is not None and hc is not None else None),
           ("bruto = credor + sucumbência", (vc + hs) if vc is not None and hs is not None else None),
           ("bruto = credor + contratuais + sucumbência",
            (vc + hc + hs) if None not in (vc, hc, hs) else None)]
    hits = [n for n, v in opc if igual(vb, v)]
    if not hits:
        if vc is None and hc is None and hs is None:
            return vb, "só o valor bruto preenchido (demais campos em branco)", None
        return vb, "", (f"valor bruto {brl(vb)} não fecha com os campos: credor {brl(vc)}, "
                        f"contratuais {brl(hc)}, sucumbência {brl(hs)}")
    if hits[0] == "bruto = credor" and hc is not None:
        return vb, "", (f"valor bruto = valor do credor ({brl(vb)}) e há honorários contratuais de {brl(hc)}: "
                        "não está claro se estão dentro ou fora do total")
    return vb, hits[0], None


def campo_preenchido(rotulo, t):
    """True se depois do rótulo do formulário vem um dado (dígito) antes do próximo rótulo."""
    m = re.search(rotulo, t, re.I)
    return bool(m and re.match(r"\s*[:.]?\s*(?:R\$\s*)?\d", t[m.end(): m.end() + 25]))


def conferir_um(row, t):
    (numero, grau, numero_doc, id_, data, especie, oficio, valor_ant, credor, cpf, devedor, data_base, arq) = row
    d = ler_detalhes(t)
    falhas, avisos = [], []
    total, comp, prob = total_e_composicao(d)
    if prob:
        falhas.append("C1 " + prob)
    # C2 extenso
    for k, e, nome in (("valor_bruto", "bruto_extenso", "valor bruto"), ("valor_credor", "credor_extenso", "valor do credor")):
        if d[e] is not None and d[k] is not None and not igual(d[k], d[e]):
            falhas.append(f"C2 {nome}: número {brl(d[k])} ≠ extenso {brl(d[e])}")
    # C3 total escrito no texto (o SAPRe não escreve o total, só as parcelas, que já foram lidas do texto)
    if total is not None and d["modelo"] != "sapre":
        alvo = f"{total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        so_dig = re.sub(r"\D", "", alvo)
        if alvo not in t and so_dig not in re.sub(r"[^\d]", "", t):
            falhas.append(f"C3 o total {brl(total)} não aparece escrito no ofício")
    # C4 campos
    if d["modelo"] == "sei_bp":
        credor = credor or d.get("credor_bp", "")
        cpf = cpf or d.get("cpf_bp", "")
        data_base = data_base or d.get("data_base_bp", "")
    if not credor:
        falhas.append("C4 credor não identificado")
    if not devedor and not re.search(r"(?i)Ente\s+devedor\s*:\s*\w|Entidade\s+devedora[^:]*:\s*\w", t):
        falhas.append("C4 devedor não identificado")
    if total is None and not prob:
        falhas.append("C4 sem valor")
    if not oficio and campo_preenchido(r"OF[ÍI]CIO\s+(?:REQUISIT[ÓO]RIO|PRECAT[ÓO]RIO)\s*N[°º.o]*", t):
        avisos.append("nº do ofício no documento não foi lido")
    if not data_base and campo_preenchido(r"Data-base\s+para\s+efeito\s+de\s+atualiza[çc][ãa]o\s+monet[áa]ria\s+do\s+valor\s*(?:\([^)]*\))?", t):
        avisos.append("data-base no documento não foi lida")
    # C5 espécie x modelo
    dois_meses = re.search(r"(?i)prazo\s+de\s+(?:2|dois)\s*\(?\s*(?:dois)?\s*\)?\s*mes", t)
    if d["modelo"] == "sei_bp" and especie != "Precatório":
        falhas.append("C5 modelo de precatório do SEI, mas a espécie gravada é RPV")
    if especie == "Precatório" and dois_meses:
        falhas.append("C5 espécie Precatório, mas o ofício fixa prazo de 2 meses (próprio de RPV)")
    # teto da RPV estadual (Lei PI 6.009/2010): maior benefício do RGPS no ano da expedição
    teto = TETO_RGPS.get((data or "")[:4])
    if especie == "RPV" and total is not None and teto and total > teto + TOL:
        avisos.append(f"C5 RPV de {brl(total)} acima do teto de {(data or '')[:4]} ({brl(teto)}, Lei PI 6.009/2010)")
    return {
        "numero": numero, "grau": grau, "numero_doc": numero_doc, "id": id_, "data": data, "especie": especie,
        "oficio": oficio, "credor": credor, "cpf": cpf, "data_base": data_base, "modelo": d["modelo"],
        "valor_bruto": d["valor_bruto"], "valor_credor": d["valor_credor"],
        "contrat_benef": d["contrat_benef"], "contrat_valor": d["contrat_valor"],
        "sucumb_benef": d["sucumb_benef"], "sucumb_valor": d["sucumb_valor"],
        "total": total, "composicao": comp, "falhas": falhas, "avisos": avisos,
        "hash": hashlib.sha1(re.sub(r"\s+", " ", t).encode()).hexdigest(), "texto": t, "arquivo": arq,
        "valor_antigo": valor_ant,
    }


def duplicidades(linhas):
    """Marca conta/conta_motivo por processo + credor, em ordem de data."""
    grupos = collections.defaultdict(list)
    for r in linhas:
        # pelo nome: o CPF gravado pela leitura antiga às vezes é o do cliente num ofício de honorários
        chave_cred = norm_nome(r["credor"]) or re.sub(r"\D", "", r["cpf"] or "") or f"sem-credor-{r['id']}"
        grupos[(r["numero"], r["especie"], chave_cred)].append(r)
    for (numero, _, _), g in grupos.items():
        g.sort(key=lambda x: (x["data"] or "", x["id"]))
        vistos_hash, vistos_total = {}, {}
        for pos, r in enumerate(g):
            # linha já decidida na conferência manual: não é alterada; se conta, serve de referência
            if r.get("dec_conta"):
                r["conta"] = r["dec_conta"]
                r["conta_motivo"] = ""
                if r["dec_conta"] == "Sim":
                    vistos_hash[r["hash"]] = r["id"]
                    if r["total"] is not None:
                        vistos_total[r["total"]] = r["id"]
                continue
            r["conta"], r["conta_motivo"] = "Sim", ""
            if r["hash"] in vistos_hash:
                r["conta"], r["conta_motivo"] = "Não", f"cópia idêntica do documento {vistos_hash[r['hash']]}"
                continue
            vistos_hash[r["hash"]] = r["id"]
            if r["total"] is not None and any(igual(r["total"], v) for v in vistos_total):
                ant = next(i for v, i in vistos_total.items() if igual(r["total"], v))
                r["conta"], r["conta_motivo"] = "Não", f"reexpedição (mesmo credor e valor do documento {ant})"
                continue
            if r["total"] is not None and vistos_total:
                antes = [x for x in g[:pos] if x["conta"] == "Sim" and x["total"] is not None and not x.get("dec_conta")]
                if antes:
                    if SUBSTITUI.search(r["texto"]):
                        for x in antes:
                            x["conta"] = "Não"
                            x["conta_motivo"] = (f"substituído pelo documento {r['id']} de {r['data'][:8]} "
                                                 f"(que fala em reexpedição/retificação)")
                    else:
                        msg = ("C6 mesmo credor com outro valor no processo: "
                               + "; ".join(f"{brl(x['total'])} (doc {x['id']}, {x['data'][:8]})" for x in antes))
                        r["falhas"].append(msg)
                        for x in antes:
                            x["falhas"].append(f"C6 mesmo credor com outro valor depois: {brl(r['total'])} (doc {r['id']})")
            vistos_total[r["total"]] = r["id"]


def arquivo_decisoes(cfg):
    return caminho(cfg, "decisoes_conferencia") if cfg["arquivos"].get("decisoes_conferencia") else ""


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cfg = config()
    con = banco(cfg)
    con.execute("""CREATE TABLE IF NOT EXISTS conferencia (
        numero TEXT, grau TEXT, numero_doc TEXT, id TEXT, modelo TEXT, valor_bruto REAL, valor_credor REAL,
        contrat_benef TEXT, contrat_valor REAL, sucumb_benef TEXT, sucumb_valor REAL, total REAL, composicao TEXT,
        conta TEXT, conta_motivo TEXT, verificacao TEXT, motivos TEXT, avisos TEXT, justificativa TEXT, trecho TEXT,
        credor TEXT, cpf TEXT, data_base TEXT, PRIMARY KEY (numero_doc, grau, id))""")
    rows = con.execute("SELECT numero, grau, numero_doc, id, data, especie, oficio_num, valor, credor, cpf_credor, "
                       "devedor, data_base, arquivo FROM documentos WHERE acao IN ('rpv','precatório') "
                       "ORDER BY numero, data").fetchall()
    linhas = []
    for row in rows:
        arq = row[-1]
        if not arq or not os.path.exists(arq):
            print("ARQUIVO SUMIU:", row[:4])
            continue
        linhas.append(conferir_um(row, texto(open(arq, "rb").read())))
    arq_dec = arquivo_decisoes(cfg)
    decisoes = json.load(open(arq_dec, encoding="utf-8")) if arq_dec and os.path.exists(arq_dec) else {}
    # decisões manuais valem antes da análise de duplicidade (total, credor e se conta)
    for r in linhas:
        dec = decisoes.get(r["id"])
        if dec:
            r["total"] = dec.get("total", r["total"])
            r["credor"] = dec.get("credor", r["credor"])
            r["dec_conta"] = dec.get("conta")
            r["hash"] = hashlib.sha1((r["hash"] + r["id"]).encode()).hexdigest()
    duplicidades(linhas)

    con.execute("DELETE FROM conferencia")
    cont = collections.Counter()
    for r in linhas:
        dec = decisoes.get(r["id"])
        if dec:
            verif = "Conferido manualmente"
            r["total"] = dec.get("total", r["total"])
            r["conta"] = dec.get("conta", r["conta"])
            r["conta_motivo"] = dec.get("conta_motivo", r["conta_motivo"] if r["conta"] == "Não" else "")
            r["credor"] = dec.get("credor", r["credor"])
            just, trecho = dec.get("justificativa", ""), dec.get("trecho", "")
        else:
            verif = "CONFERIR" if r["falhas"] else "OK automático"
            just = trecho = ""
        cont[verif] += 1
        con.execute("INSERT INTO conferencia VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (r["numero"], r["grau"], r["numero_doc"], r["id"], r["modelo"], r["valor_bruto"],
                     r["valor_credor"], r["contrat_benef"], r["contrat_valor"], r["sucumb_benef"], r["sucumb_valor"],
                     r["total"], r["composicao"], r["conta"], r["conta_motivo"], verif, " | ".join(r["falhas"]),
                     " | ".join(r["avisos"]), just, trecho, r["credor"], r["cpf"], r["data_base"]))
        # completa no cadastro principal o credor/CPF/data-base que a leitura antiga não pegou (modelo SEI)
        con.execute("UPDATE documentos SET credor=CASE WHEN credor IS NULL OR credor='' THEN ? ELSE credor END, "
                    "cpf_credor=CASE WHEN cpf_credor IS NULL OR cpf_credor='' THEN ? ELSE cpf_credor END, "
                    "data_base=CASE WHEN data_base IS NULL OR data_base='' THEN ? ELSE data_base END "
                    "WHERE numero_doc=? AND grau=? AND id=?",
                    (r["credor"], r["cpf"], r["data_base"], r["numero_doc"], r["grau"], r["id"]))
    con.commit()

    print(f"{len(linhas)} ofícios conferidos:")
    for k, v in cont.most_common():
        print(f"  {v:4}  {k}")
    motivos = collections.Counter(f.split(" ")[0] for r in linhas if not decisoes.get(r["id"]) for f in r["falhas"])
    print("Falhas por checagem:", dict(motivos))
    print("Conta no total:", dict(collections.Counter(r["conta"] for r in linhas)))
    mudou = [r for r in linhas if r["total"] is not None and r["valor_antigo"] is not None
             and not igual(r["total"], r["valor_antigo"])]
    print(f"Total da conferência diferente do valor lido pelo robô: {len(mudou)}")
    if "-v" in argv:
        for r in linhas:
            if r["falhas"] and not decisoes.get(r["id"]):
                print(f"\n{r['numero']} doc {r['id']} {r['data'][:8]} {r['especie']} {r['credor'][:30]} total {brl(r['total'])}")
                for f in r["falhas"]:
                    print("    -", f)


if __name__ == "__main__":
    main()
