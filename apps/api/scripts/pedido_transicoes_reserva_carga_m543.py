"""M-543 — carga inicial das caixinhas de reserva do quadro de transições (pedido do dono, 06/12).

"Divida a coluna reserva em duas. Retornar reserva. Lançar reserva. [...] você tica no checkbox da
forma que mantenha as informações que estão no quadro correta." Copia para as caixinhas novas
(migration 0585) o que a coluna Reserva da M-541 mostra hoje em Cadastros › Pedidos transições
(a função `reservaDe` da tela):

- Situação de destino = Em aberto (6): Reserva "Ativa" → Lançar reserva marcada, Retornar vazia;
- senão, com Estornar estoque ou Lançar estoque marcado: "Desativar" → Retornar reserva marcada,
  Lançar vazia;
- senão: "Fica como está" → as duas vazias.
Lançar contas fica vazia em todas. Vale para linhas Ativas e Inativas. Nada mais muda (as outras
caixinhas, o Status, as linhas).

SIMULA por padrão, numa transação só de leitura: lista linha a linha (origem → destino, Status, o
que a coluna Reserva mostra, o que vai gravar e se muda), a contagem por resultado e, à parte, as
linhas "sem saída": ficam com as duas vazias e levam de Em aberto, Em digitação ou Verificar
Cancelamento (onde a reserva vive) a uma situação de onde nenhuma linha com Retornar reserva sai
(a reserva ficaria presa; no quadro de 29/11, Em digitação → Entregue), com quantas trocas assim
houve nos últimos 45 dias (`pedido_situacao_historico`), para o dono decidir se marca Retornar
reserva. O histórico de situação começou em 30/11/2026 (02:10 UTC): enquanto ele não cobre os 45
dias, a saída diz "desde DD/MM/AAAA" e avisa o período real (0 trocas pode ser falta de dado).
Roda na produção antes da migration 0585 (sem as colunas, lê tudo como vazio).

    API="docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps -T api"
    $API python -m scripts.pedido_transicoes_reserva_carga_m543                       # simula
    $API python -m scripts.pedido_transicoes_reserva_carga_m543 --gravar              # grava
    $API python -m scripts.pedido_transicoes_reserva_carga_m543 --desfazer            # simula
    $API python -m scripts.pedido_transicoes_reserva_carga_m543 --desfazer --gravar   # desfaz

--gravar (depois da migration 0585): tudo ou nada. Antes de mudar, guarda a cópia em
`pedido_transicoes_backup_m543_20261206` (o id e as três caixinhas de antes de TODAS as linhas,
mais o que a carga gravou); se a cópia já existir, para e avisa (a carga é uma vez só).
Cada linha que muda vai ao Sistema › Histórico como do sistema, com o motivo "Carga inicial
Reserva das transições" ("Retornar reserva: não → sim").

MARCO DA CARGA (a M-540 lê): a coluna `gravado_em` da cópia (igual em todas as linhas), carimbada
com `clock_timestamp()` numa transação curta DEPOIS do commit da carga — e impressa no fim da
saída. Toda troca do histórico de situação com `quando` igual ou depois dele já leu o quadro
gravado (o `quando` é tomado antes de ler o quadro). Não usar a hora de começo da transação
(`now()`): as trocas gravadas enquanto a carga roda leem o quadro de antes do commit. Vazia =
carga gravada sem marco (o carimbo falhou): rodar --gravar de novo carimba (marco mais tarde é o
lado seguro). `iniciado_em` = começo da transação da carga (só para o --desfazer achar quem mexeu
depois). O desfazer gravado preenche `desfeito_em`.

--desfazer: volta as três caixinhas de cada linha ao que eram antes da carga, pela cópia. A linha
que alguém mexeu depois da carga (pelo Histórico, mesmo que tenha voltado ao valor da carga) fica
como está e é listada; a que foi excluída também é listada. Sem --gravar, só mostra.
"""

# ruff: noqa: S608, T201 — o schema e a tabela da cópia são nomes fixos, não dado da pessoa

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.services.pedido_transicoes import BRASILIA, chave_az

