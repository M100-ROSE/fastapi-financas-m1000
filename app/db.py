"""Banco SQLite (sqlite3 da stdlib) + regras de negócio das finanças.

Erros de negócio levantam `ErroRegra` com o status HTTP correspondente.
"""

import re
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta


class ErroRegra(Exception):
    def __init__(self, mensagem: str, status: int = 400):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status


# Formatos aceitos nos parâmetros de consulta (de/ate do filtro e mes do resumo).
_FORMATO_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FORMATO_MES = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _validar_data(valor: str, campo: str) -> str:
    """Valida uma data estrita AAAA-MM-DD; levanta ErroRegra 422 em pt-BR."""
    if not _FORMATO_DATA.match(valor or ""):
        raise ErroRegra(
            f"O parâmetro '{campo}' deve estar no formato AAAA-MM-DD (ex.: 2026-01-15).",
            422,
        )
    try:
        date.fromisoformat(valor)
    except ValueError:
        raise ErroRegra(
            f"O parâmetro '{campo}' deve ser uma data válida no formato AAAA-MM-DD (ex.: 2026-01-15).",
            422,
        ) from None
    return valor


def _validar_mes(valor: str, campo: str = "mes") -> str:
    """Valida um mês estrito AAAA-MM (01–12); levanta ErroRegra 422 em pt-BR."""
    if not _FORMATO_MES.match(valor or ""):
        raise ErroRegra(
            f"O parâmetro '{campo}' deve estar no formato AAAA-MM (ex.: 2026-01).",
            422,
        )
    return valor


def _mes_anterior(mes_atual: str) -> str:
    _validar_mes(mes_atual)
    ano, mes = (int(parte) for parte in mes_atual.split("-"))
    if mes == 1:
        return f"{ano - 1:04d}-12"
    return f"{ano:04d}-{mes - 1:02d}"


@contextmanager
def conectar(caminho: str):
    conn = sqlite3.connect(caminho)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def criar_banco(caminho: str) -> None:
    with conectar(caminho) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL UNIQUE,
                senha_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS contas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                tipo TEXT NOT NULL DEFAULT 'corrente',
                saldo_inicial_centavos INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS transacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                descricao TEXT NOT NULL,
                tipo TEXT NOT NULL,
                valor_centavos INTEGER NOT NULL,
                categoria TEXT NOT NULL DEFAULT 'outros',
                data TEXT NOT NULL,
                conta_id INTEGER REFERENCES contas(id)
            );
            CREATE TABLE IF NOT EXISTS metas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                valor_objetivo_centavos INTEGER NOT NULL,
                valor_atual_centavos INTEGER NOT NULL DEFAULT 0,
                prazo TEXT,
                status TEXT NOT NULL DEFAULT 'ativa'
            );
            """
        )
        # Migração simples (mecanismo do projeto: sqlite3, sem SQLAlchemy/Alembic):
        # bancos antigos foram criados sem a coluna `status` em metas. Em vez de
        # recriar a tabela, adiciona a coluna com DEFAULT 'ativa' e faz backfill:
        # metas que já atingiram o objetivo passam a 'concluida'.
        colunas_metas = [
            linha["name"] for linha in conn.execute("PRAGMA table_info(metas)").fetchall()
        ]
        if "status" not in colunas_metas:
            conn.execute(
                "ALTER TABLE metas ADD COLUMN status TEXT NOT NULL DEFAULT 'ativa'"
            )
        conn.execute(
            """
            UPDATE metas SET status = 'concluida'
             WHERE valor_objetivo_centavos > 0
               AND valor_atual_centavos >= valor_objetivo_centavos
               AND status != 'concluida'
            """
        )
        conn.execute(
            """
            UPDATE metas SET status = 'ativa'
             WHERE status = 'concluida'
               AND valor_atual_centavos < valor_objetivo_centavos
            """
        )
        total = conn.execute("SELECT COUNT(*) AS n FROM usuarios").fetchone()["n"]
        if total == 0:
            from .auth import hash_senha

            conn.execute(
                "INSERT INTO usuarios (usuario, senha_hash) VALUES (?, ?)",
                ("admin", hash_senha("admin", "m1000senha")),
            )
            conn.execute(
                "INSERT INTO contas (nome, tipo, saldo_inicial_centavos) VALUES (?, ?, ?)",
                ("Conta principal", "corrente", 100000),
            )


# ----------------------------------------------------------------- usuários
def registrar_usuario(caminho: str, usuario: str, senha_hash: str) -> dict:
    with conectar(caminho) as conn:
        if conn.execute("SELECT id FROM usuarios WHERE usuario = ?", (usuario,)).fetchone():
            raise ErroRegra("Usuário já existe.", 409)
        cursor = conn.execute(
            "INSERT INTO usuarios (usuario, senha_hash) VALUES (?, ?)", (usuario, senha_hash)
        )
        return {"id": cursor.lastrowid, "usuario": usuario}


def buscar_usuario(caminho: str, usuario: str) -> sqlite3.Row | None:
    with conectar(caminho) as conn:
        return conn.execute("SELECT * FROM usuarios WHERE usuario = ?", (usuario,)).fetchone()


# ------------------------------------------------------------------- contas
TIPOS_CONTA = ("corrente", "poupanca", "carteira")


def _conta_para_dict(linha: sqlite3.Row, saldo_centavos: int) -> dict:
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "tipo": linha["tipo"],
        "saldoInicialCentavos": linha["saldo_inicial_centavos"],
        "saldoCentavos": saldo_centavos,
    }


def _saldo_conta(conn: sqlite3.Connection, conta_id: int, saldo_inicial: int) -> int:
    linha = conn.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN tipo = 'entrada' THEN valor_centavos
                                 WHEN tipo = 'saida' THEN -valor_centavos END), 0) AS total
          FROM transacoes WHERE conta_id = ?
        """,
        (conta_id,),
    ).fetchone()
    return saldo_inicial + int(linha["total"])


