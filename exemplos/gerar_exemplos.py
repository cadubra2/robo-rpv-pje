"""Gera os dados FICTÍCIOS da demonstração: o PDF com a lista de processos e as respostas do MNI.

Tudo aqui é inventado: processos, partes, advogados, CPFs, CNPJs e valores. Os números de processo
têm dígito verificador 00, que o algoritmo do CNJ nunca gera (não coincidem com processo real).
O que é real é só o FORMATO: o envelope SOAP do MNI 2.2.2 e o modelo de ofício requisitório do PJe.

Uso:  python exemplos/gerar_exemplos.py      (regrava exemplos/processos_exemplo.pdf e exemplos/mni/*.xml)
"""
import base64
import os
from xml.sax.saxutils import escape, quoteattr

AQUI = os.path.dirname(os.path.abspath(__file__))
PASTA_MNI = os.path.join(AQUI, "mni")


# ------------------------------------------------------------------ documentos de identificação fictícios
def cpf(base9):
    """CPF com dígitos verificadores corretos a partir de 9 dígitos inventados."""
    d = [int(c) for c in base9]
    for n in (10, 11):
        s = sum(v * p for v, p in zip(d, range(n, 1, -1)))
        d.append(0 if s % 11 < 2 else 11 - s % 11)
    t = "".join(map(str, d))
    return f"{t[:3]}.{t[3:6]}.{t[6:9]}-{t[9:]}"


def cnpj(base12):
    d = [int(c) for c in base12]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        s = sum(v * p for v, p in zip(d, pesos))
        d.append(0 if s % 11 < 2 else 11 - s % 11)
    t = "".join(map(str, d))
    return f"{t[:2]}.{t[2:5]}.{t[5:8]}/{t[8:12]}-{t[12:]}"


ESTADO = ("ESTADO DO PIAUÍ", cnpj("112223330001"))
MUNICIPIO = ("MUNICÍPIO DE CIDADE EXEMPLO", cnpj("445556660001"))
ADV1 = ("ANA PAULA SOUZA", "PI000101")
ADV2 = ("JOAO PEREIRA LIMA", "PI000202")


# ------------------------------------------------------------------ modelos de documento (texto)
def oficio_rpv(numero, vara, of_num, credor, cpf_cred, bruto, bruto_ext, valor_cred, valor_cred_ext, devedor,
               data_base, local_data, contratuais=None, sucumbencia=None, obs=""):
    """Ofício requisitório de pequeno valor no modelo do formulário do PJe (em HTML, como o TJPI gera)."""
    hon = ""
    if contratuais:
        hon += (f"<p>Honorários contratuais Beneficiário: {contratuais[0]} (ADVOGADO) OAB {contratuais[1]} "
                f"Valor: R$ {contratuais[2]} ({contratuais[3]})</p>")
    if sucumbencia:
        hon += (f"<p>Honorários Sucumbenciais Beneficiário: {sucumbencia[0]} (ADVOGADO) OAB {sucumbencia[1]} "
                f"Valor: R$ {sucumbencia[2]} ({sucumbencia[3]})</p>")
    return f"""<html><body>
<p><b>PODER JUDICIÁRIO</b></p>
<p>TRIBUNAL DE JUSTIÇA DO ESTADO DO PIAUÍ</p>
<p>{vara}</p>
<p><b>OFÍCIO REQUISITÓRIO Nº {of_num} - REQUISIÇÃO DE PEQUENO VALOR</b></p>
<p>Processo nº {numero}</p>
<p>Senhor(a) Representante do ente devedor,</p>
<p>REQUISITO o pagamento da quantia abaixo discriminada, no prazo de 2 (dois) meses contados da entrega
desta requisição, nos termos do art. 535, § 3º, inciso II, do Código de Processo Civil.</p>
<p>Valor bruto: R$ {bruto} ({bruto_ext})</p>
<p>NATUREZA DO CRÉDITO: Alimentar</p>
<p>Credor: {credor} Valor: R$ {valor_cred} ({valor_cred_ext}) CPF/CNPJ: {cpf_cred}</p>
<p>Procurador: {ADV1[0]} OAB {ADV1[1]}</p>
{hon}
<p>IDENTIFICAÇÃO DO DEVEDOR</p>
<p>Ente devedor: {devedor[0]} CNPJ: {devedor[1]}</p>
<p>Data-base para efeito de atualização monetária do valor: {data_base}</p>
<p>OBSERVAÇÕES ADICIONAIS: {obs or "Nada a observar."}</p>
<p>Local e data: {local_data}</p>
<p>Juiz(a) de Direito (assinado eletronicamente)</p>
</body></html>"""


