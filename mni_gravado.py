"""Cliente do MNI que responde com respostas SOAP gravadas em disco (modo de demonstração e testes).

Só a camada de rede é trocada: o envelope montado pelo ClienteMNI é lido para saber qual operação,
processo, grau e documento foram pedidos, e a resposta vem de um arquivo XML em `exemplos/mni/`.
Todo o resto (leitura do XML, base64 do conteúdo, erros de login/sem acesso, MTOM) é o código real.

Arquivos esperados na pasta:
  tipos_1g.xml, tipos_2g.xml          consultarTodosTiposDocumentoProcessual (ConsultaPJe pública)
  <20 dígitos>_<grau>.xml             consultarProcesso com a lista de documentos e movimentos
  <20 dígitos>_<grau>_doc_<id>.xml    consultarProcesso pedindo 1 documento (com o conteúdo)
  derivados_<20 dígitos>.xml          consultarProcessosPorProcessoReferencia (opcional)
Processo sem arquivo responde "processo não encontrado", como o PJe faz.
"""
import os
import re

from mni import ClienteMNI

NAO_ENCONTRADO = (
    '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
    '<ns2:consultarProcessoResposta xmlns:ns2="http://www.cnj.jus.br/servico-intercomunicacao-2.2.2/" '
    'xmlns="http://www.cnj.jus.br/tipos-servico-intercomunicacao-2.2.2">'
    "<sucesso>false</sucesso><mensagem>Processo não encontrado.</mensagem>"
    "</ns2:consultarProcessoResposta></soap:Body></soap:Envelope>")
SEM_DERIVADOS = (
    '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
    '<ns2:consultarProcessosPorProcessoReferenciaResponse xmlns:ns2="http://ws.pje.cnj.jus.br/"/>'
    "</soap:Body></soap:Envelope>")


class RespostaGravada:
    """O mínimo de requests.Response que o ClienteMNI usa."""

    def __init__(self, conteudo, status=200):
        self.content = conteudo.encode("utf-8") if isinstance(conteudo, str) else conteudo
        self.status_code = status
        self.headers = {"Content-Type": "text/xml; charset=utf-8"}

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class ClienteMNIGravado(ClienteMNI):
    def __init__(self, pasta, url_1g="https://pje.exemplo.jus.br/1g", url_2g="https://pje.exemplo.jus.br/2g"):
        super().__init__("00000000000", "demo", url_1g, url_2g)
        self.pasta = pasta
        self.chamadas = []

    def _ler(self, nome, padrao):
        arq = os.path.join(self.pasta, nome)
        if not os.path.exists(arq):
            return padrao
        with open(arq, encoding="utf-8") as f:
            return f.read()

    def _post(self, url, env, tentativas=10):
        grau = "2g" if url.rstrip("/").split("/")[-2] == "2g" else "1g"
        if "consultarTodosTiposDocumentoProcessual" in env:
            self.chamadas.append(("tipos", grau))
            return RespostaGravada(self._ler(f"tipos_{grau}.xml", SEM_DERIVADOS))
        if "consultarProcessosPorProcessoReferencia" in env:
            ref = re.sub(r"\D", "", re.search(r"<numeroProcessoReferencia>(.*?)<", env).group(1))
            self.chamadas.append(("derivados", ref))
            return RespostaGravada(self._ler(f"derivados_{ref}.xml", SEM_DERIVADOS))
        numero = re.search(r"<tip:numeroProcesso>(\d+)<", env).group(1)
        ids = re.findall(r"<tip:documento>(.*?)</tip:documento>", env)
        if ids:
            self.chamadas.append(("documento", numero, grau, ids[0]))
            return RespostaGravada(self._ler(f"{numero}_{grau}_doc_{ids[0]}.xml", NAO_ENCONTRADO))
        self.chamadas.append(("processo", numero, grau))
        return RespostaGravada(self._ler(f"{numero}_{grau}.xml", NAO_ENCONTRADO))
