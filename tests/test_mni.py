import os

import pytest

from conftest import RAIZ
from mni import ClienteMNI, ErroLogin, LIMITE, SemAcesso, _separar_mtom, formatar_cnj
from mni_gravado import ClienteMNIGravado, RespostaGravada

LIMITE.configurar(por_segundo=500, maximo=500)
PASTA = os.path.join(RAIZ, "exemplos", "mni")


@pytest.fixture
def cli():
    return ClienteMNIGravado(PASTA)


def test_formatar_cnj():
    assert formatar_cnj("08001010020218180001") == "0800101-00.2021.8.18.0001"


def test_tipos_de_documento(cli):
    tipos = cli.tipos_documento("1g")
    assert tipos["57"] == "Ofício"
    assert tipos["14427"] == "Ofício Requisitório de RPV"


def test_consulta_completa_le_cabecalho_documentos_e_movimentos(cli):
    cab, docs, movs = cli.consultar_completo("0800101-00.2021.8.18.0001")
    assert cab["orgaoJulgador"]["nomeOrgao"] == "Vara Única da Comarca de Cidade Exemplo"
    assert [p["polo"] for p in cab["polos"]] == ["AT", "PA"]
    # o <documento> de identificação da parte (CPF, sem idDocumento) não entra na lista
    assert [d["id"] for d in docs] == ["101001", "101002", "101003", "101004"]
    expedicao = next(m for m in movs if "RPV" in m["complementos"])
    assert expedicao["documentos"] == "101003"


def test_baixa_documento_em_base64(cli):
    dados, mime = cli.baixar_documento("0800102-00.2020.8.18.0002", "102003")
    assert mime == "application/pdf" and dados[:4] == b"%PDF"


def test_processo_inexistente_vira_sem_acesso(cli):
    with pytest.raises(SemAcesso):
        cli.consultar_completo("0800106-00.2024.8.18.0006")


def test_senha_recusada_vira_erro_de_login():
    class Recusa(ClienteMNIGravado):
        def _post(self, url, env, tentativas=10):
            return RespostaGravada(
                '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body><r>'
                "<sucesso>false</sucesso><mensagem>Usuário ou senha inválidos (login recusado)</mensagem>"
                "</r></soap:Body></soap:Envelope>")
    with pytest.raises(ErroLogin):
        Recusa(PASTA).consultar_completo("0800101-00.2021.8.18.0001")


def test_envelope_leva_credenciais_e_ids_escapados():
    enviados = []

    class Espiao(ClienteMNI):
        def _post(self, url, env, tentativas=10):
            enviados.append((url, env))
            return RespostaGravada(open(os.path.join(PASTA, "08001010020218180001_1g_doc_101003.xml"), encoding="utf-8").read())

    Espiao("000.000.000-00", "s<e>nha", "https://pje.exemplo.jus.br/1g", "https://pje.exemplo.jus.br/2g") \
        .baixar_documento("0800101-00.2021.8.18.0001", "101003")
    url, env = enviados[0]
    assert url == "https://pje.exemplo.jus.br/1g/intercomunicacao"
    assert "<tip:senhaConsultante>s&lt;e&gt;nha</tip:senhaConsultante>" in env
    assert "<tip:numeroProcesso>08001010020218180001</tip:numeroProcesso>" in env
    assert "<tip:documento>101003</tip:documento>" in env
    assert "<tip:incluirDocumentos>false</tip:incluirDocumentos>" in env


def test_resposta_mtom_multipart():
    class R:
        headers = {"Content-Type": 'multipart/related; type="application/xop+xml"; boundary="xyz"'}
        content = (b"--xyz\r\nContent-Type: application/xop+xml\r\nContent-ID: <raiz>\r\n\r\n"
                   b"<Envelope>ok</Envelope>\r\n--xyz\r\nContent-Type: application/pdf\r\nContent-ID: <anexo1>\r\n\r\n"
                   b"%PDF-1.4 conteudo\r\n--xyz--\r\n")
    xml, anexos = _separar_mtom(R())
    assert xml.strip() == b"<Envelope>ok</Envelope>"
    assert anexos["anexo1"].startswith(b"%PDF")
