from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import criar_app


@pytest.fixture()
def cliente(tmp_path):
    app = criar_app(str(tmp_path / "teste.db"), segredo="segredo-teste")
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def token(cliente):
    resposta = cliente.post("/auth/login", json={"usuario": "admin", "senha": "m1000senha"})
    assert resposta.status_code == 200
    return {"Authorization": f"Bearer {resposta.json()['token']}"}


def mes_atual() -> str:
    return date.today().strftime("%Y-%m")


def dia_atual(dia: int = 10) -> str:
    return f"{mes_atual()}-{min(28, dia):02d}"


def test_saude_publica_e_rotas_exigem_token(cliente):
    assert cliente.get("/saude").status_code == 200
    assert cliente.get("/resumo").status_code == 401


def test_registrar_login_e_senha_errada(cliente):
    criado = cliente.post("/auth/registrar", json={"usuario": "kaike", "senha": "senha123"})
    assert criado.status_code == 201
    duplicado = cliente.post("/auth/registrar", json={"usuario": "kaike", "senha": "outrasenha"})
    assert duplicado.status_code == 409
    login = cliente.post("/auth/login", json={"usuario": "kaike", "senha": "senha123"})
    assert login.status_code == 200
    assert login.json()["token"]
    errada = cliente.post("/auth/login", json={"usuario": "kaike", "senha": "errada123"})
    assert errada.status_code == 401


def test_contas_saldo_e_transacoes_movimentam_saldo(cliente, token):
    contas = cliente.get("/contas", headers=token).json()["contas"]
    assert contas[0]["saldoCentavos"] == 100000
    conta_id = contas[0]["id"]

    entrada = cliente.post(
        "/transacoes",
        headers=token,
        json={
            "descricao": "Mesada",
            "tipo": "entrada",
            "valorCentavos": 50000,
            "categoria": "trabalho",
            "data": dia_atual(5),
            "contaId": conta_id,
        },
    )
    assert entrada.status_code == 201
    saida = cliente.post(
        "/transacoes",
        headers=token,
        json={
            "descricao": "Mercado",
            "tipo": "saida",
            "valorCentavos": 12345,
            "categoria": "mercado",
            "data": dia_atual(10),
            "contaId": conta_id,
        },
    )
    assert saida.status_code == 201

    conta = cliente.get(f"/contas/{conta_id}", headers=token).json()
    assert conta["saldoCentavos"] == 100000 + 50000 - 12345

    listagem = cliente.get(f"/transacoes?mes={mes_atual()}&tipo=saida", headers=token).json()
    assert listagem["total"] == 1
    assert listagem["transacoes"][0]["descricao"] == "Mercado"


def test_resumo_categorias_meses_e_csv(cliente, token):
    cliente.post("/transacoes", headers=token, json={"descricao": "Mesada", "tipo": "entrada", "valorCentavos": 50000, "categoria": "trabalho", "data": dia_atual(5)})
    cliente.post("/transacoes", headers=token, json={"descricao": "Mercado", "tipo": "saida", "valorCentavos": 12345, "categoria": "mercado", "data": dia_atual(10)})

    resumo = cliente.get(f"/resumo?mes={mes_atual()}", headers=token).json()
    assert resumo["entradasCentavos"] == 50000
    assert resumo["saldoCentavos"] == 37655
    assert any(c["categoria"] == "mercado" and c["saldoCentavos"] == -12345 for c in resumo["porCategoria"])
    assert len(resumo["porMes"]) == 6
    assert any(m["mes"] == mes_atual() and m["saldoCentavos"] == 37655 for m in resumo["porMes"])

    csv = cliente.get("/transacoes/exportar.csv", headers=token)
    assert csv.status_code == 200
    assert "Mercado" in csv.text
    assert csv.headers["content-type"].startswith("text/csv")


def test_metas_aporte_e_progresso(cliente, token):
    meta = cliente.post("/metas", headers=token, json={"nome": "Notebook", "valorObjetivoCentavos": 200000}).json()
    assert meta["percentual"] == 0
    depois = cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": 50000}).json()
    assert depois["valorAtualCentavos"] == 50000
    assert depois["percentual"] == 25.0
    assert depois["concluida"] is False


def test_validacoes_e_404(cliente, token):
    invalida = cliente.post("/transacoes", headers=token, json={"descricao": "X", "tipo": "saida", "valorCentavos": 0, "data": dia_atual()})
    assert invalida.status_code == 422
    assert cliente.get("/transacoes/9999", headers=token).status_code == 404
    assert cliente.get("/contas/9999", headers=token).status_code == 404
