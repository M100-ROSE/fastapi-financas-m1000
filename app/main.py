"""Finanças M-1000 — API FastAPI com JWT, contas, transações, metas e relatórios."""

import os
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import db
from .auth import emitir_token, hash_senha, verificar_token


class RegistrarRequest(BaseModel):
    usuario: str = Field(min_length=3)
    senha: str = Field(min_length=6)


class LoginRequest(BaseModel):
    usuario: str
    senha: str


class ContaCreate(BaseModel):
    nome: str = Field(min_length=1)
    tipo: Literal["corrente", "poupanca", "carteira"] = "corrente"
    saldoInicialCentavos: int = Field(default=0, ge=0)


class ContaUpdate(BaseModel):
    nome: str | None = None
    tipo: Literal["corrente", "poupanca", "carteira"] | None = None
    saldoInicialCentavos: int | None = Field(default=None, ge=0)


class TransacaoCreate(BaseModel):
    descricao: str = Field(min_length=1)
    tipo: Literal["entrada", "saida"]
    valorCentavos: int = Field(gt=0)
    categoria: str = "outros"
    data: str
    contaId: int | None = None


class TransacaoUpdate(BaseModel):
    descricao: str | None = None
    tipo: Literal["entrada", "saida"] | None = None
    valorCentavos: int | None = Field(default=None, gt=0)
    categoria: str | None = None
    data: str | None = None
    contaId: int | None = None


class MetaCreate(BaseModel):
    nome: str = Field(min_length=1)
    valorObjetivoCentavos: int = Field(gt=0)
    prazo: str | None = None


class AporteRequest(BaseModel):
    valorCentavos: int = Field(gt=0)


