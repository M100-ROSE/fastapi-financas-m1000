# 💰 Finanças M-1000 — API FastAPI

API completa de finanças pessoais com **FastAPI + Pydantic + SQLite + JWT** (implementado com HMAC da biblioteca padrão).

## Recursos

- **Autenticação JWT**: registro, login (`admin` / `m1000senha` já vem semeado) e rotas protegidas por `Authorization: Bearer`.
- **Contas**: CRUD com saldo calculado a partir das transações (corrente, poupança, carteira).
- **Transações**: CRUD com filtros por tipo, categoria, mês, período (`de`/`ate`), busca e conta; paginação; exportação **CSV**.
- **Metas**: criação, aportes, `percentual` (0–100, 1 casa) e `status` (`ativa`/`concluida`).
- **Resumo**: entradas/saídas do mês, saldo, por categoria, série dos últimos 6 meses e comparação com o mês anterior.

Valores monetários sempre em **centavos inteiros** (sem ponto flutuante).

## Novidades

### 1) Metas com aportes e status

`POST /metas/{id}/aportar` soma o valor ao saldo atual da meta. O corpo exige
`valorCentavos` inteiro maior que zero (senão **422**); meta inexistente retorna **404**.

```bash
curl -X POST localhost:8000/metas -H "Authorization: Bearer SEU_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"nome\":\"Notebook\",\"valorObjetivoCentavos\":200000}"

curl -X POST localhost:8000/metas/1/aportar -H "Authorization: Bearer SEU_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"valorCentavos\":50000}"
```

Resposta (criação, listagem `GET /metas` e aporte têm o mesmo formato):

```json
{
  "id": 1,
  "nome": "Notebook",
  "valorObjetivoCentavos": 200000,
  "valorAtualCentavos": 50000,
  "prazo": null,
  "percentual": 25.0,
  "status": "ativa",
  "concluida": false
}
```

- `percentual`: calculado como `valorAtualCentavos / valorObjetivoCentavos * 100`,
  **limitado a 0–100 e arredondado para 1 casa** (aportes acima do objetivo continuam em `100.0`).
- `status`: `"ativa"` ou `"concluida"`. Quando um aporte atinge ou excede o objetivo,
  o `status` passa a `"concluida"` (o campo legado `concluida: true/false` é mantido).
- Migração: bancos antigos (SQLite, mecanismo atual do projeto — sem SQLAlchemy/Alembic)
  ganham a coluna `status` automaticamente na abertura (`PRAGMA table_info` + `ALTER TABLE`
  com `DEFAULT 'ativa'`), com backfill para `concluida` nas metas que já atingiram o objetivo.

### 2) Filtro de transações por período

`GET /transacoes` aceita `?de=AAAA-MM-DD&ate=AAAA-MM-DD` (ambos inclusivos,
combináveis com os filtros existentes: `tipo`, `categoria`, `mes`, `busca`, `contaId`):

```bash
curl "localhost:8000/transacoes?de=2026-01-01&ate=2026-01-31" -H "Authorization: Bearer SEU_TOKEN"
```

- Cada parâmetro é opcional (só `de`, só `ate` ou nenhum dos dois funciona).
- Formato inválido (ex.: `15/01/2026`, `2026-13-01`) ou `de` maior que `ate`
  retorna **422** com mensagem em pt-BR, ex.: `"O parâmetro 'de' deve ser menor ou igual a 'ate'."`.

### 3) Resumo com comparação ao mês anterior

`GET /resumo?mes=AAAA-MM` (sem `mes`, usa o mês corrente) agora inclui `comparacao`:

```bash
curl "localhost:8000/resumo?mes=2026-02" -H "Authorization: Bearer SEU_TOKEN"
```

```json
{
  "mes": "2026-02",
  "saldoCentavos": 37655,
  "comparacao": {
    "mesAnterior": "2026-01",
    "variacaoCentavos": -62345,
    "variacaoPercentual": -62.3
  }
}
```

- `saldoAnterior` é derivável: `saldoCentavos - comparacao.variacaoCentavos`.
- `variacaoCentavos = saldo do mês - saldo do mês anterior` (entradas − saídas de cada mês).
- `variacaoPercentual = round(variacaoCentavos / abs(saldoAnterior) * 100, 1)` — o módulo
  evita sinal invertido quando o mês anterior fechou negativo (sair de −10000 para −5000 é `+50.0`).
- **Divisão por zero:** se o saldo do mês anterior for `0`, `variacaoPercentual` é **`null`**
  (a variação percentual é indefinida nesse caso).
- `mes` fora do formato `AAAA-MM` retorna **422** em pt-BR.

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
