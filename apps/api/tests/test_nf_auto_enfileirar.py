"""Sweep do auto-enfileirador de NF (pedidos Shopee/TikTok/ML "Em aberto").

`run_auto_enfileirar_nf()` faz sozinho o que o botão "Enfileirar" do painel
faz: varre situacao=6 de loja Shopee/TikTok/ML com faturador, confere o estoque
(saldo virtual negativo → Aguardando Cancelamento) e cria os NfCommand de
import_avulsa com source='auto'. Tentativa automática é ÚNICA por pedido:
qualquer status_faturamento pré-existente exclui o pedido do sweep.

O service usa `session_scope()` — o conftest troca o engine module-level, então
dá pra chamar direto e conferir o resultado pela fixture `db` (mesmo schema).
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingKitComponent,
    BlingOrder,
    NfCommand,
    NfEtiquetaArquivo,
    NfFaturador,
    NfFaturamento,
    NfImpressao,
    NfNota,
    Product,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.config import get_settings
from app.routers.informar import _linhas_estoque
from app.security.cipher import encrypt
from app.services import equipes as equipes_svc
from app.services import nf_auto_enfileirar, nf_emissao_gerar, threema
from app.services.nf_auto_enfileirar import (
    avaliar_restricao_loja,
    horas_de,
    loja_emite_agora,
    pedido_sai_no_sabado,
    run_auto_enfileirar_nf,
    tags_de,
)


async def _async_return(value: object) -> object:
    """`_bling_client_opt` é async — o monkeypatch devolve a coroutine pronta."""
    return value


# Datas de referência (BRT): 24/08/2026 = segunda, 22/08 = sábado, 23/08 = domingo.
def _BRT(ano: int, mes: int, dia: int, hora: int) -> datetime:
    return datetime(ano, mes, dia, hora, tzinfo=ZoneInfo("America/Sao_Paulo"))


class _RespostaSaldos:
    def __init__(self, data: list[dict]) -> None:
        self._data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"data": self._data}


class _FakeBlingSituacao:
    """Captura os PATCH de situação que o motor manda pro Bling e serve o
    saldo VIVO do check de estoque (`GET /estoques/saldos`: virtual e físico
    na mesma resposta). Pra restrição, serve o pedido (`get_order`) e captura
    o PUT das Observações."""

    def __init__(
        self,
        saldos: dict[int, float] | None = None,
        orders: dict[int, dict] | None = None,
        fisicos: dict[int, float] | None = None,
    ) -> None:
        self.chamadas: list[tuple[int, int]] = []
        self.saldos = saldos or {}
        self.fisicos = fisicos or {}
        self.orders = orders or {}
        self.puts: list[tuple[int, dict]] = []
        self.eventos: list[tuple[str, int]] = []
        self.pedidos_saldos: list[list[str]] = []

    async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> None:
        self.chamadas.append((bling_order_id, situacao_id))
        self.eventos.append(("situacao", bling_order_id))

    async def get_product(self, bling_product_id: int) -> dict:
        raise AssertionError("o check de estoque lê tudo do /estoques/saldos")

    async def _request(self, method: str, path: str, params=None):
        assert (method, path) == ("GET", "/estoques/saldos")
        ids = [v for k, v in params or [] if k == "idsProdutos[]"]
        assert len(ids) <= 50
        self.pedidos_saldos.append(ids)
        linhas = []
        for i in map(int, ids):
            if i not in self.saldos and i not in self.fisicos:
                continue
            linha: dict = {"produto": {"id": i}, "saldoVirtualTotal": self.saldos.get(i)}
            if i in self.fisicos:
                linha["saldoFisicoTotal"] = self.fisicos[i]
            linhas.append(linha)
        return _RespostaSaldos(linhas)

    async def get_order(self, bling_order_id: int) -> dict:
        return self.orders[bling_order_id]

    async def update_order(self, bling_order_id: int, body: dict) -> dict:
        self.puts.append((bling_order_id, body))
        self.eventos.append(("put", bling_order_id))
        return body


@pytest.fixture(autouse=True)
def _sem_espera_do_tipo_de_envio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Os pedidos destes testes acabaram de cair e ninguém leu o envio: com a
    espera do Flex ligada (flex_espera_envio_min, prioridade_estoque) eles
    ficariam para a próxima rodada. As regras do enfileirar são testadas sem
    ela; a espera tem teste próprio (test_sweep_espera_o_tipo_de_envio)."""
    monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 0)


class _FakeRedis:
    """Redis em memória: SET NX / DELETE (marcas dos avisos), INCR / TTL /
    EXPIRE (contador de recusas da 83955) e GET / MGET (relógio e pulo dos
    adiados do sem estoque — a validade não corre: quem decide é o relógio
    `_agora_ts` que os testes avançam)."""

    def __init__(self) -> None:
        self.chaves: dict[str, str] = {}
        self.validade: dict[str, int] = {}

    async def set(self, chave: str, valor: str, nx: bool = False, ex: int | None = None):
        if nx and chave in self.chaves:
            return None
        self.chaves[chave] = valor
        if ex:
            self.validade[chave] = ex
        return True

    async def delete(self, *chaves: str) -> int:
        for c in chaves:
            self.chaves.pop(c, None)
            self.validade.pop(c, None)
        return len(chaves)

    async def incr(self, chave: str) -> int:
        n = int(self.chaves.get(chave, "0")) + 1
        self.chaves[chave] = str(n)
        return n

    async def ttl(self, chave: str) -> int:
        if chave not in self.chaves:
            return -2
        return self.validade.get(chave, -1)

    async def expire(self, chave: str, segundos: int) -> bool:
        self.validade[chave] = segundos
        return chave in self.chaves

    async def get(self, chave: str):
        return self.chaves.get(chave)

    async def mget(self, chaves: list[str]):
        return [self.chaves.get(c) for c in chaves]


class _Relogio:
    """Relógio dos adiamentos do sem estoque (`nf_auto_enfileirar._agora_ts`)."""

    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t

    def avanca(self, minutos: float) -> None:
        self.t += minutos * 60


@pytest.fixture(autouse=True)
def _redis_falso(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    """Marcas de aviso e contador de recusas da 83955 ficam em memória, um
    Redis novo por teste — o contador do dia nunca vaza entre testes (nem
    entre rodadas da suíte num Redis de verdade)."""
    falso = _FakeRedis()
    monkeypatch.setattr(nf_auto_enfileirar, "redis", falso)
    return falso


@pytest.fixture(autouse=True)
def relogio(monkeypatch: pytest.MonkeyPatch) -> _Relogio:
    """Relógio parado: os adiados só voltam (e a dúvida só vence) quando o
    teste avança o tempo — como os ticks de 2 min do sweep."""
    r = _Relogio()
    monkeypatch.setattr(nf_auto_enfileirar, "_agora_ts", r)
    return r


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def limpa_kits(db: AsyncSession):
    """`bling_kit_components` não está na limpeza do conftest."""
    yield
    await db.execute(delete(BlingKitComponent))
    await db.commit()


async def _seed_loja(
    db: AsyncSession, admin: User, *, plataforma: str, bling_store_id: str,
    com_faturador: bool = True, excecoes: list[dict] | None = None,
    uf_restrictions: list[str] | None = None, sales_team: int | None = None,
    commercial_team: int | None = None,
    impressao: str | None = None, etiqueta_horarios: str | None = None,
    etiqueta_sabado_horario: str | None = None,
    etiqueta_sabado_tags: str | None = None,
    account_name: str | None = None, faturador_id: uuid.UUID | None = None,
    restricao_centros: list[str] | None = None,
) -> None:
    """`faturador_id` = usa um faturador já criado (várias lojas no MESMO
    faturador, como as 21 Shopee + 4 Temu no "upseller 2%" de prod).
    M-676: loja com Restrição e sem `restricao_centros` ganha os três
    centros marcados (o teste de antes: barra qualquer produto)."""
    if uf_restrictions and restricao_centros is None:
        restricao_centros = ["celular", "eletro", "mala"]
    if faturador_id is None and com_faturador:
        f = NfFaturador(
            nome=f"faturador {bling_store_id}", modo="bling", nf_cheia=True,
            sku_fonte="principal", nome_fonte="produto", ncm="4202.12.10",
            ads_power="perfil-A", usuario="user-a", senha_enc=encrypt("segredoA"),
        )
        db.add(f)
        await db.flush()
        faturador_id = f.id
    impressao_id = None
    if impressao:
        imp = NfImpressao(tipo=impressao)
        db.add(imp)
        await db.flush()
        impressao_id = imp.id
    db.add(
        StoreInfo(
            user_id=admin.id, platform=plataforma,
            account_name=account_name or f"loja {bling_store_id}",
            bling_store_id=bling_store_id, nf_faturador_id=faturador_id,
            nf_impressao_id=impressao_id,
            etiqueta_horarios=etiqueta_horarios,
            etiqueta_sabado_horario=etiqueta_sabado_horario,
            etiqueta_sabado_tags=etiqueta_sabado_tags,
            excecoes=excecoes, uf_restrictions=uf_restrictions,
            restricao_centros=restricao_centros,
            sales_team=sales_team, commercial_team=commercial_team,
        )
    )
    await db.flush()


async def _seed_pedido(
    db: AsyncSession, *, numero: str, loja: str, sku: str,
    situacao: str = "6", bling_id: int = 700001,
    data: datetime | None = None, item_produto_id: int | None = None,
    item_descricao: str | None = None, uf_destino: str = "MG",
    valorbase: float | None = None, itemvalor: float = 100,
    endereco_destino: str = "Rua Emídio Beruto",
) -> None:
    db.add(
        BlingOrder(
            bling_id=bling_id,
            numero=numero,
            valorbase=valorbase,
            data=data or (datetime.now(UTC) - timedelta(days=1)),
            loja=loja,
            situacao=situacao,
            item_index=0,
            item_codigo=sku,
            item_produto_id=item_produto_id,
            item_descricao=item_descricao or f"Produto {sku}",
            item_quantidade=1,
            itemvalor=itemvalor,
            nome_destinatario="Cleso Menezes",
            cep_destino="30570050",
            endereco_destino=endereco_destino,
            numero_destino="30",
            bairro_destino="Cinquentenário",
            cidade_destino="Belo Horizonte",
            uf_destino=uf_destino,
        )
    )


def test_horas_e_tags_leem_o_cadastro_da_loja():
    """Os dois campos da tela Lojas são texto solto — vazio/NULL é o default
    (contínuo pros horários, nenhum estoque pras tags)."""
    assert horas_de("10:00, 14:00") == (10, 14)
    assert horas_de("08:00") == (8,)
    assert horas_de("") == ()
    assert horas_de(None) == ()
    assert tags_de("pi, ra") == {"pi", "ra"}
    assert tags_de(None) == set()


def test_loja_emite_agora_continuos():
    """Shopee, TikTok, Temu e Amazon não têm regra de horário — emitem sempre,
    inclusive no domingo (Temu igual à Shopee, Eduardo 18/11)."""
    for plataforma in ("shopee", "tiktok", "temu", "amazon"):
        assert loja_emite_agora(
            plataforma=plataforma, impressao="agencia",
            etiqueta_horarios="10:00", sabado_horario=None,
            agora=_BRT(2026, 8, 23, 3),  # domingo de madrugada
        )


def test_loja_emite_agora_ml_correios_e_continuo():
    """ML de correios segue contínuo todo dia, sábado e domingo inclusive."""
    for dia in (22, 23, 24):  # sábado, domingo, segunda
        assert loja_emite_agora(
            plataforma="ml", impressao="correios",
            etiqueta_horarios="10:00, 14:00", sabado_horario=None,
            agora=_BRT(2026, 8, dia, 12),
        )


def test_loja_emite_agora_ml_agencia_dia_util():
    """Dia útil: a agência só emite nas horas cadastradas; loja SEM horário
    cadastrado fica de fora do automático ("as que estao sem horario etiqueta
    nao faça nada")."""
    def emite(hora: int, horarios: str | None) -> bool:
        return loja_emite_agora(
            plataforma="ml", impressao="agencia",
            etiqueta_horarios=horarios, sabado_horario=None,
            agora=_BRT(2026, 8, 24, hora),
        )

    assert emite(10, "10:00, 14:00")
    assert emite(14, "10:00, 14:00")
    assert not emite(12, "10:00, 14:00")
    assert not emite(12, None)  # sem horário = automático não age
    assert not emite(12, "")


def test_loja_emite_agora_ml_agencia_sabado_e_domingo():
    """Sábado: uma vez só, na hora cadastrada (NULL = não emite).
    Domingo: nunca."""
    def emite(dia: int, hora: int, sabado: str | None) -> bool:
        return loja_emite_agora(
            plataforma="ml", impressao="agencia",
            etiqueta_horarios="10:00, 14:00", sabado_horario=sabado,
            agora=_BRT(2026, 8, dia, hora),
        )

    assert emite(22, 8, "08:00")  # sábado na hora marcada
    assert not emite(22, 10, "08:00")  # nem os horários de dia útil valem
    assert not emite(22, 8, None)  # sem hora de sábado = não emite
    assert not emite(23, 8, "08:00")  # domingo nunca
    assert not emite(23, 10, "08:00")


def test_pedido_sai_no_sabado_exige_todos_os_itens_marcados():
    """No sábado a agência só emite dos estoques marcados; item de estoque
    fechado trava o pedido inteiro (não adianta faturar o que não despacha)."""
    assert pedido_sai_no_sabado(["b001.pi"], {"pi", "ra"})
    assert pedido_sai_no_sabado(["b001.pi", "b002.ra"], {"pi", "ra"})
    assert not pedido_sai_no_sabado(["b001.pi", "b002.sp"], {"pi", "ra"})
    assert not pedido_sai_no_sabado(["b001.pi"], set())  # loja sem tag marcada
    assert not pedido_sai_no_sabado([], {"pi"})


@pytest.mark.asyncio
async def test_sweep_enfileira_com_estoque(db: AsyncSession, admin: User):
    """Shopee e TikTok 'Em aberto' com faturador viram NfCommand source='auto';
    a 2ª passada não re-pega ninguém (status 'processando' já registrado)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_loja(db, admin, plataforma="tiktok", bling_store_id="930002")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    await _seed_pedido(db, numero="830002", loja="930002", sku="a2")
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=1))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2
    assert summary["enfileirados"] == 2
    assert summary["sem_estoque"] == 0

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert {c.status for c in cmds} == {"pending"}
    assert {c.action for c in cmds} == {"import_avulsa"}
    assert {c.source for c in cmds} == {"auto"}
    assert sorted(n for c in cmds for n in c.numeros) == ["830001", "830002"]
    assert all(c.planilha for c in cmds)

    fats = {f.pedido_bling: f for f in (await db.execute(select(NfFaturamento))).scalars().all()}
    assert fats["830001"].status_faturamento == "processando"
    assert fats["830002"].status_faturamento == "processando"

    # 2ª passada: nada novo (dedupe pelo status_faturamento + fila)
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 0
    assert summary2["enfileirados"] == 0
    db.expire_all()
    cmds2 = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds2) == len(cmds)


@pytest.mark.asyncio
async def test_sweep_espera_o_tipo_de_envio(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Projeto Flex (revisão de 02/10/2026): o pedido Shopee que acabou de cair
    e ainda não teve o envio lido pelo shipment check (sem prazo, sem tipo de
    envio) não vai para a NF agora — pode ser Flex (sai do .sp). Volta na
    rodada seguinte, já lido. TikTok não tem Flex: segue na hora."""
    # Desligados de fábrica desde 05/10/2026 (Flex só para quem vê): aqui ligados.
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 10)
    # A espera do CEP da loja (services/cep_loja, 30/11/2026) também seguraria
    # o 830001 — e ANTES da prioridade (roda antes do corte das vagas do tick).
    # Desligada aqui para isolar a espera do tipo de envio no robô de
    # prioridade; a do CEP tem testes próprios abaixo.
    monkeypatch.setattr(get_settings(), "nf_segurar_cep_loja", False)
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda s: _async_return(None))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_loja(db, admin, plataforma="tiktok", bling_store_id="930002")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1", bling_id=700001)
    await _seed_pedido(db, numero="830002", loja="930002", sku="a2", bling_id=700002)
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=1))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["adiados_prioridade"] == 1
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830002"]
    fats = (await db.execute(select(NfFaturamento.pedido_bling))).scalars().all()
    assert "830001" not in fats  # nem conta a tentativa única

    # O shipment check leu o envio (gravou o prazo; não é Flex): entra.
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "830001")
        .values(marketplace_ship_deadline=datetime.now(UTC) + timedelta(days=1))
    )
    await db.commit()
    summary = await run_auto_enfileirar_nf()
    assert summary.get("adiados_prioridade", 0) == 0
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830001", "830002"]


