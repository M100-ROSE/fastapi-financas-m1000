# 💰 Finanças M-1000 — API FastAPI

API completa de finanças pessoais com **FastAPI + Pydantic + SQLite + JWT** (implementado com HMAC da biblioteca padrão).

## Recursos

- **Autenticação JWT**: registro, login (`admin` / `m1000senha` já vem semeado) e rotas protegidas por `Authorization: Bearer`.
- **Contas**: CRUD com saldo calculado a partir das transações (corrente, poupança, carteira).
- **Transações**: CRUD com filtros por tipo, categoria, mês, busca e conta; paginação; exportação **CSV**.
- **Metas**: criação, aportes e progresso percentual/concluída.
- **Resumo**: entradas/saídas do mês, saldo, por categoria e série dos últimos 6 meses.

Valores monetários sempre em **centavos inteiros** (sem ponto flutuante).

## Como rodar

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

Documentação interativa automática: abra `http://localhost:8000/docs`.

## Testes

```bash
python -m pytest tests -q
```

## Exemplos rápidos

```bash
# login
curl -X POST localhost:8000/auth/login -H "Content-Type: application/json" \
  -d "{\"usuario\":\"admin\",\"senha\":\"m1000senha\"}"

# resumo (com o token retornado)
curl localhost:8000/resumo -H "Authorization: Bearer SEU_TOKEN"
```

## Estrutura

- `app/main.py` — rotas FastAPI, dependência de autenticação e modelos Pydantic
- `app/db.py` — schema SQLite e regras de negócio
- `app/auth.py` — JWT HS256 e hash de senha (stdlib)
- `tests/test_api.py` — testes de integração com TestClient

Variáveis: `BANCO_CAMINHO` (SQLite, padrão `financas.db`), `SEGREDO_JWT`, `PORT`.
