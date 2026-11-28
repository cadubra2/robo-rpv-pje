"""Lê o conteúdo de um documento do PJe e diz se é ofício requisitório (RPV ou precatório),
extraindo os campos do modelo padrão do TJPI."""
import html
import io
import re

from pypdf import PdfReader

CABECALHO_REQ = re.compile(
    r"OF[ÍI]CIO\s+REQUISIT[ÓO]RIO|OF[ÍI]CIO\s+PRECAT[ÓO]RIO|REQUISI[ÇC][ÃA]O\s+DE\s+PEQUENO\s+VALOR"
    r"|OF[ÍI]CIO\s+DE\s+REQUISI[ÇC][ÃA]O"                      # modelo do SEI
    r"|REQUISITO\s*,?\s+(?:O\s+PAGAMENTO|POR\s+INTERM)", re.I)
CORPO_REQ = re.compile(
    r"REQUISITO\s*,?\s+(?:o\s+pagamento|por\s+interm)|VALOR\s+TOTAL\s+REQUISITADO|IDENTIFICA[ÇC][ÃA]O\s+DO\s+CREDOR",
    re.I)


def texto(dados):
    if dados[:4] == b"%PDF":
        try:
            t = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(dados)).pages)
        except Exception:
            t = ""
    else:
        bruto = dados.decode("utf-8", "replace")
        if bruto.count("�") > 20:
            bruto = dados.decode("latin-1", "replace")
        t = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", bruto)))
    return re.sub(r"\s+", " ", t).strip()


def _g(padrao, t, flags=re.I):
    m = re.search(padrao, t, flags)
    return m.group(1).strip(" .;:") if m else ""


def ler_valor(trecho):
    """Lê o primeiro valor em reais de um trecho tolerando 'R$.', 'R$ _', '1.813 , 13', '1. 126,41'.
    Devolve (valor, bem_formado)."""
    tok = re.search(r"\d[\d.,\s]*?,\s*\d{2}(?!\d)", trecho or "")
    if not tok:
        return None, False
    s = re.sub(r"\s", "", tok.group(0))
    # bem formado: 1.234,56 | 1234,56 | 5,347,97 (vírgula usada como milhar)
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})*,\d{2}|\d+,\d{2}", s):
        return float(re.sub(r"[.,]", "", s[:-3]) + "." + s[-2:]), True
    # mal formado (ex.: "3.22,13"): devolve a melhor leitura, marcada como não confiável
    return float(re.sub(r"[.,]", "", s[:-3]) + "." + s[-2:]), False


def valor_num(v):
    try:
        return float(re.sub(r"\s", "", v).replace(".", "").replace(",", "."))
    except (ValueError, AttributeError):
        return None


# ------------------------------------------------------------------ valor por extenso
_UNI = {"zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6,
        "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "dozes": 12, "treze": 13,
        "quatorze": 14, "catorze": 14, "quinze": 15, "dezesseis": 16, "dezasseis": 16, "dezessete": 17,
        "dezoito": 18, "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50,
        "cincoenta": 50, "sessenta": 60, "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100,
        "cento": 100, "duzentos": 200, "duzentas": 200, "trezentos": 300, "trezentas": 300,
        "quatrocentos": 400, "quatrocentas": 400, "quinhentos": 500, "quinhentas": 500,
        "seiscentos": 600, "seiscentas": 600, "setecentos": 700, "setessentos": 700, "setecentas": 700,
        "oitocentos": 800, "oitocentas": 800, "novecentos": 900, "novecentas": 900}