@pytest.mark.asyncio
async def test_sweep_ml_amazon_entram_na_janela(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Com a flag ligada, no horário da loja (10h de um dia útil), pedidos ML
    (agência) e Amazon 'Em aberto' com faturador entram junto com os contínuos."""
    monkeypatch.setattr(get_settings(), "nf_auto_ml_amazon", True, raising=False)
    monkeypatch.setattr(
        nf_auto_enfileirar, "_agora_brt", lambda: _BRT(2026, 8, 24, 10)  # segunda
    )
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930003",
        impressao="agencia", etiqueta_horarios="10:00, 14:00",
    )
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930005")
    await _seed_pedido(db, numero="830003", loja="930003", sku="a3")
    await _seed_pedido(db, numero="830005", loja="930005", sku="a5")
    db.add(Product(user_id=admin.id, sku="a3", name="A3", stock=3))
    db.add(Product(user_id=admin.id, sku="a5", name="A5", stock=2))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2
    assert summary["enfileirados"] == 2

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert {c.action for c in cmds} == {"import_avulsa"}
    assert sorted(n for c in cmds for n in c.numeros) == ["830003", "830005"]
    fats = {
        f.pedido_bling: f
        for f in (await db.execute(select(NfFaturamento))).scalars().all()
    }
    assert fats["830003"].status_faturamento == "processando"
    assert fats["830005"].status_faturamento == "processando"

    # às 14h também entra
    monkeypatch.setattr(
        nf_auto_enfileirar, "_agora_brt", lambda: _BRT(2026, 8, 24, 14)
    )
    summary14 = await run_auto_enfileirar_nf()
    assert summary14["candidatos"] == 0  # dedupe: já processados


def test_plataformas_ativas_por_flag():
    """Sem flag de janela: Shopee/TikTok/Temu. `nf_auto_ml`: soma o ML (Eduardo
    15/09: "ligar o automático igual da Shopee", Amazon fora). Mestre: todas.
    `nf_auto_temu` desligada (chave de emergência) tira só a Temu."""
    f = nf_auto_enfileirar._plataformas_ativas
    assert f(ml_amazon=False, so_ml=False, temu=True) == ("shopee", "tiktok", "temu")
    assert f(ml_amazon=False, so_ml=True, temu=True) == ("shopee", "tiktok", "temu", "ml")
    assert f(ml_amazon=True, so_ml=False, temu=True) == (
        "shopee", "tiktok", "temu", "ml", "amazon"
    )
    assert f(ml_amazon=True, so_ml=True, temu=True) == (
        "shopee", "tiktok", "temu", "ml", "amazon"
    )
    assert f(ml_amazon=False, so_ml=False, temu=False) == ("shopee", "tiktok")
    assert f(ml_amazon=True, so_ml=False, temu=False) == ("shopee", "tiktok", "ml", "amazon")


def test_temu_ligada_por_padrao_e_fora_da_janela(monkeypatch: pytest.MonkeyPatch):
    """Decisão do Eduardo (18/11): a Temu entra no automático igual à Shopee —
    a chave nasce LIGADA (NF_AUTO_TEMU=false é só pra emergência) e a Temu
    não depende de horário/flag de janela."""
    from app.config import Settings

    assert Settings.model_fields["nf_auto_temu"].default is True
    assert "temu" in nf_auto_enfileirar._PLATAFORMAS
    assert "temu" not in nf_auto_enfileirar._PLATAFORMAS_JANELA
    s = get_settings()
    monkeypatch.setattr(s, "nf_auto_ml_amazon", False, raising=False)
    monkeypatch.setattr(s, "nf_auto_ml", False, raising=False)
    monkeypatch.setattr(s, "nf_auto_temu", True, raising=False)
    assert "temu" in nf_auto_enfileirar.plataformas_do_sweep()
    monkeypatch.setattr(s, "nf_auto_temu", False, raising=False)
    assert "temu" not in nf_auto_enfileirar.plataformas_do_sweep()


async def _seed_temu_e_shopee_no_mesmo_upseller(
    db: AsyncSession, admin: User, *, conta_temu: str = "barbosa", conta_shopee: str = "mega"
) -> uuid.UUID:
    """Como em prod: a loja Temu "barbosa" e uma Shopee no MESMO faturador
    "upseller 2%" (modo upseller, sku_fonte e3), um pedido 'Em aberto' em cada.
    O Temu com o endereço terminando em vírgula (6 de 60 Temu; 309594).
    Devolve o id do faturador."""
    fat = NfFaturador(
        nome="upseller 2%", modo="upseller", nf_cheia=False, percentual="2",
        sku_fonte="e3", nome_fonte="produto", ads_power="58",
        usuario="user-ups", senha_enc=encrypt("segredoUps"),
    )
    db.add(fat)
    await db.flush()
    await _seed_loja(db, admin, plataforma="temu", bling_store_id="930071",
                     account_name=conta_temu, faturador_id=fat.id)
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930072",
                     account_name=conta_shopee, faturador_id=fat.id)
    await _seed_pedido(db, numero="830071", loja="930071", sku="a076",
                       bling_id=700071, itemvalor=36.60, endereco_destino="Rua Tucuna,")
    await _seed_pedido(db, numero="830072", loja="930072", sku="a077",
                       bling_id=700072, itemvalor=100)
    db.add(Product(user_id=admin.id, sku="a076", name="Mala A076", stock=3))
    db.add(Product(user_id=admin.id, sku="a077", name="Mala A077", stock=3))
    await db.commit()
    return fat.id


def _celula(planilha: bytes, header: str, row: int = 4):
    """Célula da coluna `header` (cabeçalho do modelo Upseller) na linha `row`."""
    from openpyxl import load_workbook

    from app.services import nf_upseller

    ws = load_workbook(io.BytesIO(planilha)).active
    return ws.cell(row=row, column=nf_upseller._HEADERS.index(header) + 1).value


@pytest.mark.asyncio
async def test_sweep_temu_sai_em_planilha_propria_no_mesmo_faturador(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Temu + Shopee no mesmo faturador Upseller: 2 import_avulsa source='auto'
    (o gerador agrupa por faturador+plataforma e o lease divide por plataforma
    — um comando nunca mistura as duas). A planilha da Temu sai igual ao avulso
    manual: Loja = account_name, SKU e3, preço = itemvalor × 2%, endereço sem a
    vírgula sobrando."""
    from openpyxl import load_workbook

    from app.services import nf_upseller

    monkeypatch.setattr(get_settings(), "nf_auto_temu", True, raising=False)
    await _seed_temu_e_shopee_no_mesmo_upseller(db, admin)

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2
    assert summary["enfileirados"] == 2
    assert summary["comandos"] == 2

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert {c.action for c in cmds} == {"import_avulsa"}
    assert {c.source for c in cmds} == {"auto"}
    assert {c.status for c in cmds} == {"pending"}
    por_pedido = {tuple(c.numeros): c for c in cmds}
    assert set(por_pedido) == {("830071",), ("830072",)}
    assert len({c.faturador_id for c in cmds}) == 1  # o MESMO faturador

    temu = por_pedido[("830071",)]
    assert temu.nome_arquivo.endswith(".xlsx")
    ws = load_workbook(io.BytesIO(temu.planilha)).active

    def c(header: str):
        return ws.cell(row=4, column=nf_upseller._HEADERS.index(header) + 1).value

    assert c("Nome da Loja*") == "barbosa"
    assert c("Nº do Pedido da Loja*") == "830071"
    assert c("SKU*") == "e3"
    assert c("Quantidade*") == 1
    assert c("Preço Unitário* ") == 0.73  # 36,60 × 2%
    assert c("Necessita Emitir NF-e*") == "Sim"
    assert c("Endereço 1") == "Rua Tucuna"
    assert ws.cell(row=5, column=2).value is None  # só o pedido Temu no arquivo

    assert _celula(por_pedido[("830072",)].planilha, "Nome da Loja*") == "mega"

    fats = {f.pedido_bling: f for f in (await db.execute(select(NfFaturamento))).scalars().all()}
    assert fats["830071"].status_faturamento == "processando"
    assert fats["830072"].status_faturamento == "processando"


@pytest.mark.asyncio
async def test_sweep_nf_auto_temu_desligada_so_sai_shopee(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """NF_AUTO_TEMU=false (chave de emergência): a Temu fica fora do sweep —
    nem comando, nem marca no nf_faturamento (religando, ela entra sozinha)."""
    monkeypatch.setattr(get_settings(), "nf_auto_temu", False, raising=False)
    await _seed_temu_e_shopee_no_mesmo_upseller(db, admin)

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["enfileirados"] == 1

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [c.numeros for c in cmds] == [["830072"]]
    fats = (await db.execute(select(NfFaturamento.pedido_bling))).scalars().all()
    assert "830071" not in fats

    id_shopee = cmds[0].id

    # Religando: o Temu novo chega com o Shopee ainda pendente no MESMO
    # faturador (o caso comum em prod) — sai em comando próprio, nunca
    # misturado, e o comando da Shopee fica o mesmo (anti-churn).
    monkeypatch.setattr(get_settings(), "nf_auto_temu", True, raising=False)
    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert {tuple(c.numeros) for c in cmds} == {("830071",), ("830072",)}
    shopee = next(c for c in cmds if c.numeros == ["830072"])
    assert shopee.id == id_shopee
    assert _celula(next(c for c in cmds if c.numeros == ["830071"]).planilha,
                   "Nome da Loja*") == "barbosa"


@pytest.mark.asyncio
async def test_sweep_temu_e_shopee_com_o_mesmo_nome_de_loja(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Temu "jlas" e Shopee "atlas" (que no Upseller também chama "jlas") no
    mesmo faturador: o agrupamento é por faturador+plataforma, nunca pelo nome
    — 2 comandos, as duas planilhas com Loja = "jlas", cada uma só com o seu
    pedido."""
    monkeypatch.setattr(get_settings(), "nf_auto_temu", True, raising=False)
    await _seed_temu_e_shopee_no_mesmo_upseller(
        db, admin, conta_temu="jlas", conta_shopee="atlas"
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["comandos"] == 2

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert {tuple(c.numeros) for c in cmds} == {("830071",), ("830072",)}
    for cmd in cmds:
        assert _celula(cmd.planilha, "Nome da Loja*") == "jlas"
        assert _celula(cmd.planilha, "Nº do Pedido da Loja*") == cmd.numeros[0]
        assert _celula(cmd.planilha, "Nome da Loja*", row=5) is None


@pytest.mark.asyncio
async def test_sweep_pending_shopee_e_temu_no_mesmo_faturador_nao_refaz(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Anti-churn por faturador+plataforma: 1 pending Shopee + 1 pending Temu
    no mesmo "upseller 2%" já está ótimo (o gerador nunca junta os dois). Sem
    candidato novo, a passada não refaz as planilhas — nem GET no Bling."""
    monkeypatch.setattr(get_settings(), "nf_auto_temu", True, raising=False)
    fat_id = await _seed_temu_e_shopee_no_mesmo_upseller(db, admin)
    for numero in ("830071", "830072"):
        db.add(NfFaturamento(pedido_bling=numero, status_faturamento="processando"))
        db.add(_cmd_pending(fat_id, [numero]))
    await db.commit()

    async def _nao_gera(*_a, **_k):
        raise AssertionError("não devia refazer as planilhas")

    monkeypatch.setattr(nf_emissao_gerar, "gerar_por_faturador", _nao_gera)
    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 0
    assert summary["comandos"] == 0

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds) == 2
    assert {c.planilha for c in cmds} == {b"velho"}


@pytest.mark.asyncio
async def test_sweep_temu_feito_a_mao_nao_sai_de_novo(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Temu que passou pelo fluxo manual (avulso + etiqueta subida à mão) e
    ficou em 6 porque o PATCH pra 21 falhou: a etiqueta marcada no
    nf_faturamento ou guardada no nf_etiqueta_arquivo diz que a NF já saiu —
    o sweep não pega (seria a 2ª NF). A Shopee nas mesmas condições segue
    como antes."""
    monkeypatch.setattr(get_settings(), "nf_auto_temu", True, raising=False)
    await _seed_temu_e_shopee_no_mesmo_upseller(db, admin)
    await _seed_loja(db, admin, plataforma="temu", bling_store_id="930073",
                     account_name="eron")
    await _seed_pedido(db, numero="830073", loja="930073", sku="a076", bling_id=700073)
    await _seed_pedido(db, numero="830074", loja="930073", sku="a076", bling_id=700074)
    db.add(NfFaturamento(pedido_bling="830071", status_etiqueta="ok"))
    db.add(NfFaturamento(pedido_bling="830072", status_etiqueta="ok"))
    db.add(NfEtiquetaArquivo(pedido_bling="830073", filename="830073.pdf",
                             content_type="application/pdf", size_bytes=3, blob=b"pdf"))
    await db.commit()

    assert await nf_auto_enfileirar._candidatos(db) == ["830072", "830074"]


@pytest.mark.asyncio
async def test_sweep_temu_com_nf_no_nf_nota_nao_sai_de_novo(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Temu feita no avulso à mão cuja etiqueta da Anjun nunca subiu (perdida
    no passe em lote): sem etiqueta e sem status, o único sinal é a NF que o
    coletor casou no nf_nota — o sweep não pega (seria a 2ª NF). A Shopee com
    NF no nf_nota segue como antes (a regra é só da Temu)."""
    monkeypatch.setattr(get_settings(), "nf_auto_temu", True, raising=False)
    await _seed_temu_e_shopee_no_mesmo_upseller(db, admin)
    await _seed_loja(db, admin, plataforma="temu", bling_store_id="930073",
                     account_name="eron")
    await _seed_pedido(db, numero="830073", loja="930073", sku="a076", bling_id=700073)
    db.add(NfNota(chave="7" * 44, pedido_bling="830071", numero="1", xml=b"<nfe/>"))
    db.add(NfNota(chave="8" * 44, pedido_bling="830072", numero="2", xml=b"<nfe/>"))
    await db.commit()

    # 830071 = Temu com NF (fora); 830072 = Shopee com NF (como antes); 830073 = Temu sem NF
    assert await nf_auto_enfileirar._candidatos(db) == ["830072", "830073"]
    assert await nf_auto_enfileirar._temu_feitos_a_mao(db, ["830071", "830073"]) == {"830071"}


@pytest.mark.asyncio
async def test_sweep_flag_so_ml_entra_ml_e_nao_amazon(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """NF_AUTO_ML ligada (e a mestre desligada): ML entra no horário da loja
    com a checagem de estoque de sempre; Amazon continua fora."""
    monkeypatch.setattr(get_settings(), "nf_auto_ml_amazon", False, raising=False)
    monkeypatch.setattr(get_settings(), "nf_auto_ml", True, raising=False)
    monkeypatch.setattr(
        nf_auto_enfileirar, "_agora_brt", lambda: _BRT(2026, 8, 24, 10)  # segunda
    )
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930003",
        impressao="agencia", etiqueta_horarios="10:00, 14:00",
    )
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930005")
    await _seed_pedido(db, numero="830003", loja="930003", sku="a3")
    await _seed_pedido(db, numero="830005", loja="930005", sku="a5")
    await _seed_pedido(db, numero="830006", loja="930003", sku="a6")
    db.add(Product(user_id=admin.id, sku="a3", name="A3", stock=3))
    db.add(Product(user_id=admin.id, sku="a5", name="A5", stock=2))
    db.add(Product(user_id=admin.id, sku="a6", name="A6", stock=-1))  # sem estoque
    await db.commit()
    # o Bling aceita a 83955 (sem ele o pedido ficaria sem marca, pra tentar de novo)
    fake = _FakeBlingSituacao(orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2  # só os dois do ML
    assert summary["enfileirados"] == 1
    assert summary["sem_estoque"] == 1

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830003"]
    fats = {
        f.pedido_bling: f
        for f in (await db.execute(select(NfFaturamento))).scalars().all()
    }
    assert fats["830003"].status_faturamento == "processando"
    assert fats["830006"].status_faturamento == "sem_estoque"
    assert "830005" not in fats  # Amazon fora


@pytest.mark.asyncio
async def test_sweep_ml_agencia_fora_do_horario_da_loja(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """12h de um dia útil: o ML de agência tem horário 10h/14h na tela Lojas →
    fica de fora. Shopee e Amazon são CONTÍNUOS e entram; o ML de correios
    também é contínuo (não tem regra de horário)."""
    monkeypatch.setattr(get_settings(), "nf_auto_ml_amazon", True, raising=False)
    monkeypatch.setattr(
        nf_auto_enfileirar, "_agora_brt", lambda: _BRT(2026, 8, 24, 12)  # segunda
    )
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930004",
        impressao="agencia", etiqueta_horarios="10:00, 14:00",
    )
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930009",
        impressao="correios", etiqueta_horarios="10:00, 14:00",
    )
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930006")
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830004", loja="930004", sku="a4")
    await _seed_pedido(db, numero="830009", loja="930009", sku="a9")
    await _seed_pedido(db, numero="830006", loja="930006", sku="a6")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    for sku in ("a4", "a9", "a6", "a1"):
        db.add(Product(user_id=admin.id, sku=sku, name=sku.upper(), stock=3))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 3  # shopee + amazon + ml correios

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830001", "830006", "830009"]
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830004")
        )
    ).scalar_one_or_none()
    assert fat is None


@pytest.mark.asyncio
async def test_sweep_ml_amazon_flag_desligada_nao_entram(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Flag nf_auto_ml_amazon DESLIGADA (default): mesmo no horário da loja,
    ML e Amazon ficam de fora — pausa pra testar supervisionado."""
    monkeypatch.setattr(get_settings(), "nf_auto_ml_amazon", False, raising=False)
    monkeypatch.setattr(
        nf_auto_enfileirar, "_agora_brt", lambda: _BRT(2026, 8, 24, 10)
    )
    await _seed_loja(db, admin, plataforma="ml", bling_store_id="930007")
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930008")
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830007", loja="930007", sku="a7")
    await _seed_pedido(db, numero="830008", loja="930008", sku="a8")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    db.add(Product(user_id=admin.id, sku="a7", name="A7", stock=3))
    db.add(Product(user_id=admin.id, sku="a8", name="A8", stock=3))
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1  # só o shopee
    assert summary["enfileirados"] == 1

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830001"]


@pytest.mark.asyncio
async def test_sweep_sabado_agencia_so_dos_estoques_marcados(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Sábado 08h: a loja ML de agência emite uma vez, às 08:00, e só pros
    estoques marcados (pi) — o pedido do estoque sp fica pra segunda. O ML de
    correios segue contínuo no sábado, sem regra de estoque."""
    monkeypatch.setattr(get_settings(), "nf_auto_ml_amazon", True, raising=False)
    monkeypatch.setattr(
        nf_auto_enfileirar, "_agora_brt", lambda: _BRT(2026, 8, 22, 8)  # sábado
    )
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930010",
        impressao="agencia", etiqueta_horarios="10:00, 14:00",
        etiqueta_sabado_horario="08:00", etiqueta_sabado_tags="pi",
    )
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930011", impressao="correios",
    )
    await _seed_pedido(db, numero="830010", loja="930010", sku="b001.pi")
    await _seed_pedido(db, numero="830011", loja="930010", sku="b002.sp")
    await _seed_pedido(db, numero="830012", loja="930011", sku="b003.sp")
    for sku in ("b001.pi", "b002.sp", "b003.sp"):
        db.add(Product(user_id=admin.id, sku=sku, name=sku, stock=3))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2  # agência/pi + correios (contínuo)

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830010", "830012"]
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830011")
        )
    ).scalar_one_or_none()
    assert fat is None  # estoque sp não sai no sábado — segue pra segunda


