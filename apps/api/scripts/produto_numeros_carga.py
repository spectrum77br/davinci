"""M-518/M-525 (06/12/2026) — o que as duas cargas iniciais do Produtos 2 leem e mostram.

As cargas (scripts/produto_compras_carga_m518.py e scripts/produto_vendas_carga_m525.py) trabalham
por NÚMERO: o código sem a tag de envio, peça a peça (services/produto_regras.sku_base — b113.20.ci
e b113.20.sp são o b113.20; o kit tem o seu: b113.16.20.24, dg019+a020). É a chave de
`produto_regras`, a mesma do PUT do cadastro.

DE ONDE: com `--erp ARQUIVO` (ou `--erp -`, pela entrada), a lista do PRODUTOS 2, que mora no
ERP desde 03/12/2026 (app/erp_local/produtos_numeros_m518.py: código, tipo, situação, categoria e
nome). É o jeito certo: em 06/12/2026 o cadastro `products` do DaVinci tinha 45 números Simples do
Produtos 2 a menos (b026.20, dg073…) e 37 que o Produtos 2 não tem (s001, sucata…). Sem `--erp`, o
cadastro `products` do DaVinci (a reserva, com essa diferença). Nos dois, sem o código EXCLUÍDO e
sem serviço; o número só com códigos excluídos fica fora (é contado à parte).
* KIT = número com "+" OU com algum código Composto (no ERP o tipo kit; no DaVinci o formato E) — a
  mesma regra da rota (services/produto_compras_vendas.kits). Simples = o resto.
* ATIVO = situação ativa (no DaVinci, A ou vazia); número ativo = algum código ativo.
* CENTRO (só para a contagem): o escolhido no produto; senão o departamento da linha da Tabela de
  Preços do 1º código (ativo antes, A–Z; a linha como abaixo); senão o da categoria do produto;
  senão "sem centro".
* LINHAS da Tabela de Preços do número (Garantia e Categoria de venda da M-525): "a linha em que
  ele está hoje". Para cada código, os cortes de services/pricing/sku_match.sku_prefixes
  (b001.12.ci → b001.12.ci, b001.12, b001), do mais longo ao mais curto; vale o PRIMEIRO corte que
  alguma linha ATIVA lista (o mais específico vence, como o ERP acha a linha do Produtos 2 em
  erp_local/price_table._line_code e como a M-331 casa o anúncio). Com todos os cortes, a mala
  b001.12 (frasqueira) cairia também na linha que lista a família b001 (mala despacho): em
  06/12/2026 eram 648 números com duas categorias. O número junta as linhas dos seus códigos; o
  código listado em duas linhas traz as duas (aí os valores são comparados).
* DESCRIÇÃO: o nome do código (sem diferença de maiúsculas e de espaços). Número com mais de uma
  Descrição: a carga PARA e lista (o pedido do dono), nada é gravado.

Só usa o que já está no ar antes da migration 0580 (SQL direto e `to_jsonb` de produto_regras): a
SIMULAÇÃO roda na produção com a imagem de hoje, sem gravar nada.
"""

# ruff: noqa: S608, T201 — o schema e as tabelas são nomes fixos das settings, não dado da pessoa

from __future__ import annotations

import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.models import CentroCusto
from app.services.pricing.sku_match import sku_prefixes, variants_of
from app.services.produto_regras import (
    base_valida,
    centro_por_categoria,
    centros_gravados_nas_categorias,
)
from app.services.sku_tag_envio import tags_de_envio

SEM_CENTRO = "sem centro"
SIMPLES = "Simples"
COMPOSTO = "Composto"
SIMPLES_COM_MAIS = 'Simples com "+" (conta como kit)'
# As colunas de produto_regras que não são do produto (a linha "vazia" só tem estas e os padrões).
_META = {"sku_base", "sku", "atualizado_por", "atualizado_em"}
_PADROES = {"compras": False, "vendas": True}
# O número que guarda tamanho (.16/.20/.24), voltagem (.110/.220), volume (.6l) ou .kit10.
_GUARDA = {
    "tamanho": re.compile(r"\.(1[0-9]|2[0-9]|3[0-2])(\.|\+|$)"),
    "voltagem": re.compile(r"\.(110|127|220|bivolt)(\.|\+|$)"),
    "volume": re.compile(r"\.[0-9]+(,[0-9]+)?l(\.|\+|$)"),
    "kit": re.compile(r"\.kit[0-9]+(\.|\+|$)"),
}


