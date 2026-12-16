import sqlite3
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


def mes_anterior() -> str:
    hoje = date.today()
    if hoje.month == 1:
        return f"{hoje.year - 1:04d}-12"
    return f"{hoje.year:04d}-{hoje.month - 1:02d}"


def dia_mes(mes: str, dia: int = 10) -> str:
    return f"{mes}-{min(28, dia):02d}"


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


# --------------------------------------------------------------- novidades
def test_meta_aportar_conclui_e_percentual_teto_100(cliente, token):
    meta = cliente.post("/metas", headers=token, json={"nome": "Notebook", "valorObjetivoCentavos": 200000}).json()
    assert meta["status"] == "ativa"
    assert meta["percentual"] == 0.0
    assert meta["concluida"] is False

    parcial = cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": 50000}).json()
    assert parcial["valorAtualCentavos"] == 50000
    assert parcial["percentual"] == 25.0
    assert parcial["status"] == "ativa"
    assert parcial["concluida"] is False

    # Atinge exatamente o objetivo -> conclui, com 100.0%.
    concluida = cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": 150000}).json()
    assert concluida["valorAtualCentavos"] == 200000
    assert concluida["percentual"] == 100.0
    assert concluida["status"] == "concluida"
    assert concluida["concluida"] is True

    # Aporte acima do objetivo soma no valor atual, mas o percentual não passa de 100.0.
    excedeu = cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": 50000}).json()
    assert excedeu["valorAtualCentavos"] == 250000
    assert excedeu["percentual"] == 100.0
    assert excedeu["status"] == "concluida"

    listagem = cliente.get("/metas", headers=token).json()["metas"]
    assert listagem[0]["status"] == "concluida"
    assert listagem[0]["percentual"] == 100.0


def test_meta_percentual_uma_casa_e_validacoes_aporte(cliente, token):
    meta = cliente.post("/metas", headers=token, json={"nome": "Viagem", "valorObjetivoCentavos": 30000}).json()
    depois = cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": 10000}).json()
    assert depois["percentual"] == 33.3
    assert depois["status"] == "ativa"

    assert cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": 0}).status_code == 422
    assert cliente.post(f"/metas/{meta['id']}/aportar", headers=token, json={"valorCentavos": -100}).status_code == 422
    assert cliente.post("/metas/9999/aportar", headers=token, json={"valorCentavos": 1000}).status_code == 404


def test_meta_status_migracao_banco_antigo(tmp_path):
    # Banco criado no schema antigo (sem coluna status em metas), com uma meta
    # já atingida e outra ativa: criar_banco deve migrar e fazer backfill.
    caminho = str(tmp_path / "antigo.db")
    conn = sqlite3.connect(caminho)
    conn.execute(
        """
        CREATE TABLE metas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            valor_objetivo_centavos INTEGER NOT NULL,
            valor_atual_centavos INTEGER NOT NULL DEFAULT 0,
            prazo TEXT
        )
        """
    )
    conn.execute("INSERT INTO metas (nome, valor_objetivo_centavos, valor_atual_centavos) VALUES ('Antiga', 10000, 10000)")
    conn.execute("INSERT INTO metas (nome, valor_objetivo_centavos, valor_atual_centavos) VALUES ('Ativa antiga', 10000, 5000)")
    conn.commit()
    conn.close()

    app = criar_app(caminho, segredo="segredo-teste")
    with TestClient(app) as cliente_antigo:
        login = cliente_antigo.post("/auth/login", json={"usuario": "admin", "senha": "m1000senha"})
        assert login.status_code == 200
        cabecalho = {"Authorization": f"Bearer {login.json()['token']}"}
        metas = {m["nome"]: m for m in cliente_antigo.get("/metas", headers=cabecalho).json()["metas"]}
        assert metas["Antiga"]["status"] == "concluida"
        assert metas["Antiga"]["percentual"] == 100.0
        assert metas["Ativa antiga"]["status"] == "ativa"
        assert metas["Ativa antiga"]["percentual"] == 50.0


def _criar_transacao(cliente, token, descricao, data):
    resposta = cliente.post(
        "/transacoes",
        headers=token,
        json={"descricao": descricao, "tipo": "entrada", "valorCentavos": 1000, "categoria": "teste", "data": data},
    )
    assert resposta.status_code == 201