@pytest.mark.asyncio
async def test_sweep_sem_estoque_vai_para_aguardando_cancelamento(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Saldo virtual negativo: NÃO enfileira; Bling recebe 83955, o espelho
    local acompanha e nf_faturamento fica 'sem_estoque' (tentativa única)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="x1", bling_id=700009)
    db.add(Product(user_id=admin.id, sku="x1", name="X1", stock=-2))
    await db.commit()
    fake = _FakeBlingSituacao(orders={700009: {"id": 700009, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["sem_estoque"] == 1
    assert summary["enfileirados"] == 0

    assert fake.chamadas == [(700009, 83955)]
    # recado nas Observações (13/10) ANTES da situação, com o SKU que travou
    assert fake.eventos == [("put", 700009), ("situacao", 700009)]
    [(_put_id, body)] = fake.puts
    assert body["observacoes"].endswith(" - Sem estoque — saldo negativo: x1")
    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    situacao = (
        await db.execute(
            select(BlingOrder.situacao).where(BlingOrder.numero == "830001")
        )
    ).scalar()
    assert situacao == "83955"
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "sem_estoque"
    assert "Aguardando Cancelamento" in (fat.erro_faturamento or "")
    # motivo visível no painel: o erro nomeia o SKU negativo
    assert "x1" in (fat.erro_faturamento or "")

    # tentativa automática única: o sweep NÃO re-pega quem já tem status
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 0


@pytest.mark.asyncio
async def test_sweep_estoque_ao_vivo_bling_detecta_negativo(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A fonte do check é o saldo VIVO do Bling: local clampado em 0 (o sync
    faz max(0, saldo)) mas saldoVirtualTotal negativo → sem_estoque."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="dg055.ci",
        bling_id=700009, item_produto_id=555,
    )
    db.add(Product(user_id=admin.id, sku="dg055.ci", name="DG055", stock=0))
    await db.commit()
    fake = _FakeBlingSituacao(saldos={555: -7.0})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["sem_estoque"] == 1
    assert summary["enfileirados"] == 0
    assert (700009, 83955) in fake.chamadas
    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "sem_estoque"
    assert "dg055.ci" in (fat.erro_faturamento or "")


@pytest.mark.asyncio
async def test_sweep_estoque_ao_vivo_bling_positivo_vence_local(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Precedência: local negativo (cache podre) mas Bling vivo positivo →
    enfileira normal, sem Aguardando Cancelamento."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="a1",
        bling_id=700009, item_produto_id=555,
    )
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=-2))
    await db.commit()
    fake = _FakeBlingSituacao(saldos={555: 5.0})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["sem_estoque"] == 0
    assert summary["enfileirados"] == 1
    assert fake.chamadas == []  # nenhum PATCH de situação
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds) == 1
    assert cmds[0].numeros == ["830001"]


@pytest.mark.asyncio
async def test_sweep_sem_estoque_fifo_so_o_mais_novo_vai(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Queixa do Eduardo (30/10): saldo −1 com dois pedidos da mesma peça. O
    mais antigo tem a peça reservada e SEGUE pra fila; só o mais novo (que
    estourou o saldo) vai pra Aguardando Cancelamento."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    agora = datetime.now(UTC)
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001,
        item_produto_id=555, data=agora - timedelta(days=2),
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="b1", bling_id=700002,
        item_produto_id=555, data=agora - timedelta(days=1),
    )
    await db.commit()
    fake = _FakeBlingSituacao(
        saldos={555: -1.0}, orders={700002: {"id": 700002, "observacoes": ""}}
    )
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2
    assert summary["sem_estoque"] == 1
    assert summary["enfileirados"] == 1
    assert fake.chamadas == [(700002, 83955)]
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == ["830001"]
    fats = {
        f.pedido_bling: f.status_faturamento
        for f in (await db.execute(select(NfFaturamento))).scalars().all()
    }
    assert fats == {"830001": "processando", "830002": "sem_estoque"}