COPIA = "pedido_transicoes_backup_m543_20261206"
ACAO = "Carga inicial Reserva das transições"
ACAO_DESFAZER = "Desfazer carga inicial Reserva das transições"
# FIXOS (não importam o modelo: a simulação roda antes da migration 0585; o teste confere que batem
# com models/pedido_situacao e com a 0585), na ordem da tela.
COLUNAS = ("lancar_contas", "retornar_reserva", "lancar_reserva")
ROTULOS = {
    "lancar_contas": "Lançar contas",
    "retornar_reserva": "Retornar reserva",
    "lancar_reserva": "Lançar reserva",
}
# As situações (ids de `situacao_bling`): a da reserva "Ativa" e as três onde a reserva vive
# (M-540/M-544: "Em aberto, Em digitação e Verificar Cancelamento").
EM_ABERTO = 6
EM_DIGITACAO = 21
VERIFICAR_CANCELAMENTO = 83962
ONDE_A_RESERVA_VIVE = (EM_ABERTO, EM_DIGITACAO, VERIFICAR_CANCELAMENTO)
DIAS = 45
# O texto da coluna Reserva da M-541 (`reservaDe` da tela).
ATIVA, DESATIVAR, FICA = "Ativa", "Desativar", "Fica como está"


def schema() -> str:
    return get_settings().database_schema


def tabela(nome: str) -> str:
    return f'"{schema()}".{nome}'


def reserva_de(destino_id: int, estornar_estoque: bool, lancar_estoque: bool) -> str:
    """O que a coluna Reserva da M-541 mostra (a mesma regra de `reservaDe` da tela)."""
    if int(destino_id) == EM_ABERTO:
        return ATIVA
    if estornar_estoque or lancar_estoque:
        return DESATIVAR
    return FICA


def caixinhas_de(reserva: str) -> dict[str, bool]:
    """As três caixinhas que a carga grava para o texto da coluna Reserva."""
    return {
        "lancar_contas": False,
        "retornar_reserva": reserva == DESATIVAR,
        "lancar_reserva": reserva == ATIVA,
    }


def _sim(v: bool | None) -> str:
    return "—" if v is None else ("SIM" if v else "não")


@dataclass
class Linha:
    id: str
    origem_id: int
    origem: str
    destino_id: int
    destino: str
    estornar_estoque: bool
    lancar_estoque: bool
    ativa: bool
    agora: dict[str, bool | None]  # None = a coluna ainda não existe (antes da 0585)

    @property
    def reserva(self) -> str:
        return reserva_de(self.destino_id, self.estornar_estoque, self.lancar_estoque)

    @property
    def nova(self) -> dict[str, bool]:
        return caixinhas_de(self.reserva)

    @property
    def muda(self) -> bool:
        return any(bool(self.agora[c]) != self.nova[c] for c in COLUNAS)

    @property
    def status(self) -> str:
        return "Ativa" if self.ativa else "Inativa"

    @property
    def par(self) -> str:
        return f"{self.origem} → {self.destino}"


def _bool(v: str | None) -> bool | None:
    return None if v is None else v == "true"


async def tem_colunas(session: AsyncSession) -> bool:
    n = await session.scalar(
        text(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'pedido_transicoes' AND column_name = ANY(:c)"
        ),
        {"s": schema(), "c": list(COLUNAS)},
    )
    return n == len(COLUNAS)


async def tem_copia(session: AsyncSession) -> bool:
    return bool(
        await session.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": tabela(COPIA)})
    )