def oficio_precatorio_linhas(numero, vara, of_num, credor, cpf_cred, valor, valor_ext, devedor, data_base, local_data):
    """Ofício de precatório (vai como PDF, para exercitar a leitura de PDF)."""
    return [
        "PODER JUDICIÁRIO",
        "TRIBUNAL DE JUSTIÇA DO ESTADO DO PIAUÍ",
        vara,
        f"OFÍCIO PRECATÓRIO Nº {of_num}",
        f"Processo nº {numero}",
        "Excelentíssimo(a) Senhor(a) Presidente do Tribunal de Justiça,",
        "REQUISITO o pagamento do crédito abaixo, para inclusão no orçamento do ente devedor,",
        "nos termos do art. 100 da Constituição e do art. 535, § 3º, inciso I, do CPC.",
        f"Valor bruto: R$ {valor} ({valor_ext})",
        "NATUREZA DO CRÉDITO: Comum",
        f"Credor: {credor} Valor: R$ {valor} ({valor_ext}) CPF/CNPJ: {cpf_cred}",
        f"Procurador: {ADV1[0]} OAB {ADV1[1]}",
        "IDENTIFICAÇÃO DO DEVEDOR",
        f"Ente devedor: {devedor[0]} CNPJ: {devedor[1]}",
        f"Data-base para efeito de atualização monetária do valor: {data_base}",
        "OBSERVAÇÕES ADICIONAIS: Nada a observar.",
        f"Local e data: {local_data}",
    ]


def html(paragrafos):
    return "<html><body>" + "".join(f"<p>{p}</p>" for p in paragrafos) + "</body></html>"


# ------------------------------------------------------------------ PDF mínimo (sem dependências)
def pdf_simples(linhas, titulo="Documento"):
    """PDF de uma ou mais páginas com texto em Helvetica (WinAnsi). Suficiente para o pypdf extrair."""
    paginas = [linhas[i:i + 50] for i in range(0, len(linhas), 50)] or [[]]

    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objetos = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
               3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"}
    kids, prox = [], 4
    for pag in paginas:
        corpo = "BT /F1 10 Tf 14 TL 50 800 Td " + " ".join(f"({esc(l)}) Tj T*" for l in pag) + " ET"
        dados = corpo.encode("cp1252")
        objetos[prox] = b"<< /Length %d >>\nstream\n" % len(dados) + dados + b"\nendstream"
        objetos[prox + 1] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                             b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % prox)
        kids.append(prox + 1)
        prox += 2
    objetos[2] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(f"{k} 0 R" for k in kids).encode(), len(kids))
    objetos[prox] = b"<< /Title (" + esc(titulo).encode("cp1252") + b") /Producer (gerar_exemplos.py) >>"
    info = prox
    saida = bytearray(b"%PDF-1.4\n")
    pos = {}
    for n in sorted(objetos):
        pos[n] = len(saida)
        saida += b"%d 0 obj\n" % n + objetos[n] + b"\nendobj\n"
    xref = len(saida)
    saida += b"xref\n0 %d\n0000000000 65535 f \n" % (max(objetos) + 1)
    for n in range(1, max(objetos) + 1):
        saida += b"%010d 00000 n \n" % pos[n]
    saida += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (max(objetos) + 1, info, xref)
    return bytes(saida)