@pytest.mark.asyncio
async def test_sweep_sem_estoque_fifo_kit_confere_pelo_componente(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, limpa_kits: None
):
    """Caso real do b026.18 (30/10): os kits b026.18.24 e b026.12.18 e o
    simples b026.18 disputam a MESMA peça (b026.18) — o Bling reserva no
    componente. Saldo da peça −2: vão os 2 pedidos mais novos, qualquer que
    seja o SKU; o kit mais antigo segue (antes iam os três)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    agora = datetime.now(UTC)
    for numero, bling_id, sku, pid, dias in (
        ("830001", 700001, "b026.18.24", 901, 3),
        ("830002", 700002, "b026.12.18", 902, 2),
        ("830003", 700003, "b026.18", 501, 1),
    ):
        await _seed_pedido(
            db, numero=numero, loja="930001", sku=sku, bling_id=bling_id,
            item_produto_id=pid, data=agora - timedelta(days=dias),
        )
    # kit 901 = b026.18 (501) + b026.24 (502); kit 902 = b026.12 (503) + b026.18
    for kit, comp in ((901, 501), (901, 502), (902, 503), (902, 501)):
        db.add(
            BlingKitComponent(
                kit_bling_product_id=kit, component_bling_product_id=comp, quantidade=1
            )
        )
    await db.commit()
    fake = _FakeBlingSituacao(
        saldos={901: -2.0, 902: -2.0, 501: -2.0, 502: 5.0, 503: 40.0},
        orders={
            700002: {"id": 700002, "observacoes": ""},
            700003: {"id": 700003, "observacoes": ""},
        },
    )
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 2
    assert summary["enfileirados"] == 1
    assert sorted(fake.chamadas) == [(700002, 83955), (700003, 83955)]
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == ["830001"]
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830002")
        )
    ).scalar_one()
    # o motivo nomeia o SKU do pedido (o kit), como antes
    assert fat.status_faturamento == "sem_estoque"
    assert "b026.12.18" in (fat.erro_faturamento or "")


@pytest.mark.parametrize(
    ("situacao", "status", "antigo_vai"),
    [
        # o mais novo Em aberto (outra loja, fora do lote) é quem estourou
        ("6", None, False),
        # o mais novo já subiu etiqueta: peça garantida, o déficit é do antigo
        ("21", None, True),
        # o mais novo já está na fila da NF: peça garantida também
        ("6", "processando", True),
        # o mais novo já está em Aguardando Cancelamento: não segura peça
        ("83955", "sem_estoque", True),
    ],
)
@pytest.mark.asyncio
async def test_sem_estoque_fifo_considera_quem_segura_fora_do_lote(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch,
    situacao: str, status: str | None, antigo_vai: bool,
):
    """A fila FIFO é de TODO pedido que segura a peça no Bling (qualquer
    loja/plataforma), não só dos conferidos agora: o pedido mais novo Em
    aberto fica com o déficit (fora do lote: só apontado, nunca movido); Em
    digitação/já enfileirado tem a peça garantida; Aguardando Cancelamento
    não reserva."""
    from app.routers.nf import _pedidos_sem_estoque, _sem_estoque_fifo

    agora = datetime.now(UTC)
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001,
        item_produto_id=555, data=agora - timedelta(days=2),
    )
    await _seed_pedido(
        db, numero="830009", loja="930009", sku="b1", bling_id=700009,
        item_produto_id=555, data=agora - timedelta(days=1), situacao=situacao,
    )
    if status:
        db.add(NfFaturamento(pedido_bling="830009", status_faturamento=status))
    await db.commit()
    fake = _FakeBlingSituacao(saldos={555: -1.0})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    faltando = await _pedidos_sem_estoque(db, ["830001"])
    assert faltando == ({"830001": ["b1"]} if antigo_vai else {})
    fora = (await _sem_estoque_fifo(db, ["830001"])).fora_do_lote
    assert fora == ({} if antigo_vai else {"830009": ["b1"]})
    assert fake.chamadas == []  # conferir nunca move ninguém


@pytest.mark.asyncio
async def test_sweep_sem_estoque_fifo_ingest_atrasado_antigo_passa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, limpa_kits: None,
    relogio: _Relogio,
):
    """30/10 08:18: o Bling já reservava 9 pedidos da b026.18 (saldo −6), mas
    o espelho só tinha os 2 mais antigos (kit b026.12.18) + 1 Em digitação.
    Físico 4: os conhecidos cabem; o virtual manda os dois — DÚVIDA: ficam
    ADIADOS (nem 83955, nem fila) enquanto o espelho alcança o Bling. Se a
    dúvida dura mais que o prazo (65 min — uma volta da varredura de hora em
    hora, que traz o pedido cujo webhook se perdeu), decide a regra do
    físico: os 2 seguem pra fila (nunca 83955 sem certeza)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    agora = datetime.now(UTC)
    await _seed_pedido(
        db, numero="830000", loja="930001", sku="b026.18", bling_id=700000,
        item_produto_id=501, data=agora - timedelta(days=3), situacao="21",
    )
    for numero, bling_id in (("830001", 700001), ("830002", 700002)):
        await _seed_pedido(
            db, numero=numero, loja="930001", sku="b026.12.18", bling_id=bling_id,
            item_produto_id=902, data=agora - timedelta(days=1),
        )
    for comp in (503, 501):
        db.add(
            BlingKitComponent(
                kit_bling_product_id=902, component_bling_product_id=comp, quantidade=1
            )
        )
    await db.commit()
    fake = _FakeBlingSituacao(
        saldos={902: -6.0, 501: -6.0, 503: 197.0}, fisicos={501: 4.0}
    )
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 0
    assert summary["adiados_duvida"] == 2
    assert summary["enfileirados"] == 0
    assert fake.chamadas == []
    # UMA leitura: os componentes do kit do lote, virtual e físico juntos (o
    # saldo do próprio kit com composição não decide nada — nem é lido)
    assert fake.pedidos_saldos == [["501", "503"]]

    # 2 min depois: adiados há pouco não tomam vaga do tick
    relogio.avanca(2)
    assert (await run_auto_enfileirar_nf())["candidatos"] == 0
    # 6 min: voltam, a dúvida continua (dentro do prazo) — adiados de novo
    relogio.avanca(4)
    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2 and summary["adiados_duvida"] == 2
    # 60 min: a varredura de hora em hora ainda pode trazer o antigo — segue
    # na dúvida, adiado de novo
    relogio.avanca(54)
    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2 and summary["adiados_duvida"] == 2
    assert summary["enfileirados"] == 0
    # 66 min: venceu o prazo — regra do físico, os dois seguem pra fila
    relogio.avanca(6)
    summary = await run_auto_enfileirar_nf()
    assert summary.get("adiados_duvida", 0) == 0
    assert summary["enfileirados"] == 2
    assert fake.chamadas == []


@pytest.mark.asyncio
async def test_sem_estoque_fifo_bling_falhou_nao_marca(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Consulta ao Bling falhando: ninguém vai pra Aguardando Cancelamento
    (nunca sem certeza) — e o pedido também não passa sem conferência: sai
    ADIADO, mesmo com o local dizendo que tem (o cache é clampado em 0)."""
    from app.routers.nf import _pedidos_sem_estoque, _sem_estoque_fifo

    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001,
        item_produto_id=555,
    )
    db.add(Product(user_id=admin.id, sku="b1", name="B1", stock=0))
    await db.commit()

    class _Falha(_FakeBlingSituacao):
        async def _request(self, method: str, path: str, params=None):
            raise RuntimeError("429")

    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(_Falha())
    )
    assert await _pedidos_sem_estoque(db, ["830001"]) == {}
    res = await _sem_estoque_fifo(db, ["830001"])
    assert res.lote == {}
    assert res.adiados == {"830001": ["b1"]}


class _FakeThreema:
    """Captura o send_to_all do aviso de sem_estoque."""

    enviados: list[tuple[str, list[str] | None]] = []

    def __init__(self, *, contexto: str | None = None) -> None:
        pass

    async def send_to_all(
        self, text: str, recipients: list[str] | None = None
    ) -> dict[str, list[str]]:
        _FakeThreema.enviados.append((text, recipients))
        return {"sent": recipients or [], "failed": []}


@pytest.mark.asyncio
async def test_sweep_sem_estoque_avisa_threema(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Movido pra Aguardando Cancelamento automaticamente → UMA mensagem
    Threema com pedido, loja e SKUs pros IDs configurados."""
    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="930001", sales_team=101, commercial_team=2
    )
    await _seed_pedido(db, numero="830001", loja="930001", sku="x1", bling_id=700009)
    db.add(Product(user_id=admin.id, sku="x1", name="X1", stock=-2))
    await db.commit()
    fake = _FakeBlingSituacao()
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )
    monkeypatch.setattr(
        get_settings(), "nf_sem_estoque_threema_recipients",
        "7KMPCBS5,M5TT27JA", raising=False,
    )
    _FakeThreema.enviados = []
    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 1

    assert len(_FakeThreema.enviados) == 1
    texto, recipients = _FakeThreema.enviados[0]
    assert recipients == ["7KMPCBS5", "M5TT27JA"]
    assert "830001" in texto
    # rótulo = "plataforma conta Nome da equipe" (M-943), ex. "(shopee vortan Equipe 2)"
    assert "(shopee loja 930001 Equipe 2)" in texto
    assert "x1" in texto
    assert "Aguardando Cancelamento" in texto


def test_rotulo_da_loja_com_o_nome_da_equipe():
    """M-943: sem equipe fica de fora; número fora da lista, "equipe N" (para nada sumir)."""
    lista = [{"id": 101, "numero": 1, "nome": "Londres"}, {"id": 104, "numero": 4, "nome": "Sul"}]
    rotulo = equipes_svc.rotulo_da_loja
    assert rotulo("shopee", "vortan", 1, lista) == "shopee vortan Londres"
    assert rotulo("shopee", "vortan", 4, lista) == "shopee vortan Sul"
    assert rotulo("shopee", "vortan", None, lista) == "shopee vortan"
    assert rotulo("shopee", "vortan", 2, lista) == "shopee vortan equipe 2"
    assert rotulo(None, "vortan", 1, []) == "vortan equipe 1"
    assert rotulo(None, None, None, lista) == ""
    assert equipes_svc.nome_pelo_numero(101, lista) is None  # o número, não o código


@pytest.mark.asyncio
async def test_os_avisos_de_pedidos_levam_o_nome_da_equipe(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-943: o texto comum aos 4 avisos da NF automática (`_linhas_pedidos`) e o do Informar ›
    Estoque (`_linhas_estoque`): o Nome do cadastro, lido na hora."""
    for n, time in (("1", 2), ("2", None)):
        await _seed_loja(
            db, admin, plataforma="shopee", bling_store_id=f"93000{n}", commercial_team=time,
            account_name=f"vortan{n}",
        )
        await _seed_pedido(
            db, numero=f"83000{n}", loja=f"93000{n}", sku="x1", bling_id=700000 + int(n),
            situacao="83955",
        )
        db.add(
            NfFaturamento(
                pedido_bling=f"83000{n}",
                status_faturamento="sem_estoque",
                erro_faturamento="saldo negativo: x1",
            )
        )
    await db.commit()
    pedidos = {"830001": ["x1"], "830002": ["x1"], "999": ["y"]}

    async def textos() -> tuple[str, list[str]]:
        return (
            await nf_auto_enfileirar._linhas_pedidos(db, pedidos, "Título:"),
            await _linhas_estoque(db),
        )

    def com(equipe: str) -> tuple[str, list[str]]:
        linhas = [
            f"Pedido 830001 (shopee vortan1 {equipe}): x1",
            "Pedido 830002 (shopee vortan2): x1",
        ]
        return "\n".join(["Título:", *linhas, "Pedido 999: y"]), linhas

    assert await textos() == com("Equipe 2")
    await db.execute(text("UPDATE equipes SET nome = 'Londres' WHERE id = 102"))
    await db.commit()
    assert await textos() == com("Londres")

    # Sem conseguir ler o cadastro, os avisos saem com a reserva (as 3 de hoje).
    async def _quebra(session):
        await session.execute(text("select * from tabela_que_nao_existe_1512"))

    monkeypatch.setattr(equipes_svc, "_ler", _quebra)
    monkeypatch.setattr(equipes_svc, "_ultima", None)
    assert await textos() == com("Equipe 2")


@pytest.mark.asyncio
async def test_os_avisos_de_estoque_com_o_numero_da_plataforma(db: AsyncSession, admin: User):
    """Prévia 185 (M-1079, 17/12/2026): pedido com o nº da plataforma (numeroloja) nos dois
    textos de estoque (NF automática e Informar › Estoque): "Pedido Shopee <nº> (vortan1 Equipe
    2): x1"; sem ele, como antes. As chaves seguem pelo nº de hoje."""
    for n, time in (("1", 2), ("2", None)):
        await _seed_loja(
            db, admin, plataforma="shopee", bling_store_id=f"94000{n}", commercial_team=time,
            account_name=f"vortan{n}",
        )
        await _seed_pedido(
            db, numero=f"84000{n}", loja=f"94000{n}", sku="x1", bling_id=710000 + int(n),
            situacao="83955",
        )
        db.add(
            NfFaturamento(
                pedido_bling=f"84000{n}",
                status_faturamento="sem_estoque",
                erro_faturamento="saldo negativo: x1",
            )
        )
    await db.commit()
    await db.execute(
        text("UPDATE bling_orders SET numeroloja = '2612162AWPSD54' WHERE numero = '840001'")
    )
    await db.commit()
    pedidos = {"840001": ["x1"], "840002": ["x1"], "999": ["y"]}
    linhas = [
        "Pedido 840002 (shopee vortan2): x1",
        "Pedido Shopee 2612162AWPSD54 (vortan1 Equipe 2): x1",
    ]
    assert await nf_auto_enfileirar._linhas_pedidos(db, pedidos, "Título:") == "\n".join(
        ["Título:", linhas[1], linhas[0], "Pedido 999: y"]
    )
    assert await _linhas_estoque(db) == linhas


@pytest.mark.asyncio
async def test_sweep_sem_estoque_sem_recipients_nao_avisa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Config vazia (default) = aviso desligado; o sweep segue normal."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="x1", bling_id=700009)
    db.add(Product(user_id=admin.id, sku="x1", name="X1", stock=-2))
    await db.commit()
    fake = _FakeBlingSituacao()
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )
    monkeypatch.setattr(
        get_settings(), "nf_sem_estoque_threema_recipients", "", raising=False
    )
    _FakeThreema.enviados = []
    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 1
    assert _FakeThreema.enviados == []