def schema() -> str:
    return get_settings().database_schema


def tabela(nome: str) -> str:
    return f'"{schema()}".{nome}'


def _nome(t: str | None) -> str:
    return " ".join(str(t or "").split())


@dataclass
class Codigo:
    sku: str
    nome: str
    formato: str  # "S", "E" ou ""
    situacao: str  # "A", "I" ou ""
    categoria: str

    @property
    def ativo(self) -> bool:
        return self.situacao in ("", "A")


@dataclass
class Numero:
    base: str
    codigos: list[Codigo] = field(default_factory=list)
    regra: dict | None = None
    centro: str = SEM_CENTRO
    linhas: list[dict] = field(default_factory=list)

    @property
    def kit(self) -> bool:
        return "+" in self.base or any(c.formato == "E" for c in self.codigos)

    @property
    def formato(self) -> str:
        if any(c.formato == "E" for c in self.codigos):
            return COMPOSTO
        return SIMPLES_COM_MAIS if "+" in self.base else SIMPLES

    @property
    def ativo(self) -> bool:
        return any(c.ativo for c in self.codigos)

    @property
    def nomes(self) -> list[str]:
        vistos: dict[str, str] = {}
        for c in sorted(self.codigos, key=lambda c: c.sku):
            vistos.setdefault(_nome(c.nome).lower(), _nome(c.nome))
        return list(vistos.values())

    def valor(self, campo: str):
        """O valor guardado em produto_regras (sem linha ou sem a coluna = o padrão)."""
        if self.regra is None or self.regra.get(campo) is None:
            return _PADROES.get(campo)
        return self.regra[campo]


@dataclass
class Leitura:
    numeros: dict[str, Numero]
    so_excluidos: int
    invalidos: list[str]
    fonte: str = "DaVinci"

    @property
    def repetidos(self) -> list[Numero]:
        """Número com mais de uma Descrição (a carga para)."""
        return [n for n in self.numeros.values() if len(n.nomes) > 1]


def ler_erp(caminho: str) -> list[tuple[str, str, str, str, str]]:
    """A lista do Produtos 2 (app/erp_local/produtos_numeros_m518.py); "-" = a entrada."""
    arquivo = sys.stdin if caminho == "-" else open(caminho, encoding="utf-8")  # noqa: SIM115
    try:
        linhas = []
        for n, linha in enumerate(arquivo, 1):
            if not linha.strip():
                continue
            partes = linha.rstrip("\n").split("\t")
            if len(partes) != 5 or partes[1] not in ("simple", "kit", "service"):
                raise SystemExit(
                    f"Nada foi feito: a linha {n} da lista do ERP não é código, tipo, situação,"
                    " categoria e nome."
                )
            linhas.append(tuple(partes))
    finally:
        if arquivo is not sys.stdin:
            arquivo.close()
    if not linhas:
        raise SystemExit("Nada foi feito: a lista do ERP veio vazia.")
    return linhas


def _do_erp(erp: list[tuple[str, str, str, str, str]]):
    """As linhas do ERP no formato do cadastro do DaVinci (sku, nome, formato, situação,
    categoria); serviço fica fora."""
    for sku, tipo, situacao, categoria, nome in erp:
        if tipo == "service":
            continue
        sit = {"active": "A", "inactive": "I", "deleted": "E"}.get(situacao, "I")
        yield sku, nome, "E" if tipo == "kit" else "S", sit, categoria


