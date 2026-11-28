"""Cliente do MNI (Modelo Nacional de Interoperabilidade 2.2.2) do PJe do TJPI.

- listar_documentos(): consultarProcesso com incluirDocumentos=true (lista com o tipo de cada documento)
- baixar_documentos(): consultarProcesso passando os ids em <documento> (devolve o conteúdo)
- processos_derivados(): ConsultaPJe pública, consultarProcessosPorProcessoReferencia
- tipos_documento(): ConsultaPJe pública, consultarTodosTiposDocumentoProcessual (código -> nome)
"""
import base64
import email.parser
import email.policy
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import requests

NS_SER = "http://www.cnj.jus.br/servico-intercomunicacao-2.2.2/"
NS_TIP = "http://www.cnj.jus.br/tipos-servico-intercomunicacao-2.2.2"


class ErroMNI(Exception):
    pass


class Limitador:
    """Controle de velocidade compartilhado por todas as linhas (todos os ClienteMNI do programa).

    O PJe do TJPI responde HTTP 429 "Too many requests" acima de um limite (com 12 chamadas
    simultâneas, ~12/s, veio 429 em menos de 1 minuto; 1-3 chamadas/s passaram sem recusa).
    Aqui as chamadas saem espaçadas; a cada 429 a velocidade cai 40% e todos esperam;
    depois de muitas chamadas aceitas seguidas, ela sobe 10%, até o máximo.
    """

    def __init__(self, por_segundo=2.5, maximo=5.0, minimo=0.3, pausa_recusa=30):
        import threading
        self.taxa, self.maximo, self.minimo, self.pausa_recusa = por_segundo, maximo, minimo, pausa_recusa
        self.trava = threading.Lock()
        self.proximo = self.pausa_ate = 0.0
        self.ok_seguidos = self.recusas = self.chamadas = 0

    def configurar(self, por_segundo=None, maximo=None):
        with self.trava:
            if maximo:
                self.maximo = maximo
            if por_segundo:
                self.taxa = min(por_segundo, self.maximo)

    def esperar(self):
        import time
        with self.trava:
            t = max(time.monotonic(), self.proximo, self.pausa_ate)
            self.proximo = t + 1.0 / self.taxa
            self.chamadas += 1
        espera = t - time.monotonic()
        if espera > 0:
            time.sleep(espera)

    def aceito(self):
        with self.trava:
            self.ok_seguidos += 1
            if self.ok_seguidos >= 300 and self.taxa < self.maximo:
                self.taxa = min(self.maximo, self.taxa * 1.1)
                self.ok_seguidos = 0

    def recusado(self, retry_after=None):
        import time
        with self.trava:
            self.recusas += 1
            self.ok_seguidos = 0
            antes = self.taxa
            self.taxa = max(self.minimo, self.taxa * 0.6)
            espera = max(float(retry_after or 0), self.pausa_recusa)
            novo = time.monotonic() + espera
            if novo > self.pausa_ate + 5:          # só avisa uma vez por rajada de recusas
                print(f"  [PJe pediu para ir mais devagar (429): {antes:.1f} -> {self.taxa:.1f} chamadas/s, "
                      f"esperando {espera:.0f}s]", flush=True)
            self.pausa_ate = max(self.pausa_ate, novo)


LIMITE = Limitador()


class ErroLogin(ErroMNI):
    pass


class SemAcesso(ErroMNI):
    pass


def so_digitos(numero):
    return re.sub(r"\D", "", numero)


def formatar_cnj(numero):
    d = so_digitos(numero)
    return f"{d[:7]}-{d[7:9]}.{d[9:13]}.{d[13]}.{d[14:16]}.{d[16:20]}"


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _separar_mtom(resp):
    """Devolve (xml_bytes, anexos{cid: bytes}). Aceita resposta simples ou multipart (MTOM/XOP)."""
    ctype = resp.headers.get("Content-Type", "")
    if "multipart" not in ctype.lower():
        return resp.content, {}
    cru = b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + resp.content
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(cru)
    xml, anexos = None, {}
    for parte in msg.iter_parts():
        corpo = parte.get_payload(decode=True) or b""
        cid = (parte.get("Content-ID") or "").strip("<> ")
        if xml is None and b"Envelope" in corpo[:2000]:
            xml = corpo
        else:
            anexos[cid] = corpo
    return xml if xml is not None else resp.content, anexos