@pytest.mark.asyncio
async def test_sweep_fifo_ordem_de_entrada_no_bling_nao_a_data(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A antiguidade é a ordem em que o pedido entrou no Bling (bling_id) — é
    nela que a reserva foi feita. O 830001 foi vendido antes (data mais
    velha), mas entrou no Bling depois: ele é o mais novo e vai."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    agora = datetime.now(UTC)
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700009,
        item_produto_id=555, data=agora - timedelta(days=3),
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="b1", bling_id=700002,
        item_produto_id=555, data=agora - timedelta(days=1),
    )
    await db.commit()
    fake = _FakeBlingSituacao(
        saldos={555: -1.0}, orders={700009: {"id": 700009, "observacoes": ""}}
    )
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 1
    assert fake.chamadas == [(700009, 83955)]
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert [n for c in cmds for n in c.numeros] == ["830002"]


@pytest.mark.parametrize("fantasma", ["antigo", "excluido"])
@pytest.mark.asyncio
async def test_sem_estoque_fifo_fantasma_nao_absorve_o_deficit(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, fantasma: str
):
    """Pedido Em aberto no espelho há mais de 30 dias (fantasma: o ingest
    perdeu a saída dele) ou com linha 'excluido' não segura peça. Sem o
    filtro ele seria o "mais novo" e absorveria o déficit, deixando passar o
    pedido do lote sem peça."""
    from app.routers.nf import _sem_estoque_fifo

    agora = datetime.now(UTC)
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001,
        item_produto_id=555,
    )
    await _seed_pedido(
        db, numero="830009", loja="930009", sku="b1", bling_id=700009,
        item_produto_id=555,
        data=agora - timedelta(days=45 if fantasma == "antigo" else 1),
    )
    if fantasma == "excluido":
        db.add(
            BlingOrder(
                bling_id=700009, numero="830009", loja="930009", situacao="excluido",
                item_index=1, item_codigo="c9", item_quantidade=1,
                data=agora - timedelta(days=1),
            )
        )
    await db.commit()
    fake = _FakeBlingSituacao(saldos={555: -1.0})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    res = await _sem_estoque_fifo(db, ["830001"])
    assert res.lote == {"830001": ["b1"]}
    assert res.fora_do_lote == {}


@pytest.mark.parametrize(("saldo_kit", "vao"), [(-2.0, {"830001", "830002"}), (3.0, set())])
@pytest.mark.asyncio
async def test_sem_estoque_fifo_kit_sem_composicao_adia_e_depois_decide_o_virtual(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch,
    saldo_kit: float, vao: set[str], relogio: _Relogio,
):
    """Peça 501 com virtual −2 e físico 4: os 2 pedidos que o espelho conhece
    cabem no físico; o virtual manda os dois — DÚVIDA (adiados). Um kit SEM
    composição no cache (a sync é semanal) segura peça e está com saldo
    negativo — pode estar prendendo a 501 sem o espelho ver: vencido o prazo,
    decide o VIRTUAL (D = 2, os dois vão — o lado seguro) e sai o aviso do kit.
    Kit sem composição com saldo positivo não prende peça curta: vencido o
    prazo decide o físico e ninguém vai."""
    from app.routers.nf import _pedidos_sem_estoque, _sem_estoque_fifo

    for numero, bling_id in (("830001", 700001), ("830002", 700002)):
        await _seed_pedido(
            db, numero=numero, loja="930001", sku="b026.18", bling_id=bling_id,
            item_produto_id=501,
        )
    await _seed_pedido(
        db, numero="830000", loja="930009", sku="kitnovo", bling_id=700000,
        item_produto_id=950, situacao="21",
    )
    db.add(
        Product(
            user_id=admin.id, sku="kitnovo", name="Kit novo", stock=0,
            formato="E", bling_product_id=950,
        )
    )
    await db.commit()
    fake = _FakeBlingSituacao(saldos={501: -2.0, 950: saldo_kit}, fisicos={501: 4.0})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    # só com certeza: ninguém (a conferência pura não mexe no relógio)
    assert await _pedidos_sem_estoque(db, ["830001", "830002"]) == {}
    # o kit vai na MESMA leitura da peça
    assert fake.pedidos_saldos == [["501", "950"]]
    res = await _sem_estoque_fifo(db, ["830001", "830002"])
    assert res.lote == {}
    assert set(res.duvidas) == {"830001", "830002"}
    assert res.vencem_83955 == frozenset(vao)
    # quem chama avisa quando o kit sem composição deixou pedido na dúvida
    assert res.kits_sem_composicao == ([950] if vao else [])
    # dentro do prazo (64 min), segue adiado
    relogio.avanca(64)
    assert (await _sem_estoque_fifo(db, ["830001", "830002"])).lote == {}
    # vencido o prazo (66 min): virtual com o kit suspeito, físico sem ele
    relogio.avanca(2)
    res = await _sem_estoque_fifo(db, ["830001", "830002"])
    assert set(res.lote) == vao
    assert res.duvidas == {}


@pytest.mark.asyncio
async def test_saldos_bling_em_lotes_de_50():
    """Até 50 ids por chamada; virtual e físico da mesma linha."""
    from app.routers.nf import _saldos_bling

    fake = _FakeBlingSituacao(saldos={i: float(i) for i in range(1, 121)}, fisicos={7: 3.0})
    out = await _saldos_bling(fake, set(range(1, 121)))
    assert [len(x) for x in fake.pedidos_saldos] == [50, 50, 20]
    assert out[7] == (7.0, 3.0)
    assert out[100] == (100.0, None)


@pytest.mark.asyncio
async def test_sweep_sem_estoque_bling_recusou_83955_fica_sem_marca(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O Bling recusou a 83955: o pedido NÃO leva 'sem_estoque' (nem o motivo)
    no painel — fica sem marca e fora da fila, e a próxima passada tenta de
    novo (igual à trava do ML). Sem aviso de "movido"."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001,
        item_produto_id=555,
    )
    await db.commit()

    class _Recusa(_FakeBlingSituacao):
        async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> None:
            raise RuntimeError("400 situação inválida")

    recusa = _Recusa(saldos={555: -1.0}, orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(recusa)
    )
    monkeypatch.setattr(
        get_settings(), "nf_sem_estoque_threema_recipients", "7KMPCBS5", raising=False
    )
    _FakeThreema.enviados = []
    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 0
    assert summary["sem_estoque_pendente"] == 1
    assert summary["enfileirados"] == 0
    assert _FakeThreema.enviados == []
    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    assert (
        await db.execute(
            select(NfFaturamento.status_faturamento).where(
                NfFaturamento.pedido_bling == "830001"
            )
        )
    ).scalar_one_or_none() is None
    situacao = (
        await db.execute(select(BlingOrder.situacao).where(BlingOrder.numero == "830001"))
    ).scalar()
    assert situacao == "6"

    # próxima passada: o Bling aceita e aí sim a marca entra
    ok = _FakeBlingSituacao(saldos={555: -1.0}, orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(ok))
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 1
    assert summary2["sem_estoque"] == 1
    assert ok.chamadas == [(700001, 83955)]
    db.expire_all()
    fat = (
        await db.execute(select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001"))
    ).scalar_one()
    assert fat.status_faturamento == "sem_estoque"
    assert len(_FakeThreema.enviados) == 1


async def _fat(db: AsyncSession, numero: str) -> NfFaturamento | None:
    db.expire_all()
    return (
        await db.execute(select(NfFaturamento).where(NfFaturamento.pedido_bling == numero))
    ).scalar_one_or_none()


@pytest.mark.asyncio
async def test_m1009_recusa_do_83955_grava_o_recado_sem_marca(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-1009: o Bling recusou a 83955. O recado fica no DaVinci (nf_faturamento.recado), o
    status segue nulo, as Observações recebem o mesmo texto de antes e o pedido volta na passada
    seguinte (a linha sem status não tira ninguém dos candidatos)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001, item_produto_id=555,
    )
    await db.commit()

    class _Recusa(_FakeBlingSituacao):
        async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> None:
            raise RuntimeError("400 situação inválida")

    recusa = _Recusa(saldos={555: -1.0}, orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(recusa))
    monkeypatch.setattr(
        get_settings(), "nf_sem_estoque_threema_recipients", "7KMPCBS5", raising=False
    )
    _FakeThreema.enviados = []
    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque_pendente"] == 1
    [(_bid, body)] = recusa.puts
    assert body["observacoes"].endswith(" - Sem estoque — saldo negativo: b1")
    fat = await _fat(db, "830001")
    assert fat.recado == "Sem estoque — saldo negativo: b1" and fat.recado_em is not None
    assert (fat.status_faturamento, fat.erro_faturamento) == (None, None)

    ok = _FakeBlingSituacao(saldos={555: -1.0}, orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(ok))
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 1 and summary2["sem_estoque"] == 1
    assert ok.chamadas == [(700001, 83955)]
    fat = await _fat(db, "830001")
    assert fat.status_faturamento == "sem_estoque"
    assert fat.recado == "Sem estoque — saldo negativo: b1"


@pytest.mark.asyncio
async def test_m1009_sem_estoque_aceito_grava_recado_e_marca_juntos(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-1009: o 83955 aceito leva a marca e o motivo de sempre (erro_faturamento) e o recado; o
    PUT das Observações sai igual e antes da situação."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="x1", bling_id=700009)
    db.add(Product(user_id=admin.id, sku="x1", name="X1", stock=-2))
    await db.commit()
    fake = _FakeBlingSituacao(orders={700009: {"id": 700009, "observacoes": ""}})
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake))

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 1
    assert fake.eventos == [("put", 700009), ("situacao", 700009)]
    [(_put_id, body)] = fake.puts
    assert body["observacoes"].endswith(" - Sem estoque — saldo negativo: x1")
    fat = await _fat(db, "830001")
    assert fat.status_faturamento == "sem_estoque"
    assert fat.erro_faturamento == "Aguardando Cancelamento — saldo negativo: x1"
    assert fat.recado == "Sem estoque — saldo negativo: x1"


@pytest.mark.asyncio
async def test_m1009_chave_desligada_o_recado_fica_so_no_davinci(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-1009: NF_RECADO_NAS_OBSERVACOES desligada (ninguém desliga nesta fase): sem GET nem PUT
    do pedido, o recado gravado no DaVinci e o 83955 tentado como sempre."""
    from structlog.testing import capture_logs

    monkeypatch.setattr(get_settings(), "nf_recado_nas_observacoes", False)
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="x1", bling_id=700009)
    db.add(Product(user_id=admin.id, sku="x1", name="X1", stock=-2))
    await db.commit()

    class _SemGet(_FakeBlingSituacao):
        async def get_order(self, bling_order_id: int) -> dict:
            raise AssertionError("com a chave desligada não lê o pedido para as Observações")

    fake = _SemGet()
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake))
    with capture_logs() as logs:
        summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 1
    assert fake.puts == [] and fake.chamadas == [(700009, 83955)]
    assert any(e["event"] == "nf_sem_estoque_observacao_so_davinci" for e in logs)
    fat = await _fat(db, "830001")
    assert fat.recado == "Sem estoque — saldo negativo: x1"
    assert fat.status_faturamento == "sem_estoque"


@pytest.mark.asyncio
async def test_m1009_falha_no_recado_nao_segura_o_put_nem_o_83955(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-1009: o gravar_recado quebrou: só o log; as Observações, o 83955 e a marca seguem."""
    from structlog.testing import capture_logs

    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="x1", bling_id=700009)
    db.add(Product(user_id=admin.id, sku="x1", name="X1", stock=-2))
    await db.commit()
    fake = _FakeBlingSituacao(orders={700009: {"id": 700009, "observacoes": ""}})
    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake))

    async def _quebra(session, textos):
        await session.execute(text("SELECT 1/0"))

    monkeypatch.setattr(nf_auto_enfileirar, "gravar_recado", _quebra)
    with capture_logs() as logs:
        summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 1
    assert fake.eventos == [("put", 700009), ("situacao", 700009)]
    assert any(e["event"] == "nf_sem_estoque_observacao_recado_falhou" for e in logs)
    fat = await _fat(db, "830001")
    assert fat.status_faturamento == "sem_estoque" and fat.recado is None


@pytest.mark.asyncio
async def test_sweep_negativo_fora_do_lote_nao_move_e_avisa_uma_vez(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O FIFO aponta como negativo um pedido ML (o sweep não confere ML): o
    Shopee mais antigo segue pra fila e o ML NÃO é movido — vira aviso no
    Threema, UMA vez por pedido/SKU/dia (a passada é a cada 2 min)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_loja(db, admin, plataforma="ml", bling_store_id="930009", com_faturador=False)
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="b1", bling_id=700001, item_produto_id=555,
    )
    await _seed_pedido(
        db, numero="830009", loja="930009", sku="b1", bling_id=700009, item_produto_id=555,
    )
    await db.commit()
    fake = _FakeBlingSituacao(saldos={555: -1.0})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )
    monkeypatch.setattr(
        get_settings(), "nf_sem_estoque_threema_recipients", "7KMPCBS5", raising=False
    )
    _FakeThreema.enviados = []
    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)
    marcas = _FakeRedis()
    monkeypatch.setattr(nf_auto_enfileirar, "redis", marcas)

    summary = await run_auto_enfileirar_nf()
    assert summary["sem_estoque"] == 0
    assert summary["enfileirados"] == 1
    assert fake.chamadas == []
    [(texto, recipients)] = _FakeThreema.enviados
    assert recipients == ["7KMPCBS5"]
    assert "NÃO foi movido" in texto
    assert "Pedido 830009 (ml loja 930009): b1" in texto

    # 2ª passada com um Shopee novo da mesma peça (saldo −2): ele vai pra
    # 83955; o ML continua apontado, mas o aviso dele já saiu hoje.
    await _seed_pedido(
        db, numero="830010", loja="930001", sku="b1", bling_id=700010, item_produto_id=555,
    )
    await db.commit()
    fake.saldos[555] = -2.0
    fake.orders[700010] = {"id": 700010, "observacoes": ""}
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["sem_estoque"] == 1
    assert fake.chamadas == [(700010, 83955)]
    assert len(_FakeThreema.enviados) == 2
    texto2 = _FakeThreema.enviados[1][0]
    assert "movido pra Aguardando Cancelamento" in texto2
    assert "830009" not in texto2


