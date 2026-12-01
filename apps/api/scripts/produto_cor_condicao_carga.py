"""Carga da Cor e da Condição (Avulso / Salvado) do Produtos 2 — EM SECO por padrão (30/11/2026).

A Cor e a marca AVULSO/SALVADO deixam de depender do TÍTULO do produto e passam a morar nos
campos do Produtos 2 (services/produto_condicao): Cor = `produto_regras.cor_id`; Condição =
`produto_regra_condicoes`, pela chave `sku_base` (o código sem a tag de envio: dg019.ra e dg019.sp
dividem). Em produção a Cor já está em 2.245 dos 2.374 produtos ativos e a Condição tem 0 linhas.
Este script propõe (e, com `--commit`, grava) o que falta. Só ACRESCENTA: nunca desmarca uma
condição e nunca troca uma cor que já está no campo.

O CAMPO VENCE (a mesma regra de transição do leitor): produto que JÁ tem alguma condição marcada
— pela pessoa, pela Devolução ou por uma rodada anterior — responde pelo campo, e a carga não
muda essa resposta por conta própria. Se o título ou a devolução dizem uma condição que não está
no campo, ela NÃO é marcada (senão cada nova rodada desfaria o que a pessoa escolheu): a linha
sai em "Dúvidas". M-201 (30/11/2026): UMA condição só por produto — nem o `--so` acrescenta uma
segunda (a pessoa troca no cadastro). É o mesmo tratamento da cor.

Regras (M-201: uma condição por código, a do nome é `produto_condicao.condicao_pelo_nome`):
  (a) todo código que a Devolução CRIOU (`devolutions.estoque_mov_action` LIKE 'product_created%')
      recebe Avulso — ou SÓ Salvado quando a devolução é `condicao_produto = 'Usado'`. Vale também
      para o código que hoje não está ativo (a Devolução de hoje marca na criação, ativo ou não).
      Exceção: código criado com a MESMA chave do produto original (base.<tag de envio>, o modal
      antigo) é o mesmo produto em outra tag — não é marcado e sai em "Dúvidas".
  (b) produto ATIVO cujo título diz SALVADO ou AVARIAD* recebe Salvado (também com AVULSO junto:
      "AVULSO SALVADO" é só Salvado); só AVULSO recebe Avulso (palavra inteira, sem diferenciar
      maiúsculas). Com (a) e (b) dizendo condições diferentes, Salvado ganha.
  (c) produto ativo sem nenhuma condição e sem sinal: NADA é gravado ("Novo" não é gravado em
      massa; quem marca Novo é a pessoa, no cadastro).
  (d) Cor só para produto ATIVO SEM cor no campo: a do título (`produto_condicao.ler_titulo`, só
      cor da lista oficial); kit (código com "+") sem cor no título herda a da peça principal (a
      primeira peça do código: a cor do campo dela ou, sem ela, a do título dela). Nunca troca.
      A cor é da CHAVE (vale para todas as tags do produto) e é decidida por chave, olhando
      TODAS as tags ativas — também as que ficaram fora do `--so`: se os títulos das tags dizem
      cores diferentes, NENHUMA grava e todas saem em "Dúvidas" (a pessoa escolhe a cor no
      cadastro); o kit não herda de peça principal nessa situação.
  (e) `--so <arquivo>` restringe aos códigos listados (um por linha; linha vazia e "#" são
      ignorados). É assim que o dono aprova: a lista dos códigos que ele conferiu.
  (f) no fim saem os totais e as linhas com DÚVIDA: código z sem sinal; AVULSO em código que não
      é z; cor do campo diferente da do título (a do campo fica); condição do campo diferente da
      do título/devolução (a do campo fica, uma só); e o que este script não marcou por segurança
      (mesma chave do original; tags do mesmo produto com cores diferentes).

Idempotente: rodar de novo depois de gravar não grava nada.

SECO POR PADRÃO: sem `--commit` só lê o banco e mostra o que mudaria — nenhum comando de escrita
é mandado. Gravar em produção só com o OK do Eduardo. O Histórico não registra (não há pedido de
pessoa: é uma carga); a marca fica sem `criado_por`.

Uso (dentro do container da API):
    docker compose ... exec -T api python -m scripts.produto_cor_condicao_carga
    docker compose ... exec -T api python -m scripts.produto_cor_condicao_carga \
        --so /data/uploads/aprovados.txt
    docker compose ... exec -T api python -m scripts.produto_cor_condicao_carga \
        --so /data/uploads/aprovados.txt --commit

  --commit        grava (sem ele, nada é gravado).
  --so ARQUIVO    só os códigos do arquivo (um por linha).
"""