# ------------------------------------------------------------------ o cenário
TIPOS = {
    "57": "Ofício", "60": "Petição", "62": "Sentença", "64": "Decisão", "65": "Despacho",
    "317": "Ofício Requisitório de Precatório", "14427": "Ofício Requisitório de RPV",
    "1000109": "Alvará", "709": "Comprovante de Depósito Judicial", "7": "Petição Inicial",
}


def mov(data, descricao, complemento="", docs=(), codigo="60"):
    return {"data": data, "descricao": descricao, "complemento": complemento, "docs": list(docs), "codigo": codigo}


def doc(id_, tipo, descricao, data, conteudo=None, mimetype="text/html"):
    return {"id": id_, "tipo": tipo, "descricao": descricao, "data": data, "conteudo": conteudo, "mimetype": mimetype}


def _cenario():
    p1, p2, p3, p4 = ("0800101-00.2021.8.18.0001", "0800102-00.2020.8.18.0002",
                      "0800103-00.2019.8.18.0003", "0800104-00.2022.8.18.0004")
    p5, p8 = "0800105-00.2023.8.18.0005", "0800108-00.2024.8.18.0008"
    vara = "Vara Única da Comarca de Cidade Exemplo"
    return [
        {   # RPV lançada como "Ofício" genérico, com honorários contratuais destacados; depois, alvará
            "numero": p1, "classe": "CUMPRIMENTO DE SENTENÇA CONTRA A FAZENDA PÚBLICA", "orgao": vara,
            "autor": ("MARIA DAS GRAÇAS EXEMPLO", cpf("111222333")), "reu": ESTADO,
            "docs": [
                doc("101001", "7", "Petição Inicial", "20210305091500", html(["Petição inicial (texto omitido)."])),
                doc("101002", "62", "Sentença", "20220810143000", html(["Sentença (texto omitido)."])),
                doc("101003", "57", "Ofício", "20250410103000", oficio_rpv(
                    p1, vara, "12/2025", "MARIA DAS GRAÇAS EXEMPLO", cpf("111222333"), "5.000,00", "cinco mil reais",
                    "4.000,00", "quatro mil reais", ESTADO, "01/03/2025", "Cidade Exemplo-PI, 10 de abril de 2025",
                    contratuais=(ADV1[0], ADV1[1], "1.000,00", "mil reais"),
                    obs="Requisição com destaque de honorários contratuais (art. 22, § 4º, da Lei 8.906/1994).")),
                doc("101004", "1000109", "Alvará de levantamento", "20250920110000", html(["Alvará (texto omitido)."])),
            ],
            "movs": [mov("20220810143000", "Julgado procedente o pedido"),
                     mov("20250410103000", "Expedição de documento", "Expedição de RPV.", ["101003"])],
        },
        {   # Precatório com tipo próprio (317), entregue em PDF
            "numero": p2, "classe": "CUMPRIMENTO DE SENTENÇA CONTRA A FAZENDA PÚBLICA", "orgao": vara,
            "autor": ("JOSÉ RIBAMAR EXEMPLO", cpf("222333444")), "reu": ESTADO,
            "docs": [
                doc("102001", "62", "Sentença", "20210915100000", html(["Sentença (texto omitido)."])),
                doc("102003", "317", "Ofício Requisitório de Precatório", "20240620150000",
                    pdf_simples(oficio_precatorio_linhas(
                        p2, vara, "3/2024", "JOSÉ RIBAMAR EXEMPLO", cpf("222333444"), "48.750,30",
                        "quarenta e oito mil setecentos e cinquenta reais e trinta centavos", ESTADO,
                        "01/05/2024", "Cidade Exemplo-PI, 20 de junho de 2024"), "Ofício precatório"),
                    "application/pdf"),
            ],
            "movs": [mov("20240620150000", "Expedição de documento", "Expedição de Precatório.", ["102003"])],
        },
        {   # RPV e, um ano depois, a reexpedição (mesmo credor e valor: não pode somar duas vezes);
            # e uma petição do advogado pedindo a RPV (fala em "ofício requisitório", mas não é do juízo)
            "numero": p3, "classe": "PROCEDIMENTO DO JUIZADO ESPECIAL DA FAZENDA PÚBLICA", "orgao": vara,
            "autor": ("RAIMUNDO NONATO EXEMPLO", cpf("333444555")), "reu": MUNICIPIO,
            "docs": [
                doc("103001", "60", "Pedido de expedição de RPV", "20230301090000", html([
                    "EXCELENTÍSSIMO(A) SENHOR(A) JUIZ(A) DE DIREITO",
                    "RAIMUNDO NONATO EXEMPLO, por sua advogada, requer a expedição de OFÍCIO REQUISITÓRIO de "
                    "pequeno valor, conforme cálculos homologados.", "Nestes termos, pede deferimento."])),
                doc("103002", "57", "Ofício", "20230412100000", oficio_rpv(
                    p3, vara, "7/2023", "RAIMUNDO NONATO EXEMPLO", cpf("333444555"), "3.150,75",
                    "três mil cento e cinquenta reais e setenta e cinco centavos", "3.150,75",
                    "três mil cento e cinquenta reais e setenta e cinco centavos", MUNICIPIO, "01/02/2023",
                    "Cidade Exemplo-PI, 12 de abril de 2023")),
                doc("103003", "57", "Ofício", "20240415100000", oficio_rpv(
                    p3, vara, "2/2024", "RAIMUNDO NONATO EXEMPLO", cpf("333444555"), "3.150,75",
                    "três mil cento e cinquenta reais e setenta e cinco centavos", "3.150,75",
                    "três mil cento e cinquenta reais e setenta e cinco centavos", MUNICIPIO, "01/02/2023",
                    "Cidade Exemplo-PI, 15 de abril de 2024",
                    obs="Reexpedição do Ofício nº 7/2023, não pago no prazo.")),
            ],
            "movs": [mov("20230412100000", "Expedição de documento", "Expedição de RPV.", ["103002"]),
                     mov("20240415100000", "Expedição de documento", "Expedição de RPV.", ["103003"])],
        },
        {   # O juiz mandou expedir a RPV, mas o ofício ainda não existe no PJe
            "numero": p4, "classe": "CUMPRIMENTO DE SENTENÇA CONTRA A FAZENDA PÚBLICA", "orgao": vara,
            "autor": ("FRANCISCA EXEMPLO", cpf("444555666")), "reu": MUNICIPIO,
            "docs": [
                doc("104003", "64", "Decisão", "20250815120000", html([
                    "DECISÃO", "Homologo os cálculos apresentados, sem impugnação do executado.",
                    "Expeça-se RPV em favor de FRANCISCA EXEMPLO no valor de R$ 3.200,00 (três mil e duzentos reais).",
                    "Cumpra-se."])),
            ],
            "movs": [mov("20250815120000", "Determinada a expedição de RPV", "", ["104003"])],
        },
        {   # Ofício que não é requisitório (pedido de informações ao INSS): é aberto e descartado
            "numero": p5, "classe": "PROCEDIMENTO COMUM CÍVEL", "orgao": vara,
            "autor": ("PEDRO ALVES EXEMPLO", cpf("555666777")), "reu": ESTADO,
            "docs": [
                doc("105002", "57", "Ofício", "20240210100000", html([
                    "PODER JUDICIÁRIO", "TRIBUNAL DE JUSTIÇA DO ESTADO DO PIAUÍ", "OFÍCIO Nº 45/2024",
                    "Ao Instituto Nacional do Seguro Social", "Solicito informações sobre o benefício da parte autora "
                    "no prazo de 15 dias."])),
            ],
            "movs": [mov("20240210100000", "Expedição de documento", "Expedição de Ofício.", ["105002"])],
        },
        {   # RPV com o valor bruto digitado errado: a checagem automática barra e uma pessoa decide
            "numero": p8, "classe": "CUMPRIMENTO DE SENTENÇA CONTRA A FAZENDA PÚBLICA", "orgao": vara,
            "autor": ("LUCIA HELENA EXEMPLO", cpf("666777888")), "reu": ESTADO,
            "docs": [
                doc("108004", "14427", "Ofício Requisitório de RPV", "20250930160000", oficio_rpv(
                    p8, vara, "31/2025", "LUCIA HELENA EXEMPLO", cpf("666777888"), "2.500,00",
                    "dois mil e quatrocentos reais", "2.000,00", "dois mil reais", ESTADO, "01/08/2025",
                    "Cidade Exemplo-PI, 30 de setembro de 2025",
                    sucumbencia=(ADV2[0], ADV2[1], "400,00", "quatrocentos reais"))),
            ],
            "movs": [mov("20250930160000", "Expedição de documento", "Expedição de RPV.", ["108004"])],
        },
    ]


