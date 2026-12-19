"""M-1067 (Financeiro fase 1, 17/12/2026): a carga única das contas financeiras (simula antes).

A migration 0698 já deu a todas as linhas de hoje o tipo 'banco' e o nome "empresa · banco" em
minúsculas. Esta carga faz o resto do pedido do dono:
  1. os bancos da BMP (liquidada) ficam inativos (ativa = falso);
  2. a linha "MP" da Barbosa vira carteira, plataforma "Mercado Pago", nome "barbosa · mercado pago"
     (achada pelo banco "MP" e pela empresa "barbosa"; se não houver exatamente uma, não mexe e
     avisa);
  3. uma carteira para cada conta de Cadastros › Contas (não arquivada) das plataformas ML /
     mercadolivre, Shopee, Amazon, Temu e TikTok: nome "plataforma · conta" (no ML a plataforma é
     "mercado pago": "mercado pago · atlas"), a empresa do banco ligado à conta
     (store_info.banco_id) e a conta (store_info_id). Conta sem banco: carteira sem empresa (a
     pendência).

Rodar de novo não repete nada: o que já está feito fica de fora (a carteira pela conta de
marketplace). A simulação só lê; `gravar=True` grava tudo numa transação só. A tabela `bancos` fica
fora do gatilho do Histórico; o relatório que esta função devolve é o registro da carga.

M-1118 (19/12/2026, migration 0712): a Categoria e o Banco da conta financeira são cadastros. A
migration já deu a cada linha a categoria do tipo e o banco do cadastro (o texto "MP" virou
"mercado pago"); esta carga:
  • acha a linha MP da Barbosa pelo banco "MP" ou "mercado pago" (só a que não é carteira de conta
    de marketplace);
  • nas carteiras que cria e na linha MP que converte, põe a categoria que funciona como carteira
    (a de nome "carteira" primeiro) e o banco do cadastro da plataforma (mercado pago, shopee,
    amazon, temu, tiktok), com `plataforma` e `banco` iguais ao nome dele. Banco que faltar no
    cadastro, a carga cria (na simulação, só avisa: `bancos_novos`).

Nunca escreve agência nem conta (no relatório e no log).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Banco, Company, StoreInfo
from app.models.banco import ContaFinanceiraBanco, ContaFinanceiraCategoria
from app.services.bancos import _onde_em_uso
from app.services.pedido_transicoes import chave_az

# Código da plataforma em store_info -> (como vai no nome, o banco do cadastro da carteira; M-1118:
# a plataforma gravada é o nome dele).
PLATAFORMAS: dict[str, tuple[str, str]] = {
    "ml": ("mercado pago", "mercado pago"),
    "mercadolivre": ("mercado pago", "mercado pago"),
    "shopee": ("shopee", "shopee"),
    "amazon": ("amazon", "amazon"),
    "temu": ("temu", "temu"),
    "tiktok": ("tiktok", "tiktok"),
}
BMP = "bmp"
MP = "mp"
# M-1118: a migration 0712 trocou o texto "MP" pelo do cadastro.
MERCADO_PAGO = "mercado pago"
CARTEIRA = "carteira"
EMPRESA_MP = "barbosa"
NOME_MP = "barbosa · mercado pago"


@dataclass
class Relatorio:
    gravado: bool = False
    inativar: list[str] = field(default_factory=list)  # nomes dos bancos BMP que ficam inativos
    mp: str | None = None  # o que acontece com a linha MP da Barbosa
    avisos: list[str] = field(default_factory=list)
    carteiras: list[dict[str, Any]] = field(default_factory=list)  # as que serão criadas
    ja_tinham: int = 0  # contas de marketplace que já têm carteira
    # M-1118: os bancos que faltavam no cadastro (a carga cria, na categoria carteira).
    bancos_novos: list[str] = field(default_factory=list)

    @property
    def pendencias(self) -> list[str]:
        return [c["nome"] for c in self.carteiras if c["empresa"] is None]

    def linhas(self) -> list[str]:
        """O relatório em texto (o script imprime)."""
        saida = [
            "GRAVADO" if self.gravado else "SIMULAÇÃO: nada gravado (--gravar para gravar)",
            f"1. BMP inativa: {len(self.inativar)} banco(s)",
            *(f"   - {n}" for n in self.inativar),
            f"2. Linha MP da Barbosa: {self.mp or 'nada a fazer'}",
            f"3. Carteiras novas: {len(self.carteiras)}"
            f" (já tinham carteira: {self.ja_tinham}; sem empresa = pendência:"
            f" {len(self.pendencias)})",
            *(
                f"   - {c['nome']} | {c['plataforma']} | empresa: {c['empresa'] or '— (pendência)'}"
                for c in self.carteiras
            ),
            f"4. Bancos novos no cadastro (categoria carteira): {len(self.bancos_novos)}",
            *(f"   - {n}" for n in self.bancos_novos),
        ]
        saida += [f"AVISO: {a}" for a in self.avisos]
        return saida


class _Cadastro:
    """M-1118: a categoria carteira e os bancos do cadastro que a carga usa. O banco que falta é
    criado (só com `gravar`; na simulação, só anotado)."""

    def __init__(self, session: AsyncSession, r: Relatorio, gravar: bool) -> None:
        self.session, self.r, self.gravar = session, r, gravar
        self.categoria: ContaFinanceiraCategoria | None = None
        self.bancos: dict[str, ContaFinanceiraBanco | None] = {}

    async def carteira(self) -> ContaFinanceiraCategoria | None:
        if self.categoria is None:
            candidatas = (
                await self.session.scalars(
                    select(ContaFinanceiraCategoria).where(
                        ContaFinanceiraCategoria.funciona_como == CARTEIRA
                    )
                )
            ).all()
            ordem = sorted(
                candidatas, key=lambda c: (c.nome != CARTEIRA, not c.ativa, chave_az(c.nome))
            )
            if ordem:
                self.categoria = ordem[0]
            elif self.gravar:
                self.categoria = ContaFinanceiraCategoria(nome=CARTEIRA, funciona_como=CARTEIRA)
                self.session.add(self.categoria)
                await self.session.flush()
            else:
                self.r.avisos.append("categoria carteira não encontrada: a carga cria")
        return self.categoria

    async def banco(self, nome: str) -> ContaFinanceiraBanco | None:
        if nome not in self.bancos:
            achado = await self.session.scalar(
                select(ContaFinanceiraBanco).where(func.lower(ContaFinanceiraBanco.nome) == nome)
            )
            if achado is None:
                self.r.bancos_novos.append(nome)
                categoria = await self.carteira()
                if self.gravar and categoria is not None:
                    achado = ContaFinanceiraBanco(nome=nome, categoria_id=categoria.id)
                    self.session.add(achado)
                    await self.session.flush()
            self.bancos[nome] = achado
        return self.bancos[nome]

    async def carteira_de(self, conta: Banco, plataforma: str) -> None:
        """A conta financeira vira (ou nasce) carteira do banco `plataforma` do cadastro."""
        categoria, banco = await self.carteira(), await self.banco(plataforma)
        conta.tipo = CARTEIRA
        conta.plataforma = conta.banco = plataforma
        if categoria is not None:
            conta.categoria_id = categoria.id
        conta.banco_cadastro_id = banco.id if banco is not None else None


async def carga(session: AsyncSession, *, gravar: bool = False) -> Relatorio:
    r = Relatorio()
    # Trava a tabela contra outra gravação no meio (a tela de bancos espera a carga acabar).
    if gravar:
        await session.execute(select(Banco.id).with_for_update())
    cadastro = _Cadastro(session, r, gravar)

    # 1. BMP inativa.
    bmp = (
        await session.scalars(
            select(Banco).where(
                Banco.tipo == "banco",
                func.lower(func.btrim(Banco.banco)) == BMP,
                Banco.ativa.is_(True),
            )
        )
    ).all()
    for b in sorted(bmp, key=lambda b: chave_az(b.nome)):
        r.inativar.append(b.nome)
        if gravar:
            b.ativa = False

    # 2. A linha MP da Barbosa vira carteira (M-1118: "MP" ou, depois da 0712, "mercado pago"; as
    # carteiras das contas de marketplace, que também levam esse banco, ficam de fora).
    mps = (
        await session.scalars(
            select(Banco)
            .join(Company, Company.id == Banco.company_id)
            .where(
                func.lower(func.btrim(Banco.banco)).in_([MP, MERCADO_PAGO]),
                func.lower(func.btrim(Company.apelido)) == EMPRESA_MP,
                Banco.store_info_id.is_(None),
            )
        )
    ).all()
    if len(mps) > 1:
        r.avisos.append(f"{len(mps)} linhas MP da Barbosa: nenhuma mexida (confira à mão)")
    elif mps and mps[0].tipo != "carteira" and (onde := await _onde_em_uso(session, mps[0].id)):
        # Em uso nas Contas ou no Consórcio: a tela também recusa mudar o tipo (16/12: sem uso).
        r.avisos.append(f"linha MP da Barbosa em uso em {onde}: nada mexido (confira à mão)")
    elif mps and mps[0].tipo != "carteira":
        mp = mps[0]
        r.mp = f'"{mp.nome}" vira carteira Mercado Pago, nome "{NOME_MP}"'
        if gravar:
            await cadastro.carteira_de(mp, MERCADO_PAGO)
            mp.nome = NOME_MP
        else:
            await cadastro.banco(MERCADO_PAGO)
    elif not mps:
        r.avisos.append("linha MP da Barbosa não encontrada: nada mexido")

    # 3. As carteiras das contas de marketplace.
    com_carteira = select(Banco.store_info_id).where(Banco.store_info_id.is_not(None))
    contas = (
        await session.execute(
            select(StoreInfo, Banco.company_id, Company.apelido)
            .outerjoin(Banco, Banco.id == StoreInfo.banco_id)
            .outerjoin(Company, Company.id == Banco.company_id)
            .where(
                func.lower(StoreInfo.platform).in_(list(PLATAFORMAS)),
                StoreInfo.archived_at.is_(None),
            )
        )
    ).all()
    ja = set((await session.scalars(com_carteira)).all())
    for loja, empresa_id, apelido in contas:
        if loja.id in ja:
            r.ja_tinham += 1
            continue
        prefixo, plataforma = PLATAFORMAS[loja.platform.lower()]
        conta = (loja.account_name or "").strip() or "sem nome"
        nome = f"{prefixo} · {conta}".lower()
        r.carteiras.append(
            {"nome": nome, "plataforma": plataforma, "empresa": apelido, "store_info_id": loja.id}
        )
        if gravar:
            nova = Banco(nome=nome, company_id=empresa_id, store_info_id=loja.id, ativa=True)
            await cadastro.carteira_de(nova, plataforma)
            session.add(nova)
        else:
            await cadastro.banco(plataforma)
    r.carteiras.sort(key=lambda c: (chave_az(c["plataforma"]), chave_az(c["nome"])))

    if gravar:
        await session.commit()
        r.gravado = True
    else:
        await session.rollback()
    return r
