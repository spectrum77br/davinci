"""M-829 (Prévia 151, 13/12/2026): o robô do Gerente confere CADA item numerado de CADA tarefa.

Pedido do dono (13/12/2026): "Eu preciso que ele analise e faça toda a tarefa que está estipulada e
apresente todos os erros daquela tarefa aqui. O erro deve vir sempre por plataforma e conta, assim
como é hoje." E a Melhoria "serve para orientar o gerente na tarefa que ele não está conseguindo
fazer, para ele conseguir sucesso".

Quem chama: o helper `_ob_resumo.py` (dv_helper), a partir do `enviar_resumos.py` dos agentes do
OpenBot no Mac mini (cron 10:30 e 21:30). Os dados da loja chegam de lá, já lidos da pasta comum
(`ficha.md`, `tarefas.md` e as pendências contadas do `pendencias.csv`); este módulo:
1) lê as tarefas da Vendas (texto, itens numerados, plataformas, centros e contas) e roda cada uma
   só quando é devida (`devida`): 1x por semana, só no dia dela; N vezes ao dia, até N vezes (o
   cron roda 2x: a rodada 1 é a da manhã, a 2 a da noite; a tarefa de 1x que não rodou de manhã
   roda à noite);
2) confere CADA item numerado com o dado que existe (`conferir_tarefa`): o anúncio pelas
   pendências; o frete pela pendência Frete; cupom, relâmpago, anúncios pagos, afiliados,
   avaliações e desconto pelo `tarefas.md` (AVISAR/FAZER = erro; NÃO DÁ POR AQUI = não consegui
   conferir; certo = sem erro). O item sem dado vira "N) não consegui conferir: <motivo>";
3) escreve UMA linha por plataforma e conta (a conta de cada centro, como hoje), só quando algum
   item tem erro ou não foi conferido, com o Erro "1) … 2) …" no `resumo` e `erro=True`;
4) NÃO escreve na Melhoria (nem na antiga, nem na da equipe);
5) LÊ a Melhoria da equipe (`melhoria_equipe`, M-828) mais recente da mesma tarefa, plataforma e
   conta, e devolve para o robô gravar `orientacao.md` na pasta da loja (o gerente segue);
6) um lote por loja, dia e rodada (`lote`): repetir não duplica; as linhas antigas e as excluídas
   pela equipe não importam (só se LÊ a orientação delas). Não muda anúncio, preço nem conta, nem
   as tarefas (só lê).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PricingTarefa, PricingTarefaResumo
from app.models.pricing_tarefa import AREA_CHAMADOS, AREA_VENDAS, COBRANCA_PLATAFORMA
from app.services.precos_tarefas import (
    ContaDaTarefa,
    centros_das_tarefas,
    contas_da_tarefa,
    contas_dos_centros,
    linha_do_resumo,
)
from app.services.precos_tarefas_disparo import itens_da_tarefa

# Os tipos de tarefa que o robô sabe conferir (pelo título, o texto antes do "1.").
ANUNCIO = "anuncio"
FRETE = "frete"
ADS = "ads"
AFILIADOS = "afiliados"
AVALIACAO = "avaliacao"
CUPOM = "cupom"
DESCONTO = "desconto"
RELAMPAGO = "relampago"

# O prefixo de cada linha do `tarefas.md` ("- Cupom: …") → o tipo.
PREFIXOS: Mapping[str, str] = {
    "anuncios pagos": ADS,
    "afiliados": AFILIADOS,
    "avaliacoes": AVALIACAO,
    "cupom": CUPOM,
    "desconto": DESCONTO,
    "oferta relampago": RELAMPAGO,
    "frete": FRETE,
}
# As seções do `tarefas.md`.
AVISAR, FAZER, NAO_DA, CERTO = "avisar", "fazer", "nao da por aqui", "certo"

# O tipo da pendência (`pendencias.csv`) → como aparece no Erro, na ordem (a mesma de antes).
PENDENCIAS_DO_ANUNCIO: Mapping[str, str] = {
    "Loja sem conexão": "loja sem conexão",
    "Cartão vermelho": "cartão vermelho",
    "Código de barras": "sem código de barras",
    "Código de barras (conferir)": "código de barras diferente",
    "Vídeo": "sem vídeo",
    "Foto": "pouca foto",
}
PENDENCIA_FRETE = "Frete"

OK, ERRO, NAO_CONFERIDO = "ok", "erro", "nao_conferido"
NAO_CONSEGUI = "não consegui conferir: "
MOTIVO_SEM_LINHA = "a conferência da loja não trouxe nada sobre este item"
MOTIVO_TAREFAS_VELHO = "a conferência da loja (tarefas.md) não é de hoje"
MOTIVO_DADOS_VELHOS = "os dados da loja não são de hoje"
MOTIVO_MIDIA = "foto, vídeo e código de barras ainda não lidos"
MOTIVO_TIPO = "o gerente ainda não sabe conferir esta tarefa"
# As áreas que o robô roda: a Vendas (confere item por item) e, desde a M-830, a Chamados (com
# plataformas e contas, como a Vendas; ainda sem leitura: todo item sai "não consegui conferir").
AREAS_DO_ROBO = (AREA_VENDAS, AREA_CHAMADOS)
TETO_LINHA = 300
# A rodada da noite (21:30) é a 2; antes das 16h, a 1.
HORA_DA_RODADA_2 = 16


def sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in base if not unicodedata.combining(c)).lower().strip()


# ------------------------------------------------------------------ a tarefa em itens

_NUMERO = re.compile(r"^(\d+)\.\s*(.*)$", re.S)


def titulo_e_itens(texto: str) -> tuple[str, list[tuple[int, str]]]:
    """O título (o que vem antes do "1.") e os itens numerados ("1. …" → (1, "…")), pela mesma
    regra da mensagem do Threema (`itens_da_tarefa`). A tarefa sem número é um item só (1)."""
    titulo: list[str] = []
    itens: list[tuple[int, str]] = []
    for parte in itens_da_tarefa(texto):
        m = _NUMERO.match(parte)
        if m:
            itens.append((int(m[1]), m[2].strip().rstrip(",;").strip()))
        elif itens:
            n, anterior = itens[-1]
            itens[-1] = (n, f"{anterior} {parte}".strip())
        else:
            titulo.append(parte)
    if not itens:
        return "", [(1, " ".join(titulo).strip())]
    return " ".join(titulo).strip(), itens


def tipo_da_tarefa(texto: str) -> str | None:
    """O tipo pelo título ("ads 1. …" → ADS). Sem título, pelo começo do texto."""
    titulo, itens = titulo_e_itens(texto)
    t = sem_acento(titulo or (itens[0][1] if itens else ""))
    regras = (
        ("relampago", RELAMPAGO),
        ("anuncios pagos", ADS),
        ("ads", ADS),
        ("afiliad", AFILIADOS),
        ("avalia", AVALIACAO),
        ("cupo", CUPOM),
        ("desconto", DESCONTO),
        ("frete", FRETE),
        ("anuncio", ANUNCIO),
    )
    for chave, tipo in regras:
        if re.search(rf"\b{chave}", t):
            return tipo
    return None


def rotulo_do_item(texto: str) -> str:
    """O começo do item, para o Erro ("qualidade do anuncio, resolva…" → "qualidade do anuncio")."""
    curto = re.split(r"[,;:]", texto, maxsplit=1)[0].strip()
    palavras = curto.split()
    if len(palavras) > 6:
        curto = " ".join(palavras[:6]) + "…"
    return curto


# ------------------------------------------------------------------ a frequência


def devida(tarefa: Any, hoje: date, rodada: int, feitas: int) -> bool:
    """A tarefa roda agora? 1x por semana (`dia_da_semana`, 0 = segunda): só no dia dela, uma vez.
    N vezes ao dia: até N vezes (no máximo uma por rodada; o cron roda 2x). `feitas` = quantas
    vezes já rodou hoje nesta loja (o robô guarda). A diária sem a caixinha "Fim de semana" não
    roda no sábado nem no domingo, como o disparo das tarefas (precos_tarefas_disparo,
    horario_a_disparar; na semanal a caixinha não vale)."""
    dia = getattr(tarefa, "dia_da_semana", None)
    if dia is not None:
        return hoje.weekday() == dia and feitas == 0
    if hoje.weekday() >= 5 and not getattr(tarefa, "fim_de_semana", False):
        return False
    vezes = max(1, int(getattr(tarefa, "vezes_por_dia", 1) or 1))
    return feitas < min(vezes, max(1, rodada))


def rodada_da_hora(agora_local: datetime) -> int:
    return 2 if agora_local.hour >= HORA_DA_RODADA_2 else 1


# ------------------------------------------------------------------ a loja


@dataclass
class LinhaDoTarefasMd:
    secao: str
    tipo: str
    texto: str
    departamento: str | None = None  # "celular: …" vale só no centro Celular


@dataclass
class Loja:
    """Os dados de uma loja, como o robô leu da pasta comum (`Shared/davinci/lojas/<slug>/`)."""

    slug: str
    plataforma: str
    nome: str
    dia: date
    dados_de_hoje: bool = False
    conferido_hoje: bool = False
    midia_lida: bool = True
    # departamento (nome do centro) → tipo da pendência → quantas
    pendencias: dict[str, dict[str, int]] = field(default_factory=dict)
    # departamento → o texto da pendência Frete (a "melhoria" do pendencias.csv)
    frete: dict[str, str] = field(default_factory=dict)
    linhas: list[LinhaDoTarefasMd] = field(default_factory=list)


_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def _data(texto: str, rotulo: str) -> date | None:
    m = re.search(rf"{rotulo}\D*(\d{{2}}/\d{{2}}/\d{{4}})", texto or "")
    if not m:
        return None
    d = _DATA.match(m[1])
    try:
        return date(int(d[3]), int(d[2]), int(d[1]))
    except ValueError:
        return None


def ler_tarefas_md(texto: str) -> list[LinhaDoTarefasMd]:
    """As linhas "- <Tarefa>: <texto>" de cada seção ("## AVISAR", "## FAZER", "## NÃO DÁ POR
    AQUI", "## certo"). A linha de tarefa que o robô não conhece fica de fora."""
    linhas: list[LinhaDoTarefasMd] = []
    secao: str | None = None
    for bruta in (texto or "").splitlines():
        s = bruta.strip()
        if s.startswith("## "):
            nome = sem_acento(s[3:])
            secao = next((x for x in (AVISAR, FAZER, NAO_DA, CERTO) if nome.startswith(x)), None)
            continue
        if secao is None or not s.startswith("- ") or ":" not in s:
            continue
        prefixo, resto = s[2:].split(":", 1)
        tipo = PREFIXOS.get(sem_acento(prefixo))
        if tipo is None:
            continue
        resto = resto.strip()
        departamento = None
        m = re.match(r"^(celular|eletro|mala)\s*:\s*(.*)$", resto, re.I | re.S)
        if m:
            departamento, resto = m[1].lower(), m[2].strip()
        linhas.append(LinhaDoTarefasMd(secao, tipo, resto, departamento))
    return linhas


def loja_dos_dados(x: Mapping[str, Any]) -> Loja:
    """A loja do pacote do robô: {"slug", "plataforma", "loja", "dia" (AAAA-MM-DD), "ficha" (o
    texto do ficha.md), "tarefas_md" (o texto do tarefas.md), "pendencias": [[departamento,
    tipo, quantas, texto do frete], …]}."""
    dia = date.fromisoformat(str(x["dia"]))
    ficha = str(x.get("ficha") or "")
    tarefas_md = str(x.get("tarefas_md") or "")
    loja = Loja(
        slug=str(x["slug"]),
        plataforma=str(x["plataforma"]),
        nome=str(x["loja"]),
        dia=dia,
        dados_de_hoje=_data(ficha, "Dados de") == dia,
        conferido_hoje=_data(tarefas_md, "Conferido em") == dia,
        midia_lida="AINDA NÃO LIDOS" not in ficha.upper(),
        linhas=ler_tarefas_md(tarefas_md),
    )
    for dep, tipo, n, texto in x.get("pendencias") or []:
        chave = sem_acento(dep)
        por_tipo = loja.pendencias.setdefault(chave, {})
        por_tipo[str(tipo)] = por_tipo.get(str(tipo), 0) + int(n)
        if tipo == PENDENCIA_FRETE and texto:
            loja.frete.setdefault(chave, str(texto))
    return loja


# ------------------------------------------------------------------ conferir item por item


@dataclass(frozen=True)
class Regra:
    """Como conferir um item: `item` (regex no texto do item, sem acento) escolhe a regra;
    `linhas` (regex no texto da linha do tarefas.md, sem acento) diz quais linhas são dele;
    `geral` = ele recebe também as linhas que nenhum item reconheceu. Sem `linhas` e sem `geral`
    não há dado: o item vira "não consegui conferir: `motivo`"."""

    item: str
    linhas: str | None = None
    geral: bool = False
    motivo: str = MOTIVO_SEM_LINHA

    @property
    def tem_dado(self) -> bool:
        return self.linhas is not None or self.geral


REGRAS_DO_TIPO: Mapping[str, tuple[Regra, ...]] = {
    ADS: (
        Regra(r"novo", motivo="o DaVinci ainda não lê quais produtos novos estão sem anúncio pago"),
        Regra(
            r"exclu",
            motivo="o DaVinci ainda não lê os anúncios pagos de produtos que não existem mais",
        ),
        Regra(r"gast|proposto|verificar", linhas=r"gast"),
        Regra(r".", linhas=r"campanha|ligad|ativ", geral=True),
    ),
    AFILIADOS: (
        Regra(r"exclu", motivo="o DaVinci ainda não lê os afiliados de produtos que não existem"),
        Regra(
            r"mensagem|parabeniz",
            motivo="o DaVinci não sabe se a mensagem aos afiliados foi enviada",
        ),
        Regra(r".", geral=True),
    ),
    AVALIACAO: (
        Regra(r"\b1 a 3\b", linhas=r"\b1 a 3\b", geral=True),
        Regra(r".", linhas=r"\b4 (e|ou) 5\b", geral=True),
    ),
}
_REGRA_GERAL = Regra(r".", geral=True)


def _regra(tipo: str, texto_item: str) -> Regra:
    t = sem_acento(texto_item)
    for r in REGRAS_DO_TIPO.get(tipo, ()):
        if re.search(r.item, t):
            return r
    return _REGRA_GERAL


def _linhas_do_item(
    tipo: str, itens: Sequence[tuple[int, str]], linhas: Sequence[LinhaDoTarefasMd]
) -> dict[int, list[LinhaDoTarefasMd]]:
    """Cada linha do tarefas.md vai a todo item cuja regra a reconhece; a que nenhum reconhece
    vai aos itens gerais."""
    regras = {n: _regra(tipo, texto) for n, texto in itens}
    por_item: dict[int, list[LinhaDoTarefasMd]] = {n: [] for n, _t in itens}
    for linha in linhas:
        t = sem_acento(linha.texto)
        donos = [n for n, r in regras.items() if r.linhas and re.search(r.linhas, t)]
        if not donos:
            donos = [n for n, r in regras.items() if r.geral]
        for n in donos:
            por_item[n].append(linha)
    return por_item


@dataclass(frozen=True)
class Item:
    numero: int
    texto: str
    situacao: str  # OK | ERRO | NAO_CONFERIDO
    detalhe: str = ""

    def no_erro(self) -> str:
        if self.situacao == NAO_CONFERIDO:
            return f"{self.numero}) {NAO_CONSEGUI}{self.detalhe}"
        return f"{self.numero}) {rotulo_do_item(self.texto)}: {self.detalhe}"


def _juntar(linhas: Iterable[LinhaDoTarefasMd]) -> str:
    textos = list(dict.fromkeys(x.texto[:TETO_LINHA] for x in linhas))
    return "; ".join(textos)


def _pelo_tarefas_md(n: int, texto: str, regra: Regra, linhas: Sequence[LinhaDoTarefasMd]) -> Item:
    com_erro = [x for x in linhas if x.secao in (AVISAR, FAZER)]
    if com_erro:
        return Item(n, texto, ERRO, _juntar(com_erro))
    nao_da = [x for x in linhas if x.secao == NAO_DA]
    if nao_da:
        return Item(n, texto, NAO_CONFERIDO, _juntar(nao_da))
    if any(x.secao == CERTO for x in linhas):
        return Item(n, texto, OK)
    return Item(n, texto, NAO_CONFERIDO, MOTIVO_SEM_LINHA if regra.tem_dado else regra.motivo)


def _do_anuncio(n: int, texto: str, loja: Loja, departamento: str) -> Item:
    t = sem_acento(texto)
    if not re.search(r"foto|video|pendencia|qualidade|codigo", t):
        # O item 2 de hoje (descrições pelas perguntas e respostas) e o que vier sem dado.
        if re.search(r"pergunta|resposta|descri", t):
            return Item(
                n, texto, NAO_CONFERIDO, "as perguntas e respostas dos anúncios ainda não são lidas"
            )
        return Item(n, texto, NAO_CONFERIDO, MOTIVO_SEM_LINHA)
    if not loja.dados_de_hoje:
        return Item(n, texto, NAO_CONFERIDO, MOTIVO_DADOS_VELHOS)
    contagem = loja.pendencias.get(sem_acento(departamento), {})
    partes = [f"{contagem[k]} {r}" for k, r in PENDENCIAS_DO_ANUNCIO.items() if contagem.get(k)]
    outras = sorted(
        k
        for k in contagem
        if k not in PENDENCIAS_DO_ANUNCIO and k != PENDENCIA_FRETE and contagem[k]
    )
    partes += [f"{contagem[k]} {k.lower()}" for k in outras]
    if partes:
        detalhe = ", ".join(partes)
        if not loja.midia_lida:
            detalhe += f" ({MOTIVO_MIDIA})"
        return Item(n, texto, ERRO, detalhe)
    if not loja.midia_lida:
        return Item(n, texto, NAO_CONFERIDO, MOTIVO_MIDIA)
    return Item(n, texto, OK)


def _do_frete(
    n: int, texto: str, loja: Loja, departamento: str, linhas: Sequence[LinhaDoTarefasMd]
) -> Item:
    if not loja.dados_de_hoje:
        return Item(n, texto, NAO_CONFERIDO, MOTIVO_DADOS_VELHOS)
    dep = sem_acento(departamento)
    if loja.pendencias.get(dep, {}).get(PENDENCIA_FRETE):
        return Item(n, texto, ERRO, (loja.frete.get(dep) or "pendência de frete")[:TETO_LINHA])
    # O tarefas.md só vale se for de hoje (o de ontem não vira erro de hoje); sem ele, valem as
    # pendências (de hoje, conferido acima).
    com_erro = [x for x in linhas if x.secao in (AVISAR, FAZER)] if loja.conferido_hoje else []
    if com_erro:
        return Item(n, texto, ERRO, _juntar(com_erro))
    return Item(n, texto, OK)


def conferir_tarefa(texto_da_tarefa: str, loja: Loja, departamento: str) -> list[Item]:
    """Cada item numerado da tarefa, conferido nesta loja e neste centro (`departamento`, o nome:
    "Celular")."""
    tipo = tipo_da_tarefa(texto_da_tarefa)
    _titulo, itens = titulo_e_itens(texto_da_tarefa)
    if tipo is None:
        return [Item(n, t, NAO_CONFERIDO, MOTIVO_TIPO) for n, t in itens]
    if tipo == ANUNCIO:
        return [_do_anuncio(n, t, loja, departamento) for n, t in itens]
    dep = sem_acento(departamento)
    linhas = [
        x
        for x in loja.linhas
        if x.tipo == tipo and (x.departamento is None or x.departamento == dep)
    ]
    if tipo == FRETE:
        return [_do_frete(n, t, loja, departamento, linhas) for n, t in itens]
    if not loja.conferido_hoje:
        return [Item(n, t, NAO_CONFERIDO, MOTIVO_TAREFAS_VELHO) for n, t in itens]
    por_item = _linhas_do_item(tipo, itens, linhas)
    return [_pelo_tarefas_md(n, t, _regra(tipo, t), por_item[n]) for n, t in itens]


def texto_do_erro(itens: Sequence[Item]) -> str | None:
    """O Erro da linha: "1) … 2) …", só dos itens com erro ou não conferidos; None = tudo certo."""
    com_problema = [i for i in itens if i.situacao != OK]
    if not com_problema:
        return None
    return " ".join(i.no_erro() for i in com_problema)


# ------------------------------------------------------------------ a rodada no banco


def lote(dia: date | str, slug: str, rodada: int) -> UUID:
    """O lote de uma loja num dia e numa rodada (repetir não duplica)."""
    return uuid5(NAMESPACE_URL, f"openbot/{dia}/{slug}/r{rodada}")


def lote_antigo(dia: date | str, slug: str) -> UUID:
    """O lote de antes da M-829 (um por loja e dia), para o desfazer."""
    return uuid5(NAMESPACE_URL, f"openbot/{dia}/{slug}")


@dataclass
class Resultado:
    linhas: list[PricingTarefaResumo] = field(default_factory=list)
    # slug → {tarefa_id: 1} as tarefas que rodaram nesta rodada (o robô soma no que guarda)
    feitas: dict[str, dict[str, int]] = field(default_factory=dict)
    # slug → as orientações da equipe (a Melhoria) para o orientacao.md
    orientacoes: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    ja_foi: list[str] = field(default_factory=list)


def _mesma_loja(conta: ContaDaTarefa, loja: Loja) -> bool:
    return (
        conta.plataforma == loja.plataforma
        and conta.nome.strip().lower() == loja.nome.strip().lower()
    )


@dataclass(frozen=True)
class _Orientacao:
    tarefa_id: UUID | None
    tarefa: str
    conta_id: UUID | None
    plataforma: str
    texto: str


async def orientacoes_das_contas(
    session: AsyncSession, contas: Iterable[ContaDaTarefa]
) -> list[_Orientacao]:
    """As Melhorias da equipe das linhas destas contas (da Vendas), a mais nova primeiro. Lê só;
    a linha excluída pela equipe já não está (e não faz falta)."""
    ids = list({c.id for c in contas})
    if not ids:
        return []
    rows = (
        await session.execute(
            select(
                PricingTarefaResumo.tarefa_id,
                PricingTarefaResumo.tarefa,
                PricingTarefaResumo.conta_id,
                PricingTarefaResumo.plataforma,
                PricingTarefaResumo.melhoria_equipe,
            )
            .where(
                PricingTarefaResumo.area.in_(AREAS_DO_ROBO),
                PricingTarefaResumo.conta_id.in_(ids),
                PricingTarefaResumo.melhoria_equipe.is_not(None),
            )
            .order_by(
                PricingTarefaResumo.melhoria_equipe_em.desc().nulls_last(),
                PricingTarefaResumo.id,
            )
        )
    ).all()
    return [_Orientacao(*r) for r in rows]


def orientacao_da_tarefa(
    orientacoes: Sequence[_Orientacao], tarefa: PricingTarefa, conta: ContaDaTarefa
) -> str | None:
    """A Melhoria da equipe mais recente da mesma tarefa, plataforma e conta. A linha de antes da
    M-829 sem tarefa ligada (os centros fora do Celular) vale pelo tipo ("anuncio", "frete")."""
    # O tipo pelo título só vale na Vendas (a Chamados não tem linha antiga sem tarefa).
    tipo = (
        tipo_da_tarefa(tarefa.tarefa)
        if getattr(tarefa, "area", AREA_VENDAS) == AREA_VENDAS
        else None
    )
    for o in orientacoes:
        if o.conta_id != conta.id or o.plataforma != conta.plataforma:
            continue
        if o.tarefa_id == tarefa.id or (
            o.tarefa_id is None and tipo is not None and tipo_da_tarefa(o.tarefa or "") == tipo
        ):
            return o.texto
    return None


async def rodar(
    session: AsyncSession,
    pacote: Sequence[Mapping[str, Any]],
    *,
    agora: datetime,
    rodada: int,
    feitas: Mapping[str, Mapping[str, int]] | None = None,
) -> Resultado:
    """Confere as lojas do pacote e PREPARA as linhas (session.add; quem chama faz o commit ou
    o rollback). Só lê as tarefas da Vendas e da Chamados (M-830); não muda nada fora do Resumo."""
    feitas = feitas or {}
    res = Resultado()
    tarefas = list(
        (
            await session.execute(
                select(PricingTarefa)
                .where(PricingTarefa.area.in_(AREAS_DO_ROBO), PricingTarefa.ativo.is_(True))
                .order_by(PricingTarefa.tarefa)
            )
        )
        .scalars()
        .all()
    )
    centros = await centros_das_tarefas(session, tarefas)
    todos = {s for lista in centros.values() for s in lista}
    contas_por_centro = await contas_dos_centros(session, todos)
    for x in pacote:
        loja = loja_dos_dados(x)
        if not loja.dados_de_hoje and not loja.conferido_hoje:
            # Nada da loja é de hoje: fica para a próxima rodada (não conta como feita).
            res.avisos.append(f"FORA {loja.slug}: {MOTIVO_DADOS_VELHOS}")
            continue
        lote_id = lote(loja.dia, loja.slug, rodada)
        ja = (
            await session.execute(
                select(func.count()).where(PricingTarefaResumo.lote_id == lote_id)
            )
        ).scalar()
        if ja:
            res.ja_foi.append(loja.slug)
            continue
        feitas_da_loja = feitas.get(loja.slug, {})
        orientacoes: list[dict[str, str]] = []
        da_loja = [c for c in contas_por_centro if _mesma_loja(c, loja)]
        escritas = await orientacoes_das_contas(session, da_loja)
        for t in tarefas:
            dela = set(centros.get(t.id, []))
            contas = [c for c in contas_da_tarefa(t, da_loja) if c.segment_id in dela]
            if not contas:
                continue
            titulo = titulo_e_itens(t.tarefa)[0] or t.tarefa[:40]
            for c in contas:
                texto = orientacao_da_tarefa(escritas, t, c)
                if texto:
                    orientacoes.append(
                        {"tarefa": titulo, "centro": c.centro or "", "orientacao": texto}
                    )
            if not devida(t, loja.dia, rodada, int(feitas_da_loja.get(str(t.id), 0))):
                continue
            res.feitas.setdefault(loja.slug, {})[str(t.id)] = 1
            for c in contas:
                itens = (
                    conferir_tarefa(t.tarefa, loja, c.centro or "")
                    if t.area == AREA_VENDAS
                    else [
                        Item(n, x, NAO_CONFERIDO, MOTIVO_TIPO)
                        for n, x in titulo_e_itens(t.tarefa)[1]
                    ]
                )
                erro = texto_do_erro(itens)
                if erro is None:
                    continue
                linha = linha_do_resumo(
                    lote_id=lote_id,
                    tarefa=t,
                    conta=c,
                    executada_em=agora,
                    resumo=erro,
                    erro=True,
                    modo=COBRANCA_PLATAFORMA,
                )
                session.add(linha)
                res.linhas.append(linha)
        res.orientacoes[loja.slug] = orientacoes
    return res