CENARIO = _cenario()

# A lista de entrada (como sairia do relatório do software jurídico): inclui um processo sem acesso
# no PJe (0800106...), um da Justiça Federal (busca manual) e uma repetição, para mostrar a deduplicação.
LINHAS_PDF = [
    "Escritório Exemplo Advocacia - Relatório de processos ativos",
    "Gerado em 01/11/2026 - dados fictícios para demonstração",
    "",
    "Pasta  Processo                      Classe                                   Comarca",
    "001    0800101-00.2021.8.18.0001     Cumprimento de sentença (Fazenda)        Cidade Exemplo",
    "002    0800102-00.2020.8.18.0002     Cumprimento de sentença (Fazenda)        Cidade Exemplo",
    "003    0800103 - 00.2019.8.18.0003   Juizado Especial da Fazenda Pública      Cidade Exemplo",
    "004    0800104-00.2022.8.18.0004     Cumprimento de sentença (Fazenda)        Cidade Exemplo",
    "005    0800105-00.2023.8.18.0005     Procedimento comum cível                 Cidade Exemplo",
    "006    0800106-00.2024.8.18.0006     Procedimento comum cível                 Cidade Exemplo",
    "007    1000107-00.2023.4.01.4000     Procedimento comum (Justiça Federal)     Seção Judiciária",
    "008    0800108-00.2024.8.18.0008     Cumprimento de sentença (Fazenda)        Cidade Exemplo",
    "",
    "Apensos: 0800101-00.2021.8.18.0001 (mesmo cliente, ver pasta 001)",
    "Total: 8 processos",
]