async def carregar(
    session: AsyncSession, erp: list[tuple[str, str, str, str, str]] | None = None
) -> Leitura:
    tags = await tags_de_envio(session)
    numeros: dict[str, Numero] = {}
    excluidos: set[str] = set()
    invalidos: list[str] = []
    if erp is not None:
        produtos = list(_do_erp(erp))
    else:
        produtos = (
            await session.execute(
                text(
                    "SELECT sku, name, upper(btrim(coalesce(formato, ''))),"
                    " upper(btrim(coalesce(situacao, ''))),"
                    " coalesce(nullif(btrim(categoria_nome), ''), category, '')"
                    f" FROM {tabela('products')} ORDER BY sku"
                )
            )
        ).all()
    for sku, nome, formato, situacao, categoria in produtos:
        base = base_valida(sku, tags)
        if base is None:
            invalidos.append(str(sku))
            continue
        if situacao == "E":
            excluidos.add(base)
            continue
        numeros.setdefault(base, Numero(base)).codigos.append(
            Codigo(str(sku).strip(), str(nome or ""), formato, situacao, str(categoria or ""))
        )
    for base, regra in (
        await session.execute(
            text(f"SELECT sku_base, to_jsonb(r) FROM {tabela('produto_regras')} r")
        )
    ).all():
        if base in numeros:
            numeros[base].regra = regra
    await _linhas_e_centros(session, numeros)
    fonte = "Produtos 2 (ERP)" if erp is not None else "cadastro do DaVinci (sem --erp)"
    return Leitura(numeros, len(excluidos - set(numeros)), invalidos, fonte)


async def _linhas_e_centros(session: AsyncSession, numeros: dict[str, Numero]) -> None:
    linhas = [
        dict(r._mapping)
        for r in (
            await session.execute(
                text(
                    "SELECT id, name, sku, segment_id, garantia_meses"
                    f" FROM {tabela('pricing_products')} WHERE is_active ORDER BY name, id"
                )
            )
        ).all()
    ]
    segmentos = {
        r[0]: (r[1], r[2])
        for r in (
            await session.execute(text(f"SELECT id, parent_id, name FROM {tabela('segments')}"))
        ).all()
    }
    centros = list((await session.execute(select(CentroCusto))).scalars())
    centro_por_id = {c.id: c for c in centros}
    centro_da_raiz = {c.segment_id: c for c in centros if c.segment_id is not None}
    gravados = await centros_gravados_nas_categorias(session)
    por_codigo: dict[str, list[dict]] = defaultdict(list)
    for linha in linhas:
        # A raiz da linha (o departamento, subindo pelos pais) e a folha (a categoria de venda, o
        # segmento da linha; None se a linha aponta para a própria raiz).
        raiz, vistos = linha["segment_id"], set()
        while raiz in segmentos and segmentos[raiz][0] is not None and raiz not in vistos:
            vistos.add(raiz)
            raiz = segmentos[raiz][0]
        linha["raiz"] = raiz
        linha["folha"] = linha["segment_id"] if raiz != linha["segment_id"] else None
        linha["pai"] = segmentos.get(linha["segment_id"], (None, None))[0]
        centro = centro_da_raiz.get(linha["raiz"])
        linha["centro"] = centro.nome if centro is not None else None
        for v in variants_of(linha["sku"]):
            por_codigo[v.lower()].append(linha)
    for n in numeros.values():
        achadas: dict[UUID, dict] = {}
        primeira: list[dict] = []
        for c in sorted(n.codigos, key=lambda c: (not c.ativo, c.sku)):
            linhas = linhas_do_codigo(c.sku, por_codigo)
            primeira = primeira or linhas
            for linha in linhas:
                achadas.setdefault(linha["id"], linha)
        n.linhas = list(achadas.values())
        escolhido = n.valor("centro_custo_id")
        if escolhido and (c := centro_por_id.get(UUID(str(escolhido)))) is not None:
            n.centro = c.nome
            continue
        if primeira:
            n.centro = primeira[0]["centro"] or SEM_CENTRO
            continue
        cat = next((c.categoria for c in n.codigos if c.categoria), "")
        achado = centro_por_categoria(centros, cat, gravados)
        n.centro = achado.nome if achado is not None else SEM_CENTRO


def linhas_do_codigo(sku: str, por_codigo: dict[str, list[dict]]) -> list[dict]:
    """As linhas do código: as do corte mais longo que alguma linha lista ([] = sem linha)."""
    for corte in sorted(set(sku_prefixes(sku.strip().lower())), key=len, reverse=True):
        if por_codigo.get(corte):
            return por_codigo[corte]
    return []


