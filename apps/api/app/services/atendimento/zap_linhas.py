"""Os 36 telefones do Zap (M-855 S itens 9–12; Prévia 152).

Cadastros › Atendimento › Zap = SEMPRE os telefones de Cadastros › Contas › Celular (cadastros tipo
fone), ligados pelo número (só dígitos, sem o 55). Telefone novo no Celular ganha a linha sozinho
(`sincronizar`, chamado pelo GET da tela); telefone que sai do Celular NÃO some (a linha fica).

- Nome = a "Conta": minúsculo, único sem caixa (repetido → "já usado no final XXXX"), vazio repete.
  Só uma das opções: número que é `sac_fone` de marca = só o nome da marca; os demais = as contas
  que usam o número no Celular (as mesmas da grade do Celular, `routers/cadastros._celulas`). No
  número ligado à Meta o nome vai também para o `nome_na_barra` (o campo "Conta" de antes). O
  `verified_name` da Meta nunca muda.
- Símbolo = imagem própria do número (PNG/JPG/SVG até 200 KB, como o Plataforma); sem ela, o desenho
  do WhatsApp. Número de marca: o símbolo é o LOGO da marca (o upload aqui é recusado).

Nada aqui fala com a Meta.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps.team_scope import TeamScope, conta_no_escopo
from app.models import AtendimentoZapNumero, Cadastro, CadastroTipo, Marca, StoreInfo
from app.models.atendimento_zap_linha import AtendimentoZapLinha
from app.services import imagens_publicas, marca_listas


class Recusa(Exception):  # noqa: N818 — o nome da casa (zap_cadastro.Recusa)
    def __init__(self, code: str, mensagem: str, status: int = 409) -> None:
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem
        self.status = status


TEL_MAX = 20  # o tamanho da coluna (telefone que passa disso fica de fora, sem derrubar a tela)


def digitos(telefone: str | None) -> str:
    """Só os dígitos, sem o 55 do Brasil ("+55 11 95109-0424" → "11951090424")."""
    d = "".join(ch for ch in (telefone or "") if ch.isdigit())
    if len(d) >= 12 and d.startswith("55"):
        d = d[2:]
    return d


def final(telefone: str) -> str:
    return telefone[-4:]


def exibicao(telefone: str) -> str:
    d = digitos(telefone)
    if len(d) == 11:
        return f"+55 {d[:2]} {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"+55 {d[:2]} {d[2:6]}-{d[6:]}"
    return d


def nome_limpo(nome: str | None) -> str | None:
    n = " ".join((nome or "").split()).lower()
    return n[:120] or None


async def sincronizar(session: AsyncSession) -> None:
    """Garante uma linha por telefone do Celular e por número da Meta (sem apagar nada). O id da
    linha de um número da Meta é o id dele (quando ainda livre)."""
    numeros = (
        await session.execute(
            select(AtendimentoZapNumero.id, AtendimentoZapNumero.display_phone_number)
        )
    ).all()
    fones = (
        (await session.execute(select(Cadastro.codigo).where(Cadastro.tipo == CadastroTipo.FONE)))
        .scalars()
        .all()
    )
    existentes = {
        t: i
        for i, t in (
            await session.execute(select(AtendimentoZapLinha.id, AtendimentoZapLinha.telefone))
        ).all()
    }
    ids_usados = set(existentes.values())
    novos: dict[str, UUID] = {}
    for nid, disp in numeros:
        t = digitos(disp)
        if (
            t
            and len(t) <= TEL_MAX
            and t not in existentes
            and t not in novos
            and nid not in ids_usados
        ):
            novos[t] = nid
    for cod in fones:
        t = digitos(cod)
        if t and len(t) <= TEL_MAX and t not in existentes and t not in novos:
            novos[t] = uuid4()
    for t, i in novos.items():
        await session.execute(
            insert(AtendimentoZapLinha).values(id=i, telefone=t).on_conflict_do_nothing()
        )
    if novos:
        await session.flush()


@dataclass
class Contexto:
    """O que a tela e o resumo precisam saber de todas as linhas de uma vez (poucas consultas)."""

    linhas: list[AtendimentoZapLinha]
    numero_por_tel: dict[str, AtendimentoZapNumero] = field(default_factory=dict)
    marca_por_tel: dict[str, Marca] = field(default_factory=dict)
    contas_por_tel: dict[str, set[str]] = field(default_factory=dict)
    no_celular: set[str] = field(default_factory=set)


async def contexto(session: AsyncSession, *, com_opcoes: bool = True) -> Contexto:
    linhas = list(
        (
            await session.execute(
                select(AtendimentoZapLinha).order_by(AtendimentoZapLinha.telefone)
            )
        ).scalars()
    )
    ctx = Contexto(linhas=linhas)
    for n in (await session.execute(select(AtendimentoZapNumero))).scalars():
        t = digitos(n.display_phone_number)
        if t:
            ctx.numero_por_tel.setdefault(t, n)
    for m in (await session.execute(select(Marca).where(Marca.sac_fone.is_not(None)))).scalars():
        t = digitos(m.sac_fone)
        if t:
            ctx.marca_por_tel.setdefault(t, m)
    cadastros = list(
        (
            await session.execute(select(Cadastro).where(Cadastro.tipo == CadastroTipo.FONE))
        ).scalars()
    )
    ctx.no_celular = {digitos(c.codigo) for c in cadastros}
    if com_opcoes and cadastros:
        # As MESMAS contas da grade do Celular (vínculos + contas com o número no Cadastros).
        from app.routers.cadastros import _celulas

        celulas = await _celulas(session, cadastros)
        for c in cadastros:
            nomes = ctx.contas_por_tel.setdefault(digitos(c.codigo), set())
            for cells in celulas.get(c.id, {}).values():
                for cell in cells:
                    n = nome_limpo(cell.company_apelido)
                    if n:
                        nomes.add(n)
    return ctx


async def canais_das_contas(session: AsyncSession, scope: TeamScope) -> set[UUID]:
    """Os canais do Zap ("zap:<phone_number_id>") cujos números são das contas do `scope` (M-962).

    O número é das contas ligadas a ele em Cadastros › Contas › Celular, pelo TELEFONE e nunca pelo
    nome do canal (o nome é o da Meta ou o que alguém escreveu na barra). De contas de duas equipes,
    é das duas. Número de marca (`marcas.sac_fone` ou `marca_id`), sem conta no Celular ou só com
    conta sem equipe ou arquivada: não entra, fica só para o administrador.
    """
    canais: dict[str, set[UUID]] = {}
    for canal_id, telefone, marca_id in (
        await session.execute(
            select(
                AtendimentoZapNumero.canal_id,
                AtendimentoZapNumero.display_phone_number,
                AtendimentoZapNumero.marca_id,
            ).where(AtendimentoZapNumero.canal_id.is_not(None))
        )
    ).all():
        if marca_id is None and (tel := digitos(telefone)):
            canais.setdefault(tel, set()).add(canal_id)
    for sac in (
        await session.execute(select(Marca.sac_fone).where(Marca.sac_fone.is_not(None)))
    ).scalars():
        canais.pop(digitos(sac), None)
    if not canais or not scope.platform_accounts:
        return set()
    cadastros = [
        c
        for c in (
            await session.execute(select(Cadastro).where(Cadastro.tipo == CadastroTipo.FONE))
        ).scalars()
        if digitos(c.codigo) in canais
    ]
    if not cadastros:
        return set()
    # As MESMAS contas da grade do Celular, cada uma pela plataforma + nome.
    from app.routers.cadastros import _celulas

    celulas = await _celulas(session, cadastros, so_estes=True)
    # A grade mostra uma conta por plataforma; com o mesmo número em duas contas da mesma
    # plataforma (a Shopee minas e a Shopee atv), a outra vale pelo telefone da ficha dela.
    das_fichas = {
        digitos(fone)
        for fone in (
            await session.execute(
                select(StoreInfo.phone).where(
                    StoreInfo.id.in_(scope.store_info_ids),
                    StoreInfo.phone.is_not(None),
                    StoreInfo.archived_at.is_(None),
                )
            )
        ).scalars()
    }
    saida: set[UUID] = set()
    for c in cadastros:
        tel = digitos(c.codigo)
        if tel in das_fichas or any(
            conta_no_escopo(scope, plataforma, celula.company_apelido)
            for plataforma, linha in celulas.get(c.id, {}).items()
            for celula in linha
        ):
            saida |= canais[tel]
    return saida


def opcoes_da_linha(ctx: Contexto, linha: AtendimentoZapLinha) -> list[str]:
    marca = ctx.marca_por_tel.get(linha.telefone)
    if marca is not None:
        n = nome_limpo(marca.nome)
        return [n] if n else []
    return sorted(ctx.contas_por_tel.get(linha.telefone, set()))


def usados(ctx: Contexto) -> dict[str, str]:
    """{nome: final do número que já usa}."""
    return {ln.nome.lower(): final(ln.telefone) for ln in ctx.linhas if ln.nome}


def marca_out(m: Marca | None) -> dict[str, Any] | None:
    if m is None:
        return None
    logo_url, logo_fundo = marca_listas.logo_da_tela(m)
    return {
        "id": m.id,
        "nome": m.nome,
        "logo_url": logo_url,
        "logo_fundo": logo_fundo,
        "has_logo": bool(m.logo_mime),
    }


def linha_out(ctx: Contexto, linha: AtendimentoZapLinha) -> dict[str, Any]:
    ocupados = usados(ctx)
    numero = ctx.numero_por_tel.get(linha.telefone)
    opcoes = [
        {
            "nome": o,
            "usado_no_final": ocupados[o]
            if o in ocupados and ocupados[o] != final(linha.telefone)
            else None,
        }
        for o in opcoes_da_linha(ctx, linha)
    ]
    return {
        "id": linha.id,
        "telefone": linha.telefone,
        "display_phone_number": numero.display_phone_number if numero else exibicao(linha.telefone),
        "final": final(linha.telefone),
        "nome": linha.nome,
        "opcoes_nome": opcoes,
        "simbolo": imagens_publicas.caminho_simbolo_zap(linha),
        "marca": marca_out(ctx.marca_por_tel.get(linha.telefone)),
        "tem_meta": numero is not None,
        "numero_ref": numero.id if numero else None,
        "no_celular": linha.telefone in ctx.no_celular,
        "foto": _foto(linha, numero, ctx.marca_por_tel.get(linha.telefone)),
    }


def _foto(linha, numero, marca) -> dict[str, Any]:
    """M-861: o estado da coluna "Foto no WhatsApp" (a imagem: o logo da marca ou o símbolo)."""
    from app.services.atendimento import zap_foto

    tem = bool(marca.logo_mime) if marca is not None else bool(linha.simbolo_mime)
    # O logo da marca não tem data própria: a troca no meio do envio é coberta pelo reenvio.
    em = None if marca is not None else linha.simbolo_em
    return zap_foto.estado(
        linha, tem_meta=numero is not None, tem_imagem=tem, imagem_em=em
    )


async def obter(
    session: AsyncSession, linha_id: str, *, travar: bool = False
) -> AtendimentoZapLinha:
    try:
        uid = UUID(str(linha_id))
    except (ValueError, TypeError):
        raise Recusa("zap_linha_nao_encontrada", "Número não encontrado.", status=404) from None
    stmt = select(AtendimentoZapLinha).where(AtendimentoZapLinha.id == uid)
    if travar:
        stmt = stmt.with_for_update()
    linha = (await session.execute(stmt)).scalar_one_or_none()
    if linha is None:
        raise Recusa("zap_linha_nao_encontrada", "Número não encontrado.", status=404)
    return linha


async def gravar_nome(session: AsyncSession, linha: AtendimentoZapLinha, nome: str | None) -> None:
    """Grava a Conta (ou tira, com None/""): só uma das opções, e nunca a de outro número."""
    novo = nome_limpo(nome)
    if novo is not None:
        ctx = await contexto(session)
        if novo not in opcoes_da_linha(ctx, linha):
            raise Recusa(
                "nome_fora_das_opcoes",
                "Escolha um dos nomes das contas deste número em Cadastros › Contas › Celular.",
                status=422,
            )
        outro = (
            await session.execute(
                select(AtendimentoZapLinha.telefone).where(
                    func.lower(AtendimentoZapLinha.nome) == novo,
                    AtendimentoZapLinha.id != linha.id,
                )
            )
        ).scalar_one_or_none()
        if outro is not None:
            raise Recusa("nome_ja_usado", f"já usado no final {final(outro)}")
    linha.nome = novo
    numero = (await session.execute(select(AtendimentoZapNumero))).scalars().all()
    for n in numero:
        if digitos(n.display_phone_number) == linha.telefone:
            n.nome_na_barra = novo
            if n.canal_id is not None:
                # O nome da barra na hora (o mesmo do "Salvar" do número em Apps da Meta).
                from app.services.atendimento import zap_cadastro

                await zap_cadastro._canal_do_numero(session, n)  # noqa: SLF001
    await session.flush()


async def numero_de_marca(session: AsyncSession, linha: AtendimentoZapLinha) -> Marca | None:
    for m in (await session.execute(select(Marca).where(Marca.sac_fone.is_not(None)))).scalars():
        if digitos(m.sac_fone) == linha.telefone:
            return m
    return None