# ------------------------------------------------------------------ XML do MNI
ENV_INI = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>')
ENV_FIM = "</soap:Body></soap:Envelope>\n"
NS_RESP = ('xmlns:ns2="http://www.cnj.jus.br/servico-intercomunicacao-2.2.2/" '
           'xmlns:ns3="http://www.cnj.jus.br/tipos-servico-intercomunicacao-2.2.2" '
           'xmlns="http://www.cnj.jus.br/intercomunicacao-2.2.2"')


def digitos(n):
    return "".join(c for c in n if c.isdigit())


def xml_tipos():
    itens = "".join(f"<return><codigo>{c}</codigo><descricao>{escape(n)}</descricao></return>" for c, n in TIPOS.items())
    return (ENV_INI + '<ns2:consultarTodosTiposDocumentoProcessualResponse xmlns:ns2="http://ws.pje.cnj.jus.br/">'
            + itens + "</ns2:consultarTodosTiposDocumentoProcessualResponse>" + ENV_FIM)


def _parte(polo, nome, documento, advogado=None):
    tipo = "juridica" if len(digitos(documento)) == 14 else "fisica"
    adv = f'<advogado nome={quoteattr(advogado[0])} inscricao="{advogado[1]}" tipoRepresentante="A"/>' if advogado else ""
    return (f'<polo polo="{polo}"><parte><pessoa nome={quoteattr(nome)} tipoPessoa="{tipo}" '
            f'numeroDocumentoPrincipal="{digitos(documento)}">'
            f'<documento codigoDocumento="{digitos(documento)}" tipoDocumento="{"CMF" if tipo == "fisica" else "CNPJ"}" '
            f'emissorDocumento="RFB"/></pessoa>{adv}</parte></polo>')


