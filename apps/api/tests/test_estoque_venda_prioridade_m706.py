"""M-706 (10/12/2026): a Prioridade e o Flex do pedido pelo Estoque de venda (M-705).

Com a chave em Ligado, o robô da prioridade lê o Disponível do Estoque (Físico − Reservado; kit =
a peça mais curta), uma leitura por volta, e não consulta o Bling; o item sem peça procura os outros
armazéns do número mesmo com "redirecionar" desligado; o destino precisa ser ativo no Estoque E no
Bling (o PUT precisa); o que não troca e por quê vai para ALTERAÇÕES. Em Observar tudo é como em
Desligado e a regra nova só anota. Desligado = como antes (os testes antigos de prioridade passam
iguais; aqui, a prova de que nem a leitura do Estoque acontece).

O Bling simulado reserva de verdade (como em test_prioridade_reserva_real.py) e o Estoque falso
devolve, a cada leitura, o Disponível dele. Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BlingOrder,
    FlexPedido,
    MargemAudit,
    PedidoAlteracao,
    Product,
    User,
    UserRole,
    UserStatus,
)
from app.services import estoque_familia, nf_emissao_gerar, saldo_lojas_erp
from app.services import prioridade_estoque as prio
from app.services.atendimento import brinde, troca
from tests.test_prioridade_flex import _contas_flex
from tests.test_prioridade_regras_robo_m360 import DG054, MANHA, QUI, SAB, TARDE, cena, em

__all__ = ["cena"]  # a fixture do M-360, para a volta do registro com o Estoque

LIGADO, OBSERVAR, DESLIGADO = (
    saldo_lojas_erp.LIGADO,
    saldo_lojas_erp.OBSERVAR,
    saldo_lojas_erp.DESLIGADO,
)


@pytest.fixture(autouse=True)
def _regras_novas_ligadas(monkeypatch):
    """11/12/2026: as regras novas da M-706 só valem com a chave ESTOQUE_VENDA_PRIORIDADE_FLEX em
    "ligado" (nasce desligada); aqui ela está ligada. Desligada = os testes de sempre da Prioridade."""
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", "ligado")


def _id(sku: str) -> int:
    return abs(hash(sku.lower())) % 10**6


def _pecas(sku: str) -> list[str]:
    return [p.strip() for p in sku.lower().split("+") if p.strip()]


class Bling:
    """Virtual = físico − o que os pedidos em aberto seguram; kit = a peça mais escassa. Anota as
    consultas de produto (com o Estoque em Ligado, nenhuma) e os PUTs; `recusa` = os pedidos cujo
    PUT o Bling recusa por saldo (erro 67, o corpo de verdade do Bling)."""

    def __init__(self, fisico: dict[str, int], pedidos: dict[str, list[tuple[str, int]]]):
        self.fisico = {k.lower(): v for k, v in fisico.items()}
        self.pedidos = {n: [(c.lower(), q) for c, q in itens] for n, itens in pedidos.items()}
        self.puts: list[tuple[str, list[str]]] = []
        self.tentativas: list[str] = []
        self.consultas: list[str] = []
        self.recusa: set[str] = set()

    def virtual(self, sku: str) -> int:
        pecas = _pecas(sku)
        if len(pecas) > 1:
            return min(self.virtual(p) for p in pecas)
        reservado = sum(
            q for itens in self.pedidos.values() for cod, q in itens if pecas[0] in _pecas(cod)
        )
        return self.fisico.get(pecas[0], 0) - reservado

    async def find_active_product_by_sku(self, sku, estrito=False):
        self.consultas.append(sku.lower())
        if not all(p in self.fisico for p in _pecas(sku)):
            return None
        return {"id": _id(sku), "sku": sku.lower(), "name": sku, "stock": self.virtual(sku)}

    async def get_order(self, bling_id):
        numero = str(bling_id)
        return {
            "id": bling_id,
            "numero": numero,
            "situacao": {"id": 6},
            "contato": {"id": 1},
            "loja": {"id": 2},
            "observacoes": "",
            "itens": [
                {"id": 50 + i, "codigo": c, "quantidade": q, "valor": 10.0, "produto": {"id": 1}}
                for i, (c, q) in enumerate(self.pedidos[numero])
            ],
        }

    async def update_order(self, bling_id, body):
        numero = str(bling_id)
        self.tentativas.append(numero)
        if numero in self.recusa:
            req = httpx.Request("PUT", f"https://bling.test/pedidos/vendas/{bling_id}")
            corpo = {
                "error": {
                    "type": "VALIDATION_ERROR",
                    "message": "Não foi possível salvar a venda",
                    "description": "A venda não pode ser salva",
                    "fields": [
                        {"code": 67, "msg": "Saldo de estoque insuficiente", "element": "itens"}
                    ],
                }
            }
            resp = httpx.Response(400, json=corpo, request=req)
            raise httpx.HTTPStatusError("400 Bad Request", request=req, response=resp)
        novos = [(i["codigo"].lower(), int(i["quantidade"])) for i in body["itens"]]
        self.pedidos[numero] = novos
        self.puts.append((numero, [c for c, _ in novos]))
        return body


class Estoque:
    """O Estoque de venda falso: a posição da chave e, a cada leitura, o Disponível de `fonte()`
    (mais os códigos só do Estoque; menos os `sem` registro). Conta as leituras."""

    def __init__(self, monkeypatch, fonte, estado: str = LIGADO) -> None:
        self.fonte = fonte
        self.estado = estado
        self.so_no_estoque: dict[str, int] = {}
        self.sem: set[str] = set()
        self.inativos: set[str] = set()
        self.fora_da_lista: set[str] = set()  # tag fora de Cadastros › Tag de envio
        self.incompleta = False
        self.leituras = 0
        monkeypatch.setattr(saldo_lojas_erp, "estado", self._estado)
        monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", self._ler)

    async def _estado(self) -> str:
        return self.estado

    def corpo(self) -> dict:
        saldos = {}
        for sku, disp in {**self.fonte(), **self.so_no_estoque}.items():
            if sku in self.sem:
                continue
            pecas = _pecas(sku)
            numero = "+".join(p.rsplit(".", 1)[0] for p in pecas)
            tag = pecas[0].rsplit(".", 1)[1] if "." in pecas[0] else None
            saldos[sku] = {
                "disponivel": disp,
                "venda": 0,
                "numero": numero,
                "armazem": f".{tag}" if tag and sku not in self.fora_da_lista else None,
                "kit": len(pecas) > 1,
                "ativo": sku not in self.inativos,
            }
        return {
            "chave": self.estado,
            "efetivo": self.estado,
            "produtos": len(saldos),
            "saldos": saldos,
        }

    async def _ler(self) -> saldo_lojas_erp.Leitura:
        self.leituras += 1
        if self.incompleta:
            corpo = {"chave": self.estado, "efetivo": self.estado, "erro": "timeout"}
            return saldo_lojas_erp.montar_leitura(corpo, None, self.estado)
        return saldo_lojas_erp.montar_leitura(self.corpo(), None, self.estado)


@pytest.fixture
def cenario(db: AsyncSession, monkeypatch):
    """A configuração de produção com "redirecionar" DESLIGADO e sem a soma por família (o item
    2 manda procurar os outros armazéns mesmo assim); prioridade .ci cadastrada."""
    cfg = get_settings()
    monkeypatch.setattr(cfg, "prioridade_substitui_item", True)
    monkeypatch.setattr(cfg, "prioridade_pedido_estoque_unico", True)
    monkeypatch.setattr(cfg, "estoque_familia_redireciona", False)
    monkeypatch.setattr(cfg, "flex_pedido_no_sp", False)

    class _Familia:
        estoque_familia_ativo = False
        estoque_familia_prefixos = ""
        estoque_familia_minimo = 5

    monkeypatch.setattr(estoque_familia, "get_settings", lambda: _Familia())
    mapa = {"dg052": "ci", "dg053": "ci", "dg054": "ci", "a001": "ci"}

    async def _mapa(session):
        return dict(mapa)

    monkeypatch.setattr(prio, "_mapa_prioridades", _mapa)

    async def _montar(fisico, pedidos, *, estado=LIGADO, kits=(), sem_produto=(), flex=()):
        """`kits`: os códigos de kit do catálogo; `sem_produto`: códigos com peça no Bling mas
        sem produto ativo no DaVinci."""
        bling = Bling(fisico, pedidos)
        dono = User(
            open_id=f"email:{uuid.uuid4().hex[:8]}@x",
            email=f"{uuid.uuid4().hex[:8]}@x",
            name="dono",
            role=UserRole.ADMIN,
            status=UserStatus.ACTIVE,
        )
        db.add(dono)
        await db.flush()
        catalogo = sorted({*bling.fisico, *(k.lower() for k in kits)} - set(sem_produto))
        for sku in catalogo:
            db.add(
                Product(
                    user_id=dono.id,
                    sku=sku,
                    name=sku,
                    stock=0,
                    situacao="A",
                    bling_product_id=_id(sku),
                )
            )
        for numero, itens in pedidos.items():
            for i, (cod, q) in enumerate(itens):
                db.add(
                    BlingOrder(
                        numero=numero,
                        bling_id=int(numero),
                        loja="5001",
                        item_index=i,
                        item_codigo=cod,
                        item_quantidade=q,
                        situacao="6",
                        data=datetime.now(UTC),
                    )
                )
        contas = await _contas_flex(db, dono.id, monkeypatch) if flex else {}
        for numero in flex:
            db.add(
                FlexPedido(
                    bling_id=int(numero),
                    plataforma="ml",
                    integration_id=contas["sbc"],
                    numeroloja=f"2000{numero}",
                    envio_tipo="self_service",
                    no_sp=False,
                )
            )
        await db.commit()

        async def _client(session):
            return bling

        monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _client)
        todos = sorted({*bling.fisico, *(k.lower() for k in kits)})
        estoque = Estoque(monkeypatch, lambda: {s: bling.virtual(s) for s in todos}, estado)
        return SimpleNamespace(bling=bling, estoque=estoque, mapa=mapa, contas=contas)

    return _montar


async def _avisos(db: AsyncSession, numero: str) -> list[str]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(PedidoAlteracao.texto)
                .where(
                    PedidoAlteracao.numero == numero,
                    PedidoAlteracao.tipo == prio.TIPO_AVISO_DO_ESTOQUE,
                )
                .order_by(PedidoAlteracao.id)
            )
        ).scalars()
    )


async def _itens(db: AsyncSession, numero: str) -> list[str]:
    db.expire_all()
    return list(
        (
            await db.execute(
                select(BlingOrder.item_codigo)
                .where(BlingOrder.numero == numero)
                .order_by(BlingOrder.item_index)
            )
        ).scalars()
    )


# ================================================================ Desligado


@pytest.mark.asyncio
async def test_desligado_nao_le_o_estoque_e_consulta_o_bling(db: AsyncSession, cenario):
    """Item 10: com a chave em Desligado, nem a leitura do Estoque acontece; a volta consulta o
    Bling como sempre, e com "redirecionar" desligado o item no .ra sem peça não sai dele."""
    c = await cenario(
        {"dg054.ci": 0, "dg054.ra": 0, "dg054.sp": 3},
        {"706001": [("dg054.ra", 1)]},
        estado=DESLIGADO,
    )
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706001"])
    await db.commit()
    assert c.estoque.leituras == 0
    assert c.bling.consultas  # o Bling foi lido
    assert c.bling.puts == [] and resumo["trocados"] == 0
    assert "estoque_venda" not in resumo and "observar" not in resumo
    assert await _avisos(db, "706001") == []


# ================================================================ Ligado


@pytest.mark.asyncio
async def test_ligado_le_o_estoque_uma_vez_e_nao_o_bling(db: AsyncSession, cenario):
    """Item 1: o .ci com 2 peças e 3 pedidos (Disponível −1): sai UM pedido (o Reservado já conta
    o próprio pedido; nada é descontado duas vezes). Uma leitura do Estoque, nenhuma consulta de
    produto ao Bling, e a troca aceita vai no resumo para a NF (M-708)."""
    c = await cenario(
        {"dg052.ci": 2, "dg052.sp": 10},
        {"706011": [("dg052.ci", 1)], "706012": [("dg052.ci", 1)], "706013": [("dg052.ci", 1)]},
    )
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706011", "706012", "706013"])
    await db.commit()
    assert c.estoque.leituras == 1
    assert c.bling.consultas == []
    assert resumo["trocados"] == 1 and len(c.bling.puts) == 1
    numero = c.bling.puts[0][0]
    assert resumo["estoque_venda"] == "ligado"
    assert resumo["trocas_estoque"] == [
        {"numero": numero, "antigo": "dg052.ci", "alvo": "dg052.sp", "qtd": 1}
    ]
    assert prio.descontos_das_trocas(resumo["trocas_estoque"]) == {"dg052.ci": 1, "dg052.sp": -1}

    # A volta seguinte (o Estoque já refez a reserva): o .ci a 0 cobre os dois que ficaram.
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706011", "706012", "706013"])
    await db.commit()
    assert len(c.bling.puts) == 1 and c.estoque.leituras == 2


@pytest.mark.asyncio
async def test_ligado_procura_os_outros_armazens_sem_redirecionar(db: AsyncSession, cenario):
    """Item 2: o item no .ra sem peça (Disponível −1), a prioridade .ci sem peça: com
    "redirecionar" desligado ele procura os outros armazéns do número, na ordem dos irmãos (.pi
    antes do .sp)."""
    c = await cenario(
        {"dg054.ci": 0, "dg054.pi": 1, "dg054.ra": 0, "dg054.sp": 5}, {"706021": [("dg054.ra", 1)]}
    )
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706021"])
    await db.commit()
    assert c.bling.puts == [("706021", ["dg054.pi"])] and resumo["trocados"] == 1
    assert await _itens(db, "706021") == ["dg054.pi"]


@pytest.mark.asyncio
async def test_ligado_so_os_armazens_da_lista_de_tag_de_envio(db: AsyncSession, cenario):
    """Item 2: os outros armazéns são os da lista de Cadastros › Tag de envio: o .sa (fora dela,
    o Estoque não dá armazém) não recebe, mesmo com peça; o .sp, depois dele, sim."""
    c = await cenario({"dg054.ci": 0, "dg054.sa": 5, "dg054.sp": 2}, {"706025": [("dg054.ci", 1)]})
    c.estoque.fora_da_lista.add("dg054.sa")
    await prio.aplicar_prioridade_estoque(db, numeros=["706025"])
    await db.commit()
    assert c.bling.puts == [("706025", ["dg054.sp"])]


@pytest.mark.asyncio
async def test_ligado_a_peca_dada_fica_descontada_na_volta(db: AsyncSession, cenario):
    """Item 1: dois pedidos sem peça no .ci; o .pi e o .sp com uma peça cada: o 1º vai para o .pi
    e o 2º, que não pode contar a mesma peça, vai para o .sp — sem reler nada depois do PUT."""
    c = await cenario(
        {"dg054.ci": 0, "dg054.pi": 1, "dg054.sp": 1},
        {"706031": [("dg054.ci", 1)], "706032": [("dg054.ci", 1)]},
    )
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706031", "706032"])
    await db.commit()
    assert c.bling.puts == [("706031", ["dg054.pi"]), ("706032", ["dg054.sp"])]
    assert resumo["trocados"] == 2 and c.estoque.leituras == 1 and c.bling.consultas == []


@pytest.mark.asyncio
async def test_ligado_prioridade_antes_do_proprio(db: AsyncSession, cenario):
    """A ordem: o armazém da prioridade com peça vem antes do próprio que cobre."""
    c = await cenario({"dg054.ci": 3, "dg054.sp": 3}, {"706041": [("dg054.sp", 1)]})
    await prio.aplicar_prioridade_estoque(db, numeros=["706041"])
    await db.commit()
    assert c.bling.puts == [("706041", ["dg054.ci"])]


@pytest.mark.asyncio
async def test_ligado_kit_troca_inteiro(db: AsyncSession, cenario):
    """Item 2: kit troca inteiro, todas as peças no mesmo armazém: o .ci tem o celular mas não o
    fone; o .sp tem os dois — o kit vai todo para o .sp."""
    c = await cenario(
        {"dg054.ra": 0, "a001.ra": 5, "dg054.ci": 4, "a001.ci": 0, "dg054.sp": 2, "a001.sp": 2},
        {"706051": [("dg054.ra+a001.ra", 1)]},
        kits=("dg054.ra+a001.ra", "dg054.ci+a001.ci", "dg054.sp+a001.sp"),
    )
    await prio.aplicar_prioridade_estoque(db, numeros=["706051"])
    await db.commit()
    assert c.bling.puts == [("706051", ["dg054.sp+a001.sp"])]


@pytest.mark.asyncio
async def test_ligado_kit_com_peca_faltando_nao_troca(db: AsyncSession, cenario):
    """Kit com peça faltando em todo armazém: nenhum tem o kit inteiro — não troca (nem leva só
    uma peça)."""
    c = await cenario(
        {"dg054.ra": 0, "a001.ra": 5, "dg054.ci": 4, "a001.ci": 0, "dg054.sp": 0, "a001.sp": 2},
        {"706061": [("dg054.ra+a001.ra", 1)]},
        kits=("dg054.ra+a001.ra", "dg054.ci+a001.ci", "dg054.sp+a001.sp"),
    )
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706061"])
    await db.commit()
    assert c.bling.puts == [] and resumo["trocados"] == 0
    assert await _itens(db, "706061") == ["dg054.ra+a001.ra"]


@pytest.mark.asyncio
async def test_codigo_so_no_estoque_nao_troca_e_anota(db: AsyncSession, cenario):
    """Item 3 (Prévia 127): o .sp tem peça, mas o código existe só no Estoque (sem produto ativo
    no Bling): não troca e diz por quê em ALTERAÇÕES — uma vez só."""
    c = await cenario({"dg054.ci": 0, "dg054.ra": 0}, {"706071": [("dg054.ci", 1)]})
    c.estoque.so_no_estoque["dg054.sp"] = 4
    for _ in range(2):
        resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706071"])
        await db.commit()
    assert c.bling.puts == [] and resumo["trocados"] == 0
    assert await _avisos(db, "706071") == ["o armazém .sp tem peça, mas ainda não recebe pedidos"]
    linha = (
        await db.execute(select(PedidoAlteracao).where(PedidoAlteracao.numero == "706071"))
    ).scalar_one()
    assert linha.usuario_nome == "Sistema" and linha.sku_antes is None and linha.sku_depois is None
    assert linha.dados["aviso"] == prio.AVISO_SO_NO_ESTOQUE


@pytest.mark.asyncio
async def test_destino_sem_produto_ativo_no_bling_nao_recebe(db: AsyncSession, cenario):
    """Item 3: a prioridade .sp tem peça no Estoque, mas o produto dele não está ativo no
    DaVinci (sem o id do Bling o PUT não sai): vai para o próximo com peça que recebe (.ra), e o
    porquê de não ir para o .sp fica em ALTERAÇÕES."""
    c = await cenario(
        {"dg054.ci": 0, "dg054.ra": 2, "dg054.sp": 5},
        {"706081": [("dg054.ci", 1)]},
        sem_produto=("dg054.sp",),
    )
    c.mapa["dg054"] = "sp"
    await prio.aplicar_prioridade_estoque(db, numeros=["706081"])
    await db.commit()
    assert c.bling.puts == [("706081", ["dg054.ra"])]
    assert await _avisos(db, "706081") == ["o armazém .sp tem peça, mas ainda não recebe pedidos"]


@pytest.mark.asyncio
async def test_peca_so_no_cd_nao_troca_e_anota(db: AsyncSession, cenario):
    """Item 4: o .cd não recebe pedido de celular: com a peça só lá, não troca e anota."""
    c = await cenario({"dg054.ci": 0, "dg054.sp": 0, "dg054.cd": 3}, {"706091": [("dg054.ci", 1)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706091"])
    await db.commit()
    assert c.bling.puts == [] and resumo["trocados"] == 0
    assert await _avisos(db, "706091") == ["a peça está só no .cd, que não recebe este pedido"]


@pytest.mark.asyncio
async def test_mala_do_cd_nao_troca(db: AsyncSession, cenario):
    """Item 4: a mala já sai do .cd e não troca (nem anota)."""
    c = await cenario({"b025.12.cd": 0, "b025.12.sp": 5}, {"706101": [("b025.12.cd", 1)]})
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706101"])
    await db.commit()
    assert c.bling.puts == [] and resumo["trocados"] == 0
    assert await _avisos(db, "706101") == []


@pytest.mark.asyncio
async def test_codigo_ausente_do_estoque_e_nao_sei(db: AsyncSession, cenario):
    """Item 7: o código do item sem registro no Estoque = não sei: não troca (o pedido fica para a
    próxima volta, como a consulta que falha) e não fura a trava de 60 min — mesmo com o robô
    tendo trazido o pedido para cá há 10 min (hoje o "não existe" no Bling vira troca
    necessária)."""
    c = await cenario({"dg054.ci": 0, "dg054.sp": 5}, {"706111": [("dg054.ci", 1)]})
    c.estoque.sem.add("dg054.ci")
    db.add(
        MargemAudit(
            pedido_bling="706111",
            bling_id="706111",
            sku="dg054.sp",
            valor_antigo="dg054.sp",
            valor_novo="dg054.ci",
            origem="prioridade_estoque",
            acao="sku",
            created_at=datetime.now(UTC) - timedelta(minutes=10),
        )
    )
    await db.commit()
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706111"])
    await db.commit()
    assert c.bling.puts == [] and resumo["trocados"] == 0
    assert resumo["adiados"] == ["706111"] and c.bling.consultas == []


@pytest.mark.asyncio
async def test_disponivel_negativo_fura_a_trava(db: AsyncSession, cenario):
    """Item 7: o Disponível negativo do código atual fura a trava de 60 min, como o saldo
    negativo de hoje."""
    c = await cenario({"dg057.ci": 0, "dg057.sp": 36}, {"706121": [("dg057.ci", 1)]})
    db.add(
        MargemAudit(
            pedido_bling="706121",
            bling_id="706121",
            sku="dg057.sp",
            valor_antigo="dg057.sp",
            valor_novo="dg057.ci",
            origem="prioridade_estoque",
            acao="sku",
            created_at=datetime.now(UTC) - timedelta(minutes=10),
        )
    )
    await db.commit()
    c.mapa["dg057"] = "ci"
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706121"])
    await db.commit()
    assert resumo["trocados"] == 1 and c.bling.puts == [("706121", ["dg057.sp"])]


@pytest.mark.asyncio
async def test_trava_segura_a_volta_opcional(db: AsyncSession, cenario):
    """Item 7 (o resto da trava, igual): o pedido no .sp que cobre, tirado do .ci há 10 min,
    não volta para o .ci da prioridade antes da janela."""
    c = await cenario({"dg057.ci": 3, "dg057.sp": 36}, {"706131": [("dg057.sp", 1)]})
    c.mapa["dg057"] = "ci"
    db.add(
        MargemAudit(
            pedido_bling="706131",
            bling_id="706131",
            sku="dg057.ci",
            valor_antigo="dg057.ci",
            valor_novo="dg057.sp",
            origem="prioridade_estoque",
            acao="sku",
            created_at=datetime.now(UTC) - timedelta(minutes=10),
        )
    )
    await db.commit()
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706131"])
    assert resumo["trocados"] == 0 and resumo["anti_vai_e_volta"] == 1 and c.bling.puts == []


@pytest.mark.asyncio
async def test_recusa_67_fica_o_codigo_antigo_e_nao_tenta_de_novo(db: AsyncSession, cenario):
    """Item 3: o Bling recusa o PUT por saldo (erro 67): fica o código antigo, a linha em
    ALTERAÇÕES e o pedido não é tentado de novo."""
    c = await cenario({"dg052.ci": 0, "dg052.sp": 10}, {"706141": [("dg052.ci", 1)]})
    c.bling.recusa.add("706141")
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706141"])
    await db.commit()
    assert c.bling.tentativas == ["706141"] and c.bling.puts == []
    assert resumo["falhas"] == 1 and resumo["recusados_saldo"] == 1
    assert "adiados" not in resumo  # a NF segue com o código antigo (a conferência decide)
    assert resumo["trocas_estoque"] == []
    assert await _itens(db, "706141") == ["dg052.ci"]
    assert await _avisos(db, "706141") == ["recusado: saldo insuficiente em dg052.sp"]

    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706141"])
    await db.commit()
    assert c.bling.tentativas == ["706141"] and resumo["recusado_antes"] == 1
    assert await _avisos(db, "706141") == ["recusado: saldo insuficiente em dg052.sp"]


@pytest.mark.asyncio
async def test_outra_recusa_do_bling_tenta_de_novo(db: AsyncSession, cenario):
    """Só o erro 67 segura o pedido: outra recusa do Bling segue como hoje (tenta na próxima)."""
    c = await cenario({"dg052.ci": 0, "dg052.sp": 10}, {"706151": [("dg052.ci", 1)]})

    async def _recusa(bling_id, body):
        c.bling.tentativas.append(str(bling_id))
        raise ValueError("erro 12: venda inválida")

    c.bling.update_order = _recusa
    for _ in range(2):
        resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706151"])
        await db.commit()
    assert c.bling.tentativas == ["706151", "706151"] and resumo["falhas"] == 1
    assert await _avisos(db, "706151") == []


@pytest.mark.asyncio
async def test_leitura_incompleta_nao_troca(db: AsyncSession, cenario):
    """Item 7: a leitura do Estoque falhou (a trava do M-705): ninguém troca, os pedidos ficam
    para a próxima volta e o Bling não é consultado no lugar."""
    c = await cenario(
        {"dg052.ci": 0, "dg052.sp": 10}, {"706161": [("dg052.ci", 1)], "706162": [("dg052.sp", 1)]}
    )
    c.estoque.incompleta = True
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706161", "706162"])
    await db.commit()
    assert c.bling.puts == [] and c.bling.consultas == [] and resumo["trocados"] == 0
    assert sorted(resumo["adiados"]) == ["706161", "706162"]
    assert resumo["estoque_venda"] == "incompleta"


@pytest.mark.asyncio
async def test_flex_vai_inteiro_para_o_armazem_flex_da_conta(
    db: AsyncSession, cenario, monkeypatch
):
    """Item 5: o pedido Flex vai inteiro para o armazém Flex da conta (coluna Flex de Cadastros ›
    Contas), aqui o .ra — não para o .sp do local de saída."""
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    c = await cenario(
        {"dg053.ci": 10, "a001.ci": 10, "dg053.ra": 2, "a001.ra": 2, "dg053.sp": 5, "a001.sp": 5},
        {"706171": [("dg053.ci+a001.ci", 1)]},
        kits=("dg053.ci+a001.ci", "dg053.ra+a001.ra", "dg053.sp+a001.sp"),
        flex=["706171"],
    )

    async def _coluna(session, integracoes):
        return {iid: "ra" for iid in integracoes if iid == c.contas["sbc"]}

    monkeypatch.setattr(prio, "_armazem_flex_das_contas", _coluna)
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706171"])
    await db.commit()
    assert c.bling.puts == [("706171", ["dg053.ra+a001.ra"])]
    assert resumo["flex_trocados"] == 1 and c.bling.consultas == []


@pytest.mark.asyncio
async def test_flex_sem_peca_no_armazem_da_conta_nao_vai(db: AsyncSession, cenario, monkeypatch):
    """Item 5: sem peça no armazém Flex da conta, não vai (nem para outro armazém)."""
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    c = await cenario(
        {"dg053.ci": 10, "dg053.ra": 0, "dg053.sp": 5},
        {"706181": [("dg053.ci", 1)]},
        flex=["706181"],
    )

    async def _coluna(session, integracoes):
        return dict.fromkeys(integracoes, "ra")

    monkeypatch.setattr(prio, "_armazem_flex_das_contas", _coluna)
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706181"])
    await db.commit()
    assert c.bling.puts == [] and resumo["flex_sem_sp"] == 1


@pytest.mark.asyncio
async def test_flex_de_conta_sem_armazem_segue_a_regra_de_sempre(
    db: AsyncSession, cenario, monkeypatch
):
    """Item 5: a conta sem armazém Flex na coluna ("—"): a regra de sempre, como no M-373 (o
    local de saída do Flex, o .sp), e o resumo diz quais."""
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    c = await cenario(
        {"dg053.ci": 10, "dg053.sp": 5}, {"706191": [("dg053.ci", 1)]}, flex=["706191"]
    )

    async def _coluna(session, integracoes):
        return {}

    monkeypatch.setattr(prio, "_armazem_flex_das_contas", _coluna)
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706191"])
    await db.commit()
    assert c.bling.puts == [("706191", ["dg053.sp"])] and resumo["flex_trocados"] == 1
    assert resumo["flex_sem_armazem"] == ["706191"]


@pytest.mark.asyncio
async def test_armazem_flex_das_contas_sem_contas_e_vazio(db: AsyncSession):
    assert await prio._armazem_flex_das_contas(db, set()) == {}
    assert await prio._armazem_flex_das_contas(db, {uuid.uuid4()}) == {}


# ================================================================ Observar


@pytest.mark.asyncio
async def test_observar_so_anota_o_que_a_regra_nova_trocaria(db: AsyncSession, cenario):
    """Item 6: em Observar tudo é como em Desligado (o .ra sem peça fica, "redirecionar" está
    desligado) e a regra nova só anota o que faria — uma vez só; nada vai ao Bling por ela."""
    c = await cenario(
        {"dg054.ci": 0, "dg054.ra": 0, "dg054.sp": 3},
        {"706201": [("dg054.ra", 1)]},
        estado=OBSERVAR,
    )
    for _ in range(2):
        resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706201"])
        await db.commit()
    assert c.bling.puts == [] and c.bling.tentativas == [] and resumo["trocados"] == 0
    assert c.bling.consultas  # a volta de sempre leu o Bling
    assert resumo["observar"]["trocaria"] == 1
    assert "estoque_venda" not in resumo
    assert await _avisos(db, "706201") == [
        "Observar · Prioridade .sp: trocaria dg054.ra → dg054.sp · nada foi trocado"
    ]
    assert await _itens(db, "706201") == ["dg054.ra"]
    audit = (await db.execute(select(MargemAudit))).scalars().all()
    assert audit == []


@pytest.mark.asyncio
async def test_observar_a_volta_de_sempre_e_a_de_desligado(db: AsyncSession, cenario):
    """Item 6: o que a volta de sempre faz em Observar é o que faz em Desligado (a troca pela
    prioridade sai igual), e a regra nova que decidiria o mesmo não anota nada."""
    c = await cenario(
        {"dg052.ci": 2, "dg052.sp": 10},
        {"706211": [("dg052.sp", 1)]},
        estado=OBSERVAR,
    )
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706211"])
    await db.commit()
    assert c.bling.puts == [("706211", ["dg052.ci"])] and resumo["trocados"] == 1
    assert resumo["observar"]["trocaria"] == 1
    assert await _avisos(db, "706211") == [
        "Observar · Prioridade .ci: trocaria dg052.sp → dg052.ci · nada foi trocado"
    ]


@pytest.mark.asyncio
async def test_observar_com_leitura_incompleta_nao_anota(db: AsyncSession, cenario):
    c = await cenario(
        {"dg054.ci": 0, "dg054.ra": 0, "dg054.sp": 3},
        {"706221": [("dg054.ra", 1)]},
        estado=OBSERVAR,
    )
    c.estoque.incompleta = True
    resumo = await prio.aplicar_prioridade_estoque(db, numeros=["706221"])
    await db.commit()
    assert "observar" not in resumo and await _avisos(db, "706221") == []


# ================================================================ o registro das regras (M-360)


async def _estoque_da_cena(monkeypatch, cena_) -> Estoque:
    return Estoque(
        monkeypatch, lambda: {s: cena_.bling.virtual(s) for s in cena_.bling.fisico}, LIGADO
    )


@pytest.mark.asyncio
async def test_registro_das_regras_pelo_estoque(db: AsyncSession, cena, monkeypatch):
    """Item 8: o registro das regras (M-360) lê pelo mesmo Estoque e dá a mesma conta do exemplo
    do dg054 — sem consultar produto nem saldo no Bling."""
    estoque = await _estoque_da_cena(monkeypatch, cena)
    await cena.pedido(312001, [("dg054.ci", 1)], em(QUI, "10:15"))
    await cena.pedido(312002, [("dg054.ci", 2)], em(QUI, "14:20"))
    await cena.pedido(312003, [("dg054.ci", 1)], em(QUI, "11:59:40"))
    await cena.pedido(312004, [("dg054.ci", 1)], em(SAB, "10:00"))
    resumo = await prio.prioridade_estoque_sweep()
    assert resumo["trocados"] == 4 and estoque.leituras == 1
    assert await cena.ficou() == {
        312001: ("sp", "sp", MANHA),
        312002: ("sp", "ci", TARDE),
        312003: ("sp", "sp", MANHA),
        312004: ("sp", "sp", "Geral 1º"),
    }
    assert [c for c in cena.bling.chamadas if c[0] == "produto"] == []
    assert cena.bling.extras == []
    assert DG054.geral == (".sp", ".ci")


# ================================================================ peças soltas


def _leitura(saldos: dict[str, int], **extra) -> saldo_lojas_erp.Leitura:
    corpo = {
        "chave": LIGADO,
        "efetivo": LIGADO,
        "saldos": {
            sku: {
                "disponivel": d,
                "venda": 0,
                "numero": "+".join(p.rsplit(".", 1)[0] if "." in p else p for p in _pecas(sku)),
                "armazem": f".{sku.rsplit('.', 1)[1]}" if "." in sku and "+" not in sku else None,
                "kit": "+" in sku,
                "ativo": True,
                **extra.get(sku, {}),
            }
            for sku, d in saldos.items()
        },
    }
    return saldo_lojas_erp.montar_leitura(corpo, None, LIGADO)


def test_disponivel_do_kit_pela_peca_dada():
    """O kit que divide o fone com o que a volta já deu: o Disponível cai pela peça; e o
    código de onde o pedido saiu ganha a peça de volta (o kit dele também)."""
    est = prio._Estoque(
        _leitura(
            {
                "a001.sp": 2,
                "dg054.sp": 5,
                "dg053.sp": 5,
                "dg054.sp+a001.sp": 2,
                "dg053.ci": -1,
                "a001.ci": 0,
                "dg053.ci+a001.ci": -1,
            }
        ),
        {},
    )
    est.tomar([{"antigo": "dg053.ci+a001.ci", "alvo": "dg053.sp+a001.sp", "qtd": 1}])
    assert est.disponivel("a001.sp") == 1
    assert est.disponivel("dg054.sp+a001.sp") == 1
    assert est.disponivel("dg054.sp") == 5
    assert est.disponivel("dg053.ci") == 0 and est.disponivel("dg053.ci+a001.ci") == 0
    assert est.disponivel("xx.sp") is None
    # O PUT que pode não ter valido: só dá a que entra.
    est2 = prio._Estoque(_leitura({"dg053.ci": -1, "dg053.sp": 5}), {})
    est2.tomar([{"antigo": "dg053.ci", "alvo": "dg053.sp", "qtd": 1}], devolver=False)
    assert (est2.disponivel("dg053.ci"), est2.disponivel("dg053.sp")) == (-1, 4)


def test_descontos_das_trocas_com_kit():
    trocas = [{"antigo": "dg054.ci+a001.ci", "alvo": "dg054.sp+a001.sp", "qtd": 2}]
    assert prio.descontos_das_trocas(trocas) == {
        "dg054.ci+a001.ci": 2,
        "dg054.sp+a001.sp": -2,
        "dg054.ci": 2,
        "a001.ci": 2,
        "dg054.sp": -2,
        "a001.sp": -2,
    }


def test_recusa_por_saldo_pelo_corpo_do_bling():
    req = httpx.Request("PUT", "https://bling.test/x")

    def _erro(status: int, corpo) -> httpx.HTTPStatusError:
        resp = httpx.Response(status, json=corpo, request=req)
        return httpx.HTTPStatusError("x", request=req, response=resp)

    assert prio._recusa_por_saldo(_erro(400, {"error": {"fields": [{"code": 67}]}}))
    assert prio._recusa_por_saldo(_erro(400, {"error": {"code": 67}}))
    assert not prio._recusa_por_saldo(_erro(400, {"error": {"fields": [{"code": 12}]}}))
    assert not prio._recusa_por_saldo(_erro(503, {"error": {"code": 67}}))
    assert not prio._recusa_por_saldo(ValueError("67"))


# ================================================================ brinde e Troca (item 8)


class _SemBling:
    async def find_active_product_by_sku(self, sku, estrito=False):  # pragma: no cover
        raise AssertionError("com o Estoque em Ligado, o Bling não é lido")

    async def get_product(self, pid):  # pragma: no cover
        raise AssertionError("com o Estoque em Ligado, o Bling não é lido")


@pytest.mark.asyncio
async def test_brinde_pelo_disponivel_do_estoque():
    est = prio._Estoque(
        _leitura({"a019.ci": 0, "a019.cd": 3}),
        {"a019.ci": (11, "AirTag"), "a019.cd": (12, "AirTag")},
    )
    sku, produto = await brinde._escolher_produto(_SemBling(), "airtag", "ci", None, estoque=est)
    assert sku == "a019.cd" and produto["id"] == 12 and produto["stock"] == 3

    vazio = prio._Estoque(_leitura({"a019.ci": 0, "a019.cd": 0}), {"a019.ci": (11, "A")})
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde._escolher_produto(_SemBling(), "airtag", "ci", None, estoque=vazio)
    assert e.value.code == "sem_saldo" and "Estoque" in e.value.detail

    incompleta = prio._Estoque(saldo_lojas_erp.Leitura(estado=LIGADO, motivo="erro"), {})
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde._escolher_produto(_SemBling(), "airtag", "ci", None, estoque=incompleta)
    assert e.value.code == "bling_indisponivel"


def _pedido_troca(itens: list[tuple[str, int]]) -> troca._Pedido:
    return troca._Pedido(
        numero="706900",
        bling_id=706900,
        numeroloja=None,
        loja=None,
        data=None,
        prazo=None,
        pino=None,
        itens=[{"sku": s, "quantidade": q, "produto_id": None, "descricao": s} for s, q in itens],
        pedido=None,
        motivo=None,
        conversa=None,
    )


@pytest.mark.asyncio
async def test_troca_do_atendimento_pelo_disponivel_do_estoque():
    p = _pedido_troca([("dg054.ci", 1), ("a001.ci", 1)])
    est = prio._Estoque(
        _leitura({"dg054.ci": 0, "dg054.sp": 2, "a001.ci": 0}), {"dg054.sp": (55, "iPhone .sp")}
    )
    vivo = troca._Vivo()
    travas = await troca._bling_ao_vivo(_SemBling(), p, "dg054.ci", "dg054.sp", vivo, est)
    assert [t["code"] for t in travas if not t["ok"]] == []
    assert vivo.produto_id == 55 and vivo.saldo == Decimal(2)
    assert "no Estoque" in travas[1]["texto"]

    # O outro item negativo no Estoque trava; o código sem registro é "não sei".
    neg = prio._Estoque(_leitura({"dg054.sp": 2, "a001.ci": -1}), {"dg054.sp": (55, "x")})
    travas = await troca._bling_ao_vivo(_SemBling(), p, "dg054.ci", "dg054.sp", troca._Vivo(), neg)
    assert [t["code"] for t in travas if not t["ok"]] == ["outro_item_sem_estoque"]
    sem = prio._Estoque(_leitura({"dg054.sp": 2}), {"dg054.sp": (55, "x")})
    with pytest.raises(troca._Indisponivel):
        await troca._bling_ao_vivo(_SemBling(), p, "dg054.ci", "dg054.sp", troca._Vivo(), sem)

    # Sem produto ativo no Bling (só no Estoque): o produto novo não recebe.
    so = prio._Estoque(_leitura({"dg054.sp": 2, "a001.ci": 0}), {})
    travas = await troca._bling_ao_vivo(_SemBling(), p, "dg054.ci", "dg054.sp", troca._Vivo(), so)
    assert [t["code"] for t in travas if not t["ok"]] == ["produto_novo_inativo"]