@pytest.mark.asyncio
async def test_sweep_tentativa_unica_por_status_preexistente(
    db: AsyncSession, admin: User
):
    """Qualquer status_faturamento pré-existente (ex. 'erro' de tentativa
    anterior, ou seed manual de exclusão) tira o pedido do automático."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    db.add(NfFaturamento(pedido_bling="830001", status_faturamento="erro"))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 0
    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []


@pytest.mark.asyncio
async def test_sweep_filtra_candidatos(db: AsyncSession, admin: User):
    """Fora do escopo: situação != 6, plataforma não coberta, loja sem
    faturador e pedido mais velho que a janela de 7 dias."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930002")
    await _seed_loja(
        db, admin, plataforma="tiktok", bling_store_id="930003", com_faturador=False
    )
    # situação != 6 (já faturado/andamento)
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1", situacao="15")
    # plataforma amazon (não coberta)
    await _seed_pedido(db, numero="830002", loja="930002", sku="a2")
    # loja sem faturador atribuído
    await _seed_pedido(db, numero="830003", loja="930003", sku="a3")
    # fora da janela de 7 dias
    await _seed_pedido(
        db, numero="830004", loja="930001", sku="a4",
        data=datetime.now(UTC) - timedelta(days=10),
    )
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 0
    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    assert (await db.execute(select(NfFaturamento))).scalars().all() == []


async def _faturador_id(db: AsyncSession, bling_store_id: str):
    return (
        await db.execute(
            select(NfFaturador.id).where(
                NfFaturador.nome == f"faturador {bling_store_id}"
            )
        )
    ).scalar_one()


def _cmd_pending(faturador_id, numeros: list[str]) -> NfCommand:
    """Pending do próprio sweep (source='auto') aguardando lease."""
    return NfCommand(
        faturador_id=faturador_id,
        action="import_avulsa",
        numeros=numeros,
        planilha=b"velho",
        nome_arquivo="velho.csv",
        status="pending",
        source="auto",
    )


@pytest.mark.asyncio
async def test_sweep_funde_backlog_do_mesmo_faturador(db: AsyncSession, admin: User):
    """2 pendings do mesmo faturador (executor atrasado) fundem num comando
    só com planilha nova — mesmo SEM candidato novo no tick."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1", bling_id=700001)
    await _seed_pedido(db, numero="830002", loja="930001", sku="a2", bling_id=700002)
    fat_id = await _faturador_id(db, "930001")
    db.add(NfFaturamento(pedido_bling="830001", status_faturamento="processando"))
    db.add(NfFaturamento(pedido_bling="830002", status_faturamento="processando"))
    db.add(_cmd_pending(fat_id, ["830001"]))
    db.add(_cmd_pending(fat_id, ["830002"]))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 0
    assert summary["fundidos"] == 2
    assert summary["comandos"] == 1
    assert summary["enfileirados"] == 2

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds) == 1
    assert cmds[0].status == "pending"
    assert cmds[0].faturador_id == fat_id
    assert sorted(cmds[0].numeros) == ["830001", "830002"]
    assert cmds[0].planilha != b"velho"  # planilha regenerada com os 2


@pytest.mark.asyncio
async def test_sweep_pending_unico_nao_recria(db: AsyncSession, admin: User):
    """Anti-churn: 1 pending por faturador e nada novo → tick não mexe (não
    deleta/recria o mesmo comando a cada 2 min)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    fat_id = await _faturador_id(db, "930001")
    db.add(NfFaturamento(pedido_bling="830001", status_faturamento="processando"))
    db.add(_cmd_pending(fat_id, ["830001"]))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 0
    assert summary["fundidos"] == 0
    assert summary["comandos"] == 0

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds) == 1
    assert cmds[0].planilha == b"velho"  # comando original intacto


@pytest.mark.asyncio
async def test_sweep_novo_candidato_funde_com_pending(db: AsyncSession, admin: User):
    """Candidato novo do mesmo faturador funde com o pending existente: o
    comando velho some e nasce UM comando com os dois pedidos."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1", bling_id=700001)
    await _seed_pedido(db, numero="830002", loja="930001", sku="a2", bling_id=700002)
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=3))
    fat_id = await _faturador_id(db, "930001")
    db.add(NfFaturamento(pedido_bling="830001", status_faturamento="processando"))
    db.add(_cmd_pending(fat_id, ["830001"]))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["fundidos"] == 1
    assert summary["comandos"] == 1
    assert summary["enfileirados"] == 2

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert len(cmds) == 1
    assert sorted(cmds[0].numeros) == ["830001", "830002"]
    assert cmds[0].planilha != b"velho"
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830002")
        )
    ).scalar_one()
    assert fat.status_faturamento == "processando"


@pytest.mark.asyncio
async def test_sweep_pulado_vira_erro(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Pedido pulado pelo gerador vira status 'erro' de uma vez — senão o
    mesmo pedido voltaria a cada tick pra sempre."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    await db.commit()

    async def _fake_gerar(_session, _numeros):
        return nf_emissao_gerar.ResultadoPorFaturador(
            blocos=[],
            pulados=[
                nf_emissao_gerar.PedidoPulado(
                    numero="830001", motivo="loja sem faturador atribuído"
                )
            ],
        )

    monkeypatch.setattr(nf_emissao_gerar, "gerar_por_faturador", _fake_gerar)

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["pulados"] == 1
    assert summary["enfileirados"] == 0

    db.expire_all()
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "erro"
    assert fat.erro_faturamento == "loja sem faturador atribuído"

    # e a tentativa única segura: não volta no tick seguinte
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 0


@pytest.mark.asyncio
async def test_sweep_aviso_da_duimp_vai_ao_resumo_sem_travar(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-284, item 8: pedido que sai com a DUIMP cortada (não coube inteira na observação) é
    enfileirado normalmente, sem virar 'erro'; o aviso vai para o resumo e o registro, como os
    pulados."""
    from structlog.testing import capture_logs

    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(db, numero="830001", loja="930001", sku="a1")
    await db.commit()
    fat_id = await _faturador_id(db, "930001")
    motivo = "a DUIMP não coube inteira na observação da nota (até 4500 letras): 1 DUIMP(s)"

    async def _fake_gerar(_session, _numeros):
        return nf_emissao_gerar.ResultadoPorFaturador(
            blocos=[
                nf_emissao_gerar.BlocoFaturador(
                    faturador_id=fat_id, numeros=["830001"], planilha=b"csv",
                    nome_arquivo="nf_avulsa_1.csv",
                )
            ],
            pulados=[],
            avisos=[nf_emissao_gerar.PedidoPulado(numero="830001", motivo=motivo)],
        )

    monkeypatch.setattr(nf_emissao_gerar, "gerar_por_faturador", _fake_gerar)

    with capture_logs() as logs:
        summary = await run_auto_enfileirar_nf()
    assert summary["enfileirados"] == 1 and summary["pulados"] == 0
    assert summary["avisos"] == 1
    assert [e["avisos"] for e in logs if e["event"] == "nf_auto_enfileirar_avisos"] == [
        [{"numero": "830001", "motivo": motivo}]
    ]
    db.expire_all()
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "processando"


@pytest.mark.asyncio
async def test_sweep_restricao_apple_rj_bloqueia(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Shopee + produto Apple (pelo nome) + destino RJ: NÃO enfileira;
    "restrição" vai pras Observações do pedido (PUT) ANTES do PATCH pra
    83955, e nf_faturamento fica 'restricao' (tentativa única)."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="ap1", bling_id=700009,
        item_descricao="Iphone 15 Apple 128GB", uf_destino="RJ",
    )
    await db.commit()
    fake = _FakeBlingSituacao(
        orders={700009: {"id": 700009, "observacoes": ""}}
    )
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["restricao"] == 1
    assert summary["sem_estoque"] == 0
    assert summary["enfileirados"] == 0

    # ORDEM crítica: Observação (PUT) primeiro, situação (PATCH) depois —
    # um PUT com body stale reverteria o 83955 recém-aplicado.
    assert fake.eventos == [("put", 700009), ("situacao", 700009)]
    assert fake.chamadas == [(700009, 83955)]
    [(_put_id, body)] = fake.puts
    assert "restrição" in (body.get("observacoes") or "")

    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    situacao = (
        await db.execute(
            select(BlingOrder.situacao).where(BlingOrder.numero == "830001")
        )
    ).scalar()
    assert situacao == "83955"
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "restricao"
    assert "Restrição" in (fat.erro_faturamento or "")
    assert "Iphone 15 Apple 128GB" in (fat.erro_faturamento or "")
    assert fat.recado == "restrição"  # M-1009: o recado também fica no DaVinci

    # tentativa automática única: não re-pega nem re-escreve no Bling
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 0
    assert len(fake.puts) == 1
    assert len(fake.chamadas) == 1


@pytest.mark.asyncio
async def test_sweep_restricao_fora_do_escopo_enfileira_normal(
    db: AsyncSession, admin: User
):
    """Contra-casos NÃO bloqueiam: Apple→MG, não-Apple→RJ e Apple→RJ mas
    TikTok seguem o fluxo normal de enfileiramento."""
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_loja(db, admin, plataforma="tiktok", bling_store_id="930002")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="a1", bling_id=700001,
        item_descricao="Iphone 14 Apple", uf_destino="MG",
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="a2", bling_id=700002,
        item_descricao="Capinha Galaxy", uf_destino="RJ",
    )
    await _seed_pedido(
        db, numero="830003", loja="930002", sku="a3", bling_id=700003,
        item_descricao="Ipad Apple 10", uf_destino="RJ",
    )
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=3))
    db.add(Product(user_id=admin.id, sku="a3", name="A3", stock=3))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 3
    assert summary["restricao"] == 0
    assert summary["enfileirados"] == 3

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == [
        "830001", "830002", "830003"
    ]


def test_avaliar_restricao_loja_regras_puras():
    """Motor puro: a Restrição (uf_restrictions) BLOQUEIA a UF; as Exceções
    (valor/sku/palavra) LIBERAM. Dados sujos ignorados sem quebrar."""
    itens = [("A001", "Carregador Apple 20W"), ("B002", "Capinha Galaxy")]
    rj = ["RJ"]

    # valor: libera abaixo do limite, bloqueia daí pra cima
    regra_valor = [{"tipo": "valor", "valor": 700}]
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="RJ", ufs_restricao=rj, valor_total=700, itens=itens
    )
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="rj", ufs_restricao=rj, valor_total=800, itens=itens
    )
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="RJ", ufs_restricao=rj, valor_total=699.99, itens=itens
    ) is None
    # UF fora da Restrição nunca bloqueia
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="MG", ufs_restricao=rj, valor_total=900, itens=itens
    ) is None
    assert avaliar_restricao_loja(
        regra_valor, uf_destino=None, ufs_restricao=rj, valor_total=900, itens=itens
    ) is None
    # loja sem Restrição configurada → nada bloqueia
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="RJ", ufs_restricao=None, valor_total=900, itens=itens
    ) is None
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="RJ", ufs_restricao=[], valor_total=900, itens=itens
    ) is None
    # Restrição com várias UFs: qualquer uma casa
    assert avaliar_restricao_loja(
        regra_valor, uf_destino="MG", ufs_restricao=["RJ", "mg"],
        valor_total=900, itens=itens,
    )
    # regra legada gravada com "uf" segue válida (chave ignorada)
    legada = [{"uf": "SP", "tipo": "valor", "valor": 700}]
    assert avaliar_restricao_loja(
        legada, uf_destino="RJ", ufs_restricao=rj, valor_total=800, itens=itens
    )

    # sku: item na lista LIBERA (exato, case-insensitive); fora dela bloqueia
    regra_sku = [{"tipo": "sku", "termos": ["a001"]}]
    assert avaliar_restricao_loja(
        regra_sku, uf_destino="RJ", ufs_restricao=rj, valor_total=50, itens=itens
    ) is None
    motivo = avaliar_restricao_loja(
        regra_sku, uf_destino="RJ", ufs_restricao=rj, valor_total=50,
        itens=[("A0011", "Outro")],
    )
    assert "RJ" in motivo and "a001" in motivo

    # palavra: substring no nome LIBERA (case-insensitive)
    regra_palavra = [{"tipo": "palavra", "termos": ["apple"]}]
    assert avaliar_restricao_loja(
        regra_palavra, uf_destino="RJ", ufs_restricao=rj, valor_total=50, itens=itens
    ) is None
    assert avaliar_restricao_loja(
        regra_palavra, uf_destino="RJ", ufs_restricao=rj, valor_total=50,
        itens=[(None, "Capinha Galaxy")],
    )
    # basta UM item casar pra liberar o pedido inteiro
    assert avaliar_restricao_loja(
        regra_palavra, uf_destino="RJ", ufs_restricao=rj, valor_total=50,
        itens=[("Z9", "Capinha Galaxy"), ("A1", "Fone Apple")],
    ) is None

    # dados sujos: regra não-dict, valor não numérico, termos vazios, sem
    # regras → loja fica inerte, nunca bloqueia
    sujas = ["lixo", {"tipo": "valor", "valor": "abc"}, {"tipo": "zzz"}]
    assert avaliar_restricao_loja(
        sujas, uf_destino="RJ", ufs_restricao=rj, valor_total=999, itens=itens
    ) is None
    assert avaliar_restricao_loja(
        [{"tipo": "palavra", "termos": []}], uf_destino="RJ", ufs_restricao=rj,
        valor_total=999, itens=itens,
    ) is None
    assert avaliar_restricao_loja(
        [], uf_destino="RJ", ufs_restricao=rj, valor_total=999, itens=itens
    ) is None