def xml_processo(p):
    cab = (f'<dadosBasicos numero="{digitos(p["numero"])}" classeProcessual="12078" codigoLocalidade="0001" '
           f'competencia="1" nivelSigilo="0" dataAjuizamento="{p["docs"][0]["data"]}">'
           + _parte("AT", *p["autor"], advogado=ADV1) + _parte("PA", *p["reu"])
           + '<assunto principal="true"><codigoNacional>10672</codigoNacional></assunto>'
           f'<orgaoJulgador codigoOrgao="0001" nomeOrgao={quoteattr(p["orgao"])} instancia="ORIG"/>'
           "<valorCausa>10000.00</valorCausa></dadosBasicos>")
    movs = "".join(
        f'<movimento dataHora="{m["data"]}" identificadorMovimento="{p["docs"][0]["id"]}{i:02d}" nivelSigilo="0">'
        f'<movimentoLocal codigoMovimento="{m["codigo"]}" descricao={quoteattr(m["descricao"])}/>'
        + (f"<complemento>{escape(m['complemento'])}</complemento>" if m["complemento"] else "")
        + "".join(f"<idDocumentoVinculado>{d}</idDocumentoVinculado>" for d in m["docs"])
        + "</movimento>"
        for i, m in enumerate(p["movs"], 1))
    docs = "".join(_doc_attrs(d) + "/>" for d in p["docs"])
    return (ENV_INI + f"<ns2:consultarProcessoResposta {NS_RESP}><ns3:sucesso>true</ns3:sucesso>"
            "<ns3:mensagem>Processo consultado com sucesso</ns3:mensagem>"
            f"<ns3:processo>{cab}{movs}{docs}</ns3:processo></ns2:consultarProcessoResposta>" + ENV_FIM)


def _doc_attrs(d):
    return (f'<documento idDocumento="{d["id"]}" tipoDocumento="{d["tipo"]}" descricao={quoteattr(d["descricao"])} '
            f'dataHora="{d["data"]}" mimetype="{d["mimetype"]}" nivelSigilo="0"')


def xml_documento(d):
    dados = d["conteudo"] if isinstance(d["conteudo"], bytes) else d["conteudo"].encode("utf-8")
    return (ENV_INI + f"<ns2:consultarProcessoResposta {NS_RESP}><ns3:sucesso>true</ns3:sucesso>"
            "<ns3:mensagem>Processo consultado com sucesso</ns3:mensagem><ns3:processo>"
            + _doc_attrs(d) + f"><conteudo>{base64.b64encode(dados).decode()}</conteudo></documento>"
            "</ns3:processo></ns2:consultarProcessoResposta>" + ENV_FIM)


def gravar(nome, conteudo):
    modo = "wb" if isinstance(conteudo, bytes) else "w"
    with open(os.path.join(AQUI, nome), modo, **({} if modo == "wb" else {"encoding": "utf-8", "newline": "\n"})) as f:
        f.write(conteudo)


def main():
    os.makedirs(PASTA_MNI, exist_ok=True)
    for velho in os.listdir(PASTA_MNI):
        if velho.endswith(".xml"):
            os.remove(os.path.join(PASTA_MNI, velho))
    gravar("mni/tipos_1g.xml", xml_tipos())
    gravar("mni/tipos_2g.xml", xml_tipos())
    for p in CENARIO:
        gravar(f"mni/{digitos(p['numero'])}_1g.xml", xml_processo(p))
        for d in p["docs"]:
            gravar(f"mni/{digitos(p['numero'])}_1g_doc_{d['id']}.xml", xml_documento(d))
    gravar("processos_exemplo.pdf", pdf_simples(LINHAS_PDF, "Relatório de processos (fictício)"))
    print(f"{len(os.listdir(PASTA_MNI))} respostas do MNI e 1 PDF gravados em {AQUI}")


if __name__ == "__main__":
    main()