async def ler_linhas(session: AsyncSession, *, travar: bool = False) -> list[Linha]:
    """O quadro inteiro (Ativas e Inativas), A–Z pela origem e depois pelo destino, como a tela.
    `to_jsonb`: roda antes da 0585 (a coluna que não existe vem vazia)."""
    novas = ", ".join(f"to_jsonb(t) ->> '{c}'" for c in COLUNAS)
    rows = (
        await session.execute(
            text(
                "SELECT t.id::text, t.origem_situacao_id, o.nome, t.destino_situacao_id, d.nome,"
                f" t.estornar_estoque, t.lancar_estoque, t.ativa, {novas}"
                f" FROM {tabela('pedido_transicoes')} t"
                f" LEFT JOIN {tabela('situacao_bling')} o ON o.id = t.origem_situacao_id"
                f" LEFT JOIN {tabela('situacao_bling')} d ON d.id = t.destino_situacao_id"
                + (" FOR UPDATE OF t" if travar else "")
            )
        )
    ).all()
    out = [
        Linha(
            id=r[0],
            origem_id=int(r[1]),
            origem=r[2] or f"Situação {r[1]}",
            destino_id=int(r[3]),
            destino=r[4] or f"Situação {r[3]}",
            estornar_estoque=bool(r[5]),
            lancar_estoque=bool(r[6]),
            ativa=bool(r[7]),
            agora={c: _bool(v) for c, v in zip(COLUNAS, r[8:], strict=True)},
        )
        for r in rows
    ]
    out.sort(key=lambda x: (chave_az(x.origem), chave_az(x.destino), x.origem_id, x.destino_id))
    return out


def sem_saida(linhas: list[Linha]) -> list[Linha]:
    """As linhas que, depois da carga, ficam com as duas caixinhas de reserva vazias e levam de
    Em aberto, Em digitação ou Verificar Cancelamento a uma situação de onde nenhuma linha (Ativa
    ou Inativa) com Retornar reserva sai: a reserva do pedido ficaria presa lá."""
    com_retorno = {x.origem_id for x in linhas if x.nova["retornar_reserva"]}
    return [
        x
        for x in linhas
        if x.origem_id in ONDE_A_RESERVA_VIVE
        and not x.nova["retornar_reserva"]
        and not x.nova["lancar_reserva"]
        and x.destino_id not in com_retorno
    ]


@dataclass
class Periodo:
    """O período que a contagem de trocas cobre de verdade."""

    rotulo: str  # "nos últimos 45 dias" ou "desde 30/11/2026"
    aviso: str | None  # quando o histórico de situação não cobre os 45 dias


def periodo_de(inicio: datetime | None, agora: datetime) -> Periodo:
    """`inicio` = a troca mais antiga do histórico de situação (None = nenhuma). O histórico só
    existe desde 30/11/2026: enquanto não cobre os 45 dias, a saída diz desde quando conta, para o
    dono não ler "0 trocas" como caso raro."""
    if inicio is None:
        return Periodo(
            f"nos últimos {DIAS} dias",
            "O histórico de situação ainda não tem nenhuma troca: as contagens abaixo são 0 por"
            " falta de dado, não porque o caso é raro.",
        )
    if inicio <= agora - timedelta(days=DIAS):
        return Periodo(f"nos últimos {DIAS} dias", None)
    local = inicio.astimezone(BRASILIA)
    dias = max(1, round((agora - inicio).total_seconds() / 86400))
    return Periodo(
        f"desde {local:%d/%m/%Y}",
        f"O histórico de situação só tem trocas desde {local:%d/%m/%Y %H:%M} (horário de"
        f" Brasília), cerca de {dias} {'dia' if dias == 1 else 'dias'}: as contagens abaixo cobrem"
        f" só esse período, não os {DIAS} dias.",
    )


async def periodo_das_trocas(session: AsyncSession) -> Periodo:
    inicio, agora = (
        await session.execute(
            text(f"SELECT min(quando), now() FROM {tabela('pedido_situacao_historico')}")
        )
    ).one()
    return periodo_de(inicio, agora)


