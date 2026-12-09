# ruff: noqa: S105  (token de teste, nada real)
"""Perfil novo do AdsPower vira servidor sozinho (dono, 09/12/2026).

"Criamos as contas no AdsPower, porém na hora de adicionar no servidor não aparece" — a lista
"selecione um servidor disponível" sai de Cadastros › Contas servidor. "Tem que deixar automático
também, para quando cair aparecer lá." O que estes testes seguram:
- sem o token certo, nada entra (o serviço do Mac é o único cliente);
- perfil de loja criado a partir de 09/12/2026 vira servidor ativo e aparece na lista;
- perfil antigo, sem data, ou dos grupos Contabilidade/Administrativo não entra;
- servidor que uma pessoa apagou não volta (nem o criado pelo robô, nem o feito à mão);
- número que já é de outro perfil em Cadastros não é gravado (vai em `conflitos`);
- o ensaio (`simular`) não grava nada; passada repetida não duplica.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.models import AdspowerServidorAuto, Cadastro, CadastroStatus, CadastroTipo, Marketplace
from app.routers import adspower_agent
from app.services.cadastro_availability import available_cadastros

TOKEN = "token-de-teste"
H = {"X-Agent-Token": TOKEN}
URL = "/api/agent/adspower/servidores-novos"
NOVO = int(datetime(2026, 12, 9, 14, 0, tzinfo=UTC).timestamp())
ANTIGO = int(datetime(2026, 12, 1, 17, 23, tzinfo=UTC).timestamp())


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(
        adspower_agent, "get_settings", lambda: SimpleNamespace(adspower_agent_token=TOKEN)
    )


def _perfil(uid: str, no: str, nome: str, grupo: str = "Lojas", criado_em: int | None = NOVO):
    return {"user_id": uid, "profile_no": no, "nome": nome, "grupo": grupo, "criado_em": criado_em}


async def _servidores(db) -> dict[str, Cadastro]:
    db.expire_all()
    rows = (
        (await db.execute(select(Cadastro).where(Cadastro.tipo == CadastroTipo.SERVIDOR)))
        .scalars()
        .all()
    )
    return {c.label: c for c in rows}


async def _vistos(db) -> dict[str, AdspowerServidorAuto]:
    db.expire_all()
    rows = (await db.execute(select(AdspowerServidorAuto))).scalars().all()
    return {v.user_id: v for v in rows}


async def _manual(db, codigo: str, label: str) -> Cadastro:
    c = Cadastro(tipo=CadastroTipo.SERVIDOR, provedor="adspower", codigo=codigo, label=label)
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


# --- token -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sem_token_nada_entra(client, db):
    corpo = {"perfis": [_perfil("k1novo01", "224", "Alto - Magalu")]}
    assert (await client.post(URL, json=corpo)).status_code == 401
    r = await client.post(URL, json=corpo, headers={"X-Agent-Token": "errado"})
    assert r.status_code == 401
    assert await _servidores(db) == {}


# --- o que entra ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_perfil_novo_de_loja_vira_servidor_e_aparece_na_lista(client, db):
    r = await client.post(
        URL,
        json={"perfis": [_perfil("k1novo01", "224", "Alto - Magalu", "Equipe 1 - Israel - Vendedor 2")]},
        headers=H,
    )
    assert r.status_code == 200
    assert r.json() == {
        "criados": [{"codigo": "224", "user_id": "k1novo01", "nome": "Alto - Magalu"}],
        "conflitos": [],
        "simular": False,
    }
    s = (await _servidores(db))["k1novo01"]
    assert (s.codigo, s.provedor, s.status) == ("224", "adspower", CadastroStatus.ACTIVE)
    assert "Alto - Magalu" in (s.obs or "")
    sid = s.id
    assert (await _vistos(db))["k1novo01"].cadastro_id == sid
    # É exatamente o que a janela "selecione um servidor disponível" lista.
    for mk in (Marketplace.ML, Marketplace.SHOPEE):
        livres = await available_cadastros(db, CadastroTipo.SERVIDOR, mk)
        assert "224" in [c.codigo for c in livres]


@pytest.mark.asyncio
async def test_nome_com_quebra_de_linha_fica_numa_linha(client, db):
    await client.post(
        URL, json={"perfis": [_perfil("k1novo02", "225", "Nexus - am ml \nMinas - sh")]}, headers=H
    )
    assert "'Nexus - am ml Minas - sh'" in (await _servidores(db))["k1novo02"].obs


# --- o que não entra -------------------------------------------------------------


@pytest.mark.asyncio
async def test_perfil_antigo_ou_sem_data_nao_entra(client, db):
    """Os antigos sem cadastro (204–212 etc.) ficam como estão: o dono decide um por um."""
    r = await client.post(
        URL,
        json={
            "perfis": [
                _perfil("k1velho1", "204", "Uranyx - Tiktok", criado_em=ANTIGO),
                _perfil("k1semdat", "230", "Sem data", criado_em=None),
            ]
        },
        headers=H,
    )
    assert r.json()["criados"] == [] and r.json()["conflitos"] == []
    assert await _servidores(db) == {}
    assert await _vistos(db) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "grupo", ["Contabilidade", "contabilidade", "  Contabilidade  2 ", "Administrativo"]
)
async def test_grupos_que_nao_sao_de_loja_ficam_fora(client, db, grupo):
    r = await client.post(
        URL, json={"perfis": [_perfil("k1contab", "223", "ALTO - am ml sh tk", grupo)]}, headers=H
    )
    assert r.json()["criados"] == []
    assert await _servidores(db) == {}


@pytest.mark.asyncio
async def test_servidor_apagado_pela_pessoa_nao_volta(client, db):
    corpo = {"perfis": [_perfil("k1novo03", "226", "Alto - Shein")]}
    await client.post(URL, json=corpo, headers=H)
    s = (await _servidores(db))["k1novo03"]
    await db.delete(s)
    await db.commit()

    r = await client.post(URL, json=corpo, headers=H)
    assert r.json()["criados"] == []
    assert "k1novo03" not in await _servidores(db)
    assert (await _vistos(db))["k1novo03"].cadastro_id is None  # o FK solta, a lembrança fica


@pytest.mark.asyncio
async def test_ja_cadastrado_a_mao_nao_duplica_e_apagado_depois_nao_volta(client, db):
    feito_id = (await _manual(db, "219", "k1jmxe97")).id
    corpo = {"perfis": [_perfil("k1jmxe97", "219", "Alto - ML")]}
    r = await client.post(URL, json=corpo, headers=H)
    assert r.json()["criados"] == []
    assert list(await _servidores(db)) == ["k1jmxe97"]
    assert (await _vistos(db))["k1jmxe97"].cadastro_id is None

    await db.delete(await db.get(Cadastro, feito_id))
    await db.commit()
    await client.post(URL, json=corpo, headers=H)
    assert await _servidores(db) == {}


@pytest.mark.asyncio
async def test_numero_de_outro_perfil_vai_em_conflitos_e_nada_grava(client, db):
    """O número do AdsPower muda: o 227 em Cadastros ainda é do perfil antigo."""
    await _manual(db, "227", "k1antigo")
    r = await client.post(URL, json={"perfis": [_perfil("k1novo04", "227", "Alto - Temu")]}, headers=H)
    [c] = r.json()["conflitos"]
    assert c["codigo"] == "227" and c["user_id"] == "k1novo04" and "k1antigo" in c["motivo"]
    assert r.json()["criados"] == []
    assert list(await _servidores(db)) == ["k1antigo"]
    # Não anota: quando acertarem o cadastro antigo, o novo entra na passada seguinte.
    assert await _vistos(db) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("simular", [False, True])
async def test_dois_perfis_novos_com_o_mesmo_numero_so_o_primeiro_entra(client, db, simular):
    """O ensaio mostra o mesmo que a passada de verdade."""
    r = await client.post(
        URL,
        json={
            "perfis": [_perfil("k1novo06", "228", "B"), _perfil("k1novo05", "228", "A")],
            "simular": simular,
        },
        headers=H,
    )
    assert [x["user_id"] for x in r.json()["criados"]] == ["k1novo05"]
    assert [x["user_id"] for x in r.json()["conflitos"]] == ["k1novo06"]
    assert list(await _servidores(db)) == ([] if simular else ["k1novo05"])


@pytest.mark.asyncio
async def test_caractere_de_controle_no_nome_nao_derruba(client, db):
    r = await client.post(
        URL, json={"perfis": [_perfil("k1novo10", "232", "Alto\x00 - Kwai\x07")]}, headers=H
    )
    assert r.status_code == 200
    assert "'Alto - Kwai'" in (await _servidores(db))["k1novo10"].obs


# --- ensaio e repetição --------------------------------------------------------------


@pytest.mark.asyncio
async def test_simular_nao_grava_nada(client, db):
    r = await client.post(
        URL,
        json={"perfis": [_perfil("k1novo07", "229", "Alto - Kwai")], "simular": True},
        headers=H,
    )
    assert r.json()["simular"] is True
    assert [x["codigo"] for x in r.json()["criados"]] == ["229"]
    assert await _servidores(db) == {}
    assert await _vistos(db) == {}


@pytest.mark.asyncio
async def test_passada_repetida_e_perfil_repetido_nao_duplicam(client, db):
    p = _perfil("k1novo08", "231", "Alto - Site")
    for _ in range(3):
        r = await client.post(URL, json={"perfis": [p, p]}, headers=H)
        assert r.status_code == 200
    n = await db.scalar(
        select(func.count()).select_from(Cadastro).where(Cadastro.label == "k1novo08")
    )
    assert n == 1


@pytest.mark.asyncio
async def test_lista_vazia_ou_dado_estranho(client, db):
    assert (await client.post(URL, json={"perfis": []}, headers=H)).json()["criados"] == []
    for ruim in (
        _perfil("K1;DROP", "240", "x"),
        _perfil("k1novo09", "24a", "x"),
        _perfil("k1novo09", "240", "x", criado_em=-1),
    ):
        r = await client.post(URL, json={"perfis": [ruim]}, headers=H)
        assert r.status_code == 422
    assert await _servidores(db) == {}