@pytest.mark.asyncio
async def test_sweep_restricao_loja_valor_bloqueia(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Loja que não envia pro RJ, com exceção "valor" 700 (libera só abaixo
    disso), bloqueia o pedido de 800: obs "restrição" (PUT) antes do PATCH
    83955, painel 'restricao' com o motivo, tentativa única."""
    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="930001",
        excecoes=[{"tipo": "valor", "valor": 700}],
        uf_restrictions=["RJ"],
    )
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="c1", bling_id=700009,
        uf_destino="RJ", valorbase=800,
    )
    await db.commit()
    fake = _FakeBlingSituacao(orders={700009: {"id": 700009, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 1
    assert summary["restricao_loja"] == 1
    assert summary["restricao"] == 0
    assert summary["enfileirados"] == 0

    # mesma ordem crítica da restrição hardcoded: PUT antes do PATCH
    assert fake.eventos == [("put", 700009), ("situacao", 700009)]
    assert fake.chamadas == [(700009, 83955)]
    [(_put_id, body)] = fake.puts
    assert "restrição" in (body.get("observacoes") or "")

    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    situacao = (
        await db.execute(
            select(BlingOrder.situacao).where(BlingOrder.numero == "830001")
        )
    ).scalar()
    assert situacao == "83955"
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "restricao"
    assert "não envia pro RJ" in (fat.erro_faturamento or "")
    assert "R$ 700,00" in (fat.erro_faturamento or "")
    assert fat.recado == "restrição"  # M-1009

    # tentativa automática única
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["candidatos"] == 0
    assert len(fake.puts) == 1
    assert len(fake.chamadas) == 1


@pytest.mark.asyncio
async def test_sweep_restricao_loja_fora_do_escopo_enfileira_normal(
    db: AsyncSession, admin: User
):
    """Contra-casos passam direto: valor abaixo do limite (exceção LIBERA),
    UF fora da Restrição e loja SEM exceções enfileiram normal."""
    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="930001",
        excecoes=[{"tipo": "valor", "valor": 700}],
        uf_restrictions=["RJ"],
    )
    await _seed_loja(db, admin, plataforma="tiktok", bling_store_id="930002")
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="a1", bling_id=700001,
        uf_destino="RJ", valorbase=500,
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="a2", bling_id=700002,
        uf_destino="MG", valorbase=900,
    )
    await _seed_pedido(
        db, numero="830003", loja="930002", sku="a3", bling_id=700003,
        uf_destino="RJ", valorbase=900,
    )
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=3))
    db.add(Product(user_id=admin.id, sku="a3", name="A3", stock=3))
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 3
    assert summary["restricao_loja"] == 0
    assert summary["enfileirados"] == 3

    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == [
        "830001", "830002", "830003"
    ]


def test_avaliar_restricao_loja_por_centro_de_custo_m676():
    """M-676: com o centro de cada item, só barra se a UF estiver marcada E
    algum item for de um centro marcado; basta um item; nenhum centro
    marcado não barra; centro desconhecido ou fora da janela (Insumos) conta
    como marcado; pedido sem item lido barra pela UF; a exceção
    (a de valor olha o pedido inteiro) libera por cima; sem `centros_itens`,
    a regra de antes (só a UF)."""
    valor = [{"tipo": "valor", "valor": 1500}]
    palavra = [{"tipo": "palavra", "termos": ["mala"]}]
    cel = [("dg101.pi", "iPhone 13"), ("x", "Air fryer")]

    def av(regras, centros_itens, centros=("celular",), uf="RS", valor_total=2000, itens=cel):
        return avaliar_restricao_loja(
            regras, uf_destino=uf, ufs_restricao=["RS"], valor_total=valor_total,
            itens=itens[: len(centros_itens)] if centros_itens is not None else itens,
            centros_restricao=list(centros) if centros is not None else None,
            centros_itens=centros_itens,
        )

    # Celular + RS e exceção "Valor do pedido abaixo de R$ 1.500,00" (o exemplo do pedido)
    assert av(valor, ["Celular"], valor_total=1200) is None
    assert "não envia pro RS" in av(valor, ["Celular"], valor_total=2000)
    assert av(valor, ["Eletro"], valor_total=2000) is None, "centro não marcado passa"
    assert av(valor, ["Celular"], uf="SP") is None, "UF fora da Restrição"
    # basta um item de centro marcado para barrar o pedido inteiro
    assert av(valor, ["Eletro", "Celular"]) is not None
    assert av(valor, ["Eletro", "Mala"]) is None
    # nenhum centro marcado: não barra
    assert av(valor, ["Celular"], centros=()) is None
    assert av(valor, ["Celular"], centros=None) is None
    # centro desconhecido (sem cadastro): na dúvida, barra
    assert av(valor, [None]) is not None
    assert av(valor, [""]) is not None
    # centro que a janela não mostra (Insumos): não dá para desmarcar, barra sempre
    assert av(valor, ["Insumos"]) is not None
    assert av(valor, ["Insumos"], centros=()) is not None
    assert av(valor, ["Mala", "Insumos"], centros=("celular",)) is not None
    # pedido sem item lido: a UF barra, como antes
    assert av(valor, []) is not None
    # maiúsculas/espaços não importam
    assert av(valor, [" CELULAR "], centros=("Celular",)) is not None
    # exceção de palavra continua liberando por cima do centro
    assert av(palavra, ["Celular"], itens=[("m1", "Mala de bordo")]) is None
    # loja sem exceção válida segue inerte (como antes)
    assert av([], ["Celular"]) is None
    # sem centros_itens: a regra de antes, só a UF (o agente; a leitura que falhou)
    assert av(valor, None, centros=()) is not None


@pytest.mark.asyncio
async def test_sweep_restricao_por_centro_de_custo_m676(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-676 no sweep: loja com RJ e só Celular marcado. O pedido de eletro
    para o RJ enfileira; o de celular vai para 83955 (restrição). O centro
    vem do cadastro do produto (importacao_estoque.centros_de_custo)."""
    from app.services import importacao_estoque

    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="930001",
        excecoes=[{"tipo": "valor", "valor": 700}],
        uf_restrictions=["RJ"], restricao_centros=["celular"],
    )
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="c1", bling_id=700001,
        uf_destino="RJ", valorbase=900,
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="e1", bling_id=700002,
        uf_destino="RJ", valorbase=900,
    )
    db.add(Product(user_id=admin.id, sku="c1", name="C1", stock=3))
    db.add(Product(user_id=admin.id, sku="e1", name="E1", stock=3))
    await db.commit()
    pedidos_centro: list[list[str]] = []

    async def _centros(_session, skus):
        pedidos_centro.append(sorted(skus))
        return {"c1": "Celular", "e1": "Eletro"}

    monkeypatch.setattr(importacao_estoque, "centros_de_custo", _centros)
    fake = _FakeBlingSituacao(orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["restricao_loja"] == 1
    assert summary["enfileirados"] == 1
    assert fake.chamadas == [(700001, 83955)]
    assert pedidos_centro == [["c1", "e1"]], "uma leitura só"
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830002"]


@pytest.mark.asyncio
async def test_sweep_restricao_centro_leitura_falhou_vale_a_uf_m676(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """M-676: se a leitura do centro falhar, vale a regra de antes (só a
    UF): o pedido de eletro para o RJ também é barrado — nunca passa por
    engano."""
    from app.services import importacao_estoque

    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="930001",
        excecoes=[{"tipo": "valor", "valor": 700}],
        uf_restrictions=["RJ"], restricao_centros=["celular"],
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="e1", bling_id=700002,
        uf_destino="RJ", valorbase=900,
    )
    await db.commit()

    async def _quebra(_session, _skus):
        raise RuntimeError("caiu")

    monkeypatch.setattr(importacao_estoque, "centros_de_custo", _quebra)
    fake = _FakeBlingSituacao(orders={700002: {"id": 700002, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )
    summary = await run_auto_enfileirar_nf()
    assert summary["restricao_loja"] == 1
    assert fake.chamadas == [(700002, 83955)]


@pytest.mark.asyncio
async def test_sweep_restricao_loja_palavra_libera_o_que_casa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Caso real: loja não envia pro RS, EXCETO airfryer. O pedido de
    airfryer fatura normal; o de outro produto vai pra 83955."""
    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="930001",
        excecoes=[{"tipo": "palavra", "termos": ["airfryer"]}],
        uf_restrictions=["RS"],
    )
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="a1", bling_id=700001,
        uf_destino="RS", item_descricao="Airfryer Vidro UAF001 M1 220v",
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="a2", bling_id=700002,
        uf_destino="RS", item_descricao="Capinha Galaxy",
    )
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=3))
    await db.commit()
    fake = _FakeBlingSituacao(orders={700002: {"id": 700002, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["candidatos"] == 2
    assert summary["restricao_loja"] == 1
    assert summary["enfileirados"] == 1

    assert fake.chamadas == [(700002, 83955)]
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["830001"]


_EXCECOES_RS = [
    {"tipo": "palavra", "termos": ["mala"]},
    {"tipo": "palavra", "termos": ["airfryer"]},
]


@pytest.mark.asyncio
async def test_trava_ml_barra_rs_com_automatico_do_ml_desligado(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Caso real (21/10): conta ML de Correios não envia pro RS, só passa
    mala/airfryer. O automático do ML está DESLIGADO (a NF sai pelo robô do
    Eduardo) e a loja nem tem faturador — mesmo assim o celular pro RS vai
    pra Aguardando Cancelamento (obs antes do PATCH), a mala pro RS e o
    celular pra SP ficam "Em aberto", e nada entra na fila."""
    monkeypatch.setattr(get_settings(), "nf_auto_ml_amazon", False, raising=False)
    monkeypatch.setattr(get_settings(), "nf_auto_ml", False, raising=False)
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930001",
        com_faturador=False, impressao="correios",
        excecoes=_EXCECOES_RS, uf_restrictions=["RS"],
    )
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="c1", bling_id=700001,
        uf_destino="RS", item_descricao="Smartphone Galaxy A15 128GB",
    )
    await _seed_pedido(
        db, numero="830002", loja="930001", sku="m1", bling_id=700002,
        uf_destino="RS", item_descricao="Mala de Bordo 10kg ABS",
    )
    await _seed_pedido(
        db, numero="830003", loja="930001", sku="c2", bling_id=700003,
        uf_destino="SP", item_descricao="Smartphone Galaxy A15 128GB",
    )
    await db.commit()
    fake = _FakeBlingSituacao(orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["restricao_ml"] == 1
    assert summary["candidatos"] == 0  # automático do ML segue desligado

    assert fake.eventos == [("put", 700001), ("situacao", 700001)]
    assert fake.chamadas == [(700001, 83955)]
    [(_put_id, body)] = fake.puts
    assert "restrição" in (body.get("observacoes") or "")

    db.expire_all()
    assert (await db.execute(select(NfCommand))).scalars().all() == []
    situacoes = dict(
        (
            await db.execute(
                select(BlingOrder.numero, BlingOrder.situacao).where(
                    BlingOrder.numero.in_(["830001", "830002", "830003"])
                )
            )
        ).all()
    )
    assert situacoes == {"830001": "83955", "830002": "6", "830003": "6"}
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert fat.status_faturamento == "restricao"
    assert "não envia pro RS" in (fat.erro_faturamento or "")
    assert fat.recado == "restrição"  # M-1009

    # tentativa única: a passada seguinte não mexe em mais nada
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["restricao_ml"] == 0
    assert len(fake.puts) == 1
    assert len(fake.chamadas) == 1


@pytest.mark.asyncio
async def test_trava_ml_bling_recusou_tenta_de_novo(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Se o Bling recusar a mudança de situação, o pedido NÃO fica marcado
    'restricao' (no ML ninguém mais segura o pedido) e a próxima passada
    tenta de novo."""
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930001",
        impressao="correios", excecoes=_EXCECOES_RS, uf_restrictions=["RS"],
    )
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="c1", bling_id=700001,
        uf_destino="RS", item_descricao="iPhone 13 128GB",
    )
    await db.commit()

    class _BlingRecusa(_FakeBlingSituacao):
        async def update_order_situacao(self, bling_order_id: int, situacao_id: int) -> None:
            raise RuntimeError("Bling 429")

    recusa = _BlingRecusa(orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(recusa)
    )
    summary = await run_auto_enfileirar_nf()
    assert summary["restricao_ml"] == 0
    db.expire_all()
    # M-1009: sem marca (status nulo); a linha só guarda o recado que foi às Observações.
    fat = (
        await db.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "830001")
        )
    ).scalar_one()
    assert (fat.status_faturamento, fat.erro_faturamento, fat.recado) == (None, None, "restrição")

    ok = _FakeBlingSituacao(orders={700001: {"id": 700001, "observacoes": ""}})
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(ok)
    )
    summary2 = await run_auto_enfileirar_nf()
    assert summary2["restricao_ml"] == 1
    assert ok.chamadas == [(700001, 83955)]


@pytest.mark.asyncio
async def test_trava_ml_loja_sem_excecao_nao_barra(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Loja ML com Restrição e SEM exceção fica inerte, como no resto do
    sweep: nada vai pro Bling."""
    await _seed_loja(
        db, admin, plataforma="ml", bling_store_id="930001",
        impressao="correios", uf_restrictions=["RS"],
    )
    await _seed_pedido(
        db, numero="830001", loja="930001", sku="c1", bling_id=700001,
        uf_destino="RS", item_descricao="Smartphone Galaxy A15",
    )
    await db.commit()
    fake = _FakeBlingSituacao()
    monkeypatch.setattr(
        nf_emissao_gerar, "_bling_client_opt", lambda _s: _async_return(fake)
    )

    summary = await run_auto_enfileirar_nf()
    assert summary["restricao_ml"] == 0
    assert fake.chamadas == []
    assert fake.puts == []


# ─── CEP da loja × CEP do Bling (dono, 30/11/2026 — pedido 311099) ─────────
#
# O cliente mudou o endereço na Shopee depois da compra; o Bling ficou com o
# CEP antigo e a NF sairia com ele. O shipment check grava o CEP da entrega
# que a loja diz (`pedido_cep_loja`); aqui, a NF automática: CEP da loja
# CONHECIDO e diferente do Bling = não enfileira + aviso no sino (um por
# pedido e par de CEPs); igual ou desconhecido = enfileira; corrigido no Bling
# = enfileira na passada seguinte.


async def _seed_311099(
    db: AsyncSession, admin: User, *, cep_bling: str = "02730020", cep_loja: str | None = "02849020"
) -> None:
    from app.models import PedidoCepLoja

    await _seed_loja(
        db, admin, plataforma="shopee", bling_store_id="205925313", account_name="barbosa"
    )
    await _seed_pedido(db, numero="311099", loja="205925313", sku="a1", bling_id=27544911874)
    await db.flush()
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "311099")
        .values(
            numeroloja="261129H3YNSY25",
            cep_destino=cep_bling,
            # O shipment check já leu (prazo gravado na mesma transação do CEP).
            marketplace_ship_deadline=datetime.now(UTC) + timedelta(days=1),
        )
    )
    if cep_loja is not None:
        db.add(PedidoCepLoja(bling_id=27544911874, numero="311099", cep=cep_loja))
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=3))
    await db.commit()