def listar_contas(caminho: str) -> list[dict]:
    with conectar(caminho) as conn:
        linhas = conn.execute("SELECT * FROM contas ORDER BY nome").fetchall()
        return [
            _conta_para_dict(l, _saldo_conta(conn, l["id"], l["saldo_inicial_centavos"]))
            for l in linhas
        ]


def buscar_conta(caminho: str, conta_id: int) -> dict | None:
    with conectar(caminho) as conn:
        linha = conn.execute("SELECT * FROM contas WHERE id = ?", (conta_id,)).fetchone()
        if not linha:
            return None
        return _conta_para_dict(linha, _saldo_conta(conn, linha["id"], linha["saldo_inicial_centavos"]))


def criar_conta(caminho: str, nome: str, tipo: str, saldo_inicial_centavos: int) -> dict:
    if tipo not in TIPOS_CONTA:
        raise ErroRegra(f"Tipo de conta inválido. Use {', '.join(TIPOS_CONTA)}.")
    with conectar(caminho) as conn:
        cursor = conn.execute(
            "INSERT INTO contas (nome, tipo, saldo_inicial_centavos) VALUES (?, ?, ?)",
            (nome.strip(), tipo, saldo_inicial_centavos),
        )
        conta_id = cursor.lastrowid
    resultado = buscar_conta(caminho, conta_id)
    assert resultado is not None
    return resultado


def atualizar_conta(caminho: str, conta_id: int, patch: dict) -> dict | None:
    atual = buscar_conta(caminho, conta_id)
    if not atual:
        return None
    if "tipo" in patch and patch["tipo"] not in TIPOS_CONTA:
        raise ErroRegra(f"Tipo de conta inválido. Use {', '.join(TIPOS_CONTA)}.")
    nome = patch.get("nome", atual["nome"])
    tipo = patch.get("tipo", atual["tipo"])
    saldo = patch.get("saldoInicialCentavos", atual["saldoInicialCentavos"])
    with conectar(caminho) as conn:
        conn.execute(
            "UPDATE contas SET nome = ?, tipo = ?, saldo_inicial_centavos = ? WHERE id = ?",
            (str(nome).strip(), tipo, saldo, conta_id),
        )
    return buscar_conta(caminho, conta_id)


def remover_conta(caminho: str, conta_id: int) -> bool:
    with conectar(caminho) as conn:
        cursor = conn.execute("DELETE FROM contas WHERE id = ?", (conta_id,))
        return cursor.rowcount > 0


# -------------------------------------------------------------- transações
def _transacao_para_dict(linha: sqlite3.Row) -> dict:
    return {
        "id": linha["id"],
        "descricao": linha["descricao"],
        "tipo": linha["tipo"],
        "valorCentavos": linha["valor_centavos"],
        "categoria": linha["categoria"],
        "data": linha["data"],
        "contaId": linha["conta_id"],
    }