# ruff: noqa: T201

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import Devolution, Product
from app.services import produto_condicao as pcond
from app.services.produto_regras import base_valida, sku_base

ROTULO = pcond.NOMES_FIXOS

DUVIDA_Z_SEM_SINAL = "código z sem AVULSO no título e sem devolução"
DUVIDA_AVULSO_NAO_Z = "AVULSO em código que não é z"
DUVIDA_COR_DIFERENTE = "cor do campo diferente da do título"
DUVIDA_MESMA_CHAVE = "a devolução criou outra tag do mesmo produto: não marquei"
DUVIDA_COR_ENTRE_TAGS = "tags do mesmo produto com cores diferentes no título: não gravei"
DUVIDA_COR_DA_PECA = "peça principal do kit com cores diferentes entre as tags: não gravei"
DUVIDA_CONDICAO_DIFERENTE = (
    "condição do campo diferente da do título/devolução: o campo fica (uma só), não marquei"
)
TOTAL_CONDICAO_FORA = "condição do título/devolução fora do campo (não marcada)"


@dataclass
class Linha:
    """O que a carga propõe para um código. `condicoes` = a chave que FALTA marcar (uma só,
    M-201; vazio = nada); `cor` = a cor a gravar (None = nada). `nome` None = o código não é
    produto ativo."""

    sku: str
    base: str
    nome: str | None = None
    condicoes: list[str] = field(default_factory=list)
    origem_condicao: list[str] = field(default_factory=list)
    cor: str | None = None
    origem_cor: str = ""
    duvidas: list[str] = field(default_factory=list)

    @property
    def grava(self) -> bool:
        return bool(self.condicoes or self.cor)


@dataclass
class Plano:
    linhas: list[Linha]
    totais: Counter
    # Códigos do --so que não são produto ativo nem foram criados pela devolução.
    nao_achados: list[str] = field(default_factory=list)
    # Avulso/Salvado que não existem em Cadastros › Produtos (nada pode ser marcado com eles).
    sem_cadastro: list[str] = field(default_factory=list)

    @property
    def duvidas(self) -> list[Linha]:
        return [linha for linha in self.linhas if linha.duvidas]


def _codigo(sku: str | None) -> str:
    return (sku or "").strip().lower()


def ler_lista(caminho: str | Path) -> set[str]:
    """Os códigos do arquivo do `--so`: um por linha, sem olhar maiúsculas; linha vazia e
    comentário ("#") ficam de fora."""
    codigos: set[str] = set()
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        codigo = _codigo(linha.split("#", 1)[0])
        if codigo:
            codigos.add(codigo)
    return codigos


def _cor_proposta(
    sku: str,
    nome: str,
    cores: pcond.CoresDoTitulo,
    leitor: pcond.LeitorProduto,
    ativos: dict[str, tuple[str, str]],
) -> tuple[str | None, str, str | None]:
    """(d) A cor que o TÍTULO de um código ativo sem cor no campo propõe: (cor, de onde veio, a
    peça de quem o kit herdou ou None). Kit sem cor no título herda a da peça principal: a cor do
    campo dela ou, sem ela, a do título dela."""
    proposta = pcond.ler_titulo(nome, cores).cor
    if proposta is not None or "+" not in sku:
        return proposta, "título", None
    peca = sku.split("+")[0].strip()
    proposta = leitor.cor(peca)
    if proposta is None and _codigo(peca) in ativos:
        proposta = pcond.ler_titulo(ativos[_codigo(peca)][1], cores).cor
    return proposta, f"peça principal ({peca})", peca


def _tags_e_cores(por_sku: dict[str, str]) -> str:
    return "; ".join(f"{sku}: {cor}" for sku, cor in sorted(por_sku.items()))