class ClienteMNI:
    def __init__(self, cpf, senha, url_1g, url_2g, timeout=180):
        self.cpf = so_digitos(cpf)
        self.senha = senha
        self.urls = {"1g": url_1g.rstrip("/"), "2g": url_2g.rstrip("/")}
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'})

    def _post(self, url, env, tentativas=10):
        """POST com controle de velocidade; 429, 5xx e falha de rede são repetidos (não viram erro)."""
        import time
        for n in range(1, tentativas + 1):
            LIMITE.esperar()
            try:
                r = self.s.post(url, data=env.encode("utf-8"), timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                if n == tentativas:
                    raise ErroMNI(f"falha de rede: {e}")
                time.sleep(min(60, 5 * n))
                continue
            if r.status_code == 429:
                LIMITE.recusado(r.headers.get("Retry-After"))
                continue
            if r.status_code in (502, 503, 504) and n < tentativas:
                time.sleep(min(60, 5 * n))
                continue
            LIMITE.aceito()
            return r
        raise ErroMNI(f"PJe recusou {tentativas} vezes seguidas (HTTP {r.status_code}): {r.text[:200]}")

    # ---------- MNI (com login) ----------
    def _consultar(self, numero, grau, ids=None, incluir_documentos=True, movimentos=False, cabecalho=True):
        docs = "".join(f"<tip:documento>{escape(str(i))}</tip:documento>" for i in (ids or []))
        env = (
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            f'xmlns:ser="{NS_SER}" xmlns:tip="{NS_TIP}"><soapenv:Body><ser:consultarProcesso>'
            f"<tip:idConsultante>{escape(self.cpf)}</tip:idConsultante>"
            f"<tip:senhaConsultante>{escape(self.senha)}</tip:senhaConsultante>"
            f"<tip:numeroProcesso>{so_digitos(numero)}</tip:numeroProcesso>"
            f"<tip:movimentos>{'true' if movimentos else 'false'}</tip:movimentos>"
            f"<tip:incluirCabecalho>{'true' if cabecalho else 'false'}</tip:incluirCabecalho>"
            f"<tip:incluirDocumentos>{'true' if incluir_documentos else 'false'}</tip:incluirDocumentos>"
            f"{docs}</ser:consultarProcesso></soapenv:Body></soapenv:Envelope>"
        )
        r = self._post(self.urls[grau] + "/intercomunicacao", env)
        xml, anexos = _separar_mtom(r)
        try:
            raiz = ET.fromstring(xml)
        except ET.ParseError:
            raise ErroMNI(f"resposta inválida (HTTP {r.status_code}): {r.text[:300]}")
        falha = next((e for e in raiz.iter() if _local(e.tag) == "Fault"), None)
        if falha is not None:
            texto = " ".join(t.strip() for t in falha.itertext() if t.strip())
            raise ErroMNI(f"SOAP Fault: {texto[:300]}")
        sucesso = next((e.text for e in raiz.iter() if _local(e.tag) == "sucesso"), "false")
        mensagem = next((e.text or "" for e in raiz.iter() if _local(e.tag) == "mensagem"), "")
        if (sucesso or "").strip().lower() != "true":
            m = mensagem.lower()
            if "login" in m or "senha" in m:
                raise ErroLogin(mensagem)
            if "sigil" in m or "permiss" in m or "acesso" in m or "não encontrado" in m or "nao encontrado" in m:
                raise SemAcesso(mensagem)
            raise ErroMNI(mensagem or f"falha sem mensagem (HTTP {r.status_code})")
        return raiz, anexos

    @staticmethod
    def _documentos(raiz):
        """Percorre <documento> e <documentoVinculado>, devolvendo dicionários com os metadados."""
        saida = []

        def visitar(el, pai=None):
            for filho in el:
                nome = _local(filho.tag)
                # <documento> sem idDocumento é documento de identificação de parte (CPF, CNPJ, título)
                if nome in ("documento", "documentoVinculado") and filho.attrib.get("idDocumento"):
                    a = filho.attrib
                    conteudo = next((c for c in filho if _local(c.tag) == "conteudo"), None)
                    saida.append({
                        "id": a.get("idDocumento", ""),
                        "tipo": a.get("tipoDocumento", ""),
                        "descricao": a.get("descricao", ""),
                        "data": a.get("dataHora", ""),
                        "mimetype": a.get("mimetype", ""),
                        "sigilo": a.get("nivelSigilo", ""),
                        "vinculado_a": pai or "",
                        "_conteudo": conteudo,
                    })
                    visitar(filho, a.get("idDocumento", ""))
                elif nome not in ("conteudo",):
                    visitar(filho, pai)

        visitar(raiz)
        return saida

    @staticmethod
    def _cabecalho(raiz):
        db = next((e for e in raiz.iter() if _local(e.tag) == "dadosBasicos"), None)
        if db is None:
            return {}
        cab = dict(db.attrib)
        oj = next((e for e in db.iter() if _local(e.tag) == "orgaoJulgador"), None)
        if oj is not None:
            cab["orgaoJulgador"] = oj.attrib.get("nomeOrgao", "")
        return cab

    @staticmethod
    def _cabecalho_completo(raiz):
        """Cabeçalho com partes, advogados, assuntos e valor da causa."""
        db = next((e for e in raiz.iter() if _local(e.tag) == "dadosBasicos"), None)
        if db is None:
            return {}
        cab = {"atributos": dict(db.attrib), "polos": [], "assuntos": [], "outros": {}}
        for filho in db:
            nome = _local(filho.tag)
            if nome == "polo":
                polo = {"polo": filho.attrib.get("polo", ""), "partes": []}
                for parte in (p for p in filho if _local(p.tag) == "parte"):
                    pessoa = next((x for x in parte if _local(x.tag) == "pessoa"), None)
                    polo["partes"].append({
                        "nome": pessoa.attrib.get("nome", "") if pessoa is not None else "",
                        "documento": pessoa.attrib.get("numeroDocumentoPrincipal", "") if pessoa is not None else "",
                        "tipo": pessoa.attrib.get("tipoPessoa", "") if pessoa is not None else "",
                        "advogados": [{"nome": a.attrib.get("nome", ""), "inscricao": a.attrib.get("inscricao", "")}
                                      for a in parte if _local(a.tag) == "advogado"],
                    })
                cab["polos"].append(polo)
            elif nome == "assunto":
                cod = next((x for x in filho.iter() if _local(x.tag) in ("codigoNacional", "codigoAssunto")), None)
                cab["assuntos"].append({"principal": filho.attrib.get("principal", ""),
                                        "codigo": (cod.text or "").strip() if cod is not None else "",
                                        "descricao": " ".join(t.strip() for t in filho.itertext() if t.strip())})
            elif nome == "orgaoJulgador":
                cab["orgaoJulgador"] = dict(filho.attrib)
            elif nome == "valorCausa":
                cab["valorCausa"] = (filho.text or "").strip()
            else:
                txt = " ".join(t.strip() for t in filho.itertext() if t.strip())
                cab["outros"].setdefault(nome, []).append(dict(filho.attrib, texto=txt) if filho.attrib else txt)
        return cab

    @staticmethod
    def _movimentos(raiz):
        saida = []
        for m in (e for e in raiz.iter() if _local(e.tag) == "movimento"):
            nac = next((x for x in m if _local(x.tag) == "movimentoNacional"), None)
            loc = next((x for x in m if _local(x.tag) == "movimentoLocal"), None)
            compl = [(c.text or "").strip() for c in m.iter() if _local(c.tag) == "complemento" and (c.text or "").strip()]
            saida.append({
                "data": m.attrib.get("dataHora", ""),
                "id": m.attrib.get("identificadorMovimento", ""),
                "sigilo": m.attrib.get("nivelSigilo", ""),
                "codigo_nacional": nac.attrib.get("codigoNacional", "") if nac is not None else "",
                "codigo_local": loc.attrib.get("codigoMovimento", "") if loc is not None else "",
                "descricao": loc.attrib.get("descricao", "") if loc is not None else "",
                "complementos": " | ".join(compl),
                "documentos": ",".join((d.text or "").strip() for d in m if _local(d.tag) == "idDocumentoVinculado"),
            })
        return saida

    def consultar_completo(self, numero, grau="1g"):
        """1 chamada: cabeçalho completo, lista de documentos (sem conteúdo) e movimentos."""
        raiz, _ = self._consultar(numero, grau, movimentos=True)
        docs = self._documentos(raiz)
        for d in docs:
            d.pop("_conteudo", None)
        return self._cabecalho_completo(raiz), docs, self._movimentos(raiz)

    def listar_documentos(self, numero, grau="1g"):
        raiz, _ = self._consultar(numero, grau)
        docs = self._documentos(raiz)
        for d in docs:
            d.pop("_conteudo", None)
        return self._cabecalho(raiz), docs

    def baixar_documento(self, numero, id_doc, grau="1g"):
        """O MNI do TJPI só entrega 1 documento binário por chamada. Devolve (bytes, mimetype) ou None."""
        return self.baixar_documentos(numero, [id_doc], grau).get(str(id_doc))

    def baixar_documentos(self, numero, ids, grau="1g"):
        """Devolve {id: (bytes, mimetype)} para os ids pedidos (no TJPI, use 1 id por vez).
        incluirDocumentos=false: o TJPI devolve só o documento pedido (21 KB de XML em vez da lista
        inteira do processo, ~1,9 MB) e responde na metade do tempo; conteúdo conferido byte a byte."""
        raiz, anexos = self._consultar(numero, grau, ids=ids, incluir_documentos=False, cabecalho=False)
        saida = {}
        for d in self._documentos(raiz):
            if d["id"] not in {str(i) for i in ids}:
                continue
            c = d["_conteudo"]
            if c is None:
                continue
            inc = next((e for e in c if _local(e.tag) == "Include"), None)
            if inc is not None:
                cid = inc.attrib.get("href", "").replace("cid:", "")
                from urllib.parse import unquote
                dados = anexos.get(cid) or anexos.get(unquote(cid))
            else:
                dados = base64.b64decode((c.text or "").strip()) if (c.text or "").strip() else None
            if dados:
                saida[d["id"]] = (dados, d["mimetype"])
        return saida

    # ---------- ConsultaPJe (pública) ----------
    def _consulta_publica(self, grau, corpo):
        env = (
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:ws="http://ws.pje.cnj.jus.br/"><soapenv:Body>' + corpo + "</soapenv:Body></soapenv:Envelope>"
        )
        r = self._post(self.urls[grau] + "/ConsultaPJe", env)
        r.raise_for_status()
        return ET.fromstring(_separar_mtom(r)[0])

    def processos_derivados(self, numero, grau="2g"):
        corpo = ("<ws:consultarProcessosPorProcessoReferencia><numeroProcessoReferencia>"
                 f"{formatar_cnj(numero)}</numeroProcessoReferencia></ws:consultarProcessosPorProcessoReferencia>")
        raiz = self._consulta_publica(grau, corpo)
        return [e.text.strip() for e in raiz.iter() if _local(e.tag) == "return" and e.text]

    def tipos_documento(self, grau="1g"):
        raiz = self._consulta_publica(grau, "<ws:consultarTodosTiposDocumentoProcessual/>")
        tipos = {}
        for e in raiz.iter():
            if _local(e.tag) == "return":
                campos = {_local(c.tag): (c.text or "").strip() for c in e}
                cod = campos.get("codigo") or campos.get("id")
                if cod:
                    tipos[cod] = campos.get("descricao") or campos.get("nome") or ""
        return tipos