def _validar_transacao(tipo: str, valor_centavos: int) -> None:
    if tipo not in ("entrada", "saida"):
        raise ErroRegra("Tipo inválido. Use entrada ou saida.")
    if not isinstance(valor_centavos, int) or valor_centavos <= 0:
        raise ErroRegra("Valor deve ser um inteiro em centavos maior que zero.")


def criar_transacao(caminho: str, dados: dict) -> dict:
    _validar_transacao(dados["tipo"], dados["valorCentavos"])
    conta_id = dados.get("contaId")
    if conta_id is not None and buscar_conta(caminho, conta_id) is None:
        raise ErroRegra("Conta não encontrada.", 404)
    with conectar(caminho) as conn:
        cursor = conn.execute(
            "INSERT INTO transacoes (descricao, tipo, valor_centavos, categoria, data, conta_id) VALUES (?, ?, ?, ?, ?, ?)",
            (
                dados["descricao"].strip(),
                dados["tipo"],
                dados["valorCentavos"],
                (dados.get("categoria") or "outros").strip() or "outros",
                dados["data"],
                conta_id,
            ),
        )
        transacao_id = cursor.lastrowid
    resultado = buscar_transacao(caminho, transacao_id)
    assert resultado is not None
    return resultado


def listar_transacoes(
    caminho: str,
    *,
    tipo: str | None = None,
    categoria: str | None = None,
    mes: str | None = None,
    busca: str | None = None,
    conta_id: int | None = None,
    limite: int = 50,
    deslocamento: int = 0,
    de: str | None = None,
    ate: str | None = None,
) -> dict:
    # Filtro por período (inclusivo): ?de=AAAA-MM-DD&ate=AAAA-MM-DD.
    # Cada parâmetro é opcional; juntos, exige de <= ate. Datas inválidas -> 422.
    if de is not None:
        _validar_data(de, "de")
    if ate is not None:
        _validar_data(ate, "ate")
    if de is not None and ate is not None and de > ate:
        raise ErroRegra("O parâmetro 'de' deve ser menor ou igual a 'ate'.", 422)
    condicoes: list[str] = []
    params: list = []
    if tipo in ("entrada", "saida"):
        condicoes.append("tipo = ?")
        params.append(tipo)
    if categoria:
        condicoes.append("categoria = ?")
        params.append(categoria)
    if mes:
        condicoes.append("substr(data, 1, 7) = ?")
        params.append(mes)
    if busca:
        condicoes.append("lower(descricao) LIKE lower(?)")
        params.append(f"%{busca}%")
    if conta_id is not None:
        condicoes.append("conta_id = ?")
        params.append(conta_id)
    if de is not None:
        condicoes.append("data >= ?")
        params.append(de)
    if ate is not None:
        condicoes.append("data <= ?")
        params.append(ate)
    where = f"WHERE {' AND '.join(condicoes)}" if condicoes else ""
    lim = min(200, max(1, limite))
    des = max(0, deslocamento)
    with conectar(caminho) as conn:
        total = conn.execute(f"SELECT COUNT(*) AS n FROM transacoes {where}", params).fetchone()["n"]
        linhas = conn.execute(
            f"SELECT * FROM transacoes {where} ORDER BY data DESC, id DESC LIMIT ? OFFSET ?",
            [*params, lim, des],
        ).fetchall()
    return {
        "transacoes": [_transacao_para_dict(l) for l in linhas],
        "total": total,
        "limite": lim,
        "deslocamento": des,
    }


def buscar_transacao(caminho: str, transacao_id: int) -> dict | None:
    with conectar(caminho) as conn:
        linha = conn.execute("SELECT * FROM transacoes WHERE id = ?", (transacao_id,)).fetchone()
    return _transacao_para_dict(linha) if linha else None


def atualizar_transacao(caminho: str, transacao_id: int, patch: dict) -> dict | None:
    atual = buscar_transacao(caminho, transacao_id)
    if not atual:
        return None
    novo = {**atual, **patch}
    _validar_transacao(novo["tipo"], novo["valorCentavos"])
    if novo.get("contaId") is not None and buscar_conta(caminho, novo["contaId"]) is None:
        raise ErroRegra("Conta não encontrada.", 404)
    with conectar(caminho) as conn:
        conn.execute(
            "UPDATE transacoes SET descricao = ?, tipo = ?, valor_centavos = ?, categoria = ?, data = ?, conta_id = ? WHERE id = ?",
            (
                str(novo["descricao"]).strip(),
                novo["tipo"],
                novo["valorCentavos"],
                (novo.get("categoria") or "outros").strip() or "outros",
                novo["data"],
                novo.get("contaId"),
                transacao_id,
            ),
        )
    return buscar_transacao(caminho, transacao_id)