def extenso_para_num(s):
    """'dois mil setecentos e treze reais e oitenta e quatro centavos' -> 2713.84.
    Devolve None se aparecer palavra desconhecida (aí a checagem do extenso não é feita)."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[(),.;:]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # "um mil quinhentos e trinta e sete e tres centavos" (sem "reais"): o último "e <número> centavos" são os centavos
    if "centavo" in s and not re.search(r"\breai?s?\b|\breal\b", s):
        m = re.match(r"(.*)\be\s+((?:\w+\s+(?:e\s+)?)?\w+)\s+centavos?", s)
        if m:
            s = f"{m.group(1)} reais e {m.group(2)} centavos"
    # "... nove reais e quarenta e quatro reais": o 2º "reais" vale como centavos
    partes = re.split(r"\breais\b", s)
    if len(partes) == 3 and not partes[2].strip() and "centavo" not in s:
        s = f"{partes[0]} reais {partes[1]} centavos"
    palavras = s.split()
    if not palavras:
        return None
    reais, cent, grupo, atual, parte = 0, 0, 0, 0, "reais"
    total_reais = 0
    viu_numero = False
    for p in palavras:
        if p in ("e", "de"):
            continue
        if p in _UNI:
            atual += _UNI[p]
            viu_numero = True
        elif p == "mil":
            grupo += (atual or 1) * 1000
            atual = 0
            viu_numero = True
        elif p in ("milhao", "milhoes"):
            grupo += (atual or 1) * 1_000_000
            atual = 0
        elif p in ("real", "reais"):
            total_reais = grupo + atual
            grupo = atual = 0
            parte = "centavos"
        elif p in ("centavo", "centavos"):
            cent = grupo + atual
            grupo = atual = 0
            break
        else:
            return None
    if not viu_numero:
        return None
    if parte == "reais":                      # sem a palavra "reais"
        total_reais = grupo + atual
    return round(total_reais + cent / 100, 2)


def _valor_e_extenso(trecho):
    """Lê 'R$ 2.713,84 (dois mil ... centavos)' -> (valor, bem_formado, valor_extenso|None)."""
    v, bem = ler_valor(trecho)
    ext = None
    m = re.search(r"\d,\s*\d{2}\s*\)?\s*\(?\s*([A-Za-zÀ-ú ,]+?centavos?)", trecho or "", re.I)
    if not m:
        m = re.search(r"\d,\s*\d{2}\s*\)?\s*\(?\s*([A-Za-zÀ-ú ,]+?reais)\b", trecho or "", re.I)
    if m:
        ext = extenso_para_num(m.group(1))
    return v, bem, ext


def _depois(padrao, t, janela=220):
    """Trecho de texto logo depois do padrão (ou '')."""
    m = re.search(padrao, t, re.I)
    return t[m.end(): m.end() + janela] if m else ""


def _vazio_ate(trecho, parada):
    """Corta o trecho no próximo rótulo do formulário, para não ler o valor do campo seguinte."""
    m = re.search(parada, trecho, re.I)
    return trecho[:m.start()] if m else trecho


def ler_detalhes(t):
    """Todos os valores do ofício, por modelo. Cada valor vem com o trecho de onde foi lido.

    Modelos encontrados nos 540 ofícios do TJPI (04/11/2026):
      'pje'     formulário padrão do PJe (Valor bruto / Credor: ... Valor: / Honorários contratuais Beneficiário /
                Honorários Sucumbenciais Beneficiário)
      'sei'     ofício do SEI antigo (IDENTIFICAÇÃO DO CREDOR ... Nome completo ... Valor Atualizado)
      'sei_bp'  'Ofício Precatório de Beneficiário Principal' do SEI (itens 2.6.1, 4.1, 7.1, 7.2 ...)
    """
    d = {"modelo": "", "valor_bruto": None, "bruto_bem": None, "bruto_extenso": None,
         "valor_credor": None, "credor_extenso": None, "contrat_benef": "", "contrat_valor": None,
         "sucumb_benef": "", "sucumb_valor": None, "principal": None, "juros_mora": None,
         "juros_comp": None, "despesas": None, "trechos": {}}
    if re.search(r"Selecione\s+a\s+unidade\s+abaixo\s+pra\s+disponibilizar|SAPRe\s+-", t, re.I):
        # SAPRe (sistema de precatórios do TJPI, 2026): impressão do formulário web; total = 13.2 + 13.3 + 13.6
        d["modelo"] = "sapre"
        for chave, rot in (("principal", r"13\.2\.?\s+Valor\s+Principal\s+Corrigido\*?"),
                           ("juros_mora", r"13\.3\.?\s+Valor\s+dos\s+juros\*?"),
                           ("despesas", r"13\.6\.?\s+Valor\s+das\s+despesas\s+antecipadas/custas/multa")):
            tr = _depois(rot, t, 30)
            v, _ = ler_valor(_vazio_ate(tr, r"\s1\d\.\d|[A-Za-zÀ-ú]{3,}"))
            d[chave] = v
            if tr:
                d["trechos"][chave] = tr[:40]
        d["valor_bruto"] = round(sum(x or 0 for x in (d["principal"], d["juros_mora"], d["despesas"])), 2) or None
        d["bruto_bem"] = True
        tr = _depois(r"17\.1\.?\s+Valor\s+total\s+Requisitado\*?", t, 30)
        d["total_17_1"], _ = ler_valor(_vazio_ate(tr, r"[A-Za-zÀ-ú]{3,}")) if tr else (None, False)
        d["credor_bp"] = _g(r"8\.2\.?\s+Nome\s+do\s+benefici[áa]rio\s+principal\*?\s*(.+?)\s+8\.3", t)
        d["valor_credor"] = d["valor_bruto"]
        return d
    if re.search(r"4\.1\s+Nome\s+do\s+benefici[áa]rio\s+principal", t, re.I) or \
            re.search(r"Of[íi]cio\s+Precat[óo]rio\s+de\s+Benefici[áa]rio", t[:300], re.I):
        d["modelo"] = "sei_bp"
        num = r"([\d.]+,\d{2}|-)"
        for chave, rot in (("valor_bruto", r"7\.1\s+Valor\s+Bruto\s*:"), ("principal", r"7\.2\s+Valor\s+Principal\s+Corrigido\s*:"),
                           ("juros_mora", r"7\.5\.1\s+Valor\s+dos\s+juros\s+morat[óo]rios\s*:"),
                           ("juros_comp", r"7\.6\.1\s+Valor\s+dos\s+juros\s+compensat[óo]rios[^:]*:"),
                           ("despesas", r"7\.7\s+Valor\s+das\s+despesas[^:]*:"),
                           ("contrat_valor", r"2\.6\.1\s+Valor\s+destacado\s*:")):
            tr = _depois(rot, t, 40)
            v, bem = ler_valor(_vazio_ate(tr, r"\s[A-Za-zÀ-ú]{3,}"))
            d[chave] = v
            if chave == "valor_bruto":
                d["bruto_bem"] = bem
            if tr:
                d["trechos"][chave] = tr[:60]
        d["contrat_benef"] = _g(r"2\.6\.3\s+Nome\s+do\(a\)\s+benefici[áa]rio\(a\)\s+dos\s+honor[áa]rios\s+contratuais\s*:\s*(.+?)\s+2\.6\.4", t)
        d["contrat_benef"] = "" if d["contrat_benef"] in ("-", "") else d["contrat_benef"]
        d["credor_bp"] = _g(r"4\.1\s+Nome\s+do\s+benefici[áa]rio\s+principal\s*:\s*(.+?)\s+4\.2", t)
        d["cpf_bp"] = _g(r"4\.3\s+CPF/CNPJ\s+ou\s+RNE\s+N[ºo°]?\s*:\s*([\d./-]+)", t)
        d["data_base_bp"] = _g(r"7\.3\s+Data-base[^:]*:\s*(\d{2}/\d{2}/\d{4}|\d{2}/\d{4})", t)
        d["valor_credor"] = d["valor_bruto"]
        return d

    if re.search(r"IDENTIFICA[ÇC][ÃA]O\s+DO\s+CREDOR.{0,400}?Nome\s+completo", t, re.I):
        d["modelo"] = "sei"
        tr = _depois(r"VALOR\s+TOTAL\s+REQUISITADO.{0,400}?Valor\s+Total\s*:?", t, 160)
        d["valor_bruto"], d["bruto_bem"], d["bruto_extenso"] = _valor_e_extenso(tr)
        d["trechos"]["valor_bruto"] = tr[:80]
        tr = _depois(r"Valor\s+Atualizado\s*:", t, 120)
        d["valor_credor"], _, d["credor_extenso"] = _valor_e_extenso(_vazio_ate(tr, r"Banco\s+para"))
        d["trechos"]["valor_credor"] = tr[:80]
    else:
        d["modelo"] = "pje"
        tr = _depois(r"Valor\s+bruto\s*:", t, 220)
        tr = _vazio_ate(tr, r"At[ée]\s+o\s+limite|NATUREZA\s+DO")
        d["valor_bruto"], d["bruto_bem"], d["bruto_extenso"] = _valor_e_extenso(tr)
        d["trechos"]["valor_bruto"] = tr[:120]
        m_cred = re.search(r"Credor[a]?(?:\(a\))?\s*:.{0,160}?V\s?a\s?l\s?o\s?r(?:\s+Atualizado)?\s*:", t, re.I)
        if m_cred:
            tr = _vazio_ate(t[m_cred.end(): m_cred.end() + 220], r"Data[\s-]*base|CPF")
            d["valor_credor"], _, d["credor_extenso"] = _valor_e_extenso(tr)
            d["trechos"]["valor_credor"] = tr[:120]

    # honorários (modelos pje e sei)
    for chave, rot in (("contrat", r"Honor[áa]rios\s+contratuais\s+Benefici[áa]rio\s*:"),
                       ("sucumb", r"Honor[áa]rios\s+(?:Sucumbenciais|de\s+sucumb[êe]ncia)\s+Benefici[áa]rio\s*:")):
        m = re.search(rot, t, re.I)
        if not m:
            continue
        bloco = _vazio_ate(t[m.end(): m.end() + 400],
                           r"Penhora\s+ou|Perito\s+Benefici|Honor[áa]rios\s+(?:Sucumb|de\s+sucumb|contratuais)|IN?DENTIFICA[ÇC][ÃA]O\s+DO\s+DEVEDOR")
        nome = re.split(r"\s*\(?ADVOGAD|\s+CPF|\s+OAB|\s+Valor", bloco, maxsplit=1, flags=re.I)[0].strip(" .;:-/")
        mv = re.search(r"Valor\s*:\s*(.{0,140})", bloco, re.I)
        v = None
        if mv:
            tv = _vazio_ate(mv.group(1), r"Data[\s-]*base")
            v, _, _ = _valor_e_extenso(tv)
        d[chave + "_benef"] = nome if re.search(r"[A-Za-z]{3}", nome) else ""
        d[chave + "_valor"] = v
        d["trechos"][chave] = bloco[:160]
    return d


def ler_requisitorio(t, tipo_explicito=False):
    """Devolve dict com os campos se o texto for ofício requisitório expedido pelo juízo; senão None.
    tipo_explicito=True quando o PJe já classificou o documento como RPV/precatório."""
    cabeca = t[:4000]
    if not CABECALHO_REQ.search(cabeca):
        return None
    # petições de advogado também falam em "ofício requisitório": exige documento do tribunal
    if not tipo_explicito and not re.search(r"PODER\s+JUDICI[ÁA]RIO|TRIBUNAL\s+DE\s+JUSTI[ÇC]A", t[:600], re.I):
        return None
    # precisa ter o corpo do ofício (certidões, comunicações e cópias só citam a RPV)
    if not CORPO_REQ.search(t):
        return None
    if re.search(r"O\s+referido\s+[ée]\s+verdade|Dou\s+f[ée]", t, re.I) and not re.search(
            r"VALOR\s+TOTAL\s+REQUISITADO|IDENTIFICA[ÇC][ÃA]O\s+DO\s+CREDOR", t, re.I):
        return None
    # espécie: primeiro pelo título do ofício; depois pelo inciso do art. 535, §3º; por fim pelo prazo de 2 meses
    titulo = cabeca[:1500]
    if re.search(r"OF[ÍI]CIO\s+(?:DE\s+REQUISI[ÇC][ÃA]O\s+DE\s+|REQUISIT[ÓO]RIO\s+DE\s+)?PRECAT[ÓO]RIO", titulo, re.I):
        especie = "Precatório"
    elif re.search(r"PEQUENO\s+VALOR|\bRPV\b", titulo, re.I):
        especie = "RPV"
    elif re.search(r"535,?\s*§\s*3[º°o]?,?\s*inciso\s+I\b(?!I)", cabeca, re.I):
        especie = "Precatório"
    else:
        especie = "RPV"
    obs = _g(r"OBSERVA[ÇC][ÕO]ES\s+ADICIONAIS(.*?)(?:Local\s+e\s+data|$)", t)
    NUM = r"(\d{1,3}(?:\.\d{3})*,\s?\d{2}|\d+,\s?\d{2})"
    VALOR = r"V\s?a\s?l\s?o\s?r(?:\s+Atualizado)?\s*:"   # o HTML às vezes quebra a palavra ("Va lor")
    m_cred = re.search(r"Credor[a]?(?:\(a\))?\s*:\s*([^:]{2,120}?)\s+" + VALOR, t, re.I)
    if not m_cred:
        # "Credor: NOME - CPF: 000.000.000-00 Valor:" e "Credor: NOME CPF/CNPJ do Beneficiário: ... Valor Atualizado:"
        # (o ':' do CPF quebrava a regra acima); o nome não pode começar pelo rótulo "Valor"
        m_cred = re.search(r"Credor[a]?(?:\(a\))?\s*:\s*(?!V\s?a\s?l\s?o\s?r)([^:]{2,120}?\s*[-,]?\s*CPF[^:]{0,40}:"
                           r"[^:]{0,160}?(?::[^:]{0,60}?)?)\s+" + VALOR, t, re.I)
    credor = re.split(r"\s*[-,]?\s+CPF", m_cred.group(1), flags=re.I)[0].strip(" .;:-") if m_cred else ""
    cpf = ""
    if m_cred:
        # primeiro CPF/CNPJ depois do nome do credor; se o campo estiver vazio, fica vazio
        # (não pula para o CPF do procurador, que vem logo depois)
        # Aceita "CPF/CNPJ:", "CPF:" e "CPF 000..." (04/11/2026: a regra antiga exigia "CPF/CNPJ:" e, quando o campo
        # do credor dizia só "CPF:", pegava o CPF do procurador). Procura só até o rótulo "Procurador".
        rot = r"CPF(?:\s*/\s*CNPJ)?(?:\s+do\s+Benefici[áa]rio)?\s*:?\s*([\d][\d./ -]{9,19}\d)?"
        dentro = re.search(rot, m_cred.group(1), re.I)       # "Credor: NOME - CPF: 000... Valor:"
        depois = t[m_cred.end():m_cred.end() + 900]
        depois = re.split(r"(?i)Procurador", depois, maxsplit=1)[0]
        m_cpf = dentro if dentro and dentro.group(1) else re.search(rot, depois, re.I)
        cpf = re.sub(r"\s", "", m_cpf.group(1)) if m_cpf and m_cpf.group(1) else ""
    # ofício só de honorários de sucumbência: o nome vem como "Beneficiário"
    benef = _g(r"Honor[áa]rios\s+(?:Sucumbenciais|de\s+sucumb[êe]ncia)\s+Benefici[áa]rio\s*:\s*"
               r"([^:]{2,120}?)\s+(?:\(ADVOGADO\)\s+)?(?:CPF|OAB|Valor)", t)
    # modelo do SEI: "IDENTIFICAÇÃO DO CREDOR ... Nome completo: X CPF/CNPJ do Beneficiário: 000..."
    if not credor:
        m_sei = re.search(r"IDENTIFICA[ÇC][ÃA]O\s+DO\s+CREDOR.{0,400}?Nome\s+completo\s*:\s*([^:]{2,120}?)\s+CPF", t, re.I)
        if m_sei:
            credor = m_sei.group(1).strip(" .;:-")
            m_cpf = re.search(r"CPF/CNPJ\s+do\s+Benefici[áa]rio\s*:\s*([\d][\d./ -]{9,19}\d)?", t[m_sei.end() - 4:m_sei.end() + 200], re.I)
            cpf = re.sub(r"\s", "", m_cpf.group(1)) if m_cpf and m_cpf.group(1) else ""
    # SAPRe (2026): "8.2. Nome do beneficiário principal* NOME 8.3." e "8.1 ... CPF/CNPJ ou RNE Nº* 000"
    if not credor:
        m_sp = re.search(r"8\.2\.?\s+Nome\s+do\s+benefici[áa]rio\s+principal\*?\s*(.+?)\s+8\.3", t, re.I)
        if m_sp:
            credor = m_sp.group(1).strip(" .;:-")
            cpf = _g(r"CPF/CNPJ\s+ou\s+RNE\s+N[ºo°]\*?\s*(\d{11,14})", t)
    # modelo SEI "Ofício Precatório de Beneficiário Principal": 4.1 nome, 4.3 CPF
    if not credor:
        m_bp = re.search(r"4\.1\s+Nome\s+do\s+benefici[áa]rio\s+principal\s*:\s*(.+?)\s+4\.2", t, re.I)
        if m_bp:
            credor = m_bp.group(1).strip(" .;:-")
            cpf = _g(r"4\.3\s+CPF/CNPJ\s+ou\s+RNE\s+N[ºo°]?\s*:\s*([\d./-]+)", t)
    so_honorarios = not credor and bool(benef)
    if so_honorarios:
        credor = benef
        cpf = _g(r"Honor[áa]rios\s+(?:Sucumbenciais|de\s+sucumb[êe]ncia)\s+Benefici[áa]rio\s*:.{0,160}?"
                 r"CPF[^\d]{0,12}([\d./-]{11,20})", t)
    # valor bruto; se vier mal escrito (ex.: "3.22,13"), usa o valor do campo do credor
    v_bruto, bem = ler_valor(_g(r"Valor\s+bruto\s*:\s*(.{0,40})", t))
    v_cred, _ = ler_valor(t[m_cred.end():m_cred.end() + 40] if m_cred else "")
    if v_cred is None and so_honorarios:
        v_cred, _ = ler_valor(_g(r"Honor[áa]rios\s+(?:Sucumbenciais|de\s+sucumb[êe]ncia)\s+Benefici[áa]rio\s*:"
                                 r".{0,160}?Valor\s*:\s*(.{0,40})", t))
    if v_bruto is None:   # modelo do SEI: "Valor Total R$ 25.846,20" / "Valor principal: R$ ..."
        v_bruto, bem = ler_valor(_g(r"VALOR\s+TOTAL\s+REQUISITADO.{0,400}?Valor\s+Total\s*:?\s*(.{0,40})", t)
                                 or _g(r"Valor\s+principal\s*:\s*(.{0,40})", t))
    valor = v_bruto if (v_bruto is not None and bem) else (v_cred if v_cred is not None else v_bruto)
    return {
        "especie": especie,
        "oficio_num": _g(r"OF[ÍI]CIO\s+(?:REQUISIT[ÓO]RIO|PRECAT[ÓO]RIO|DE\s+REQUISI[ÇC][ÃA]O\s+DE\s+"
                         r"(?:PRECAT[ÓO]RIO|PEQUENO\s+VALOR))\s*N?\s*[°º.o]*\s*(\d+(?:/\d+)?)", t),
        "valor": valor,
        "credor": credor,
        "cpf_credor": cpf,
        "devedor": _g(r"Ente\s+devedor\s*:\s*(.+?)\s+CNPJ", t),
        "data_base": _g(r"Data-base\s+para\s+efeito\s+de\s+atualiza[çc][ãa]o\s+monet[áa]ria\s+do\s+valor\s*"
                        r"(?:\([^)]*\))?\s*:\s*(\d{2}/\d{2}/\d{4}|\d{2}/\d{4})", t),
        "honorarios": "Sim" if so_honorarios or re.search(r"HONOR[ÁA]RIOS", obs, re.I) else "Não",
        "local_data": _g(r"Local\s+e\s+data:\s*(.+?\d{4})", t),
    }
