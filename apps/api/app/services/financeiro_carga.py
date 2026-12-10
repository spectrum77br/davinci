"""M-726: a carga inicial de Cadastros › Financeiro (Fornecedor e Cliente). SÓ SIMULA por padrão.

O texto do pedido (Prévia 137): "o Fornecedor começa com os nomes que já estão na Contas a pagar
(coluna Serviço), no nome curto. O nome curto é o texto antes de ' - ' ('company hero - endereço
fiscal' vira 'company hero', 'higgsfield - 3 planos' vira 'higgsfield') (...) O Cliente começa com
os nomes da Contas a receber. Os demais campos ficam vazios. Não inventar dados."

Regras daqui:
- nome curto = o texto antes do PRIMEIRO " - " (com os espaços), sem os espaços das pontas; sem
  " - ", o Serviço inteiro;
- o mesmo nome com outra caixa ("Mega" e "mega") é UM fornecedor: fica a grafia que aparece em mais
  linhas (empate: a primeira em ordem alfabética, maiúscula antes);
- Serviço vazio não cria nada (aparece em "vazios");
- nome que já está no cadastro (sem diferença de caixa) não é criado de novo (rodar duas vezes não
  cria nada);
- Contas a receber: o Cliente é o Pagador, inteiro (o nome curto é só do Fornecedor, como o pedido
  diz). Conta sem Pagador não cria Cliente (a Descrição não é nome de ninguém: aparece em "vazios");
- o que a carga cria fica com `origem = 'carga_m726'`. O desfazer só apaga esses, e só os que
  ninguém mexeu: sem uso, nunca editados (`updated_at = created_at`) e com todos os outros campos
  vazios. O que a equipe já preencheu fica.

Quem roda: scripts/financeiro_carga.py (simula por padrão; --gravar grava; --desfazer mostra o que
sairia e --desfazer --gravar apaga), depois do OK do Eduardo. O que grava vai para o Histórico como
"Sistema" (app/historico/sistema.py).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ContaAReceber, Fatura
from app.models.financeiro_contas import FinanceiroAgente
from app.services import financeiro_agentes

ORIGEM_CARGA = "carga_m726"
SEPARADOR = " - "


def nome_curto(texto: str | None) -> tuple[str, str]:
    """(nome curto, o resto): 'company hero - endereço fiscal' → ('company hero', 'endereço
    fiscal'); sem ' - ', (texto, '')."""
    t = (texto or "").strip()
    antes, sep, depois = t.partition(SEPARADOR)
    return antes.strip(), depois.strip() if sep else ""


def _grafia(contagem: Counter[str]) -> str:
    """A grafia que aparece em mais linhas; empate: a primeira em ordem (maiúscula antes)."""
    return sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


@dataclass
class Nome:
    papel: str
    nome: str
    linhas: int
    grafias: list[str]
    origens: list[str]
    ja_existe: bool = False


@dataclass
class PlanoAgentes:
    nomes: list[Nome] = field(default_factory=list)
    vazios: list[str] = field(default_factory=list)

    @property
    def criar(self) -> list[Nome]:
        return [n for n in self.nomes if not n.ja_existe]


def planejar_agentes(
    servicos: list[str | None],
    receber: list[tuple[str | None, str | None]],
    existentes: dict[str, set[str]],
) -> PlanoAgentes:
    """O plano da carga, sem banco: `servicos` = a coluna Serviço de cada fatura; `receber` =
    (pagador, descrição) de cada conta a receber; `existentes` = papel → nomes já cadastrados (em
    minúsculas)."""
    plano = PlanoAgentes()
    # (papel, o texto do nome, como chamar a linha se o nome vier vazio)
    fontes: list[tuple[str, str | None, str]] = [
        ("fornecedor", s, "Serviço em branco") for s in servicos
    ]
    for pagador, descricao in receber:
        fontes.append(("cliente", pagador, f"conta a receber “{descricao}” sem Pagador"))
    grupos: dict[tuple[str, str], tuple[Counter[str], list[str]]] = {}
    for papel, texto, rotulo in fontes:
        # Fornecedor: o nome curto (antes de " - "); Cliente: o Pagador inteiro.
        curto = nome_curto(texto)[0] if papel == "fornecedor" else (texto or "").strip()
        if not curto:
            plano.vazios.append(f"{papel}: {rotulo}")
            continue
        contagem, origens = grupos.setdefault((papel, curto.lower()), (Counter(), []))
        contagem[curto] += 1
        if texto and texto.strip() not in origens:
            origens.append(texto.strip())
    for (papel, chave), (contagem, origens) in sorted(grupos.items()):
        plano.nomes.append(
            Nome(
                papel=papel,
                nome=_grafia(contagem),
                linhas=sum(contagem.values()),
                grafias=sorted(contagem),
                origens=origens,
                ja_existe=chave in existentes.get(papel, set()),
            )
        )
    return plano


async def ler_plano_agentes(session: AsyncSession) -> PlanoAgentes:
    servicos = list((await session.scalars(select(Fatura.servico))).all())
    receber = [
        (p, d)
        for p, d in (
            await session.execute(select(ContaAReceber.pagador, ContaAReceber.descricao))
        ).all()
    ]
    existentes: dict[str, set[str]] = {}
    for papel, nome in (
        await session.execute(select(FinanceiroAgente.papel, FinanceiroAgente.nome))
    ).all():
        existentes.setdefault(papel, set()).add(nome.lower())
    return planejar_agentes(servicos, receber, existentes)


async def gravar_agentes(session: AsyncSession, plano: PlanoAgentes) -> int:
    """Cria os nomes que faltam (só o nome; o resto vazio). Devolve quantos criou de fato."""
    criados = 0
    for n in plano.criar:
        r = await session.execute(
            insert(FinanceiroAgente)
            .values(papel=n.papel, nome=n.nome, origem=ORIGEM_CARGA)
            .on_conflict_do_nothing(
                index_elements=[FinanceiroAgente.papel, func.lower(FinanceiroAgente.nome)]
            )
            .returning(FinanceiroAgente.id)
        )
        if r.scalar_one_or_none() is not None:
            criados += 1
    return criados


def _intocado():
    """A linha da carga que ninguém mexeu: nunca editada e com tudo vazio além do nome."""
    return and_(
        FinanceiroAgente.origem == ORIGEM_CARGA,
        FinanceiroAgente.updated_at == FinanceiroAgente.created_at,
        *(
            getattr(FinanceiroAgente, campo).is_(None)
            for campo in (
                "tipo_pessoa",
                "documento",
                "inscricao_estadual",
                "endereco",
                "email",
                "telefone",
                "contato",
            )
        ),
    )


@dataclass
class PlanoDesfazer:
    sair: list[tuple[str, str]] = field(default_factory=list)  # (papel, nome)
    ficam: list[tuple[str, str, str]] = field(default_factory=list)  # (papel, nome, motivo)
    ids: list[Any] = field(default_factory=list)


async def planejar_desfazer(session: AsyncSession) -> PlanoDesfazer:
    """O que o desfazer apagaria (só lê): da carga, sem uso e intocado. O resto fica, com o
    motivo."""
    plano = PlanoDesfazer()
    intocados = set((await session.scalars(select(FinanceiroAgente.id).where(_intocado()))).all())
    linhas = (
        await session.execute(
            select(FinanceiroAgente.id, FinanceiroAgente.papel, FinanceiroAgente.nome)
            .where(FinanceiroAgente.origem == ORIGEM_CARGA)
            .order_by(FinanceiroAgente.papel, func.lower(FinanceiroAgente.nome))
        )
    ).all()
    for id_, papel, nome in linhas:
        n = await financeiro_agentes.usos(session, id_)
        if n:
            plano.ficam.append((papel, nome, financeiro_agentes.texto_dos_usos(n)))
        elif id_ not in intocados:
            plano.ficam.append((papel, nome, "editado pela equipe"))
        else:
            plano.sair.append((papel, nome))
            plano.ids.append(id_)
    return plano


async def desfazer_agentes(session: AsyncSession, plano: PlanoDesfazer) -> int:
    """Apaga o que o plano listou, conferindo de novo na hora (intocado). Devolve quantos saíram."""
    if not plano.ids:
        return 0
    r = await session.execute(
        delete(FinanceiroAgente)
        .where(FinanceiroAgente.id.in_(plano.ids), _intocado())
        .returning(FinanceiroAgente.id)
    )
    return len(r.scalars().all())
