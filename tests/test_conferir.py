from conferir import duplicidades, total_e_composicao


def det(**kw):
    base = {"modelo": "pje", "valor_bruto": None, "bruto_bem": True, "valor_credor": None, "contrat_valor": None,
            "sucumb_valor": None, "trechos": {}}
    base.update(kw)
    return base


def test_bruto_fecha_com_credor_mais_contratuais():
    total, comp, prob = total_e_composicao(det(valor_bruto=5000.0, valor_credor=4000.0, contrat_valor=1000.0))
    assert (total, prob) == (5000.0, None)
    assert comp == "bruto = credor + honorários contratuais"


def test_bruto_que_nao_fecha_vai_para_conferencia():
    total, comp, prob = total_e_composicao(det(valor_bruto=2500.0, valor_credor=2000.0, sucumb_valor=400.0))
    assert total == 2500.0 and prob.startswith("valor bruto R$ 2.500,00 não fecha")


def test_bruto_mal_escrito_com_um_unico_valor():
    total, comp, prob = total_e_composicao(det(valor_bruto=322.13, bruto_bem=False, valor_credor=3220.13))
    assert (total, prob) == (3220.13, None)


def linha(id_, data, total, texto="", credor="FULANO EXEMPLO"):
    return {"id": id_, "numero": "0800103-00.2019.8.18.0003", "especie": "RPV", "credor": credor, "cpf": "",
            "data": data, "total": total, "hash": f"h{id_}", "texto": texto, "falhas": []}


def test_reexpedicao_nao_soma_duas_vezes():
    a, b = linha("1", "20230412", 3150.75), linha("2", "20240415", 3150.75)
    duplicidades([a, b])
    assert (a["conta"], b["conta"]) == ("Sim", "Não")
    assert b["conta_motivo"].startswith("reexpedição")


def test_retificacao_substitui_o_anterior():
    a = linha("1", "20230412", 3000.0)
    b = linha("2", "20230601", 3100.0, texto="Retifica o ofício anterior, com o valor atualizado.")
    duplicidades([a, b])
    assert (a["conta"], b["conta"]) == ("Não", "Sim")


def test_mesmo_credor_com_outro_valor_sem_explicacao_pede_conferencia():
    a, b = linha("1", "20230412", 3000.0), linha("2", "20230601", 3100.0)
    duplicidades([a, b])
    assert any(f.startswith("C6") for f in b["falhas"])