def test_transacoes_filtro_periodo_de_ate(cliente, token):
    _criar_transacao(cliente, token, "Antes do periodo", dia_mes(mes_anterior(), 10))
    _criar_transacao(cliente, token, "Inicio", dia_atual(5))
    _criar_transacao(cliente, token, "Meio", dia_atual(10))
    _criar_transacao(cliente, token, "Fim", dia_atual(15))

    # de+ate inclusivos: só o dia 10.
    entre = cliente.get(f"/transacoes?de={dia_atual(6)}&ate={dia_atual(14)}", headers=token).json()
    assert entre["total"] == 1
    assert entre["transacoes"][0]["descricao"] == "Meio"

    # Fronteiras inclusive (de == ate).
    exato = cliente.get(f"/transacoes?de={dia_atual(10)}&ate={dia_atual(10)}", headers=token).json()
    assert exato["total"] == 1
    assert exato["transacoes"][0]["descricao"] == "Meio"

    # Só de.
    desde = cliente.get(f"/transacoes?de={dia_atual(11)}", headers=token).json()
    assert [t["descricao"] for t in desde["transacoes"]] == ["Fim"]

    # Só ate (inclui o mês anterior).
    ate = cliente.get(f"/transacoes?ate={dia_atual(5)}", headers=token).json()
    assert {t["descricao"] for t in ate["transacoes"]} == {"Antes do periodo", "Inicio"}


def test_transacoes_filtro_periodo_invalido_422(cliente, token):
    invertido = cliente.get(f"/transacoes?de={dia_atual(15)}&ate={dia_atual(5)}", headers=token)
    assert invertido.status_code == 422
    assert "menor ou igual" in invertido.json()["detail"]

    formato = cliente.get("/transacoes?de=15/01/2026", headers=token)
    assert formato.status_code == 422
    assert "AAAA-MM-DD" in formato.json()["detail"]

    assert cliente.get("/transacoes?ate=2026-13-01", headers=token).status_code == 422
    assert cliente.get("/transacoes?de=ontem", headers=token).status_code == 422


def test_resumo_comparacao_mes_anterior(cliente, token):
    _criar_transacao(cliente, token, "Salario anterior", dia_mes(mes_anterior(), 5))
    cliente.post("/transacoes", headers=token, json={"descricao": "Mesada", "tipo": "entrada", "valorCentavos": 49000, "categoria": "trabalho", "data": dia_atual(5)})
    cliente.post("/transacoes", headers=token, json={"descricao": "Mercado", "tipo": "saida", "valorCentavos": 12345, "categoria": "mercado", "data": dia_atual(10)})

    # Mês anterior: saldo 1000 (a helper cria entrada de 1000). Atual: 49000 - 12345 = 36655.
    resumo = cliente.get(f"/resumo?mes={mes_atual()}", headers=token).json()
    assert resumo["saldoCentavos"] == 36655
    comparacao = resumo["comparacao"]
    assert comparacao["mesAnterior"] == mes_anterior()
    assert comparacao["variacaoCentavos"] == 36655 - 1000
    # round(35655 / 1000 * 100, 1) — base positiva pequena, sem ambiguidade de sinal.
    assert comparacao["variacaoPercentual"] == pytest.approx(3565.5)


def test_resumo_comparacao_variacao_percentual_negativa(cliente, token):
    cliente.post("/transacoes", headers=token, json={"descricao": "Anterior", "tipo": "entrada", "valorCentavos": 100000, "categoria": "trabalho", "data": dia_mes(mes_anterior(), 5)})
    cliente.post("/transacoes", headers=token, json={"descricao": "Mesada", "tipo": "entrada", "valorCentavos": 50000, "categoria": "trabalho", "data": dia_atual(5)})
    cliente.post("/transacoes", headers=token, json={"descricao": "Mercado", "tipo": "saida", "valorCentavos": 12345, "categoria": "mercado", "data": dia_atual(10)})

    resumo = cliente.get(f"/resumo?mes={mes_atual()}", headers=token).json()
    assert resumo["comparacao"]["mesAnterior"] == mes_anterior()
    assert resumo["comparacao"]["variacaoCentavos"] == 37655 - 100000
    assert resumo["comparacao"]["variacaoPercentual"] == -62.3


def test_resumo_comparacao_sem_saldo_anterior_e_mes_invalido(cliente, token):
    cliente.post("/transacoes", headers=token, json={"descricao": "Mesada", "tipo": "entrada", "valorCentavos": 10000, "categoria": "trabalho", "data": dia_atual(5)})

    resumo = cliente.get(f"/resumo?mes={mes_atual()}", headers=token).json()
    assert resumo["comparacao"]["mesAnterior"] == mes_anterior()
    assert resumo["comparacao"]["variacaoCentavos"] == 10000
    # Saldo do mês anterior = 0 -> divisão indefinida -> null (documentado no README).
    assert resumo["comparacao"]["variacaoPercentual"] is None

    invalido = cliente.get("/resumo?mes=2026-13", headers=token)
    assert invalido.status_code == 422
    assert "AAAA-MM" in invalido.json()["detail"]