async def trocas_recentes(session: AsyncSession, pares: list[tuple[int, int]]) -> dict:
    """Quantas trocas de → para o histórico de situação gravou nos últimos 45 dias (o histórico
    pode cobrir menos: ver `periodo_das_trocas`)."""
    if not pares:
        return {}
    rows = await session.execute(
        text(
            "SELECT de_id, para_id, count(*) FROM"
            f" {tabela('pedido_situacao_historico')}"
            f" WHERE quando >= now() - make_interval(days => {DIAS})"
            " AND de_id = ANY(:de) GROUP BY de_id, para_id"
        ),
        {"de": sorted({p[0] for p in pares})},
    )
    contagem = {(int(a), int(b)): int(n) for a, b, n in rows.all()}
    return {p: contagem.get(p, 0) for p in pares}


def mostrar(linhas: list[Linha], colunas_existem: bool) -> Counter:
    largura = max([len(x.par) for x in linhas] + [16])
    print(
        f"\n  {'Origem → Destino':<{largura}}  {'Status':<7}  {'Reserva (tela)':<14}"
        f"  {'Lançar contas':<13}  {'Retornar reserva':<16}  {'Lançar reserva':<14}  Muda?"
    )
    por: Counter = Counter()
    for x in linhas:
        n = x.nova
        muda = "sim" if x.muda else "não"
        if x.muda and colunas_existem and any(x.agora[c] for c in COLUNAS):
            antes = ", ".join(f"{ROTULOS[c]} {_sim(x.agora[c])}" for c in COLUNAS)
            muda += f" (hoje: {antes})"
        print(
            f"  {x.par:<{largura}}  {x.status:<7}  {x.reserva:<14}"
            f"  {_sim(n['lancar_contas']):<13}  {_sim(n['retornar_reserva']):<16}"
            f"  {_sim(n['lancar_reserva']):<14}  {muda}"
        )
        por[x.reserva] += 1
    return por


def contagem(linhas: list[Linha], por: Counter) -> None:
    ativas = [x for x in linhas if x.reserva == ATIVA]
    todas_em_aberto = all(x.destino_id == EM_ABERTO for x in ativas)
    print(f"\nCONTAGEM ({len(linhas)} transições):")
    print(
        f'  Lançar reserva marcada (Reserva "{ATIVA}"): {por[ATIVA]}'
        f" — {'todas' if todas_em_aberto else 'NEM TODAS'} com destino Em aberto"
    )
    print(f'  Retornar reserva marcada (Reserva "{DESATIVAR}"): {por[DESATIVAR]}')
    print(f'  As duas vazias (Reserva "{FICA}"): {por[FICA]}')
    print(f"  Lançar contas: vazia em todas ({len(linhas)})")
    inativas = [x for x in linhas if not x.ativa]
    if inativas:
        print("  Inativas (entram igual): " + "; ".join(f"{x.par} ({x.reserva})" for x in inativas))
    mudam = sum(1 for x in linhas if x.muda)
    print(f"  Mudam: {mudam} linhas; já estão assim: {len(linhas) - mudam}.")


async def mostrar_sem_saida(session: AsyncSession, linhas: list[Linha]) -> list[Linha]:
    presas = sem_saida(linhas)
    print(
        "\nSEM SAÍDA (ficam com as duas vazias e levam de Em aberto, Em digitação ou Verificar"
        " Cancelamento a uma situação de onde nenhuma linha com Retornar reserva sai; a reserva"
        " do pedido ficaria presa lá — o dono decide se marca Retornar reserva):"
    )
    if not presas:
        print("  nenhuma.")
        return presas
    vezes = await trocas_recentes(session, [(x.origem_id, x.destino_id) for x in presas])
    periodo = await periodo_das_trocas(session)
    if periodo.aviso:
        print(f"  ATENÇÃO: {periodo.aviso}")
    total = 0
    for x in presas:
        n = vezes.get((x.origem_id, x.destino_id), 0)
        total += n
        print(f"  {x.par} ({x.status}): {n} trocas {periodo.rotulo}")
    print(f"  Total: {len(presas)} linhas, {total} trocas {periodo.rotulo}.")
    return presas