async def _alertas_cep(db: AsyncSession) -> list:
    from app.models import Alert

    db.expire_all()
    return [
        a
        for a in (await db.execute(select(Alert))).scalars().all()
        if (a.payload or {}).get("origem") == "nf_cep_loja"
    ]


async def _na_fila(db: AsyncSession) -> list[str]:
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    return sorted(n for c in cmds for n in c.numeros)


@pytest.mark.asyncio
async def test_sweep_segura_o_cep_diferente_e_solta_quando_o_bling_bate(
    db: AsyncSession, admin: User
):
    await _seed_311099(db, admin)

    summary = await run_auto_enfileirar_nf()
    # O segurado sai ANTES do corte das vagas do tick: não conta como candidato.
    assert summary["candidatos"] == 0
    assert summary["segurados_cep"] == 1
    assert summary["avisos_cep"] == 1
    assert summary["enfileirados"] == 0
    assert await _na_fila(db) == []
    # Sem marca: nem 'erro', nem tentativa única gasta — volta sozinho.
    fats = (await db.execute(select(NfFaturamento.pedido_bling))).scalars().all()
    assert "311099" not in fats
    alertas = await _alertas_cep(db)
    assert len(alertas) == 1
    assert alertas[0].message == (
        "Pedido 311099 (barbosa · 261129H3YNSY25): o cliente mudou o endereço na loja — "
        "CEP da entrega 02849-020 × CEP no Bling 02730-020. Atualize o endereço no Bling; "
        "a nota sai sozinha quando os dois baterem."
    )
    assert alertas[0].payload["cep_loja"] == "02849020"
    assert alertas[0].payload["cep_bling"] == "02730020"

    # A passada seguinte: continua segurado, o aviso não repete (dedupe).
    summary = await run_auto_enfileirar_nf()
    assert summary["segurados_cep"] == 1
    assert "avisos_cep" not in summary
    assert len(await _alertas_cep(db)) == 1
    assert await _na_fila(db) == []

    # Alguém corrigiu o endereço no Bling e o espelho foi relido (com traço,
    # como o Bling às vezes manda): a passada seguinte enfileira sozinha.
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "311099")
        .values(cep_destino="02849-020")
    )
    await db.commit()
    summary = await run_auto_enfileirar_nf()
    assert "segurados_cep" not in summary
    assert summary["enfileirados"] == 1
    assert await _na_fila(db) == ["311099"]


@pytest.mark.asyncio
async def test_sweep_cep_igual_ou_desconhecido_enfileira(db: AsyncSession, admin: User):
    from app.models import PedidoCepLoja

    # Igual (o Bling com traço, a loja sem) e desconhecido (a loja não deu o CEP).
    await _seed_311099(db, admin, cep_bling="02849-020", cep_loja="02849020")
    await _seed_loja(db, admin, plataforma="tiktok", bling_store_id="930002")
    await _seed_pedido(db, numero="830002", loja="930002", sku="a2", bling_id=700002)
    db.add(Product(user_id=admin.id, sku="a2", name="A2", stock=1))
    await db.commit()
    assert (await db.execute(select(PedidoCepLoja.numero))).scalars().all() == ["311099"]

    summary = await run_auto_enfileirar_nf()
    assert "segurados_cep" not in summary and "esperando_cep" not in summary
    assert summary["enfileirados"] == 2
    assert await _na_fila(db) == ["311099", "830002"]
    assert await _alertas_cep(db) == []


@pytest.mark.asyncio
async def test_sweep_bling_sem_cep_nao_segura(db: AsyncSession, admin: User):
    """Sem o CEP no Bling não há o que comparar: segue como antes."""
    await _seed_311099(db, admin)
    await db.execute(
        BlingOrder.__table__.update().where(BlingOrder.numero == "311099").values(cep_destino=None)
    )
    await db.commit()
    summary = await run_auto_enfileirar_nf()
    assert "segurados_cep" not in summary
    assert await _na_fila(db) == ["311099"]


@pytest.mark.asyncio
async def test_sweep_espera_a_leitura_do_cep_do_pedido_recem_chegado(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A corrida: o pedido Shopee que acabou de cair e o shipment check ainda
    não leu (sem prazo e sem CEP) espera a leitura — mesmo com a espera do
    Flex no robô de prioridade desligada (aqui só a de minutos ligada). Lido
    (prazo e CEP gravados juntos), segue a regra do CEP."""
    from app.models import PedidoCepLoja

    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", False)
    monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 10)
    await _seed_311099(db, admin, cep_loja=None)
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "311099")
        .values(marketplace_ship_deadline=None)
    )
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["esperando_cep"] == 1
    assert summary.get("adiados_prioridade", 0) == 0  # quem segurou foi o CEP
    assert await _na_fila(db) == []
    assert await _alertas_cep(db) == []

    # O shipment check leu: prazo + CEP (diferente) na mesma transação.
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "311099")
        .values(marketplace_ship_deadline=datetime.now(UTC) + timedelta(days=1))
    )
    db.add(PedidoCepLoja(bling_id=27544911874, numero="311099", cep="02849020"))
    await db.commit()
    summary = await run_auto_enfileirar_nf()
    assert "esperando_cep" not in summary
    assert summary["segurados_cep"] == 1
    assert await _na_fila(db) == []

    # Passou da espera sem leitura nenhuma (conta sem API): não segura.
    await db.execute(delete(PedidoCepLoja))
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "311099")
        .values(
            marketplace_ship_deadline=None,
            created_at=datetime.now(UTC) - timedelta(minutes=30),
        )
    )
    await db.commit()
    summary = await run_auto_enfileirar_nf()
    assert "esperando_cep" not in summary and "segurados_cep" not in summary
    assert await _na_fila(db) == ["311099"]


@pytest.mark.asyncio
async def test_sweep_cep_chave_de_emergencia_desliga(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "nf_segurar_cep_loja", False)
    await _seed_311099(db, admin)
    summary = await run_auto_enfileirar_nf()
    assert "segurados_cep" not in summary
    assert await _na_fila(db) == ["311099"]


@pytest.mark.asyncio
async def test_sweep_cep_conferencia_quebrada_nao_trava_a_nf(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Falha ao conferir o CEP = como antes (não segura), nunca trava a NF."""
    from app.services import cep_loja

    async def _quebra(*a, **k):
        raise RuntimeError("conferência do CEP quebrou")

    monkeypatch.setattr(cep_loja, "conferir_nf", _quebra)
    await _seed_311099(db, admin)
    summary = await run_auto_enfileirar_nf()
    assert summary["enfileirados"] == 1
    assert await _na_fila(db) == ["311099"]


@pytest.mark.asyncio
async def test_sweep_segurados_pelo_cep_nao_tomam_as_vagas_do_tick(
    db: AsyncSession, admin: User
):
    """Revisão de 30/11: o segurado pelo CEP ficava em `_candidatos` e ocupava
    uma das 30 vagas do tick (`_MAX_POR_TICK`, os números menores primeiro).
    Com 30 segurados, nenhum pedido novo de plataforma nenhuma entrava na fila.
    Agora a conferência do CEP roda sobre todos ANTES do corte: os 30 seguem
    segurados (com aviso) e o novo, com o CEP certo, entra na mesma passada."""
    from app.models import PedidoCepLoja

    assert nf_auto_enfileirar._MAX_POR_TICK == 30
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="905000")
    prazo = datetime.now(UTC) + timedelta(days=1)
    for i in range(30):
        numero = f"4000{i:02d}"
        await _seed_pedido(db, numero=numero, loja="905000", sku="a1", bling_id=9_000_000 + i)
        db.add(PedidoCepLoja(bling_id=9_000_000 + i, numero=numero, cep="02849020"))
    # O novo: CEP da loja = CEP do Bling (30570050, o do _seed_pedido).
    await _seed_pedido(db, numero="400099", loja="905000", sku="a1", bling_id=9_000_099)
    db.add(PedidoCepLoja(bling_id=9_000_099, numero="400099", cep="30570050"))
    # E um TikTok (sem CEP da loja), também depois dos 30.
    await _seed_loja(db, admin, plataforma="tiktok", bling_store_id="905002")
    await _seed_pedido(db, numero="400100", loja="905002", sku="a1", bling_id=9_000_100)
    db.add(Product(user_id=admin.id, sku="a1", name="A1", stock=100))
    await db.flush()
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.loja == "905000")
        .values(marketplace_ship_deadline=prazo)
    )
    await db.commit()

    summary = await run_auto_enfileirar_nf()
    assert summary["segurados_cep"] == 30
    assert summary["avisos_cep"] == 30  # todos avisados, não só os do corte
    assert summary["candidatos"] == 2
    assert summary["enfileirados"] == 2
    assert await _na_fila(db) == ["400099", "400100"]
    assert len(await _alertas_cep(db)) == 30

    # Passadas seguintes: os 30 continuam conferidos (sem repetir o aviso) e,
    # corrigido um no Bling, ele entra sozinho.
    await db.execute(
        BlingOrder.__table__.update()
        .where(BlingOrder.numero == "400007")
        .values(cep_destino="02849-020")
    )
    await db.commit()
    summary = await run_auto_enfileirar_nf()
    assert summary["segurados_cep"] == 29
    assert "avisos_cep" not in summary
    assert await _na_fila(db) == ["400007", "400099", "400100"]
    assert len(await _alertas_cep(db)) == 30


@pytest.mark.asyncio
async def test_sweep_espera_do_cep_nao_depende_do_flex_no_sp(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Revisão de 30/11: a espera pela leitura do CEP vinha só de
    `flex_config.espera_envio_min()`, que vira 0 com o "pedido Flex no .sp"
    desligado na tela (o .env de produção não tem FLEX_ESPERA_ENVIO_MIN) — e o
    Shopee recém-chegado entrava na fila antes de o CEP ser lido. Agora a
    conferência do CEP tem espera própria (`nf_cep_loja_espera_min`, 10 de
    fábrica); vale a maior das duas."""
    from app.config import Settings
    from app.models import FlexAjuste, PedidoCepLoja
    from app.services import cep_loja, flex_config

    assert Settings.model_fields["nf_cep_loja_espera_min"].default == 10
    monkeypatch.setattr(get_settings(), "nf_cep_loja_espera_min", 10)  # o de produção
    db.add(FlexAjuste(id=1, modo="ativo", pedido_no_sp=False))  # .sp desligado na tela
    await db.commit()
    try:
        await flex_config.carregar(forcar=True)
        assert flex_config.espera_envio_min() == 0
        assert cep_loja.espera_padrao_min() == 10
        await _seed_311099(db, admin, cep_loja=None)
        await db.execute(
            BlingOrder.__table__.update()
            .where(BlingOrder.numero == "311099")
            .values(marketplace_ship_deadline=None)  # ninguém leu ainda
        )
        await db.commit()

        summary = await run_auto_enfileirar_nf()
        assert summary["esperando_cep"] == 1
        assert await _na_fila(db) == []

        # A 1ª leitura (prazo + CEP diferente na mesma transação): segurado.
        await db.execute(
            BlingOrder.__table__.update()
            .where(BlingOrder.numero == "311099")
            .values(marketplace_ship_deadline=datetime.now(UTC) + timedelta(days=1))
        )
        db.add(PedidoCepLoja(bling_id=27544911874, numero="311099", cep="02849020"))
        await db.commit()
        summary = await run_auto_enfileirar_nf()
        assert "esperando_cep" not in summary
        assert summary["segurados_cep"] == 1
        assert await _na_fila(db) == []

        # Com a espera do Flex MAIOR (ex.: 15 no .env com o .sp ligado), vale ela.
        monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 15)
        await db.execute(delete(FlexAjuste))
        await db.commit()
        await flex_config.carregar(forcar=True)
        assert cep_loja.espera_padrao_min() == 15
        # A espera própria zerada no .env: volta a seguir só a do Flex.
        monkeypatch.setattr(get_settings(), "nf_cep_loja_espera_min", 0)
        monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 0)
        assert cep_loja.espera_padrao_min() == 0
    finally:
        await db.execute(delete(FlexAjuste))
        await db.commit()
        flex_config.limpar_cache()