async def planejar(session: AsyncSession, so: Iterable[str] | None = None) -> Plano:
    """Só LEITURA: o que a carga gravaria. Número fixo de consultas (os cadastros, o leitor, os
    produtos ativos e as devoluções que criaram código), não importa quantos produtos."""
    cad = await pcond.carregar_cadastros(session)
    leitor = await pcond.carregar_leitor(session)
    cores = pcond.preparar_cores(cad.nomes_das_cores())
    so_set = None if so is None else {_codigo(c) for c in so if _codigo(c)}

    ativos: dict[str, tuple[str, str]] = {}
    for sku, nome in (
        await session.execute(
            select(Product.sku, Product.name)
            .where(Product.situacao == "A")
            .order_by(Product.sku, Product.id)
        )
    ).all():
        ativos.setdefault(_codigo(sku), (sku.strip(), nome or ""))

    # código criado → [(condição da devolução, sku original, sku da troca)]
    criados: dict[str, list[tuple[str, str, str]]] = {}
    grafia: dict[str, str] = {}
    for mov_sku, condicao, original, troca in (
        await session.execute(
            select(
                Devolution.estoque_mov_sku,
                Devolution.condicao_produto,
                Devolution.sku,
                Devolution.troca_sku,
            )
            .where(
                Devolution.estoque_mov_action.like("product_created%"),
                Devolution.estoque_mov_sku.is_not(None),
            )
            .order_by(Devolution.created_at, Devolution.id)
        )
    ).all():
        codigo = _codigo(mov_sku)
        if not codigo:
            continue
        grafia.setdefault(codigo, mov_sku.strip())
        criados.setdefault(codigo, []).append(
            ((condicao or "").strip(), original or "", troca or "")
        )

    totais: Counter = Counter()
    totais["produtos ativos"] = len(ativos)
    totais["códigos criados pela devolução"] = len(criados)
    totais["códigos criados pela devolução que não são produto ativo"] = sum(
        1 for c in criados if c not in ativos
    )

    candidatos = sorted(set(ativos) | set(criados))
    nao_achados: list[str] = []
    if so_set is not None:
        nao_achados = sorted(so_set - set(candidatos))
        candidatos = [c for c in candidatos if c in so_set]
        totais["códigos na lista (--so)"] = len(so_set)

    # (d) A cor é da CHAVE: decidida por sku_base ANTES de montar as linhas, com TODAS as tags
    # ativas (também as de fora do --so). Tags cujos títulos dizem cores diferentes → nenhuma
    # propõe (gravar a de uma valeria para todas) e todas saem em Dúvidas.
    cor_do_codigo: dict[str, tuple[str, str, str | None]] = {}  # código → (cor, origem, peça)
    cores_da_base: dict[str, dict[str, str]] = {}  # base → {código: cor que o título propõe}
    for codigo, (sku, nome) in ativos.items():
        base = base_valida(sku, cad.tags)
        if base is None or leitor.cor(sku):
            continue
        proposta, origem, peca = _cor_proposta(sku, nome, cores, leitor, ativos)
        if proposta is not None:
            cor_do_codigo[codigo] = (proposta, origem, peca)
            cores_da_base.setdefault(base, {})[sku] = proposta
    divergentes = {b: por for b, por in cores_da_base.items() if len(set(por.values())) > 1}

    linhas: list[Linha] = []
    cor_proposta_da_base: set[str] = set()  # chaves que já têm uma linha propondo a cor
    for codigo in candidatos:
        sku, nome = ativos[codigo] if codigo in ativos else (grafia[codigo], None)
        base = base_valida(sku, cad.tags)
        if base is None:
            totais["código que não serve de chave (pulado)"] += 1
            continue
        linha = Linha(sku=sku, base=base, nome=nome)
        eh_z = codigo.startswith("z")
        chaves: dict[str, str] = {}  # chave → de onde veio (a primeira origem fica)
        # AVULSO na devolução ou no título (mesmo quando a condição é Salvado): o aviso do não-z.
        sinal_avulso = nome is not None and pcond.nome_tem_avulso(nome)

        # (a) a devolução criou o código
        devolucoes = criados.get(codigo, [])
        if devolucoes:
            originais = {
                sku_base(o, cad.tags) for _, orig, troca in devolucoes for o in (orig, troca) if o
            }
            if base in originais:
                linha.duvidas.append(DUVIDA_MESMA_CHAVE)
            elif any(cond == "Usado" for cond, _, _ in devolucoes):
                sinal_avulso = True
                chaves.setdefault(pcond.CHAVE_SALVADO, "devolução: condição Usado")
            else:
                sinal_avulso = True
                chaves.setdefault(pcond.CHAVE_AVULSO, "devolução criou o código")
        # (b) o título do produto ativo (M-201: "AVULSO SALVADO" é só Salvado)
        pelo_nome = pcond.condicao_pelo_nome(nome) if nome is not None else None
        if pelo_nome == pcond.CHAVE_SALVADO:
            chaves.setdefault(pcond.CHAVE_SALVADO, "título diz SALVADO")
        elif pelo_nome == pcond.CHAVE_AVULSO:
            chaves.setdefault(pcond.CHAVE_AVULSO, "título diz AVULSO")
        # Uma só (M-201): a devolução e o título dizendo condições diferentes → Salvado ganha.
        if pcond.CHAVE_SALVADO in chaves:
            chaves = {pcond.CHAVE_SALVADO: chaves[pcond.CHAVE_SALVADO]}

        ja = leitor.condicoes(sku)
        faltam: list[str] = []
        for chave in pcond.CHAVES:
            if chave not in chaves:
                continue
            if chave in ja:
                totais[f"condição {ROTULO[chave]} já marcada"] += 1
            else:
                faltam.append(chave)
        # O CAMPO VENCE: produto que já tem ALGUMA condição marcada responde pelo campo. A do
        # título/devolução não entra por conta da carga (mudaria a resposta do campo e desfaria, a
        # cada rodada, o que a pessoa escolheu) — nem com o --so: uma condição só (M-201).
        if faltam and leitor.marcado(sku):
            campo = " + ".join(ROTULO[c] for c in pcond.CHAVES if c in ja) or "outra condição"
            a_mais = ", ".join(f"{ROTULO[c]} [{chaves[c]}]" for c in faltam)
            linha.duvidas.append(
                f"{DUVIDA_CONDICAO_DIFERENTE} (campo: {campo}; faltaria: {a_mais})"
            )
            totais[TOTAL_CONDICAO_FORA] += len(faltam)
            faltam = []
        for chave in faltam:
            linha.condicoes.append(chave)
            linha.origem_condicao.append(chaves[chave])
            totais[f"condição {ROTULO[chave]} a marcar"] += 1
        # (c) sem sinal: nada (e o z sem sinal é dúvida)
        if nome is not None and not chaves and not leitor.marcado(sku):
            totais["produtos ativos sem condição e sem sinal (nada gravado)"] += 1
            if eh_z:
                linha.duvidas.append(DUVIDA_Z_SEM_SINAL)
        if sinal_avulso and not eh_z:
            linha.duvidas.append(DUVIDA_AVULSO_NAO_Z)

        # (d) a cor: só produto ativo sem cor no campo (decidida por chave, lá em cima)
        if nome is not None:
            no_campo = leitor.cor(sku)
            if no_campo:
                lido = pcond.ler_titulo(nome, cores)
                if lido.cor and lido.cor != no_campo:
                    linha.duvidas.append(
                        f"{DUVIDA_COR_DIFERENTE} (campo: {no_campo}; título: {lido.cor_texto})"
                    )
            elif codigo not in cor_do_codigo:
                totais["produtos ativos sem cor no campo e sem cor no título"] += 1
            else:
                proposta, origem, peca = cor_do_codigo[codigo]
                base_da_peca = sku_base(peca, cad.tags) if peca else None
                if base in divergentes:
                    linha.duvidas.append(
                        f"{DUVIDA_COR_ENTRE_TAGS} ({_tags_e_cores(divergentes[base])})"
                    )
                    totais[
                        "tags do mesmo produto com cores diferentes no título (nada gravado)"
                    ] += 1
                elif base_da_peca in divergentes:
                    linha.duvidas.append(
                        f"{DUVIDA_COR_DA_PECA} ({_tags_e_cores(divergentes[base_da_peca])})"
                    )
                    totais[
                        "tags do mesmo produto com cores diferentes no título (nada gravado)"
                    ] += 1
                elif base in cor_proposta_da_base:
                    totais["cor igual à de outra tag do mesmo produto (uma gravação só)"] += 1
                else:
                    cor_proposta_da_base.add(base)
                    linha.cor, linha.origem_cor = proposta, origem
                    totais["cor a gravar"] += 1
                    totais[
                        "cor a gravar: do título"
                        if origem == "título"
                        else "cor a gravar: da peça principal do kit"
                    ] += 1
        if linha.grava or linha.duvidas:
            linhas.append(linha)

    totais["linhas com dúvida"] = sum(1 for linha in linhas if linha.duvidas)
    sem_cadastro = [
        ROTULO[c]
        for c in (pcond.CHAVE_AVULSO, pcond.CHAVE_SALVADO)
        if c not in cad.condicao_ids and any(c in linha.condicoes for linha in linhas)
    ]
    return Plano(linhas, totais, nao_achados, sem_cadastro)