# --------------------------------------------------------------- o que a simulação mostra


def contagem(titulo: str, numeros: Iterable[Numero]) -> None:
    """Por centro e formato: números e códigos, ativos e inativos."""
    tab: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for n in numeros:
        t = tab[(n.centro, n.formato)]
        t[0 if n.ativo else 1] += 1
        t[2] += sum(c.ativo for c in n.codigos)
        t[3] += sum(not c.ativo for c in n.codigos)
    total = [sum(t[i] for t in tab.values()) for i in range(4)]
    print(f"\n{titulo}")
    print(
        f"  {'Centro':<14} {'Formato':<34} {'Números ativos':>15} {'inativos':>9}"
        f" {'Códigos ativos':>15} {'inativos':>9}"
    )
    for (centro, formato), t in sorted(tab.items(), key=lambda kv: (kv[0][0] == SEM_CENTRO, kv)):
        print(f"  {centro:<14} {formato:<34} {t[0]:>15} {t[1]:>9} {t[2]:>15} {t[3]:>9}")
    print(f"  {'TOTAL':<14} {'':<34} {total[0]:>15} {total[1]:>9} {total[2]:>15} {total[3]:>9}")


def mostrar_guarda(numeros: Iterable[Numero]) -> None:
    """Confere que o número guarda tamanho, voltagem, volume e kit (exemplos)."""
    por: dict[str, list[str]] = defaultdict(list)
    for n in numeros:
        for nome, padrao in _GUARDA.items():
            if padrao.search(n.base):
                por[nome].append(n.base)
    for nome in _GUARDA:
        ex = sorted(por[nome])
        print(f"  número com {nome}: {len(ex)} (ex.: {', '.join(ex[:4]) or '—'})")


def cabecalho(leitura: Leitura) -> None:
    numeros = leitura.numeros.values()
    print(f"Lista lida: {leitura.fonte}.")
    print(
        f"Números (código sem a tag de envio): {len(leitura.numeros)}, com"
        f" {sum(len(n.codigos) for n in numeros)} códigos não excluídos. Só com códigos"
        f" excluídos (fora): {leitura.so_excluidos}. Códigos que não servem de chave:"
        f" {len(leitura.invalidos)}."
    )
    mostrar_guarda(numeros)


def mostrar_repetidos(leitura: Leitura) -> bool:
    """Lista os números com mais de uma Descrição. Devolve se há algum."""
    rep = leitura.repetidos
    if not rep:
        print("\nNúmero com mais de uma Descrição: nenhum.")
        return False
    print(
        f"\nNÚMERO COM MAIS DE UMA DESCRIÇÃO: {len(rep)}. A carga não grava enquanto houver (ou"
        " grava sem eles, com --pular-repetidos; eles ficam como estão)."
    )
    for n in sorted(rep, key=lambda n: n.base):
        codigos = ", ".join(c.sku for c in n.codigos)
        print(f"  {n.base} ({codigos}): " + " | ".join(n.nomes))
    return True


# --------------------------------------------------------------- gravar, cópia e desfazer


async def tem_coluna(session: AsyncSession, coluna: str) -> bool:
    return bool(
        await session.scalar(
            text(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'produto_regras' AND column_name = :c"
            ),
            {"s": schema(), "c": coluna},
        )
    )


async def copias(session: AsyncSession, prefixo: str) -> list[str]:
    """As tabelas de cópia da carga (`produto_regras_backup_m518_…`), da mais nova à mais velha."""
    return [
        r[0]
        for r in (
            await session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    " AND table_name LIKE :p ORDER BY table_name DESC"
                ),
                {"s": schema(), "p": f"{prefixo}%"},
            )
        ).all()
    ]


async def nome_livre(session: AsyncSession, prefixo: str, dia) -> str:
    """O nome da cópia do dia (`…_20261206`); se já existe (carga desfeita e gravada de novo no
    mesmo dia), `…_20261206_2`, `_3`… A cópia de antes fica, para conferir."""
    existentes = set(await copias(session, prefixo))
    nome, n = f"{prefixo}{dia:%Y%m%d}", 1
    while nome in existentes:
        n += 1
        nome = f"{prefixo}{dia:%Y%m%d}_{n}"
    return nome