def criar_app(caminho_banco: str | None = None, segredo: str | None = None) -> FastAPI:
    caminho = caminho_banco or os.environ.get("BANCO_CAMINHO", "financas.db")
    segredo_efetivo = segredo or os.environ.get("SEGREDO_JWT", "dev-segredo-mude-em-producao")
    db.criar_banco(caminho)

    app = FastAPI(title="Finanças M-1000", description="API de finanças pessoais do M-1000 (FastAPI + SQLite + JWT).")
    app.state.caminho_banco = caminho
    app.state.segredo = segredo_efetivo

    def usuario_atual(authorization: str | None = Header(default=None)) -> str:
        token = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
        payload = verificar_token(token, segredo_efetivo) if token else None
        if not payload:
            raise HTTPException(status_code=401, detail="Não autorizado. Faça login para obter um token.")
        return str(payload.get("sub", ""))

    def tratar_erro(erro: db.ErroRegra) -> HTTPException:
        return HTTPException(status_code=erro.status, detail=erro.mensagem)

    @app.get("/saude")
    def saude() -> dict:
        return {"status": "ok", "servico": "fastapi-financas-m1000", "framework": "FastAPI + SQLite + JWT"}

    @app.post("/auth/registrar", status_code=201)
    def registrar(corpo: RegistrarRequest) -> dict:
        try:
            return db.registrar_usuario(caminho, corpo.usuario.strip(), hash_senha(corpo.usuario.strip(), corpo.senha))
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro

    @app.post("/auth/login")
    def login(corpo: LoginRequest) -> dict:
        linha = db.buscar_usuario(caminho, corpo.usuario)
        if linha is None or linha["senha_hash"] != hash_senha(corpo.usuario, corpo.senha):
            raise HTTPException(status_code=401, detail="Usuário ou senha inválidos.")
        return {"token": emitir_token({"sub": corpo.usuario}, segredo_efetivo), "usuario": corpo.usuario}

    @app.get("/contas")
    def listar_contas(_: str = Depends(usuario_atual)) -> dict:
        return {"contas": db.listar_contas(caminho)}

    @app.post("/contas", status_code=201)
    def criar_conta(corpo: ContaCreate, _: str = Depends(usuario_atual)) -> dict:
        try:
            return db.criar_conta(caminho, corpo.nome, corpo.tipo, corpo.saldoInicialCentavos)
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro

    @app.get("/contas/{conta_id}")
    def detalhar_conta(conta_id: int, _: str = Depends(usuario_atual)) -> dict:
        conta = db.buscar_conta(caminho, conta_id)
        if not conta:
            raise HTTPException(status_code=404, detail="Conta não encontrada.")
        return conta

    @app.put("/contas/{conta_id}")
    def editar_conta(conta_id: int, corpo: ContaUpdate, _: str = Depends(usuario_atual)) -> dict:
        patch = corpo.model_dump(exclude_unset=True)
        try:
            conta = db.atualizar_conta(caminho, conta_id, patch)
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro
        if not conta:
            raise HTTPException(status_code=404, detail="Conta não encontrada.")
        return conta

    @app.delete("/contas/{conta_id}", status_code=204)
    def excluir_conta(conta_id: int, _: str = Depends(usuario_atual)) -> None:
        if not db.remover_conta(caminho, conta_id):
            raise HTTPException(status_code=404, detail="Conta não encontrada.")

    @app.get("/transacoes")
    def listar_transacoes(
        tipo: str | None = None,
        categoria: str | None = None,
        mes: str | None = None,
        busca: str | None = None,
        contaId: int | None = None,
        de: str | None = None,
        ate: str | None = None,
        limite: int = Query(default=50, ge=1, le=200),
        deslocamento: int = Query(default=0, ge=0),
        _: str = Depends(usuario_atual),
    ) -> dict:
        # de/ate (AAAA-MM-DD, inclusivos) são validados em db.listar_transacoes:
        # formato inválido ou de > ate -> 422 em pt-BR.
        try:
            return db.listar_transacoes(
                caminho, tipo=tipo, categoria=categoria, mes=mes, busca=busca,
                conta_id=contaId, limite=limite, deslocamento=deslocamento,
                de=de, ate=ate,
            )
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro

    @app.post("/transacoes", status_code=201)
    def criar_transacao(corpo: TransacaoCreate, _: str = Depends(usuario_atual)) -> dict:
        try:
            return db.criar_transacao(caminho, corpo.model_dump())
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro

    @app.get("/transacoes/exportar.csv")
    def exportar_csv(mes: str | None = None, _: str = Depends(usuario_atual)) -> PlainTextResponse:
        return PlainTextResponse(
            db.exportar_csv(caminho, mes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="transacoes.csv"'},
        )

    @app.get("/transacoes/{transacao_id}")
    def detalhar_transacao(transacao_id: int, _: str = Depends(usuario_atual)) -> dict:
        transacao = db.buscar_transacao(caminho, transacao_id)
        if not transacao:
            raise HTTPException(status_code=404, detail="Transação não encontrada.")
        return transacao

    @app.put("/transacoes/{transacao_id}")
    def editar_transacao(transacao_id: int, corpo: TransacaoUpdate, _: str = Depends(usuario_atual)) -> dict:
        patch = corpo.model_dump(exclude_unset=True)
        try:
            transacao = db.atualizar_transacao(caminho, transacao_id, patch)
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro
        if not transacao:
            raise HTTPException(status_code=404, detail="Transação não encontrada.")
        return transacao

    @app.delete("/transacoes/{transacao_id}", status_code=204)
    def excluir_transacao(transacao_id: int, _: str = Depends(usuario_atual)) -> None:
        if not db.remover_transacao(caminho, transacao_id):
            raise HTTPException(status_code=404, detail="Transação não encontrada.")

    @app.get("/metas")
    def listar_metas(_: str = Depends(usuario_atual)) -> dict:
        return {"metas": db.listar_metas(caminho)}

    @app.post("/metas", status_code=201)
    def criar_meta(corpo: MetaCreate, _: str = Depends(usuario_atual)) -> dict:
        try:
            return db.criar_meta(caminho, corpo.nome, corpo.valorObjetivoCentavos, corpo.prazo)
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro

    @app.post("/metas/{meta_id}/aportar")
    def aportar_meta(meta_id: int, corpo: AporteRequest, _: str = Depends(usuario_atual)) -> dict:
        try:
            meta = db.aportar_meta(caminho, meta_id, corpo.valorCentavos)
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro
        if not meta:
            raise HTTPException(status_code=404, detail="Meta não encontrada.")
        return meta

    @app.delete("/metas/{meta_id}", status_code=204)
    def excluir_meta(meta_id: int, _: str = Depends(usuario_atual)) -> None:
        if not db.remover_meta(caminho, meta_id):
            raise HTTPException(status_code=404, detail="Meta não encontrada.")

    @app.get("/resumo")
    def obter_resumo(mes: str | None = None, _: str = Depends(usuario_atual)) -> dict:
        # mes inválido (fora de AAAA-MM) -> 422 em pt-BR; a resposta sempre
        # inclui `comparacao` com o mês anterior (ver db.resumo).
        try:
            return db.resumo(caminho, mes)
        except db.ErroRegra as erro:
            raise tratar_erro(erro) from erro

    return app


app = criar_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