async def aplicar(session: AsyncSession, plano: Plano) -> Counter:
    """Grava o plano com a escrita de sempre (services/produto_condicao: só acrescenta, uma
    condição só, não troca cor). NÃO faz commit. Devolve o que entrou de verdade agora."""
    cad = await pcond.carregar_cadastros(session)
    feito: Counter = Counter()
    for linha in plano.linhas:
        if linha.condicoes:
            marcacao = await pcond.marcar_condicao(
                session, linha.sku, linha.condicoes[0], None, cadastros=cad
            )
            for chave in marcacao.marcadas:
                feito[f"condição {ROTULO[chave]} marcada"] += 1
            feito["produtos com condição marcada agora"] += bool(marcacao.marcadas)
            # M-201: alguém marcou outra entre o plano e a gravação: a que está fica (uma só).
            if marcacao.motivo == pcond.MOTIVO_JA_TEM_OUTRA:
                feito["não marcada: o código já tem outra condição"] += 1
        if linha.cor:
            cor = await pcond.gravar_cor_se_vazia(
                session, linha.sku, linha.cor, None, cadastros=cad
            )
            feito["cor gravada"] += cor.gravou
    return feito


def _texto_da_linha(linha: Linha) -> str:
    partes = []
    if linha.condicoes:
        marcas = " ".join(f"+{ROTULO[c]}" for c in linha.condicoes)
        partes.append(f"Condição {marcas} ({'; '.join(dict.fromkeys(linha.origem_condicao))})")
    if linha.cor:
        partes.append(f"Cor +{linha.cor} ({linha.origem_cor})")
    titulo = f" — {linha.nome}" if linha.nome else " — (não é produto ativo)"
    return f"  {linha.sku}: {' | '.join(partes)}{titulo}"


