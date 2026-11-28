import pytest

import gerar_exemplos as ex
from leitura import extenso_para_num, ler_detalhes, ler_requisitorio, ler_valor, texto


def doc(id_):
    return next(d for p in ex.CENARIO for d in p["docs"] if d["id"] == id_)


def conteudo(id_):
    c = doc(id_)["conteudo"]
    return texto(c if isinstance(c, bytes) else c.encode("utf-8"))


@pytest.mark.parametrize("trecho, valor, bem", [
    ("R$ 1.234,56", 1234.56, True),
    ("R$ 1234,56", 1234.56, True),
    ("R$. 1.813 , 13", 1813.13, True),
    ("5,347,97", 5347.97, True),          # vírgula usada como separador de milhar
    ("3.22,13", 322.13, False),           # mal escrito: devolve a melhor leitura, marcada como não confiável
    ("sem valor", None, False),
])
def test_ler_valor(trecho, valor, bem):
    assert ler_valor(trecho) == (valor, bem)


@pytest.mark.parametrize("extenso, valor", [
    ("cinco mil reais", 5000.0),
    ("dois mil setecentos e treze reais e oitenta e quatro centavos", 2713.84),
    ("quarenta e oito mil setecentos e cinquenta reais e trinta centavos", 48750.30),
    ("um mil quinhentos e trinta e sete e tres centavos", 1537.03),   # sem a palavra "reais"
    ("um milhão e duzentos mil reais", 1_200_000.0),
    ("mil reais e banana", None),                                     # palavra desconhecida: não arrisca
])
def test_extenso_para_num(extenso, valor):
    assert extenso_para_num(extenso) == valor


def test_rpv_lancada_como_oficio_generico():
    r = ler_requisitorio(conteudo("101003"))
    assert r["especie"] == "RPV"
    assert r["oficio_num"] == "12/2025"
    assert r["valor"] == 5000.0
    assert r["credor"] == "MARIA DAS GRAÇAS EXEMPLO"
    assert r["cpf_credor"] == ex.cpf("111222333")
    assert r["devedor"] == "ESTADO DO PIAUÍ"
    assert r["data_base"] == "01/03/2025"


def test_precatorio_em_pdf():
    r = ler_requisitorio(conteudo("102003"), tipo_explicito=True)
    assert (r["especie"], r["oficio_num"], r["valor"]) == ("Precatório", "3/2024", 48750.30)


def test_peticao_do_advogado_nao_e_oficio():
    # fala em "ofício requisitório", mas não é documento do juízo
    assert ler_requisitorio(conteudo("103001")) is None


def test_oficio_que_nao_e_requisitorio():
    assert ler_requisitorio(conteudo("105002")) is None
    assert ler_requisitorio(conteudo("104003")) is None   # decisão que manda expedir não é o ofício


def test_detalhes_com_honorarios():
    d = ler_detalhes(conteudo("101003"))
    assert d["modelo"] == "pje"
    assert (d["valor_bruto"], d["bruto_extenso"], d["valor_credor"]) == (5000.0, 5000.0, 4000.0)
    assert (d["contrat_benef"], d["contrat_valor"]) == ("ANA PAULA SOUZA", 1000.0)

    d = ler_detalhes(conteudo("108004"))
    assert (d["valor_bruto"], d["bruto_extenso"]) == (2500.0, 2400.0)   # número e extenso divergem
    assert (d["sucumb_benef"], d["sucumb_valor"]) == ("JOAO PEREIRA LIMA", 400.0)