async def garantir_linha(session: AsyncSession, base: str) -> bool:
    """Cria a linha de produto_regras (só com os padrões) FORA do Histórico, para a mudança da carga
    aparecer como "Não → Sim" e não como produto novo. Devolve se criou."""
    await historico_sistema.desmarcar(session)
    r = await session.execute(
        text(
            f"INSERT INTO {tabela('produto_regras')} (sku_base) VALUES (:b)"
            " ON CONFLICT (sku_base) DO NOTHING"
        ),
        {"b": base},
    )
    return bool(r.rowcount)


async def no_historico(session: AsyncSession, base: str, acao: str, sql: str, params: dict) -> None:
    """Roda `sql` marcado como do sistema e grava UM evento do Histórico para este produto, com o
    motivo `acao` ("Carga inicial Compras"). Sem mudança, nada vai ao Histórico."""
    req = uuid4()
    await historico_sistema.marcar(session, req)
    await session.execute(text(sql), params)
    await historico_sistema.registrar(
        session, req, metodo="PUT", rota=f"/api/produto-regras/{base}", acao=acao
    )
    await historico_sistema.desmarcar(session)


async def apagar_se_vazia(session: AsyncSession, base: str) -> bool:
    """Tira, fora do Histórico, a linha que a carga criou e que voltou a ter só os padrões (o
    produto volta a "sem registro", como antes). Linha com qualquer outro valor fica."""
    regra = await session.scalar(
        text(f"SELECT to_jsonb(r) FROM {tabela('produto_regras')} r WHERE sku_base = :b"),
        {"b": base},
    )
    if regra is None:
        return False
    for k, v in regra.items():
        if k in _META:
            continue
        if v is not None and _PADROES.get(k, object()) != v:
            return False
    await historico_sistema.desmarcar(session)
    await session.execute(
        text(f"DELETE FROM {tabela('produto_regras')} WHERE sku_base = :b"), {"b": base}
    )
    return True


async def mexidos_no_historico(
    session: AsyncSession, copia: str, colunas: Iterable[str], acao_carga: str
) -> dict[str, set[str]]:
    """M-518/M-525, revisão (06/12/2026): por número da cópia ainda não desfeito, as colunas (das
    `colunas`) que alguém mudou DEPOIS da carga, pelo Histórico: uma pessoa, ou o sistema em
    outro motivo que não o da própria carga (`acao_carga`). É o que pega a ida e volta
    (A → B → A): o valor de agora igual ao da carga não quer dizer que ninguém mexeu, e o
    --desfazer não pode apagar a escolha de quem voltou ao mesmo valor de propósito. A linha do
    Histórico de produto_regras se acha pelo código (`ident.sku`, a cópia de sku_base) e conta a
    partir da hora da carga (`gravado_em`)."""
    linhas = await session.execute(
        text(
            "SELECT DISTINCT b.sku_base, c.coluna"
            f" FROM {tabela(copia)} b"
            f" JOIN {tabela('historico_alteracao')} a ON a.tabela = 'produto_regras'"
            "  AND a.ident ->> 'sku' = b.sku_base AND a.criado_em >= b.gravado_em"
            f" LEFT JOIN {tabela('historico_evento')} e ON e.req_id = a.req_id"
            " CROSS JOIN unnest(CAST(:colunas AS text[])) AS c(coluna)"
            " WHERE b.desfeito_em IS NULL"
            "  AND (jsonb_exists(coalesce(a.antes, '{}'::jsonb), c.coluna)"
            "   OR jsonb_exists(coalesce(a.depois, '{}'::jsonb), c.coluna))"
            "  AND coalesce(e.acao, '') <> :acao"
        ),
        {"colunas": list(colunas), "acao": acao_carga},
    )
    saida: dict[str, set[str]] = defaultdict(set)
    for base, coluna in linhas.all():
        saida[base].add(coluna)
    return dict(saida)