def imprimir(plano: Plano, *, commit: bool, saida: Callable[[str], None] = print) -> None:
    saida(
        "CARGA (--commit): gravando Cor e Condição do Produtos 2"
        if commit
        else "CARGA EM SECO: só mostra — NADA é gravado (para gravar, --commit)"
    )
    propostas = [linha for linha in plano.linhas if linha.grava]
    saida(f"\nPropostas ({len(propostas)}):")
    for linha in propostas:
        saida(_texto_da_linha(linha))
    saida("\nTotais:")
    for nome, n in plano.totais.items():
        saida(f"  {nome}: {n}")
    duvidas = plano.duvidas
    saida(f"\nDúvidas ({len(duvidas)}):")
    for linha in duvidas:
        titulo = linha.nome if linha.nome is not None else "(não é produto ativo)"
        saida(f"  {linha.sku}: {'; '.join(linha.duvidas)} — {titulo}")
    if plano.totais[TOTAL_CONDICAO_FORA]:
        saida(
            "\nCondição do campo diferente da do título/devolução: o produto já tem condição"
            " marcada e o campo fica (uma condição só por produto). Para trocar, mude no cadastro"
            " do produto."
        )
    if plano.nao_achados:
        saida(
            f"\nNa lista (--so) e não achados ({len(plano.nao_achados)}): "
            + ", ".join(plano.nao_achados)
        )
    if plano.sem_cadastro:
        saida(
            "\nATENÇÃO: não existe em Cadastros › Produtos a condição "
            + " / ".join(plano.sem_cadastro)
            + ": nada pode ser marcado com ela."
        )


async def rodar(
    session: AsyncSession,
    *,
    commit: bool,
    so: Iterable[str] | None = None,
    saida: Callable[[str], None] = print,
) -> tuple[Plano, Counter]:
    """Planeja, mostra e — só com `commit` — grava e faz o commit (um só, no fim: ou entra tudo
    ou nada). Devolve (o plano, o que foi gravado de verdade)."""
    plano = await planejar(session, so)
    imprimir(plano, commit=commit, saida=saida)
    feito: Counter = Counter()
    if commit:
        feito = await aplicar(session, plano)
        await session.commit()
        saida("\nGravado:")
        for nome in (
            "produtos com condição marcada agora",
            f"condição {ROTULO[pcond.CHAVE_AVULSO]} marcada",
            f"condição {ROTULO[pcond.CHAVE_SALVADO]} marcada",
            "cor gravada",
        ):
            saida(f"  {nome}: {feito[nome]}")
    else:
        saida("\nEM SECO — nada foi gravado. Passe --commit para gravar.")
    return plano, feito


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="produto_cor_condicao_carga",
        description="Carga da Cor e da Condição (Avulso/Salvado) do Produtos 2 (seco por padrão).",
    )
    p.add_argument("--commit", action="store_true", help="grava (sem ele, nada é gravado)")
    p.add_argument("--so", metavar="ARQUIVO", help="só os códigos do arquivo (um por linha)")
    return p.parse_args(argv)


async def _rodar(args: argparse.Namespace) -> int:
    so = None
    if args.so:
        try:
            so = ler_lista(args.so)
        except OSError as e:
            print(f"Não consegui ler a lista do --so, nada gravado: {e}", file=sys.stderr)
            return 1
        if not so:
            print("A lista do --so está vazia: nada a fazer.", file=sys.stderr)
            return 1
    # Sessão sem commit automático: no seco nada é gravado nem por engano.
    async with _db.SessionLocal() as session:
        await rodar(session, commit=args.commit, so=so)
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
