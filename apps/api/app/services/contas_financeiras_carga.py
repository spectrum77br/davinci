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

Nunca escreve agência nem conta (no relatório e no log).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Banco, Company, StoreInfo
from app.services.bancos import _onde_em_uso
from app.services.pedido_transicoes import chave_az

# Código da plataforma em store_info -> (como vai no nome, a plataforma da carteira).
PLATAFORMAS: dict[str, tuple[str, str]] = {
    "ml": ("mercado pago", "Mercado Pago"),
    "mercadolivre": ("mercado pago", "Mercado Pago"),
    "shopee": ("shopee", "Shopee"),
    "amazon": ("amazon", "Amazon"),
    "temu": ("temu", "Temu"),
    "tiktok": ("tiktok", "TikTok"),
}
BMP = "bmp"
MP = "mp"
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
        ]
        saida += [f"AVISO: {a}" for a in self.avisos]
        return saida


async def carga(session: AsyncSession, *, gravar: bool = False) -> Relatorio:
    r = Relatorio()
    # Trava a tabela contra outra gravação no meio (a tela de bancos espera a carga acabar).
    if gravar:
        await session.execute(select(Banco.id).with_for_update())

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

    # 2. A linha MP da Barbosa vira carteira.
    mps = (
        await session.scalars(
            select(Banco)
            .join(Company, Company.id == Banco.company_id)
            .where(
                func.lower(func.btrim(Banco.banco)) == MP,
                func.lower(func.btrim(Company.apelido)) == EMPRESA_MP,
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
            mp.tipo = "carteira"
            mp.plataforma = "Mercado Pago"
            mp.nome = NOME_MP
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
            session.add(
                Banco(
                    tipo="carteira",
                    nome=nome,
                    plataforma=plataforma,
                    company_id=empresa_id,
                    store_info_id=loja.id,
                    ativa=True,
                )
            )
    r.carteiras.sort(key=lambda c: (chave_az(c["plataforma"]), chave_az(c["nome"])))

    if gravar:
        await session.commit()
        r.gravado = True
    else:
        await session.rollback()
    return r
