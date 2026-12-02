"""M-295 (02/12/2026) — a troca do robô da prioridade aparece em ALTERAÇÕES do painel do pedido.

O pedido do dono: "toda vez que for acionado essa prioridade, o sistema vai em pedido e troca o
produto pela tag que deseja priorizar" — a troca, que já existe desde 27/08/2026, passa a gravar
uma linha em `pedido_alteracoes` ("Prioridade .sp: dg010.pi → dg010.sp · Trocado pelo sistema",
usuário "Sistema"), uma por item trocado e só depois do PUT que deu certo. As outras trocas do
mesmo robô (Flex, pedido num estoque só levado a outro estoque, lote irmão com saldo) seguem sem
linha. O exemplo é o do pedido: ML fiore 2000019945470912 (número 311954), Em aberto, dg010.pi
(26 em estoque; o dg010.sp tem 16), Qtd 1, 2.811,00 — com a prioridade .sp no dg010.

O Bling é FALSO (nada sai daqui) e reserva de verdade (virtual = físico − pedidos em aberto; kit =
a peça mais escassa), como em test_prioridade_reserva_real.py.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import (
    BlingOrder,
    FlexPedido,
    MargemAudit,
    NfCommand,
    Product,
    User,
    UserRole,
    UserStatus,
)
from app.models.pedido_situacao import PedidoAlteracao
from app.services import erp_acesso, nf_auto_enfileirar, nf_emissao_gerar
from app.services import pedido_alteracoes as svc
from app.services import prioridade_estoque as prio
from tests.test_nf_auto_enfileirar import _FakeRedis, _seed_loja
from tests.test_prioridade_flex import _contas_flex

NUMERO = "311954"
NUMEROLOJA = "2000019945470912"
BASE_BLING = 27_550_000_000
# O nome do cadastro (Estoque) — é o que a linha guarda, como na troca à mão.
NOME = {
    "dg010.pi": "Produto dg010 lote PI",
    "dg010.sp": "Produto dg010 lote SP",
    "dg053.ci": "Produto dg053 lote CI",
    "dg053.sp": "Produto dg053 lote SP",
    "a001.ci": "Fone a001 lote CI",
    "a001.pi": "Fone a001 lote PI",
    "a001.sp": "Fone a001 lote SP",
    "a020.pi": "Fone a020 lote PI",
    "a020.sp": "Fone a020 lote SP",
    "dg010.pi+a020.pi": "Kit dg010 + a020 lote PI",
}
TEXTO = "Prioridade .sp: dg010.pi → dg010.sp · Trocado pelo sistema"


def _bling_id(numero: str) -> int:
    return BASE_BLING + int(numero)


def _nome_bling(sku: str) -> str:
    """O nome do produto lido ao vivo (diferente do cadastro, para ver qual a linha guarda)."""
    return f"{sku} (lido ao vivo)"


class BlingComReserva:
    """Virtual = físico − o que os pedidos em aberto seguram; kit = a peça mais escassa. O PUT
    troca o item e, com ele, a reserva (modo substituir). `pedidos`: número → [(código, qtd,
    valor)]. `falha_put`: o PUT recusado (erro 67)."""

    def __init__(self, fisico: dict[str, int], pedidos: dict[str, list[tuple]]):
        self.fisico = {k.lower(): v for k, v in fisico.items()}
        self.pedidos = {n: [(c.lower(), q, v) for c, q, v in itens] for n, itens in pedidos.items()}
        self.ids: dict[str, int] = {}
        self.puts: list[tuple[str, list[str]]] = []
        self.observacoes: dict[str, str] = {}
        self.situacoes: list[tuple[int, int]] = []
        self.falha_put = False

    def _id(self, sku: str) -> int:
        return self.ids.setdefault(sku.lower(), 16_400_000_000 + len(self.ids))

    @staticmethod
    def _pecas(sku: str) -> list[str]:
        return [p.strip() for p in sku.lower().split("+") if p.strip()]

    def virtual(self, sku: str) -> int:
        pecas = self._pecas(sku)
        if len(pecas) > 1:
            return min(self.virtual(p) for p in pecas)
        peca = pecas[0]
        reservado = sum(
            q for itens in self.pedidos.values() for cod, q, _v in itens if peca in self._pecas(cod)
        )
        return self.fisico.get(peca, 0) - reservado

    async def find_active_product_by_sku(self, sku, estrito=False):
        if not all(p in self.fisico for p in self._pecas(sku)):
            return None
        return {
            "id": self._id(sku),
            "sku": sku.lower(),
            "name": _nome_bling(sku.lower()),
            "stock": self.virtual(sku),
        }

    async def get_order(self, bling_id):
        numero = str(int(bling_id) - BASE_BLING)
        return {
            "id": bling_id,
            "numero": numero,
            "numeroLoja": NUMEROLOJA,
            "situacao": {"id": 6},
            "contato": {"id": 1},
            "loja": {"id": 2},
            "observacoes": self.observacoes.get(numero, ""),
            "itens": [
                {
                    "id": 50 + i,
                    "codigo": c,
                    "quantidade": float(q),  # o Bling devolve 1.0
                    "valor": v,
                    "descricao": _nome_bling(c),
                    "produto": {"id": self._id(c)},
                }
                for i, (c, q, v) in enumerate(self.pedidos[numero])
            ],
        }

    async def update_order(self, bling_id, body):
        numero = str(int(bling_id) - BASE_BLING)
        if self.falha_put:
            req = httpx.Request("PUT", f"https://api.bling.com.br/Api/v3/pedidos/vendas/{bling_id}")
            raise httpx.HTTPStatusError(
                "400",
                request=req,
                response=httpx.Response(400, request=req, text='{"error":{"code":67}}'),
            )
        self.pedidos[numero] = [
            (i["codigo"].lower(), int(i["quantidade"]), i.get("valor")) for i in body["itens"]
        ]
        self.observacoes[numero] = body.get("observacoes") or ""
        self.puts.append((numero, [i["codigo"].lower() for i in body["itens"]]))
        return body

    async def update_order_situacao(self, bling_order_id, situacao_id):
        self.situacoes.append((bling_order_id, situacao_id))

    async def _request(self, method, path, params=None, **kw):
        """O saldo ao vivo (`GET /estoques/saldos`) do check de estoque e do GET do painel."""
        assert (method, path) == ("GET", "/estoques/saldos")
        sku_de = {i: s for s, i in self.ids.items()}
        ids = [int(v) for _k, v in params or []]
        req = httpx.Request("GET", "https://api.bling.com.br/Api/v3/estoques/saldos")
        dados = [
            {
                "produto": {"id": i},
                "saldoVirtualTotal": self.virtual(sku_de[i]),
                "saldoFisicoTotal": sum(self.fisico.get(p, 0) for p in self._pecas(sku_de[i])),
            }
            for i in ids
            if i in sku_de
        ]
        return httpx.Response(200, json={"data": dados}, request=req)


@pytest.fixture
def mapa() -> dict[str, str]:
    """A prioridade de cada número (o `_mapa_prioridades` da rodada): dg010 → .sp."""
    return {"dg010": "sp", "dg053": "sp"}


@pytest.fixture
def cenario(db: AsyncSession, monkeypatch, mapa):
    """Configuração de produção (substitui o item, pedido num estoque só ligado), sem a soma por
    família e sem o Flex (o teste do Flex liga)."""
    cfg = get_settings()
    monkeypatch.setattr(cfg, "prioridade_substitui_item", True)
    monkeypatch.setattr(cfg, "prioridade_pedido_estoque_unico", True)
    monkeypatch.setattr(cfg, "estoque_familia_redireciona", False)
    monkeypatch.setattr(cfg, "flex_pedido_no_sp", False)

    async def _mapa(session):
        return dict(mapa)

    monkeypatch.setattr(prio, "_mapa_prioridades", _mapa)

    async def _montar(fisico, pedidos, *, loja: str = "5001", dono: User | None = None):
        bling = BlingComReserva(fisico, pedidos)
        if dono is None:
            dono = User(
                open_id=f"email:{uuid.uuid4().hex[:8]}@x",
                email=f"{uuid.uuid4().hex[:8]}@x",
                name="dono",
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
            )
            db.add(dono)
            await db.flush()
        for sku, nome in NOME.items():
            db.add(Product(user_id=dono.id, sku=sku, name=nome, stock=0, situacao="A", formato="S"))
        for numero, itens in pedidos.items():
            for i, (cod, q, v) in enumerate(itens):
                db.add(
                    BlingOrder(
                        numero=numero,
                        bling_id=_bling_id(numero),
                        numeroloja=NUMEROLOJA,
                        loja=loja,
                        item_index=i,
                        item_codigo=cod,
                        item_produto_id=bling._id(cod),
                        item_descricao=_nome_bling(cod.lower()),
                        item_quantidade=q,
                        itemvalor=v,
                        situacao="6",
                        data=datetime.now(UTC) - timedelta(hours=1),
                        nome_destinatario="Cleso Menezes",
                        cep_destino="30570050",
                        endereco_destino="Rua Emídio Beruto",
                        numero_destino="30",
                        bairro_destino="Cinquentenário",
                        cidade_destino="Belo Horizonte",
                        uf_destino="MG",
                    )
                )
        await db.commit()

        async def _client(session):
            return bling

        monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _client)
        monkeypatch.setattr(svc, "_cliente_bling", _client)
        return bling

    return _montar


async def _linhas(db: AsyncSession) -> list[PedidoAlteracao]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(PedidoAlteracao).order_by(PedidoAlteracao.numero, PedidoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )


async def _espelho(db: AsyncSession, numero: str) -> list[str]:
    return list(
        (
            await db.execute(
                select(BlingOrder.item_codigo)
                .where(BlingOrder.numero == numero)
                .order_by(BlingOrder.item_index)
            )
        )
        .scalars()
        .all()
    )


async def _auditoria(db: AsyncSession) -> list[tuple]:
    return [
        (a.pedido_bling, a.valor_antigo, a.valor_novo, a.origem)
        for a in (await db.execute(select(MargemAudit).order_by(MargemAudit.id))).scalars()
    ]


EXEMPLO = {"dg010.pi": 27, "dg010.sp": 16}


# ─────────────── uma troca, uma linha ───────────────


async def test_o_exemplo_311954_uma_troca_uma_linha_com_os_campos_e_o_texto(db, cenario):
    """dg010.pi (26 em estoque) com a prioridade .sp no dg010 (16): o robô troca para o dg010.sp
    e grava UMA linha: o pedido, a hora da troca, "Sistema" sem pessoa nem chave da tela, os
    códigos e os nomes do cadastro, a origem e a quantidade, e o texto da foto 3. O resto (o PUT,
    as Observações, a cópia do pedido e o margem_audit) segue como antes."""
    bling = await cenario(EXEMPLO, {NUMERO: [("dg010.pi", 1, 2811.0)]})
    assert bling.virtual("dg010.pi") == 26 and bling.virtual("dg010.sp") == 16
    antes = datetime.now(UTC)
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=[NUMERO])
    await db.commit()
    depois = datetime.now(UTC)

    assert resumo["trocados"] == 1
    assert bling.puts == [(NUMERO, ["dg010.sp"])]
    (linha,) = await _linhas(db)
    assert (linha.numero, linha.bling_id, linha.tipo) == (
        NUMERO,
        _bling_id(NUMERO),
        "produto_trocado",
    )
    assert (linha.usuario_nome, linha.usuario_id, linha.idem_key) == ("Sistema", None, None)
    assert (linha.sku_antes, linha.nome_antes, linha.sku_depois, linha.nome_depois) == (
        "dg010.pi",
        NOME["dg010.pi"],
        "dg010.sp",
        NOME["dg010.sp"],
    )
    assert linha.dados == {"origem": "prioridade_estoque", "quantidade": 1}
    assert linha.texto == TEXTO
    assert antes <= linha.quando <= depois
    # O que já existia continua igual.
    assert (
        "SKU trocado pela prioridade de estoque: dg010.pi -> dg010.sp" in bling.observacoes[NUMERO]
    )
    assert await _espelho(db, NUMERO) == ["dg010.sp"]
    assert await _auditoria(db) == [(NUMERO, "dg010.pi", "dg010.sp", "prioridade_estoque")]

    # A volta seguinte: já está no .sp — nada muda e nenhuma linha nova.
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=[NUMERO])
    await db.commit()
    assert resumo["trocados"] == 0 and len(bling.puts) == 1
    assert len(await _linhas(db)) == 1


async def test_dois_itens_iguais_duas_linhas_cada_uma_com_a_sua_quantidade(db, cenario):
    """O mesmo código em dois itens do pedido: um PUT troca os dois e cada item ganha a sua linha
    (é o que a lista de PRODUTOS usa para mostrar o código novo nos dois)."""
    bling = await cenario(EXEMPLO, {"311955": [("dg010.pi", 1, 100.0), ("dg010.pi", 2, 200.0)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["311955"])
    await db.commit()

    assert resumo["trocados"] == 1 and bling.puts == [("311955", ["dg010.sp", "dg010.sp"])]
    linhas = await _linhas(db)
    assert [(a.sku_antes, a.sku_depois, a.texto) for a in linhas] == [
        ("dg010.pi", "dg010.sp", TEXTO),
        ("dg010.pi", "dg010.sp", TEXTO),
    ]
    assert [a.dados["quantidade"] for a in linhas] == [1, 2]
    assert await _espelho(db, "311955") == ["dg010.sp", "dg010.sp"]


async def test_kit_inteiro_uma_linha_so_pela_prioridade_da_1a_peca(db, cenario, mapa):
    """Kit dg010.pi+a020.pi: a prioridade é a do número da 1ª peça (dg010). O kit inteiro vira
    UMA linha com os códigos inteiros. O kit .sp não está no cadastro: o nome de depois é o do
    produto lido ao vivo (como na troca à mão)."""
    fisico = {"dg010.pi": 5, "a020.pi": 5, "dg010.sp": 5, "a020.sp": 5}
    bling = await cenario(fisico, {"311956": [("dg010.pi+a020.pi", 1, 300.0)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["311956"])
    await db.commit()

    assert resumo["trocados"] == 1 and bling.puts == [("311956", ["dg010.sp+a020.sp"])]
    (linha,) = await _linhas(db)
    assert linha.texto == (
        "Prioridade .sp: dg010.pi+a020.pi → dg010.sp+a020.sp · Trocado pelo sistema"
    )
    assert (linha.sku_antes, linha.nome_antes) == ("dg010.pi+a020.pi", NOME["dg010.pi+a020.pi"])
    assert (linha.sku_depois, linha.nome_depois) == (
        "dg010.sp+a020.sp",
        _nome_bling("dg010.sp+a020.sp"),
    )
    assert linha.dados == {"origem": "prioridade_estoque", "quantidade": 1}


async def test_kit_com_prioridade_so_na_2a_peca_nao_troca_nem_grava(db, cenario, mapa):
    """A prioridade só no a020 (2ª peça): o robô não troca o kit (a de sempre) e nada é gravado."""
    mapa.clear()
    mapa["a020"] = "sp"
    fisico = {"dg010.pi": 5, "a020.pi": 5, "dg010.sp": 5, "a020.sp": 5}
    bling = await cenario(fisico, {"311957": [("dg010.pi+a020.pi", 1, 300.0)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["311957"])
    await db.commit()
    assert resumo["trocados"] == 0 and bling.puts == []
    assert await _linhas(db) == []


# ─────────────── as outras trocas do robô: sem linha ───────────────


async def test_pedido_num_estoque_so_grava_so_o_item_da_prioridade(db, cenario):
    """dg010.pi + a001.pi, prioridade .sp só no dg010, o .sp com tudo: o pedido inteiro vai para
    o .sp (pedido num estoque só). Só o dg010 foi trocado pela prioridade dele: uma linha; o a001
    (sem prioridade) foi junto pelo estoque só e fica sem linha, como hoje."""
    fisico = {"dg010.pi": 5, "a001.pi": 5, "dg010.sp": 5, "a001.sp": 5}
    bling = await cenario(fisico, {"311958": [("dg010.pi", 1, 100.0), ("a001.pi", 1, 50.0)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["311958"])
    await db.commit()

    assert resumo["trocados"] == 2 and bling.puts == [("311958", ["dg010.sp", "a001.sp"])]
    assert "(pedido todo no estoque SP)" in bling.observacoes["311958"]
    (linha,) = await _linhas(db)
    assert (linha.sku_antes, linha.sku_depois, linha.texto) == ("dg010.pi", "dg010.sp", TEXTO)


async def test_pedido_num_estoque_so_levado_para_outro_estoque_nao_grava(db, cenario):
    """dg010.sp (já na prioridade) + a001.ci (sem prioridade): o .sp tem tudo e o a001 vai para o
    .sp pelo pedido num estoque só — a troca acontece, sem linha."""
    fisico = {"dg010.sp": 5, "a001.ci": 5, "a001.sp": 5}
    bling = await cenario(fisico, {"311959": [("dg010.sp", 1, 100.0), ("a001.ci", 1, 50.0)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["311959"])
    await db.commit()

    assert resumo["trocados"] == 1 and bling.puts == [("311959", ["dg010.sp", "a001.sp"])]
    assert await _auditoria(db) == [("311959", "a001.ci", "a001.sp", "prioridade_estoque")]
    assert await _linhas(db) == []


async def test_pedido_flex_vai_para_o_sp_sem_linha_mesmo_com_a_prioridade_sp(
    db, cenario, monkeypatch
):
    """Pedido Flex (sai de São Bernardo): o robô o leva para o .sp pela regra do Flex — que aqui
    coincide com a prioridade .sp do dg010. A troca é do Flex: sem linha, como hoje."""
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    admin = User(
        open_id=f"email:{uuid.uuid4().hex[:8]}@x",
        email=f"{uuid.uuid4().hex[:8]}@x",
        name="admin",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(admin)
    await db.flush()
    contas = await _contas_flex(db, admin.id, monkeypatch)
    db.add(
        FlexPedido(
            bling_id=_bling_id("311960"),
            plataforma="ml",
            integration_id=contas["sbc"],
            numeroloja=NUMEROLOJA,
            envio_tipo="self_service",
            no_sp=False,
        )
    )
    bling = await cenario(EXEMPLO, {"311960": [("dg010.pi", 1, 2811.0)]}, dono=admin)
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["311960"])
    await db.commit()

    assert resumo["trocados"] == 1 and resumo["flex_trocados"] == 1
    assert bling.puts == [("311960", ["dg010.sp"])]
    assert "(pedido Flex)" in bling.observacoes["311960"]
    assert await _linhas(db) == []


async def test_ida_com_linha_e_volta_sem_linha_o_incluir_nao_toma_a_linha(db, cenario, monkeypatch):
    """M295-R1 (02/12/2026), com o robô de verdade: o dg010.pi de 0,01 entrou pelo Incluir
    (gravado); a 1ª rodada o leva ao dg010.sp pela prioridade (com linha); o .sp fica negativo e,
    com a soma por família ligada, a 2ª rodada o devolve ao dg010.pi pelo lote irmão com saldo —
    obrigatória e SEM linha (item 5). O dg010.pi de 0,01 no pedido está explicado pelo robô (o
    rastro dele no margem_audit, mais novo que a linha): o Incluir dele conta como já gravado. Um
    Incluir do dg010.sp, que a linha pôs e a volta tirou, não."""
    numero = "311962"
    bling = await cenario(EXEMPLO, {numero: [("b007.20", 1, 248.0), ("dg010.pi", 1, 0.01)]})
    db.add(
        PedidoAlteracao(
            numero=numero,
            bling_id=_bling_id(numero),
            quando=datetime.now(UTC) - timedelta(minutes=30),
            usuario_id=None,
            usuario_nome="harry potter",
            tipo="produto_incluido",
            texto=svc.texto_produto_incluido(NOME["dg010.pi"], "dg010.pi"),
            sku_depois="dg010.pi",
            nome_depois=NOME["dg010.pi"],
            dados={"pedido": {"tipo": "incluir", "sku": "dg010.pi"}, "quantidade": 1},
        )
    )
    await db.commit()
    incluido = svc.TIPO_PRODUTO_INCLUIDO
    assert await svc._ja_registrada(db, numero, incluido, "dg010.pi") is True

    resumo = await prio.aplicar_prioridade_estoque(db, numeros=[numero])
    await db.commit()
    assert resumo["trocados"] == 1 and bling.puts == [(numero, ["b007.20", "dg010.sp"])]
    # Depois da linha do robô, o dg010.pi saiu do pedido: um Incluir dele ainda não está gravado.
    assert await svc._ja_registrada(db, numero, incluido, "dg010.pi") is False

    bling.fisico["dg010.sp"] = 0  # o .sp negativo (outros pedidos, o Flex)
    monkeypatch.setattr(prio, "_redireciona", lambda cod: cod.lower().startswith("dg010"))
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=[numero])
    await db.commit()
    assert resumo["trocados"] == 1 and bling.puts[-1] == (numero, ["b007.20", "dg010.pi"])
    assert await _espelho(db, numero) == ["b007.20", "dg010.pi"]
    assert [(a.tipo, a.usuario_nome, a.sku_antes, a.sku_depois) for a in await _linhas(db)] == [
        ("produto_incluido", "harry potter", None, "dg010.pi"),
        ("produto_trocado", "Sistema", "dg010.pi", "dg010.sp"),
    ]
    assert [(a, n) for _p, a, n, _o in await _auditoria(db)] in (
        [("dg010.pi", "dg010.sp"), ("dg010.sp", "dg010.pi")],
        [("dg010.sp", "dg010.pi"), ("dg010.pi", "dg010.sp")],
    )
    assert await svc._ja_registrada(db, numero, incluido, "dg010.pi") is True
    # O dg010.sp, que a linha pôs e a volta sem linha tirou: um Incluir dele não está gravado.
    assert await svc._ja_registrada(db, numero, incluido, "dg010.sp") is False


def test_so_a_troca_pela_prioridade_tem_tag():
    """A regra do item 5, pura: a tag nova é a prioridade do número (no kit, a da 1ª peça) e o
    pedido não é Flex."""
    m = {"dg010": "sp", "dg057": "sp", "dg054": "sp"}
    tag = prio.tag_da_prioridade
    assert tag({"antigo": "dg010.pi", "alvo": "dg010.sp"}, m, flex=False) == "sp"
    assert tag({"antigo": "DG010.PI", "alvo": "DG010.SP"}, m, flex=False) == "sp"
    assert tag({"antigo": "dg010.pi+a020.pi", "alvo": "dg010.sp+a020.sp"}, m, flex=False) == "sp"
    # Flex (o pedido, ou a troca marcada pelo `_decidir_flex`).
    assert tag({"antigo": "dg010.pi", "alvo": "dg010.sp"}, m, flex=True) is None
    assert tag({"antigo": "dg010.pi", "alvo": "dg010.sp", "flex": True}, m, flex=False) is None
    # Outra tag com saldo (o lote irmão, com a prioridade sem peça) e o estoque só para outro.
    assert tag({"antigo": "dg057.ci", "alvo": "dg057.pi"}, m, flex=False) is None
    assert (
        tag({"antigo": "dg054.sp", "alvo": "dg054.ci", "estoque_unico": "ci"}, m, flex=False)
        is None
    )
    # Sem prioridade no número; prioridade só da 2ª peça do kit; código sem tag.
    assert tag({"antigo": "a001.ci", "alvo": "a001.sp"}, m, flex=False) is None
    assert tag({"antigo": "a020.pi+dg010.pi", "alvo": "a020.sp+dg010.sp"}, m, flex=False) is None
    assert tag({"antigo": "b007.20", "alvo": "b007.24"}, m, flex=False) is None
    # O texto da coluna Alteração, sem citar o sistema de pedidos.
    texto = prio.texto_da_alteracao("sp", "dg010.pi", "dg010.sp")
    assert texto == TEXTO
    for t in (texto, prio.USUARIO_NA_ALTERACAO):
        assert "bling" not in t.lower()


# ─────────────── sem PUT certo, nada ───────────────


async def test_put_recusado_nao_grava_e_volta_sem_troca_tambem_nao(db, cenario):
    """O PUT recusado (erro 67): nada trocado, nada gravado. A volta em que o .sp não tem peça
    (dg053.ci com o .sp a 0, o exemplo): fica, sem linha. Com o PUT aceito, a linha vem."""
    bling = await cenario(
        {"dg010.pi": 27, "dg010.sp": 16, "dg053.ci": 5, "dg053.sp": 0},
        {NUMERO: [("dg010.pi", 1, 2811.0)], "311961": [("dg053.ci", 1, 100.0)]},
    )
    bling.falha_put = True
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=[NUMERO, "311961"])
    await db.commit()
    # O dg053.ci fica no lote dele (o .sp sem peça): "já no lote certo".
    assert resumo["trocados"] == 0 and resumo["falhas"] == 1 and resumo["ja_no_lote_certo"] == 1
    assert await _linhas(db) == []
    assert await _espelho(db, NUMERO) == ["dg010.pi"]
    assert await _espelho(db, "311961") == ["dg053.ci"]
    assert await _auditoria(db) == []

    bling.falha_put = False
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=[NUMERO, "311961"])
    await db.commit()
    assert resumo["trocados"] == 1
    assert [(a.numero, a.sku_depois) for a in await _linhas(db)] == [(NUMERO, "dg010.sp")]


async def test_erro_ao_gravar_a_linha_vai_para_o_log_e_o_resto_fica(db, cenario, monkeypatch):
    """A linha não grava (o banco recusa): vai para o log e o resto da troca fica — a cópia do
    pedido, o margem_audit e o commit de quem chamou."""
    monkeypatch.setattr(prio, "USUARIO_NA_ALTERACAO", "  ")  # o banco não aceita usuário vazio
    await cenario(EXEMPLO, {NUMERO: [("dg010.pi", 1, 2811.0)]})
    with capture_logs() as logs:
        resumo = await prio.aplicar_prioridade_estoque(db, numeros=[NUMERO])
    await db.commit()

    assert resumo["trocados"] == 1
    falhas = [e for e in logs if e["event"] == "prioridade_estoque_alteracao_falhou"]
    assert len(falhas) == 1
    assert (falhas[0]["log_level"], falhas[0]["pedido"], falhas[0]["de"], falhas[0]["para"]) == (
        "warning",
        NUMERO,
        "dg010.pi",
        "dg010.sp",
    )
    assert await _linhas(db) == []
    assert await _espelho(db, NUMERO) == ["dg010.sp"]
    assert await _auditoria(db) == [(NUMERO, "dg010.pi", "dg010.sp", "prioridade_estoque")]


# ─────────────── os três caminhos ───────────────


async def test_varredura_grava_a_linha(db, cenario):
    """O sweep próprio (sessão e commit dele)."""
    await cenario(EXEMPLO, {NUMERO: [("dg010.pi", 1, 2811.0)]})
    resumo = await prio.prioridade_estoque_sweep()
    assert resumo["trocados"] == 1
    (linha,) = await _linhas(db)
    assert (linha.numero, linha.texto, linha.usuario_nome) == (NUMERO, TEXTO, "Sistema")


async def _loja_shopee(db: AsyncSession) -> User:
    admin = User(
        open_id=f"email:adm-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(admin)
    await db.flush()
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930095")
    await db.commit()
    return admin


async def test_nf_automatica_grava_a_linha(db, cenario, monkeypatch):
    """A NF automática (o robô roda dentro dela, antes do check de estoque; o commit é dela)."""
    monkeypatch.setattr(nf_auto_enfileirar, "redis", _FakeRedis())
    admin = await _loja_shopee(db)
    await cenario(EXEMPLO, {NUMERO: [("dg010.pi", 1, 2811.0)]}, loja="930095", dono=admin)
    summary = await nf_auto_enfileirar.run_auto_enfileirar_nf()

    assert summary["enfileirados"] == 1, summary
    (linha,) = await _linhas(db)
    assert (linha.numero, linha.texto, linha.usuario_nome) == (NUMERO, TEXTO, "Sistema")
    assert await _espelho(db, NUMERO) == ["dg010.sp"]
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == [NUMERO]


async def test_enfileirar_grava_a_linha(db, cenario, client, auth_as):
    """O botão "Enfileirar" do Painel Faturamento (o commit é da rota)."""
    admin = await _loja_shopee(db)
    auth_as(admin)
    await cenario(EXEMPLO, {NUMERO: [("dg010.pi", 1, 2811.0)]}, loja="930095", dono=admin)
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": [NUMERO]})
    assert r.status_code == 200, r.text
    assert r.json()["pedidos_ok"] == 1

    (linha,) = await _linhas(db)
    assert (linha.numero, linha.texto, linha.usuario_nome) == (NUMERO, TEXTO, "Sistema")
    assert await _espelho(db, NUMERO) == ["dg010.sp"]


# ─────────────── o GET do painel ───────────────


async def test_get_do_painel_mostra_a_linha_e_o_estoque_do_codigo_novo(
    db, cenario, client, make_user, auth_as, monkeypatch
):
    """Data e hora em Brasília ("02/12/2026 16:40"), "Sistema" e o texto da foto 3. O estoque ao
    lado do produto (e o "Alterar") vale para o código novo, o da cópia do pedido."""
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "")
    harry = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({harry.email}))
    auth_as(harry)
    await cenario(EXEMPLO, {NUMERO: [("dg010.pi", 1, 2811.0)]}, dono=harry)
    await prio.aplicar_prioridade_estoque(db, numeros=[NUMERO])
    await db.commit()
    # A troca "às 16:40" de Brasília.
    await db.execute(
        update(PedidoAlteracao).values(quando=datetime(2026, 12, 2, 19, 40, tzinfo=UTC))
    )
    await db.commit()

    r = await client.get(f"/api/pedidos-venda/{NUMERO}/alteracoes")
    assert r.status_code == 200, r.text
    g = r.json()
    (a,) = g["alteracoes"]
    assert {k: v for k, v in a.items() if k != "id"} == {
        "quando": "2026-12-02T16:40:00-03:00",
        "data": "02/12/2026",
        "hora": "16:40",
        "usuario": "Sistema",
        "tipo": "produto_trocado",
        "texto": TEXTO,
        "sku_antes": "dg010.pi",
        "nome_antes": NOME["dg010.pi"],
        "sku_depois": "dg010.sp",
        "nome_depois": NOME["dg010.sp"],
        "quantidade": 1,
        "valor": None,
        "sku_recebe": None,
    }
    assert g["pode_alterar"] is True
    assert g["estoque"] == {"dg010.sp": {"disponivel": 15, "falta": False}}