def remover_transacao(caminho: str, transacao_id: int) -> bool:
    with conectar(caminho) as conn:
        cursor = conn.execute("DELETE FROM transacoes WHERE id = ?", (transacao_id,))
        return cursor.rowcount > 0


# ------------------------------------------------------------------- metas
def _meta_para_dict(linha: sqlite3.Row) -> dict:
    objetivo = linha["valor_objetivo_centavos"]
    atual = linha["valor_atual_centavos"]
    # Percentual calculado: sempre entre 0 e 100, com 1 casa decimal.
    # Aportes acima do objetivo mantêm 100.0 (não passa de 100.0).
    percentual_bruto = (atual / objetivo * 100) if objetivo else 0.0
    percentual = round(min(100.0, max(0.0, percentual_bruto)), 1)
    # `status` é persistido (migração em criar_banco); a derivação abaixo cobre
    # linhas lidas de um banco ainda sem a coluna. Atingir/exceder o objetivo
    # sempre resulta em "concluida".
    status = None
    if "status" in linha.keys():
        status = linha["status"]
    if objetivo and atual >= objetivo:
        status = "concluida"
    elif status not in ("ativa", "concluida"):
        status = "ativa"
    return {
        "id": linha["id"],
        "nome": linha["nome"],
        "valorObjetivoCentavos": objetivo,
        "valorAtualCentavos": atual,
        "prazo": linha["prazo"],
        "percentual": percentual,
        "status": status,
        "concluida": status == "concluida",
    }


def listar_metas(caminho: str) -> list[dict]:
    with conectar(caminho) as conn:
        return [_meta_para_dict(l) for l in conn.execute("SELECT * FROM metas ORDER BY nome").fetchall()]


def criar_meta(caminho: str, nome: str, valor_objetivo_centavos: int, prazo: str | None) -> dict:
    if valor_objetivo_centavos <= 0:
        raise ErroRegra("O objetivo da meta deve ser maior que zero (centavos).")
    with conectar(caminho) as conn:
        cursor = conn.execute(
            "INSERT INTO metas (nome, valor_objetivo_centavos, prazo, status) VALUES (?, ?, ?, 'ativa')",
            (nome.strip(), valor_objetivo_centavos, prazo),
        )
        meta_id = cursor.lastrowid
    with conectar(caminho) as conn:
        linha = conn.execute("SELECT * FROM metas WHERE id = ?", (meta_id,)).fetchone()
    return _meta_para_dict(linha)


def aportar_meta(caminho: str, meta_id: int, valor_centavos: int) -> dict | None:
    """Soma `valor_centavos` ao atual da meta; conclui ao atingir/exceder o objetivo.

    Retorna None se a meta não existe (a rota traduz para 404); valor <= 0 levanta
    ErroRegra (a rota/Pydantic traduzem para 422).
    """
    if not isinstance(valor_centavos, int) or isinstance(valor_centavos, bool) or valor_centavos <= 0:
        raise ErroRegra("O aporte deve ser maior que zero (centavos).", 422)
    with conectar(caminho) as conn:
        linha = conn.execute("SELECT * FROM metas WHERE id = ?", (meta_id,)).fetchone()
        if not linha:
            return None
        novo_atual = linha["valor_atual_centavos"] + valor_centavos
        objetivo = linha["valor_objetivo_centavos"]
        novo_status = "concluida" if objetivo and novo_atual >= objetivo else "ativa"
        conn.execute(
            "UPDATE metas SET valor_atual_centavos = ?, status = ? WHERE id = ?",
            (novo_atual, novo_status, meta_id),
        )
        linha = conn.execute("SELECT * FROM metas WHERE id = ?", (meta_id,)).fetchone()
    return _meta_para_dict(linha)


def remover_meta(caminho: str, meta_id: int) -> bool:
    with conectar(caminho) as conn:
        cursor = conn.execute("DELETE FROM metas WHERE id = ?", (meta_id,))
        return cursor.rowcount > 0


# ------------------------------------------------------------------ resumo
def _meses_recentes(quantidade: int = 6) -> list[str]:
    hoje = date.today()
    chaves = []
    for i in range(quantidade - 1, -1, -1):
        ano = hoje.year + (hoje.month - 1 - i) // 12
        mes = (hoje.month - 1 - i) % 12 + 1
        chaves.append(f"{ano:04d}-{mes:02d}")
    return chaves