async def rodar(session: AsyncSession, *, gravar: bool = False) -> int:
    """Mostra e, só com `gravar`, grava. Devolve quantas linhas mudam (ou mudaram)."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("GRAVANDO" if gravar else "SIMULAÇÃO (nada é gravado)")
    colunas = await tem_colunas(session)
    copia = await tem_copia(session)
    if gravar:
        if not colunas:
            await session.rollback()
            raise SystemExit(
                "Nada foi gravado: rode antes a migration 0585 (as três caixinhas novas)."
            )
        if copia:
            await session.rollback()
            carimbado = await _carimbar_marco(session)
            raise SystemExit(
                f"Nada foi gravado: a cópia {schema()}.{COPIA} já existe (a carga já foi gravada"
                " uma vez). Para voltar, use --desfazer --gravar."
                + (
                    f" O marco da carga faltava e foi carimbado agora: {_iso(carimbado)}."
                    if carimbado is not None
                    else ""
                )
            )
        await session.execute(text("SET LOCAL lock_timeout = '5s'"))
    linhas = await ler_linhas(session, travar=gravar)
    ativas = sum(1 for x in linhas if x.ativa)
    print(
        f"Quadro: {len(linhas)} transições ({ativas} Ativas, {len(linhas) - ativas} Inativas)."
        + (
            ""
            if colunas
            else " As caixinhas novas ainda não existem (migration 0585): lidas como vazias."
        )
    )
    por = mostrar(linhas, colunas)
    contagem(linhas, por)
    await mostrar_sem_saida(session, linhas)
    mudam = [x for x in linhas if x.muda]
    if not gravar:
        marco = await _marco(session) if copia else None
        await session.rollback()
        if copia:
            print(
                f"\nA carga JÁ foi gravada (cópia {COPIA}): o --gravar recusa."
                + (
                    f" Marco da carga (M-540): {_iso(marco)}."
                    if marco is not None
                    else " Sem marco ainda (o --gravar carimba)."
                )
            )
        print("\nPara gravar: --gravar (depois da migration 0585).")
        return len(mudam)
    await session.execute(
        text(
            f"CREATE TABLE {tabela(COPIA)} (id uuid PRIMARY KEY,"
            " lancar_contas boolean NOT NULL, retornar_reserva boolean NOT NULL,"
            " lancar_reserva boolean NOT NULL,"
            " gravado_lancar_contas boolean NOT NULL, gravado_retornar_reserva boolean NOT NULL,"
            " gravado_lancar_reserva boolean NOT NULL,"
            " iniciado_em timestamptz NOT NULL DEFAULT now(),"  # começo da transação da carga
            " gravado_em timestamptz,"  # o MARCO: carimbado depois do commit (_carimbar_marco)
            " desfeito_em timestamptz)"
        )
    )
    for x in linhas:
        n = x.nova
        await session.execute(
            text(
                f"INSERT INTO {tabela(COPIA)} (id, lancar_contas, retornar_reserva,"
                " lancar_reserva, gravado_lancar_contas, gravado_retornar_reserva,"
                " gravado_lancar_reserva) VALUES (CAST(:id AS uuid), :lc, :rr, :lr, :nlc, :nrr,"
                " :nlr)"
            ),
            {
                "id": x.id,
                "lc": bool(x.agora["lancar_contas"]),
                "rr": bool(x.agora["retornar_reserva"]),
                "lr": bool(x.agora["lancar_reserva"]),
                "nlc": n["lancar_contas"],
                "nrr": n["retornar_reserva"],
                "nlr": n["lancar_reserva"],
            },
        )
    for x in mudam:
        await _no_historico(session, x.id, ACAO, x.nova)
    await session.commit()
    por_reserva = Counter(x.reserva for x in mudam)
    print(
        f"\nGravadas: {len(mudam)} linhas ({por_reserva[ATIVA]} com Lançar reserva,"
        f" {por_reserva[DESATIVAR]} com Retornar reserva, {por_reserva[FICA]} esvaziadas)."
        f" Cópia em {schema()}.{COPIA}."
    )
    try:
        marco = await _carimbar_marco(session)
    except Exception as exc:  # noqa: BLE001 — a carga já está gravada; só o marco falta
        await session.rollback()
        print(
            f"ATENÇÃO: a carga ESTÁ gravada, mas o marco não foi carimbado ({type(exc).__name__})."
            " Rode --gravar de novo: ele não grava nada e só carimba o marco."
        )
        return len(mudam)
    print(
        f"Marco da carga (M-540, gravado_em da cópia; --carga-m543-em): {_iso(marco)}."
        " Trocas com quando igual ou depois dele já leram o quadro gravado."
    )
    return len(mudam)


def _iso(quando: datetime | None) -> str:
    return "—" if quando is None else quando.isoformat(timespec="microseconds")


async def _marco(session: AsyncSession) -> datetime | None:
    return await session.scalar(text(f"SELECT max(gravado_em) FROM {tabela(COPIA)}"))


async def _carimbar_marco(session: AsyncSession) -> datetime | None:
    """O marco da carga, numa transação curta DEPOIS do commit dela: a hora do relógio agora
    (`clock_timestamp()`), não a do começo da transação da carga. Só onde ainda falta (None = já
    estava carimbado)."""
    quando = await session.scalar(text("SELECT clock_timestamp()"))
    n = (
        await session.execute(
            text(f"UPDATE {tabela(COPIA)} SET gravado_em = :q WHERE gravado_em IS NULL"),
            {"q": quando},
        )
    ).rowcount
    await session.commit()
    return quando if n else None


async def _no_historico(session: AsyncSession, tid: str, acao: str, valores: dict) -> None:
    """Grava as três caixinhas da linha marcado como do sistema, com UM evento no Histórico com o
    motivo `acao`. Sem mudança, nada vai ao Histórico."""
    req = uuid4()
    await historico_sistema.marcar(session, req)
    await session.execute(
        text(
            f"UPDATE {tabela('pedido_transicoes')} SET lancar_contas = :lc,"
            " retornar_reserva = :rr, lancar_reserva = :lr WHERE id = CAST(:id AS uuid)"
        ),
        {
            "id": tid,
            "lc": valores["lancar_contas"],
            "rr": valores["retornar_reserva"],
            "lr": valores["lancar_reserva"],
        },
    )
    await historico_sistema.registrar(
        session, req, metodo="PUT", rota=f"/api/pedido-transicoes/{tid}", acao=acao
    )
    await historico_sistema.desmarcar(session)


async def _mexidas_depois(session: AsyncSession) -> set[str]:
    """As linhas da cópia (ainda não desfeitas) em que alguém mexeu numa das três caixinhas DEPOIS
    da carga, pelo Histórico: uma pessoa, ou o sistema com outro motivo. Pega a ida e volta
    (sim → não → sim): o valor de agora igual ao da carga não quer dizer que ninguém mexeu. Conta
    desde o COMEÇO da transação da carga (`iniciado_em`; o `criado_em` do Histórico é o começo da
    transação de quem mexeu, que pode ter esperado a trava da carga), não do marco."""
    rows = await session.execute(
        text(
            "SELECT DISTINCT b.id::text"
            f" FROM {tabela(COPIA)} b"
            f" JOIN {tabela('historico_alteracao')} a ON a.tabela = 'pedido_transicoes'"
            "  AND a.registro_id = b.id::text AND a.criado_em >= b.iniciado_em"
            f" LEFT JOIN {tabela('historico_evento')} e ON e.req_id = a.req_id"
            " CROSS JOIN unnest(CAST(:colunas AS text[])) AS c(coluna)"
            " WHERE b.desfeito_em IS NULL"
            "  AND (jsonb_exists(coalesce(a.antes, '{}'::jsonb), c.coluna)"
            "   OR jsonb_exists(coalesce(a.depois, '{}'::jsonb), c.coluna))"
            "  AND coalesce(e.acao, '') <> :acao"
        ),
        {"colunas": list(COLUNAS), "acao": ACAO},
    )
    return {r[0] for r in rows.all()}


async def desfazer(session: AsyncSession, *, gravar: bool = False) -> int:
    """Volta as três caixinhas ao que eram antes da carga, pela cópia. Sem `gravar`, só mostra.
    Devolve quantas linhas voltam (ou voltaram)."""
    if not gravar:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    print("DESFAZENDO" if gravar else "SIMULAÇÃO DO DESFAZER (nada é gravado)")
    if not await tem_copia(session):
        await session.rollback()
        raise SystemExit(f"Nada foi desfeito: não achei a cópia {schema()}.{COPIA}.")
    if gravar:
        await session.execute(text("SET LOCAL lock_timeout = '5s'"))
    rows = (
        await session.execute(
            text(
                "SELECT b.id::text, o.nome, d.nome, b.lancar_contas, b.retornar_reserva,"
                " b.lancar_reserva, b.gravado_lancar_contas, b.gravado_retornar_reserva,"
                " b.gravado_lancar_reserva, t.id IS NOT NULL, t.lancar_contas,"
                " t.retornar_reserva, t.lancar_reserva"
                f" FROM {tabela(COPIA)} b"
                f" LEFT JOIN {tabela('pedido_transicoes')} t ON t.id = b.id"
                f" LEFT JOIN {tabela('situacao_bling')} o ON o.id = t.origem_situacao_id"
                f" LEFT JOIN {tabela('situacao_bling')} d ON d.id = t.destino_situacao_id"
                " WHERE b.desfeito_em IS NULL" + (" FOR UPDATE OF b" if gravar else "")
            )
        )
    ).all()
    mexidas = await _mexidas_depois(session)
    voltam: list[tuple[str, str, dict]] = []
    ficam: list[str] = []
    excluidas = 0
    for r in rows:
        tid, existe = r[0], bool(r[9])
        if not existe:
            excluidas += 1
            continue
        par = f"{r[1]} → {r[2]}"
        antes = dict(zip(COLUNAS, (bool(r[3]), bool(r[4]), bool(r[5])), strict=True))
        gravado = dict(zip(COLUNAS, (bool(r[6]), bool(r[7]), bool(r[8])), strict=True))
        agora = dict(zip(COLUNAS, (bool(r[10]), bool(r[11]), bool(r[12])), strict=True))
        if antes == agora:
            continue  # nada a voltar
        if agora != gravado or tid in mexidas:
            ficam.append(par)
        else:
            voltam.append((tid, par, antes))
    voltam.sort(key=lambda v: chave_az(v[1]))
    for _tid, par, antes in voltam:
        print(f"  volta: {par} — " + ", ".join(f"{ROTULOS[c]} {_sim(antes[c])}" for c in COLUNAS))
    if not gravar:
        await session.rollback()
        print(f"\nVoltariam: {len(voltam)} linhas.")
        _avisos(sorted(ficam, key=chave_az), excluidas)
        print("Para desfazer: --desfazer --gravar.")
        return len(voltam)
    for tid, _par, antes in voltam:
        await _no_historico(session, tid, ACAO_DESFAZER, antes)
    await session.execute(
        text(f"UPDATE {tabela(COPIA)} SET desfeito_em = now() WHERE desfeito_em IS NULL")
    )
    await session.commit()
    print(
        f"\nDesfeito pela cópia {COPIA}: {len(voltam)} linhas voltaram ao que eram antes da carga."
    )
    _avisos(sorted(ficam, key=chave_az), excluidas)
    return len(voltam)


def _avisos(ficam: list[str], excluidas: int) -> None:
    if ficam:
        print(f"Mexidas depois da carga (ficam como estão): {'; '.join(ficam)}.")
    if excluidas:
        print(f"Excluídas depois da carga (nada a voltar): {excluidas}.")


async def _rodar(a: argparse.Namespace) -> None:
    async with _db.SessionLocal() as session:
        if a.desfazer:
            await desfazer(session, gravar=a.gravar)
        else:
            await rodar(session, gravar=a.gravar)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="M-543: carga inicial de Retornar/Lançar reserva no quadro de transições."
    )
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    p.add_argument("--desfazer", action="store_true", help="volta o que a carga mudou")
    asyncio.run(_rodar(p.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
