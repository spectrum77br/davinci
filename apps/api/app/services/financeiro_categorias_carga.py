"""M-1093 (Financeiro fase 2, 17/12/2026): a carga única das categorias financeiras (simula antes).

Pedido do dono (prévia 188 aprovada):
  1. as 64 categorias do Bling (app/erp_local/bling_categories.py, lidas na tela do Bling em
     23/11/2026) com o MESMO nome e o MESMO pai (o grupo), o código do Bling em `bling_id`;
  2. mais uma nova, "Vendas em marketplace", tipo 'receita', sem grupo;
  3. tipo 'fora_resultado' para 12: Compras e as filhas BRAS, IMPORTADO, USADOS e Y; Consórcio;
     Financiamento; Importação; Investimento; Loteamento; IMOBILIZADO (ATIVO) (dentro de Material) e
     Retirada. As outras 52: 'despesa'.
  Ficam como estão (o dono acerta depois na tela): "Frete" (sem grupo) e "FRETE" (dentro de
  Transporte); "Y" dentro de Compras.

Rodar de novo não repete nada: a categoria com o mesmo `bling_id` fica de fora ("já tinham"). A que
o dono já cadastrou pela tela com o MESMO nome no MESMO grupo também fica como está (aviso; as de
dentro dela entram nela). A simulação só lê; `gravar=True` grava tudo numa transação só, com a
tabela travada contra outra gravação no meio. Sem pessoa no pedido, o gatilho do Histórico não
grava: o relatório que esta função devolve é o registro da carga.

Não mexe em app/erp_local/bling_categories.py (só lê) e não liga a categoria a conta nenhuma
(a conta escolhe a categoria na tela, M-1101/M-1102).

M-1115 (19/12/2026): o grupo e o tipo viraram cadastros (migration 0711). A carga continua dizendo
o grupo pelo nome da categoria de cima e o tipo pela lista fixa ('despesa'…), e grava o grupo do
mesmo nome (criado se faltar) e o tipo da carga do mesmo "Aparece em" (Despesa, Fora do resultado,
Receita; criado se faltar). Na produção ela já rodou antes da 0711 (65 categorias).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local.bling_categories import CATEGORIES
from app.models.financeiro_contas import (
    TIPO_ANTIGO,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
)
from app.services.financeiro_categoria_cadastros import tipo_da_carga
from app.services.pedido_transicoes import chave_az

# Os 12 'fora_resultado', pelo código do Bling (o nome ao lado, conferido no teste).
FORA_DO_RESULTADO: dict[str, str] = {
    "14640946838": "Compras",
    "14694085716": "BRAS",
    "14693438796": "IMPORTADO",
    "14704377754": "USADOS",
    "14693438921": "Y",
    "14642080270": "Consórcio",
    "14708972038": "Financiamento",
    "14640948588": "Importação",
    "14640946900": "Investimento",
    "14640943346": "Loteamento",
    "14709689538": "IMOBILIZADO (ATIVO)",
    "14694091083": "Retirada",
}
NOVA = ("Vendas em marketplace", "receita")
TIPOS_ROTULO = {"despesa": "DESPESA", "fora_resultado": "FORA DO RESULTADO", "receita": "RECEITA"}


def tipo_do_bling(bling_id: str) -> str:
    return "fora_resultado" if bling_id in FORA_DO_RESULTADO else "despesa"


@dataclass
class Relatorio:
    gravado: bool = False
    novas: list[dict[str, Any]] = field(default_factory=list)  # as que serão criadas
    ja_tinham: int = 0  # as do Bling que já estão (pelo código) e a nova, se já estiver
    avisos: list[str] = field(default_factory=list)

    def por_tipo(self) -> dict[str, int]:
        conta = dict.fromkeys(TIPOS_ROTULO, 0)
        for c in self.novas:
            conta[c["tipo"]] += 1
        return conta

    def linhas(self) -> list[str]:
        """O relatório em texto (o script imprime), agrupado como a tela: o tipo, e em cada um as
        categorias sem grupo em A–Z com as de dentro logo abaixo."""
        saida = [
            "GRAVADO" if self.gravado else "SIMULAÇÃO: nada gravado (--gravar para gravar)",
            f"Categorias novas: {len(self.novas)} (já estavam: {self.ja_tinham})",
        ]
        for tipo, rotulo in TIPOS_ROTULO.items():
            do_tipo = [c for c in self.novas if c["tipo"] == tipo]
            if not do_tipo:
                continue
            n = len(do_tipo)
            saida.append(f"{rotulo} · {n} CATEGORIA{'' if n == 1 else 'S'}")
            for c, dentro in _em_arvore(do_tipo):
                grupo = f" (em {c['grupo']})" if c["grupo"] else ""
                codigo = f" [{c['bling_id']}]" if c["bling_id"] else " [nova]"
                saida.append(f"{'      ' if dentro else '   '}- {c['nome']}{grupo}{codigo}")
        saida += [f"AVISO: {a}" for a in self.avisos]
        return saida


def _em_arvore(linhas: list[dict[str, Any]]) -> list[tuple[dict[str, Any], bool]]:
    """As sem grupo (e as de dentro cujo grupo é de outro tipo) em A–Z; logo abaixo de cada grupo,
    as dele em A–Z (com `True`: vão recuadas)."""
    topo = {c["nome"] for c in linhas if not c["grupo"]}
    raiz = sorted((c for c in linhas if c["grupo"] not in topo), key=lambda c: chave_az(c["nome"]))
    saida: list[tuple[dict[str, Any], bool]] = []
    for c in raiz:
        saida.append((c, False))
        if not c["grupo"]:
            dentro = (f for f in linhas if f["grupo"] == c["nome"])
            saida += [(f, True) for f in sorted(dentro, key=lambda f: chave_az(f["nome"]))]
    return saida


async def carga(session: AsyncSession, *, gravar: bool = False) -> Relatorio:
    r = Relatorio()
    if gravar:
        # Ninguém grava na tabela enquanto a carga roda (a tela espera); ler continua.
        tabela = FinanceiroCategoria.__table__
        await session.execute(
            text(f'LOCK TABLE "{tabela.schema}"."{tabela.name}" IN SHARE ROW EXCLUSIVE MODE')
        )

    existentes = (await session.scalars(select(FinanceiroCategoria))).all()
    grupos = {
        g.nome.lower(): g for g in (await session.scalars(select(FinanceiroCategoriaGrupo))).all()
    }
    nome_do_grupo = {g.id: g.nome for g in grupos.values()}
    por_bling = {c.bling_id: c for c in existentes if c.bling_id}
    # (grupo em minúsculas, nome em minúsculas) -> id, das que já estão e das que a carga vai criar.
    por_nome: dict[tuple[str | None, str], UUID] = {
        (nome_do_grupo[c.grupo_id].lower() if c.grupo_id else None, c.nome.lower()): c.id
        for c in existentes
    }
    nomes_por_id: dict[UUID, str] = {c.id: c.nome for c in existentes}
    id_do_bling: dict[str, UUID] = {b: c.id for b, c in por_bling.items()}
    gravar_depois: list[tuple[UUID, str, str | None, str, str | None]] = []

    def incluir(nome: str, tipo: str, pai: UUID | None, bling_id: str | None) -> UUID | None:
        # O grupo é o nome da categoria de cima (a do Bling ou a que a tela já tinha).
        grupo = nomes_por_id[pai] if pai else None
        chave = (grupo.lower() if grupo else None, nome.lower())
        if chave in por_nome:
            achado = por_nome[chave]
            onde = f" dentro de {grupo}" if grupo else " sem grupo"
            r.avisos.append(f'"{nome}"{onde} já existe (cadastrada na tela): não mexida')
            return achado
        novo_id = uuid4()
        por_nome[chave] = novo_id
        nomes_por_id[novo_id] = nome
        r.novas.append({"nome": nome, "grupo": grupo, "tipo": tipo, "bling_id": bling_id})
        gravar_depois.append((novo_id, nome, grupo, tipo, bling_id))
        return novo_id

    # 1. As do Bling: primeiro as sem pai (os grupos), depois as de dentro.
    for com_pai in (False, True):
        for bling_id, (nome, pai_bling) in sorted(
            CATEGORIES.items(), key=lambda x: chave_az(x[1][0])
        ):
            if (pai_bling is not None) != com_pai:
                continue
            if bling_id in por_bling:
                r.ja_tinham += 1
                continue
            pai = id_do_bling.get(pai_bling) if pai_bling else None
            if pai_bling and pai is None:
                r.avisos.append(f'"{nome}": o grupo {pai_bling} não está na lista: não incluída')
                continue
            novo = incluir(nome, tipo_do_bling(bling_id), pai, bling_id)
            if novo is not None:
                id_do_bling[bling_id] = novo

    # 2. A nova: "Vendas em marketplace", receita, sem grupo.
    if (None, NOVA[0].lower()) in por_nome:
        r.ja_tinham += 1  # de uma carga anterior ou da tela: fica como está
    else:
        incluir(*NOVA, None, None)

    if gravar:
        for novo_id, nome, grupo, tipo, bling_id in gravar_depois:
            grupo_id = None
            if grupo is not None:
                g = grupos.get(grupo.lower())
                if g is None:
                    g = grupos[grupo.lower()] = FinanceiroCategoriaGrupo(nome=grupo)
                    session.add(g)
                    await session.flush()
                grupo_id = g.id
            t = await tipo_da_carga(session, tipo, criar=True)
            assert t is not None
            session.add(
                FinanceiroCategoria(
                    id=novo_id,
                    nome=nome,
                    grupo_id=grupo_id,
                    tipo_id=t.id,
                    ativa=True,
                    bling_id=bling_id,
                )
            )
        await session.flush()
        await session.commit()
        r.gravado = True
    else:
        await session.rollback()
    return r


async def contagem(session: AsyncSession) -> dict[str, int]:
    """Quantas há de cada tipo da lista fixa de antes, pelo "Aparece em" do tipo (o teste e a
    conferência depois de gravar)."""
    linhas = await session.execute(
        select(FinanceiroCategoriaTipo.aparece_em, func.count())
        .join(FinanceiroCategoria, FinanceiroCategoria.tipo_id == FinanceiroCategoriaTipo.id)
        .group_by(FinanceiroCategoriaTipo.aparece_em)
    )
    return {TIPO_ANTIGO[a]: int(n) for a, n in linhas.all()}