def resumo(caminho: str, mes: str | None = None) -> dict:
    """Resumo do mês + comparação com o mês anterior (`comparacao`).

    `comparacao.variacaoCentavos` = saldo do mês - saldo do mês anterior.
    `comparacao.variacaoPercentual` = round(variacao / abs(saldoAnterior) * 100, 1)
    (o módulo evita sinal invertido quando o mês anterior fechou negativo:
    sair de -10000 para -5000 é melhora de +50.0%). Quando o saldo do mês
    anterior é 0, a divisão é indefinida e `variacaoPercentual` é null.
    """
    mes_atual = mes or date.today().strftime("%Y-%m")
    _validar_mes(mes_atual)
    mes_anterior = _mes_anterior(mes_atual)
    with conectar(caminho) as conn:
        todas = conn.execute("SELECT * FROM transacoes").fetchall()
        contas = conn.execute("SELECT * FROM contas").fetchall()
        saldo_contas = sum(
            _saldo_conta(conn, c["id"], c["saldo_inicial_centavos"]) for c in contas
        )

    def somar(linhas, tipo):
        return sum(l["valor_centavos"] for l in linhas if l["tipo"] == tipo)

    do_mes = [l for l in todas if l["data"][:7] == mes_atual]
    mapa: dict[str, dict] = {}
    for t in do_mes:
        item = mapa.setdefault(
            t["categoria"], {"categoria": t["categoria"], "entradasCentavos": 0, "saidasCentavos": 0}
        )
        if t["tipo"] == "entrada":
            item["entradasCentavos"] += t["valor_centavos"]
        else:
            item["saidasCentavos"] += t["valor_centavos"]
    por_categoria = [
        {**c, "saldoCentavos": c["entradasCentavos"] - c["saidasCentavos"]}
        for c in sorted(mapa.values(), key=lambda c: (-c["saidasCentavos"], c["categoria"]))
    ]
    por_mes = []
    for chave in _meses_recentes(6):
        do = [l for l in todas if l["data"][:7] == chave]
        entradas, saidas = somar(do, "entrada"), somar(do, "saida")
        por_mes.append(
            {"mes": chave, "entradasCentavos": entradas, "saidasCentavos": saidas, "saldoCentavos": entradas - saidas}
        )
    entradas, saidas = somar(do_mes, "entrada"), somar(do_mes, "saida")
    saldo_atual = entradas - saidas
    do_mes_anterior = [l for l in todas if l["data"][:7] == mes_anterior]
    saldo_anterior = somar(do_mes_anterior, "entrada") - somar(do_mes_anterior, "saida")
    variacao_centavos = saldo_atual - saldo_anterior
    variacao_percentual = (
        round(variacao_centavos / abs(saldo_anterior) * 100, 1) if saldo_anterior != 0 else None
    )
    return {
        "mes": mes_atual,
        "saldoContasCentavos": saldo_contas,
        "entradasCentavos": entradas,
        "saidasCentavos": saidas,
        "saldoCentavos": saldo_atual,
        "totalTransacoes": len(do_mes),
        "porCategoria": por_categoria,
        "porMes": por_mes,
        "comparacao": {
            "mesAnterior": mes_anterior,
            "variacaoCentavos": variacao_centavos,
            "variacaoPercentual": variacao_percentual,
        },
    }


def _campo_csv(valor) -> str:
    texto = str(valor or "")
    return f'"{texto.replace(chr(34), chr(34) * 2)}"' if any(c in texto for c in '";\n\r') else texto


def exportar_csv(caminho: str, mes: str | None = None) -> str:
    resultado = listar_transacoes(caminho, mes=mes, limite=200)
    linhas = ["id;descricao;tipo;valorCentavos;categoria;data;contaId"]
    for t in resultado["transacoes"]:
        linhas.append(
            ";".join(
                [
                    str(t["id"]),
                    _campo_csv(t["descricao"]),
                    t["tipo"],
                    str(t["valorCentavos"]),
                    _campo_csv(t["categoria"]),
                    t["data"],
                    "" if t["contaId"] is None else str(t["contaId"]),
                ]
            )
        )
    return "\ufeff" + "\n".join(linhas)


def dias_para_prazo(prazo: str | None) -> int | None:
    if not prazo:
        return None
    try:
        alvo = date.fromisoformat(prazo)
    except ValueError:
        return None
    return (alvo - date.today() + timedelta(days=0)).days
