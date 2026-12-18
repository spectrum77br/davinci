"""Cadastros › Produtos (M-29, 24/11/2026): a lista oficial de categorias e tags de envio.

Tabela Tipo | Nome (models/produto_cadastro.py, migration 0508). Quem pode:
- ver a aba: permissão `cadastro_produtos` (view), como cada aba do grupo Cadastros tem a sua; a
  0508 deu essa view a quem já via alguma aba de Cadastros (item 11 do pedido);
- criar, editar e excluir: só administrador, no servidor (`require_admin`);
- GET /listas (só os nomes, para os filtros Tags e Categoria do Produtos 2): qualquer pessoa
  logada e ativa — é a lista dos filtros, não a tela de cadastro.

Regras do pedido:
- nome repetido dentro do mesmo tipo (sem olhar maiúsculas): 409 `nome_repetido`;
- Categoria com produto (contado na base do ERP, pelo nome): excluir, renomear ou trocar de tipo
  é RECUSADO (409 `categoria_em_uso`, com quantos usam). Sem resposta do ERP também é recusado
  (503 `erp_indisponivel`): sem conferir, não dá para garantir que nenhum produto perde a
  categoria. A ligação produto → categoria continua no ERP e não é mexida aqui;
- Tag de envio com produto (SKU que termina com ela): excluir/renomear/trocar de tipo pede
  confirmação (409 `tag_em_uso` com a contagem); com `confirmar=true`, vai;
- renomear TIPO é permitido (a regra segue a `chave` do tipo, não o nome).

M-75 (25/11/2026): o tipo "Categoria de venda" são os segmentos filhos das raízes de
Cadastros › Segmentos (tabela `segments`, NÃO um cadastro novo), com a raiz como "Centro de
custo". Aparecem na mesma lista (GET "") e são incluídos, renomeados e excluídos pelas rotas
/categorias-venda (só administrador). As regras que seguram as colunas de margem/frete estão em
services/categorias_venda.py (as mesmas da aba Segmentos).

M-76 (25/11/2026): o menu "Centro de custo" do Novo cadastro de Categoria de venda vem de
Cadastros › Centro de custo (routers/centros_custo.py); centro novo (sem raiz) aparece no menu,
mas ainda não recebe categoria de venda ("Categoria de venda só em Celular, Eletro e Mala por
enquanto.").

M-89 (26/11/2026): coluna "Tabela" — a tabela do sistema que cada cadastro alimenta:
- Categoria e Tag de envio (e os tipos criados na tela, que ficam na mesma lista) → "Produtos 2";
- Categoria de venda → "Contas Celular" / "Contas Eletro" / "Contas Mala" (as três tabelas da aba
  Contas, pelo centro de custo). As do Catálogo (raiz que não é centro de custo) saem desta lista:
  o catálogo é uma opção dentro das três tabelas. Nada é apagado — seguem em Cadastros ›
  Segmentos e em todo cálculo que as lê;
- tipo novo "Tipo de conta" (tabela "Lojas"): os centros de custo com raiz (Celular, Eletro,
  Mala), no fim da lista. Só para ver: não tem rota de criar, editar nem excluir.

M-90 (26/11/2026): a lixeira da Categoria de venda confere o uso só na tabela dela (Tabela de
Preços e contas). Em uso, a janela pede o destino (outra categoria de venda ativa do mesmo
centro) e o DELETE vai com `destino_id`: transfere e exclui num commit só. Os produtos da tela
Produtos (products.segment_id) não travam: vão junto ou ficam sem segmento. Categoria e Tag de
envio (Produtos 2) seguem como antes: a ligação produto → categoria/tag mora na base do ERP, que
esta API só lê — transferir exigiria gravar lá (e a tag faz parte do SKU).

M-91 (26/11/2026): a lixeira da Categoria de venda aceita a do meio. As seguintes sobem uma
posição e, em todas as contas do centro, a margem/frete de cada uma anda junto (o GET /uso diz
quais andam em `sobem` e em quantas contas a margem/frete da excluída somem em `contas_centro`).
Pela aba Segmentos continua só a última (services/categorias_venda.py).

M-322 (03/12/2026, migration 0552): "Obedece a margem mínima" da Categoria de venda
(`segments.obedece_margem_minima`). Desmarcada, a categoria fica fora do Custo total das contas
(services/pricing/custo_total). `obedece_margem_minima` em toda linha de Categoria de venda (lista,
POST e PATCH; null nos outros cadastros). Criar: sempre true, mesmo com false no corpo. Só o
PATCH /categorias-venda/{id} muda (só administrador, inativa também): true ou false (outro valor:
422; ausente ou null não mexe; só a flag não confere o nome). Mudou: na mesma transação, o Custo
total das contas do centro é recalculado (recalcular_contas_da_raiz, como ao ativar e desativar);
nome recusado ou erro no recálculo: nada grava. Valor igual: não recalcula.

M-107 (27/11/2026, migration 0521): o tipo "Cor" (chave 'cor', Tabela "Produtos 2"). Os nomes
entram pelo "Novo cadastro" e seguem as regras da Categoria: só administrador mexe; nome repetido
no tipo é recusado (sem olhar maiúsculas); cor em uso (produtos com `produto_regras.cor_id`
nela, contados no próprio DaVinci) NÃO sai nem muda de tipo (409 `cor_em_uso`, com quantos usam).
Diferente da Categoria, RENOMEAR a cor em uso pode: o produto guarda o id, então todos passam a
mostrar o nome novo (item 13 do pedido). GET /cores: as cores (id e nome, em ordem alfabética),
para o menu do campo Cor do cadastro do Produtos 2 — qualquer pessoa logada e ativa, como /listas.

M-122 (28/11/2026, migration 0522): o tipo "Condição" (chave 'condicao', Tabela "Produtos 2"), que
tem Novo e Salvado (M-462), segue as regras da Cor: só administrador mexe; nome repetido
no tipo é recusado; condição em uso (produtos com a marca em `produto_regra_condicoes`, contados no
próprio DaVinci) NÃO sai nem muda de tipo (409 `condicao_em_uso`, com quantos usam; o FK RESTRICT
segura a corrida da lixeira); renomear pode (o produto guarda o id). GET /condicoes: as condições
(id e nome, A–Z), para o menu de caixinhas do campo Condição — qualquer pessoa logada e ativa.

30/11/2026 (Cor e Condição pelo campo): Novo e Salvado passam a ser procurados pelo NOME
(services/produto_condicao.chave_da_condicao: sem acento, maiúsculas nem espaços nas pontas) — a
Devolução marca sozinha e o sistema pergunta "é novo? é salvado?" por eles. Por isso esses dois
não trocam de nome, não saem e não mudam de tipo, com ou sem produto usando (409
`condicao_nome_fixo`; o GET /uso já avisa a lixeira com `bloqueia`); só a grafia pode mudar
("salvado" → "Salvado"). E nenhuma outra condição passa a se chamar como um deles com outra grafia
("Sálvado": 409 `condicao_nome_reservado`). Criar, renomear e excluir as OUTRAS condições continua
como antes (o molde é o dos nomes procurados da Categoria de venda,
services/categorias_venda.NOMES_PROCURADOS).

M-203 (01/12/2026): cada Categoria (tipo de chave 'categoria') pertence a um Centro de custo, como a
Categoria de venda (`produto_cadastros.centro_custo_id`, migration 0537 com a carga das 8):
- POST "": no tipo Categoria, `centro_custo_id` é obrigatório e precisa existir em Cadastros ›
  Centro de custo (qualquer um: não exige a caixinha "Tabela de Preços" nem raiz — Insumos não
  tem). Nos outros tipos o centro é ignorado (fica vazio). O nome segue único no tipo, não por
  centro;
- PATCH: o lápis só troca o nome (o centro não muda por aqui). Sair do tipo Categoria (quando
  permitido) apaga o centro; entrar no tipo Categoria por aqui é recusado com a recusa do Novo
  cadastro sem centro (422 `centro_obrigatorio`, "Escolha o centro de custo."; sem texto novo),
  depois da trava de uso da Cor e da Condição (o 409 `cor_em_uso`/`condicao_em_uso` de antes) e
  antes de a Tag de envio em uso pedir confirmação. A tela não oferece Categoria nesse lápis;
- GET "": `centro_custo` (nome) e `centro_custo_id` em cada Categoria (vazios sem centro);
- GET /listas: `categorias` segue só os nomes (o ERP lê assim) e entra `categorias_centro` (nome
  da categoria, `centro_custo_id` e `centro_custo`), para o menu do Produtos 2.

M-208 (01/12/2026, migration 0538 com a carga dos 8 kits e dos 16 modelos): os tipos "Composição"
(chave 'composicao') e "Modelo" (chave 'modelo'), as sub-abas "Produtos composição" e "Produtos
modelo" (Tabela "Produtos 2"):
- POST "": `centro_custo_id` obrigatório nos dois (qualquer centro que exista em Cadastros › Centro
  de custo, mesmo sem a caixinha "Tabela de Preços"), com as recusas da Categoria (422
  `centro_obrigatorio`, 404 `centro_nao_encontrado`); na Composição, `estrutura` (texto livre,
  pode ficar vazia; espaços sobrando saem). O nome é único POR CENTRO (409 `nome_repetido`, a
  mensagem de hoje); nos tipos de antes segue único POR TIPO;
- PATCH (lápis): troca o nome e, na Composição, a `estrutura` (mandada = troca; vazia = apaga); o
  centro não muda por aqui. Entrar num desses tipos pelo lápis é recusado como entrar na
  Categoria (422 `centro_obrigatorio`); sair deles confere o uso, como a Cor;
- M-210 (migration 0539): em uso num produto (`produto_regras.composicao_id` /
  `produto_modelo_id`, contados no DaVinci) NÃO sai nem muda de tipo (409 `composicao_em_uso` /
  `modelo_em_uso`, com quantos usam; o GET /uso já avisa a lixeira com `bloqueia`; o FK RESTRICT
  da 0539 segura a corrida); renomear pode (o produto guarda o id). Revisão de 01/12/2026: a
  composição RECONHECIDA pelo código (não gravada no produto, mas é a que ele mostra) também conta
  como uso — os kits do ERP (catalog/usage?kits=1: código, linha e categoria, o que a lista manda)
  que a mostram no centro que vale (services/produto_regras.bases_com_composicao_reconhecida), por
  código sem a tag, somados aos que a escolheram. Sem resposta do ERP, a lixeira da Composição com
  estrutura é recusada como a da Categoria (503 `erp_indisponivel`): sem conferir, não dá para
  garantir que nenhum kit perde a composição. O lápis que troca a estrutura não confere uso (o
  pedido deixa trocar);
- GET "": `centro_custo`, `centro_custo_id` e `estrutura` (só na Composição) em cada linha, por
  centro e nome em A–Z com o número na ordem (Kit 1 … Kit 8; M1 … M6, ME1, ME2, P1 … P8);
- GET /composicoes e GET /modelos (os menus do cadastro do Produtos 2, no molde de /cores e
  /condicoes; qualquer pessoa logada e ativa): `id`, `nome`, `centro_custo_id`, `centro_custo` e
  `estrutura` de cada um, por centro e nome (A–Z com o número na ordem); `?centro_custo_id=`
  filtra um centro. GET /listas traz as mesmas duas listas (`composicoes` e `modelos`).
- Cadastros › Centro de custo: o centro com composição ou modelo ligado não sai (o uso conta).

M-361 (03/12/2026): a "Cidade" de cada Tag de envio, só cadastro (services/tag_cidade). Sem a tabela
da migration 0556 no banco, tudo como antes (sem cidade):
- GET "": `cidade` nas linhas de Tag de envio (null nos outros cadastros) e `tag_com_cidade` (a
  tabela está no banco: a tela só mostra a coluna e o campo com true);
- M-869 (14/12/2026): o "Fornecedor" de cada Tag de envio, no mesmo molde (services/tag_fornecedor;
  sem a tabela da migration 0646, tudo como antes): GET "" traz `fornecedor_id` e `fornecedor_nome`
  nas linhas de Tag de envio e `tag_com_fornecedor`; POST "" e PATCH aceitam `fornecedor_id` (um
  fornecedor de Cadastros › Financeiro › Fornecedor, ou null; outro id: 422 fornecedor_invalido);
  GET /fornecedores devolve a lista do campo (id e nome, A–Z) com a permissão do próprio cadastro.
- M-1105 (18/12/2026): a "Empresa pagadora" da Tag de envio, na mesma linha do fornecedor: GET ""
  traz `company_id` e `empresa_nome` nas linhas de Tag de envio; POST "" e PATCH aceitam
  `company_id` (uma empresa de Cadastros › Empresas, ou null; outro id: 422 empresa_invalida).
- POST "" e PATCH: `cidade` (texto ou null), só na Tag de envio (ignorada nos outros tipos); mais de
  60 letras ou outro tipo de valor: 422. No PATCH, ausente não mexe. Vai na mesma transação do nome.

M-357 (03/12/2026, migration 0557): a Tag de envio no Flex de alguma conta (a escolhida em Cadastros
› Contas ou a em uso) NÃO sai nem muda de tipo, mesmo confirmando (409 `tag_no_flex`, com as contas;
o GET /uso já avisa a lixeira com `bloqueia`; o FK RESTRICT segura a corrida). Renomear pode (a
conta guarda o id).

M-463 (04/12/2026, migration 0567): a Tag de envio escolhida no cadastro de algum produto também NÃO
sai nem muda de tipo, mesmo confirmando (409 `tag_no_produto`, com os códigos); renomear pode. GET
/listas: `tags_produtos` = {código sem tag: tag} (services/produto_tag_envio).

M-551 (06/12/2026, pedido do dono): excluir vários de uma vez nas sub-abas Produtos categoria,
condições, cor, composição, modelo e Tag de envio (a peça comum da M-550, services/excluir_varios).
- POST /excluir-varios (só administrador, como o DELETE): `tipo_id` (a sub-aba) e os ids marcados,
  até 1.000. Cada id passa pela MESMA exclusão de um item (`_excluir_um`, que o DELETE também usa):
  id de outro tipo é recusado; Categoria de venda e Tipo de conta ficam fora (a Categoria de venda
  segue com a lixeira dela, que transfere); tipo sem sub-aba também. Não é tudo ou nada: cada item
  sai inteiro ou não sai, e os recusados voltam com a frase de hoje. Com `so_conferir`, só lê e
  devolve o uso de cada um para a janela ("em uso em 3 produtos", "sem uso", "condição fixa do
  sistema"; a tag, também a frase de hoje da contagem).
- O uso da exclusão (de um ou de vários; também o GET /uso) é o de antes MAIS os produtos em
  Excluídos (a base do ERP agora conta os dois, `svc.contagem`; os inativos sempre contaram) e, no
  Modelo, MAIS o Modelo digitado no cadastro com o mesmo nome (`produto_regras.modelo`): nunca
  menos. Renomear e trocar de tipo (o lápis) seguem com o uso de antes. O ERP de antes da M-551
  (contêiner ainda não refeito) não conta os Excluídos: na exclusão vale como ERP fora, como hoje
  (categoria e composição recusadas com "Não consegui conferir…"; a tag só sai confirmada, com
  "Não consegui contar…"); o lápis segue.
- Tag em uso (produtos terminando com ela) não é recusada: o Excluir da janela vale como a
  confirmação de hoje, SÓ para a tag cuja contagem a janela mostrou e com a MESMA contagem
  (`LoteIn.confirmado(id, detalhe=…)`): contagem que mudou volta recusada e segue marcada. A tag no
  Flex ou no cadastro de um produto continua recusada. Novo e Salvado nunca saem (a trava de hoje).
- O Histórico fica como hoje: o gatilho registra cada exclusão da pessoa (nada a mais).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, StrictBool, StrictStr
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_active_user, require_admin, require_permission
from app.models import (
    CentroCusto,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    User,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_COMPOSICAO,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_MODELO,
    CHAVE_TAG_ENVIO,
    CHAVES_POR_CENTRO,
    CIDADE_MAX,
    ESTRUTURA_MAX,
    NOME_MAX,
)
from app.services import categorias_venda as cv
from app.services import categorias_venda_lote as cv_lote
from app.services import (
    centros_custo,
    financeiro_contas,
    store_info_flex,
    tag_cidade,
    tag_fornecedor,
)
from app.services import produto_cadastros as svc
from app.services import produto_composicao as pcomp
from app.services import produto_condicao as pcond
from app.services import produto_regras as pregras
from app.services import produto_tag_envio as ptag
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote
from app.services.pricing.custo_total import recalcular_contas_da_raiz

router = APIRouter(prefix="/api/produto-cadastros", tags=["produto_cadastros"])

_view = require_permission("cadastro_produtos", "view")

# M-89: os nomes da coluna "Tabela".
TABELA_PRODUTOS2 = "Estoque"
TABELA_CONTAS = "Contas"  # o tipo Categoria de venda; cada linha diz qual: "Contas Celular"…
TABELA_LOJAS = "Cadastros › Contas"  # Tipo de conta (M-181: só "Contas" repetiria a de cima)


def tabela_contas(centro_nome: str) -> str:
    """A tabela da aba Contas de um centro de custo: "Contas Celular", "Contas Eletro"…"""
    return f"{TABELA_CONTAS} {centro_nome}"


# ---------------------------------------------------------------- formatos


class TipoOut(BaseModel):
    id: UUID
    nome: str
    chave: str | None
    # M-89: a tabela do tipo ("Produtos 2", "Contas" ou "Lojas").
    tabela: str | None = TABELA_PRODUTOS2


class CadastroOut(BaseModel):
    id: UUID
    tipo_id: UUID
    tipo_nome: str
    tipo_chave: str | None
    nome: str
    # M-75: só nas linhas de Categoria de venda (nas outras: None / True). M-203: também nas de
    # Categoria (o nome do centro gravado nela; None sem centro).
    centro_custo: str | None = None
    # M-203: o id do centro da Categoria (None nos outros tipos e na Categoria sem centro). M-208:
    # também na Composição e no Modelo (onde é obrigatório).
    centro_custo_id: UUID | None = None
    # M-208: a estrutura da Composição ("+a001"; None vazia e nos outros tipos).
    estrutura: str | None = None
    ativa: bool = True
    # M-89: a coluna "Tabela".
    tabela: str | None = TABELA_PRODUTOS2
    # M-322: só nas linhas de Categoria de venda (true/false); null nos outros cadastros.
    obedece_margem_minima: bool | None = None
    # M-361: só nas linhas de Tag de envio ("Saltinho"); null sem cidade e nos outros cadastros.
    cidade: str | None = None
    # M-869: só nas linhas de Tag de envio (o fornecedor do armazém); null sem fornecedor.
    fornecedor_id: UUID | None = None
    fornecedor_nome: str | None = None
    # M-1105: só nas linhas de Tag de envio (a Empresa pagadora: id e apelido); null sem empresa.
    company_id: UUID | None = None
    empresa_nome: str | None = None


class FornecedorOut(BaseModel):
    """M-869: uma opção do campo Fornecedor da Tag de envio."""

    id: UUID
    nome: str


class CentroCustoOut(BaseModel):
    id: UUID
    nome: str
    # M-76: só Celular, Eletro e Mala (os centros com raiz em Segmentos) recebiam categoria de
    # venda; desde a M-153, todo centro marcado na caixinha "Tabela de Preços" (o menu da tela só
    # mostra esses).
    aceita_categoria: bool = True
    # M-89: a tabela do "Novo cadastro" ("Contas Celular"…); None no centro sem raiz, que não tem
    # tabela na aba Contas.
    tabela: str | None = None


class ListaOut(BaseModel):
    tipos: list[TipoOut]
    cadastros: list[CadastroOut]
    # O menu do "Novo cadastro" de Categoria de venda: M-75 eram as raízes de Segmentos; desde a
    # M-76, a lista de Cadastros › Centro de custo (id = centros_custo.id).
    centros_custo: list[CentroCustoOut] = []
    # M-361: a tabela das cidades já está no banco? (a tela só mostra a Cidade com true)
    tag_com_cidade: bool = False
    # M-869: a tabela dos fornecedores já está no banco? (a tela só mostra o Fornecedor com true)
    tag_com_fornecedor: bool = False


class CategoriaCentroOut(BaseModel):
    """M-203: uma Categoria e o centro de custo dela (None sem centro)."""

    nome: str
    centro_custo_id: UUID | None = None
    centro_custo: str | None = None


class CadastroDoCentroOut(BaseModel):
    """M-208: uma Composição ou um Modelo, com o centro de custo (os menus do Produtos 2)."""

    id: UUID
    nome: str
    centro_custo_id: UUID | None = None
    centro_custo: str | None = None
    # Só na Composição ("+a001", como foi gravada; None vazia e no Modelo).
    estrutura: str | None = None


class ComposicoesOut(BaseModel):
    """M-208: as Composições, por centro e nome (A–Z com o número na ordem)."""

    composicoes: list[CadastroDoCentroOut]


class ModelosOut(BaseModel):
    """M-208: os Modelos, por centro e nome (A–Z com o número na ordem)."""

    modelos: list[CadastroDoCentroOut]


class ListasFiltroOut(BaseModel):
    categorias: list[str]
    tags_envio: list[str]
    # M-203: as mesmas categorias (A–Z) com o centro de custo de cada uma — o menu Categoria do
    # Produtos 2. `categorias` continua só os nomes (o ERP lê assim).
    categorias_centro: list[CategoriaCentroOut] = []
    # M-208: as Composições e os Modelos (os mesmos de GET /composicoes e GET /modelos).
    composicoes: list[CadastroDoCentroOut] = []
    modelos: list[CadastroDoCentroOut] = []
    # M-463: a Tag de envio escolhida em cada produto sem tag no código ({"z0218": ".dv"}).
    tags_produtos: dict[str, str] = {}


class CorOut(BaseModel):
    id: UUID
    nome: str


class CoresOut(BaseModel):
    """M-107: as cores do tipo "Cor", em ordem alfabética (lista vazia sem nenhuma)."""

    cores: list[CorOut]


class CondicaoOut(BaseModel):
    id: UUID
    nome: str


class CondicoesOut(BaseModel):
    """M-122: as condições do tipo "Condição", em ordem alfabética (lista vazia sem nenhuma)."""

    condicoes: list[CondicaoOut]


class UsoOut(BaseModel):
    regra: str | None
    produtos: int | None
    bloqueia: bool
    mensagem: str | None


class DestinoOut(BaseModel):
    id: UUID
    nome: str


class UsoVendaOut(UsoOut):
    """M-90: a lixeira da Categoria de venda. `produtos` = os da Tabela de Preços (a tabela dela);
    em uso (`precisa_destino`), `mensagem` é o quadro vermelho e a tela pede o destino entre
    `destinos` (as outras ativas do mesmo centro). `produtos_tela_produtos` (products.segment_id)
    não trava: vão junto para o destino ou ficam sem segmento. `avisos`: frases da confirmação
    simples (nome reservado; produtos da tela Produtos que ficam sem segmento).
    M-91: `sobem` = as categorias que andam uma posição na aba Contas (vazia se for a última) e
    `contas_centro` = em quantas contas do centro a margem/frete dela são apagados."""

    contas: int = 0
    produtos_tela_produtos: int = 0
    precisa_destino: bool = False
    destinos: list[DestinoOut] = []
    centro_custo: str | None = None
    avisos: list[str] = []
    sobem: list[str] = []
    contas_centro: int = 0


class TipoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=200)


class CadastroIn(BaseModel):
    tipo_id: UUID
    nome: str = Field(min_length=1, max_length=200)
    # M-203: obrigatório no tipo Categoria; M-208: também na Composição e no Modelo; ignorado nos
    # outros.
    centro_custo_id: UUID | None = None
    # M-208: só na Composição (texto livre; vazio = sem estrutura); ignorada nos outros tipos.
    estrutura: str | None = Field(default=None, max_length=ESTRUTURA_MAX)
    # M-361: só na Tag de envio (vazia ou null = sem cidade); ignorada nos outros tipos. O tamanho
    # é conferido sem os espaços das pontas (_cidade).
    cidade: StrictStr | None = None
    # M-869: só na Tag de envio (null = sem fornecedor); ignorado nos outros tipos.
    fornecedor_id: UUID | None = None
    # M-1105: só na Tag de envio (null = sem Empresa pagadora); ignorada nos outros tipos.
    company_id: UUID | None = None


class CadastroPatch(BaseModel):
    tipo_id: UUID | None = None
    nome: str | None = Field(default=None, min_length=1, max_length=200)
    # M-208: só na Composição; mandada troca (vazia apaga), não mandada fica como está.
    estrutura: str | None = Field(default=None, max_length=ESTRUTURA_MAX)
    # M-361: só na Tag de envio; mandada troca (vazia ou null apaga), não mandada fica como está.
    cidade: StrictStr | None = None
    # M-869: só na Tag de envio; mandado troca (null tira), não mandado fica como está.
    fornecedor_id: UUID | None = None
    # M-1105: a Empresa pagadora, só na Tag de envio, com as mesmas regras do fornecedor.
    company_id: UUID | None = None
    confirmar: bool = False


class VendaIn(BaseModel):
    centro_custo_id: UUID
    nome: str = Field(min_length=1, max_length=200)


class VendaPatch(BaseModel):
    """M-322: o nome, a marcação "Obedece a margem mínima" ou os dois. Ausente ou null não mexe.
    A marcação só aceita true ou false (StrictBool: "sim", "true", 1… dão 422)."""

    nome: str | None = Field(default=None, min_length=1, max_length=200)
    obedece_margem_minima: StrictBool | None = None


# ---------------------------------------------------------------- ajudantes


def _nome(bruto: str, o_que: str) -> str:
    nome = svc.normalizar(bruto)
    if not nome:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "nome_vazio", "mensagem": f"Informe o nome do {o_que}."},
        )
    if len(nome) > NOME_MAX:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "nome_longo",
                "mensagem": f"O nome do {o_que} vai até {NOME_MAX} letras.",
            },
        )
    return nome


def _tem_centro(t: ProdutoCadastroTipo) -> bool:
    """Os tipos com centro de custo: Categoria (M-203), Composição e Modelo (M-208)."""
    return t.chave == CHAVE_CATEGORIA or t.chave in CHAVES_POR_CENTRO


def _cadastro_out(
    c: ProdutoCadastro,
    t: ProdutoCadastroTipo,
    centro_nome: str | None = None,
    cidade: str | None = None,
    fornecedor: tuple[UUID, str] | None = None,
    empresa: tuple[UUID, str] | None = None,
) -> CadastroOut:
    """M-203: na Categoria, `centro_nome` é o nome do centro gravado nela (None sem centro). M-208:
    também na Composição e no Modelo; a `estrutura` só na Composição. M-361: a `cidade` só na Tag
    de envio."""
    com_centro = _tem_centro(t)
    return CadastroOut(
        id=c.id,
        tipo_id=t.id,
        tipo_nome=t.nome,
        tipo_chave=t.chave,
        nome=c.nome,
        centro_custo=centro_nome if com_centro else None,
        centro_custo_id=c.centro_custo_id if com_centro else None,
        estrutura=c.estrutura if t.chave == CHAVE_COMPOSICAO else None,
        cidade=cidade if t.chave == CHAVE_TAG_ENVIO else None,
        fornecedor_id=fornecedor[0] if fornecedor and t.chave == CHAVE_TAG_ENVIO else None,
        fornecedor_nome=fornecedor[1] if fornecedor and t.chave == CHAVE_TAG_ENVIO else None,
        company_id=empresa[0] if empresa and t.chave == CHAVE_TAG_ENVIO else None,
        empresa_nome=empresa[1] if empresa and t.chave == CHAVE_TAG_ENVIO else None,
    )


async def _fornecedor(session: AsyncSession, fornecedor_id: UUID | None) -> tuple[UUID, str] | None:
    """M-869: o fornecedor escolhido existe em Cadastros › Financeiro › Fornecedor (422 senão);
    devolve (id, nome), ou None sem fornecedor."""
    if fornecedor_id is None:
        return None
    if not await tag_fornecedor.existe(session, fornecedor_id):
        raise HTTPException(
            422,
            detail={"code": "fornecedor_invalido", "mensagem": tag_fornecedor.FORNECEDOR_INVALIDO},
        )
    return fornecedor_id, await tag_fornecedor.nome_de(session, fornecedor_id) or ""


async def _empresa(session: AsyncSession, company_id: UUID | None) -> tuple[UUID, str] | None:
    """M-1105: a Empresa pagadora escolhida existe em Cadastros › Empresas (422 senão; travada até
    gravar, como na Contas); devolve (id, apelido), ou None sem empresa."""
    if company_id is None:
        return None
    await financeiro_contas.conferir_empresa(session, company_id)
    return company_id, await tag_fornecedor.nome_da_empresa(session, company_id) or ""


def _estrutura(bruta: str | None) -> str | None:
    """M-208: a estrutura da Composição como a pessoa escreveu, sem espaços nas pontas e com um
    espaço só entre as palavras; vazia → None."""
    return svc.normalizar(bruta or "") or None


def _cidade(bruta: str | None) -> str | None:
    """M-361: a Cidade sem os espaços das pontas; vazia → None."""
    cidade = (bruta or "").strip()
    if len(cidade) > CIDADE_MAX:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "cidade_longa",
                "mensagem": f"A cidade vai até {CIDADE_MAX} letras.",
            },
        )
    return cidade or None


def _ordem_da_linha(c: CadastroOut) -> tuple:
    """A ordem da aba: por tipo; na Composição e no Modelo (M-208), por centro e nome em A–Z com o
    número na ordem (Kit 2 antes de Kit 10); nos outros, o nome em A–Z, como antes."""
    if c.tipo_chave in CHAVES_POR_CENTRO:
        return (
            svc.ordem(c.tipo_nome),
            1,
            pcomp.ordem_natural(c.centro_custo),
            pcomp.ordem_natural(c.nome),
        )
    return (svc.ordem(c.tipo_nome), 0, svc.ordem(c.nome), ())


async def _nome_do_centro_da_categoria(session: AsyncSession, cad: ProdutoCadastro) -> str | None:
    """M-203: o nome do centro de custo gravado na categoria (None sem centro). M-208: o mesmo na
    Composição e no Modelo."""
    if cad.centro_custo_id is None:
        return None
    centro = await session.get(CentroCusto, cad.centro_custo_id)
    return centro.nome if centro is not None else None


async def _centro_da_nova_categoria(session: AsyncSession, centro_id: UUID | None) -> CentroCusto:
    """M-203: o centro escolhido no Novo cadastro de uma Categoria. Obrigatório e precisa existir
    em Cadastros › Centro de custo (qualquer um: sem exigir a caixinha "Tabela de Preços" nem
    raiz). As frases são as da Categoria de venda (services/categorias_venda e a tela)."""
    if centro_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "centro_obrigatorio", "mensagem": "Escolha o centro de custo."},
        )
    return await centros_custo.obter(session, centro_id)


def _venda_out(seg: Segment, raiz: Segment, centro_nome: str | None = None) -> CadastroOut:
    """Categoria de venda (M-75): a linha é o próprio segmento filho (id = segments.id). O Centro
    de custo é o nome do cadastro de Centro de custo (M-76) ou, na raiz que não é centro (o
    Catálogo), o nome da raiz. M-89: a Tabela é a do centro na aba Contas ("Contas Celular");
    a raiz que não é centro (o Catálogo) não tem tabela (None)."""
    return CadastroOut(
        id=seg.id,
        tipo_id=cv.TIPO_ID,
        tipo_nome=cv.TIPO_NOME,
        tipo_chave=cv.CHAVE,
        nome=seg.name,
        centro_custo=centro_nome or raiz.name,
        ativa=seg.active,
        tabela=tabela_contas(centro_nome) if centro_nome else None,
        obedece_margem_minima=seg.obedece_margem_minima,
    )


def _tipo_conta_out(centro: CentroCusto) -> CadastroOut:
    """Tipo de conta (M-89): a linha é o próprio centro de custo (id = centros_custo.id)."""
    return CadastroOut(
        id=centro.id,
        tipo_id=centros_custo.TIPO_CONTA_ID,
        tipo_nome=centros_custo.TIPO_CONTA_NOME,
        tipo_chave=centros_custo.CHAVE_TIPO_CONTA,
        nome=centro.nome,
        tabela=TABELA_LOJAS,
    )


async def _nome_do_centro(session: AsyncSession, raiz: Segment) -> str | None:
    """O nome do centro de custo da raiz; None na raiz que não é centro (o Catálogo)."""
    return (await centros_custo.nomes_por_raiz(session)).get(raiz.id)


async def _venda(session: AsyncSession, venda_id: UUID) -> tuple[Segment, Segment]:
    # M-579: o mesmo de antes (404 "Categoria de venda não encontrada."), num lugar só com o lote.
    return await cv_lote.categoria(session, venda_id)


async def _tipo(session: AsyncSession, tipo_id: UUID) -> ProdutoCadastroTipo:
    tipo = await session.get(ProdutoCadastroTipo, tipo_id)
    if tipo is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "tipo_nao_encontrado", "mensagem": "Tipo não encontrado."},
        )
    return tipo


async def _cadastro(session: AsyncSession, cadastro_id: UUID) -> ProdutoCadastro:
    cad = await session.get(ProdutoCadastro, cadastro_id)
    if cad is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail={"code": "cadastro_nao_encontrado", "mensagem": "Cadastro não encontrado."},
        )
    return cad


async def _sem_repetir_tipo(session: AsyncSession, nome: str, menos: UUID | None = None) -> None:
    # Os tipos de id fixo (sem linha em produto_cadastro_tipos) também são nomes ocupados.
    for fixo in (cv.TIPO_NOME, centros_custo.TIPO_CONTA_NOME):
        if svc.igual(nome, fixo):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={"code": "tipo_repetido", "mensagem": f"Já existe o tipo “{fixo}”."},
            )
    q = select(ProdutoCadastroTipo.id).where(func.lower(ProdutoCadastroTipo.nome) == nome.lower())
    if menos is not None:
        q = q.where(ProdutoCadastroTipo.id != menos)
    if (await session.execute(q)).first():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "tipo_repetido", "mensagem": f"Já existe o tipo “{nome}”."},
        )


async def _sem_repetir_nome(
    session: AsyncSession,
    tipo: ProdutoCadastroTipo,
    nome: str,
    menos: UUID | None = None,
    centro_id: UUID | None = None,
) -> None:
    """Nome repetido no tipo (sem olhar maiúsculas). M-208: na Composição e no Modelo, só no
    mesmo centro de custo (`centro_id`)."""
    q = select(ProdutoCadastro.id).where(
        ProdutoCadastro.tipo_id == tipo.id, func.lower(ProdutoCadastro.nome) == nome.lower()
    )
    if tipo.chave in CHAVES_POR_CENTRO:
        q = q.where(
            ProdutoCadastro.centro_custo_id == centro_id
            if centro_id is not None
            else ProdutoCadastro.centro_custo_id.is_(None)
        )
    if menos is not None:
        q = q.where(ProdutoCadastro.id != menos)
    if (await session.execute(q)).first():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "nome_repetido",
                "mensagem": f"Já existe “{nome}” em {tipo.nome}.",
            },
        )


def _repetido(e: IntegrityError) -> HTTPException:
    """A corrida que passa pela pré-checagem: o índice único responde."""
    if is_unique_violation(e):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "nome_repetido", "mensagem": "Esse nome já existe neste tipo."},
        )
    raise e


def _plural(n: int) -> str:
    return "1 produto" if n == 1 else f"{n:,} produtos".replace(",", ".")


async def produtos_com_cor(session: AsyncSession, cor_id: UUID) -> int:
    """M-107: quantos produtos (códigos sem a tag de envio) têm esta cor."""
    return (
        await session.execute(
            select(func.count()).select_from(ProdutoRegra).where(ProdutoRegra.cor_id == cor_id)
        )
    ).scalar_one()


async def produtos_com_tag_envio(session: AsyncSession, tag_id: UUID) -> list[str]:
    """M-463: os códigos (sem tag no fim) com esta Tag de envio no cadastro."""
    codigos = await session.scalars(
        select(ProdutoRegra.sku_base).where(ProdutoRegra.tag_envio_id == tag_id)
    )
    return sorted(codigos)


async def produtos_com_condicao(session: AsyncSession, condicao_id: UUID) -> int:
    """M-122: quantos produtos (códigos sem a tag de envio) têm esta condição marcada."""
    return (
        await session.execute(
            select(func.count())
            .select_from(ProdutoRegraCondicao)
            .where(ProdutoRegraCondicao.condicao_id == condicao_id)
        )
    ).scalar_one()


async def produtos_com_composicao_ou_modelo(
    session: AsyncSession, chave: str, cadastro_id: UUID
) -> int:
    """M-208/M-210: quantos produtos (códigos sem a tag de envio) ESCOLHERAM esta composição
    (`produto_regras.composicao_id`) ou este modelo (`produto_regras.produto_modelo_id`)."""
    coluna = (
        ProdutoRegra.composicao_id if chave == CHAVE_COMPOSICAO else ProdutoRegra.produto_modelo_id
    )
    return (
        await session.execute(
            select(func.count()).select_from(ProdutoRegra).where(coluna == cadastro_id)
        )
    ).scalar_one()


async def produtos_com_modelo_na_exclusao(
    session: AsyncSession, cadastro_id: UUID, nome: str
) -> int:
    """M-551: quantos produtos usam o modelo na exclusão — os que o ESCOLHERAM
    (`produto_modelo_id`) mais os que têm o Modelo DIGITADO no cadastro com o mesmo nome
    (`produto_regras.modelo`, sem olhar maiúsculas nem os espaços: o digitado guarda os do meio
    como a pessoa pôs, "M2  Lisa", e o nome do cadastro tem um só, como `svc.normalizar`). Cada
    produto conta uma vez."""
    alvo = svc.normalizar(nome).lower()
    digitado = func.lower(func.btrim(func.regexp_replace(ProdutoRegra.modelo, r"\s+", " ", "g")))
    return (
        await session.execute(
            select(func.count())
            .select_from(ProdutoRegra)
            .where((ProdutoRegra.produto_modelo_id == cadastro_id) | (digitado == alvo))
        )
    ).scalar_one()


async def produtos_com_composicao_reconhecida(
    session: AsyncSession, cadastro: ProdutoCadastro, para_excluir: bool = False
) -> int | None:
    """Revisão M-208/M-210 (01/12/2026): quantos produtos (códigos sem a tag de envio) MOSTRAM esta
    composição reconhecida pelo código (sem escolha gravada). Os kits vêm do ERP (o código, a linha
    da Tabela de Preços e a categoria de cada um); a conta é a da lista do Produtos 2. Composição
    sem estrutura não é reconhecida em nenhum (0, sem perguntar ao ERP); sem resposta do ERP, None.
    """
    if pcomp.normalizar_estrutura(cadastro.estrutura, ()) is None:
        return 0
    uso = await svc.uso_no_erp(kits=True)
    # M-551: na exclusão, também os kits em Excluídos (o ERP que não os conta = sem resposta).
    todos = None if uso is None else svc.contagem(uso, para_excluir)
    if todos is None:
        return None
    itens = [
        pregras.ItemLista(
            sku=str(k["sku"]),
            linha=str(k["pricing_id"]) if k.get("pricing_id") else None,
            categoria=str(k["category"]) if k.get("category") else None,
        )
        for k in todos.get("kits") or []
        if isinstance(k, dict) and k.get("sku")
    ]
    return len(await pregras.bases_com_composicao_reconhecida(session, itens, cadastro.id))


def _msg_composicao_sem_erp(nome: str) -> str:
    """A frase da Categoria sem resposta do ERP, com a composição."""
    return (
        "Não consegui conferir na base da tela Estoque quantos produtos usam a composição "
        f"“{nome}”. Nada foi mudado; tente de novo em instantes."
    )


def _msg_composicao_ou_modelo_em_uso(chave: str, n: int, nome: str) -> str:
    """M-208: a frase da Cor, com a composição ou o modelo."""
    verbo = "usa" if n == 1 else "usam"
    if chave == CHAVE_COMPOSICAO:
        return (
            f"{_plural(n)} {verbo} a composição “{nome}”. Troque a composição desses produtos "
            "antes: nenhum produto pode perder a composição."
        )
    return (
        f"{_plural(n)} {verbo} o modelo “{nome}”. Troque o modelo desses produtos antes: nenhum "
        "produto pode perder o modelo."
    )


def _code_em_uso(chave: str) -> str:
    return "composicao_em_uso" if chave == CHAVE_COMPOSICAO else "modelo_em_uso"


def _msg_condicao_em_uso(n: int, nome: str) -> str:
    return (
        f"{_plural(n)} {'usa' if n == 1 else 'usam'} a condição “{nome}”. Desmarque essa "
        "condição nesses produtos antes: nenhum produto pode perder a condição."
    )


def _msg_condicao_fixa(nome: str) -> str:
    """30/11/2026: por que Novo e Salvado não trocam de nome nem saem."""
    return (
        f"A condição “{nome}” não pode ser renomeada nem excluída: o sistema usa esta condição "
        "pelo nome (é por ele que sabe o que é novo e o que é salvado, e a Devolução marca "
        "sozinha). Para outro nome, crie uma condição nova."
    )


def _conferir_condicao_fixa(tipo: ProdutoCadastroTipo, nome: str) -> None:
    """Novo e Salvado (services/produto_condicao) não deixam de existir no tipo
    Condição: excluir, trocar de tipo ou trocar o nome por outro é recusado, com ou sem uso."""
    if tipo.chave == CHAVE_CONDICAO and pcond.chave_da_condicao(nome):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "condicao_nome_fixo", "mensagem": _msg_condicao_fixa(nome)},
        )


async def _conferir_condicao_reservada(
    session: AsyncSession, tipo: ProdutoCadastroTipo, nome: str, menos: UUID | None = None
) -> None:
    """Nenhuma OUTRA condição passa a ter o nome de uma das duas com outra grafia ("Sálvado",
    que o índice único não vê): o sistema acharia duas com a mesma chave. A primeira (num banco
    sem a carga da 0522) pode ser criada."""
    chave = pcond.chave_da_condicao(nome) if tipo.chave == CHAVE_CONDICAO else None
    if chave is None:
        return
    q = select(ProdutoCadastro.id, ProdutoCadastro.nome).where(ProdutoCadastro.tipo_id == tipo.id)
    if menos is not None:
        q = q.where(ProdutoCadastro.id != menos)
    for _id, existente in (await session.execute(q)).all():
        if pcond.chave_da_condicao(existente) == chave:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "code": "condicao_nome_reservado",
                    "mensagem": (
                        f"Já existe a condição “{existente}”, que o sistema usa pelo nome; "
                        "escolha outro nome."
                    ),
                },
            )


def _msg_tag_no_produto(codigos: list[str], nome: str) -> str:
    """Com os códigos (até 10 e "e mais N"): o produto pode nem existir mais no Estoque."""
    n = max(len(codigos), 1)  # nenhum = o banco barrou e alguém tirou logo depois
    lista = f": {', '.join(codigos[:10])}" if codigos else ""
    mais = f" e mais {n - 10}" if n > 10 else ""
    return (
        f"{_plural(n)} {'usa' if n == 1 else 'usam'} a Tag de envio “{nome}” no cadastro"
        f"{lista}{mais}. Troque a Tag de envio desses produtos antes."
    )


def _tag_no_produto(n: int, mensagem: str | None) -> HTTPException:
    """M-463: a tag de envio está no cadastro de algum produto."""
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={
            "code": "tag_no_produto",
            "produtos": n,
            "mensagem": mensagem,
        },
    )


def _tag_no_flex(mensagem: str | None) -> HTTPException:
    """M-357: a tag de envio está no Flex de alguma conta."""
    return HTTPException(
        status.HTTP_409_CONFLICT, detail={"code": "tag_no_flex", "mensagem": mensagem}
    )


async def _uso(
    tipo: ProdutoCadastroTipo,
    nome: str,
    session: AsyncSession | None = None,
    cadastro_id: UUID | None = None,
    para_excluir: bool = False,
) -> UsoOut:
    """Quantos produtos usam este nome, para os tipos que têm regra.

    M-551: `para_excluir` (a exclusão de um ou de vários e o GET /uso) conta também os produtos em
    Excluídos na base do ERP (Categoria, Tag de envio, kits da Composição) e, no Modelo, o Modelo
    digitado no cadastro com o mesmo nome. Sem ele (renomear, trocar de tipo), o uso de antes."""
    if tipo.chave == CHAVE_COR and session is not None and cadastro_id is not None:
        # M-107: a cor do produto mora no DaVinci, pelo id (não precisa perguntar ao ERP).
        n = await produtos_com_cor(session, cadastro_id)
        return UsoOut(
            regra=CHAVE_COR,
            produtos=n,
            bloqueia=n > 0,
            mensagem=(
                f"{_plural(n)} {'usa' if n == 1 else 'usam'} a cor “{nome}”. Troque a cor "
                "desses produtos antes: nenhum produto pode perder a cor."
            )
            if n
            else None,
        )
    if tipo.chave in CHAVES_POR_CENTRO and session is not None and cadastro_id is not None:
        # M-208/M-210: a composição e o modelo do produto moram no DaVinci, pelo id (como a cor).
        n = await produtos_com_composicao_ou_modelo(session, tipo.chave, cadastro_id)
        if tipo.chave == CHAVE_MODELO and para_excluir:
            # M-551: e o Modelo digitado no cadastro com o mesmo nome (nunca menos).
            n = await produtos_com_modelo_na_exclusao(session, cadastro_id, nome)
        cad = await session.get(ProdutoCadastro, cadastro_id)
        if tipo.chave == CHAVE_COMPOSICAO and cad is not None:
            # Revisão 01/12/2026: e os kits que a mostram reconhecida pelo código (sem escolha).
            reconhecidos = await produtos_com_composicao_reconhecida(session, cad, para_excluir)
            if reconhecidos is None:
                return UsoOut(
                    regra=tipo.chave,
                    produtos=None,
                    bloqueia=True,
                    mensagem=_msg_composicao_sem_erp(nome),
                )
            n += reconhecidos
        return UsoOut(
            regra=tipo.chave,
            produtos=n,
            bloqueia=n > 0,
            mensagem=_msg_composicao_ou_modelo_em_uso(tipo.chave, n, nome) if n else None,
        )
    if tipo.chave == CHAVE_CONDICAO and session is not None and cadastro_id is not None:
        # M-122: a condição do produto mora no DaVinci, pelo id (como a cor).
        n = await produtos_com_condicao(session, cadastro_id)
        if pcond.chave_da_condicao(nome):
            # 30/11/2026: Novo e Salvado não saem nem com zero produtos (a lixeira só
            # avisa, sem Excluir).
            return UsoOut(
                regra=CHAVE_CONDICAO, produtos=n, bloqueia=True, mensagem=_msg_condicao_fixa(nome)
            )
        return UsoOut(
            regra=CHAVE_CONDICAO,
            produtos=n,
            bloqueia=n > 0,
            mensagem=_msg_condicao_em_uso(n, nome) if n else None,
        )
    if tipo.chave == CHAVE_CATEGORIA:
        uso = await svc.uso_no_erp()
        # M-551: na exclusão, a contagem com os Excluídos (None = o ERP não contou).
        contagem = None if uso is None else svc.contagem(uso, para_excluir)
        if contagem is None:
            return UsoOut(
                regra=CHAVE_CATEGORIA,
                produtos=None,
                bloqueia=True,
                mensagem=(
                    "Não consegui conferir na base da tela Estoque quantos produtos usam a "
                    f"categoria “{nome}”. Nada foi mudado; tente de novo em instantes."
                ),
            )
        n = svc.produtos_na_categoria(contagem, nome)
        return UsoOut(
            regra=CHAVE_CATEGORIA,
            produtos=n,
            bloqueia=n > 0,
            mensagem=(
                f"{_plural(n)} {'usa' if n == 1 else 'usam'} a categoria “{nome}”. Troque a "
                "categoria desses produtos antes: nenhum produto pode perder a categoria."
            )
            if n
            else None,
        )
    if tipo.chave == CHAVE_TAG_ENVIO:
        if session is not None and cadastro_id is not None:
            # M-357: a tag no Flex de alguma conta não sai.
            contas = await store_info_flex.contas_com_a_tag(session, cadastro_id, nome)
            if contas:
                return UsoOut(
                    regra=CHAVE_TAG_ENVIO,
                    produtos=None,
                    bloqueia=True,
                    mensagem=store_info_flex.mensagem_em_uso(nome, contas),
                )
            # M-463: nem a escolhida no cadastro de algum produto.
            codigos = await produtos_com_tag_envio(session, cadastro_id)
            if codigos:
                return UsoOut(
                    regra=CHAVE_TAG_ENVIO,
                    produtos=len(codigos),
                    bloqueia=True,
                    mensagem=_msg_tag_no_produto(codigos, nome),
                )
        uso = await svc.uso_no_erp([nome])
        contagem = None if uso is None else svc.contagem(uso, para_excluir)
        n = None if contagem is None else svc.produtos_com_tag(contagem, nome)
        if n is None:
            msg = f"Não consegui contar quantos produtos terminam com “{nome}”."
        elif n:
            msg = f"{_plural(n)} {'termina' if n == 1 else 'terminam'} com “{nome}”."
        else:
            msg = None
        return UsoOut(regra=CHAVE_TAG_ENVIO, produtos=n, bloqueia=False, mensagem=msg)
    return UsoOut(regra=None, produtos=None, bloqueia=False, mensagem=None)


async def _pode_tirar(
    tipo: ProdutoCadastroTipo,
    nome: str,
    confirmar: bool,
    session: AsyncSession | None = None,
    cadastro_id: UUID | None = None,
    *,
    para_excluir: bool = False,
    uso: UsoOut | None = None,
) -> None:
    """O nome deixa de existir no tipo (excluir, renomear, trocar de tipo): confere o uso.

    M-551: `para_excluir` = o uso da exclusão (com Excluídos; ver `_uso`); `uso` = o já lido pela
    exclusão de vários (a MESMA contagem que decidiu se a tag está confirmada)."""
    # 30/11/2026: Novo e Salvado não saem (antes do uso: nem vale desmarcar nos produtos).
    _conferir_condicao_fixa(tipo, nome)
    if uso is None:
        uso = await _uso(tipo, nome, session, cadastro_id, para_excluir=para_excluir)
    if uso.regra == CHAVE_COR and uso.bloqueia:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "cor_em_uso", "produtos": uso.produtos, "mensagem": uso.mensagem},
        )
    if uso.regra in CHAVES_POR_CENTRO and uso.bloqueia:
        if uso.produtos is None:
            # Revisão 01/12/2026: a Composição sem resposta do ERP (como a Categoria).
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "erp_indisponivel", "mensagem": uso.mensagem},
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": _code_em_uso(uso.regra),
                "produtos": uso.produtos,
                "mensagem": uso.mensagem,
            },
        )
    if uso.regra == CHAVE_CONDICAO and uso.bloqueia:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "condicao_em_uso",
                "produtos": uso.produtos,
                "mensagem": uso.mensagem,
            },
        )
    if uso.regra == CHAVE_CATEGORIA and uso.bloqueia:
        if uso.produtos is None:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "erp_indisponivel", "mensagem": uso.mensagem},
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "categoria_em_uso",
                "produtos": uso.produtos,
                "mensagem": uso.mensagem,
            },
        )
    if uso.regra == CHAVE_TAG_ENVIO and uso.bloqueia:
        if uso.produtos:
            raise _tag_no_produto(uso.produtos, uso.mensagem)
        raise _tag_no_flex(uso.mensagem)
    if uso.regra == CHAVE_TAG_ENVIO and (uso.produtos is None or uso.produtos > 0):
        if not confirmar:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "code": "tag_em_uso",
                    "produtos": uso.produtos,
                    "precisa_confirmar": True,
                    "mensagem": uso.mensagem,
                },
            )


# ---------------------------------------------------------------- leitura


@router.get("", response_model=ListaOut)
async def listar(
    _user: Annotated[User, Depends(_view)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ListaOut:
    tipos = list((await session.execute(select(ProdutoCadastroTipo))).scalars())
    por_id = {t.id: t for t in tipos}
    centros = await cv.centros_do_menu(session)
    # M-203: o nome do centro de cada Categoria (todos os centros, com ou sem raiz). M-208: e de
    # cada Composição e Modelo.
    centro_por_id = {c.id: c.nome for c, _raiz in centros}
    # M-361: a cidade de cada Tag de envio.
    tag_com_cidade = await tag_cidade.tabela_existe(session)
    cidade_por_id = await tag_cidade.cidades(session) if tag_com_cidade else {}
    # M-869: o fornecedor de cada Tag de envio.
    tag_com_fornecedor = await tag_fornecedor.tabela_existe(session)
    fornecedor_por_id = await tag_fornecedor.fornecedores(session) if tag_com_fornecedor else {}
    # M-1105: a Empresa pagadora de cada Tag de envio (a mesma tabela).
    empresa_por_id = await tag_fornecedor.empresas(session) if tag_com_fornecedor else {}
    cadastros = [
        _cadastro_out(
            c,
            por_id[c.tipo_id],
            centro_por_id.get(c.centro_custo_id) if c.centro_custo_id is not None else None,
            cidade_por_id.get(c.id),
            fornecedor_por_id.get(c.id),
            empresa_por_id.get(c.id),
        )
        for c in (await session.execute(select(ProdutoCadastro))).scalars()
    ]
    cadastros.sort(key=_ordem_da_linha)
    # M-75: Categoria de venda = os segmentos filhos, por centro de custo (Celular, Eletro,
    # Mala) e na ordem das colunas de margem/frete (cv.listar); o sort estável só encaixa o tipo
    # entre os outros. M-89: só as das três tabelas de Contas (raiz ligada a um centro de
    # custo); as do Catálogo não aparecem aqui (continuam em Cadastros › Segmentos).
    # M-153: só as dos centros marcados na caixinha "Tabela de Preços" (os fixos e os novos
    # marcados, que têm raiz).
    nomes = {
        raiz.id: c.nome for c, raiz in centros if raiz is not None and centros_custo.marcado(c)
    }
    cadastros += [
        _venda_out(s, raiz, nomes[raiz.id])
        for s, raiz in await cv.listar(session)
        if raiz.id in nomes
    ]
    cadastros.sort(key=lambda c: svc.ordem(c.tipo_nome))
    # M-89: Tipo de conta (tabela Lojas) = os centros de custo com raiz, no fim da lista.
    cadastros += [_tipo_conta_out(c) for c, raiz in centros if raiz is not None]
    tipos_out = [TipoOut(id=t.id, nome=t.nome, chave=t.chave) for t in tipos]
    tipos_out.append(
        TipoOut(id=cv.TIPO_ID, nome=cv.TIPO_NOME, chave=cv.CHAVE, tabela=TABELA_CONTAS)
    )
    tipos_out.sort(key=lambda t: svc.ordem(t.nome))
    tipos_out.append(
        TipoOut(
            id=centros_custo.TIPO_CONTA_ID,
            nome=centros_custo.TIPO_CONTA_NOME,
            chave=centros_custo.CHAVE_TIPO_CONTA,
            tabela=TABELA_LOJAS,
        )
    )
    return ListaOut(
        tipos=tipos_out,
        cadastros=cadastros,
        centros_custo=[
            CentroCustoOut(
                id=c.id,
                nome=c.nome,
                # M-153: só o centro marcado na Tabela de Preços recebe categoria de venda.
                aceita_categoria=raiz is not None and centros_custo.marcado(c),
                tabela=tabela_contas(c.nome) if raiz is not None else None,
            )
            for c, raiz in centros
        ],
        tag_com_cidade=tag_com_cidade,
        tag_com_fornecedor=tag_com_fornecedor,
    )


@router.get("/fornecedores", response_model=list[FornecedorOut])
async def fornecedores_da_tag(
    _user: Annotated[User, Depends(_view)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[FornecedorOut]:
    """M-869: a lista do campo Fornecedor da Tag de envio — os de Cadastros › Financeiro ›
    Fornecedor, de A a Z, só id e nome, com a permissão do próprio cadastro (as rotas do Financeiro
    pedem administrador)."""
    return [FornecedorOut(id=i, nome=n) for i, n in await tag_fornecedor.opcoes(session)]


@router.get("/listas", response_model=ListasFiltroOut)
async def listas_dos_filtros(
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ListasFiltroOut:
    """Os nomes dos filtros Categoria e Tags do Produtos 2 (M-30), em ordem alfabética.
    M-203: `categorias_centro` = as categorias (A–Z) com o centro de custo de cada uma."""
    linhas = (
        await session.execute(
            select(
                ProdutoCadastroTipo.chave,
                ProdutoCadastro.nome,
                ProdutoCadastro.centro_custo_id,
                CentroCusto.nome,
            )
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .outerjoin(CentroCusto, CentroCusto.id == ProdutoCadastro.centro_custo_id)
            .where(ProdutoCadastroTipo.chave.in_((CHAVE_CATEGORIA, CHAVE_TAG_ENVIO)))
        )
    ).all()

    def de(chave: str) -> list[str]:
        return sorted((n for c, n, _cid, _cn in linhas if c == chave), key=svc.ordem)

    categorias_centro = [
        CategoriaCentroOut(
            nome=n,
            centro_custo_id=cid if centro_nome is not None else None,
            centro_custo=centro_nome,
        )
        for c, n, cid, centro_nome in sorted(linhas, key=lambda r: svc.ordem(r[1]))
        if c == CHAVE_CATEGORIA
    ]
    catalogo = await pcomp.carregar(session)
    return ListasFiltroOut(
        categorias=de(CHAVE_CATEGORIA),
        tags_envio=de(CHAVE_TAG_ENVIO),
        categorias_centro=categorias_centro,
        composicoes=_do_centro(catalogo.composicoes.values(), None),
        modelos=_do_centro(catalogo.modelos.values(), None),
        tags_produtos=await ptag.tags_gravadas(session),
    )


def _do_centro(
    cadastros: Iterable[pcomp.CadastroCentro], centro_id: UUID | None
) -> list[CadastroDoCentroOut]:
    """M-208: os cadastros (todos, ou só os do centro `centro_id`), por centro e nome."""
    return [
        CadastroDoCentroOut(
            id=c.id,
            nome=c.nome,
            centro_custo_id=c.centro_custo_id,
            centro_custo=c.centro_custo,
            estrutura=c.estrutura,
        )
        for c in pcomp.ordenados(list(cadastros))
        if centro_id is None or c.centro_custo_id == centro_id
    ]


@router.get("/composicoes", response_model=ComposicoesOut)
async def composicoes(
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
    centro_custo_id: Annotated[UUID | None, Query()] = None,
) -> ComposicoesOut:
    """M-208: o menu do campo Composição do cadastro do Produtos 2 — as composições (tipo de chave
    'composicao'), por centro e nome (A–Z com o número na ordem), lidas agora. Com
    `centro_custo_id`, só as desse centro."""
    catalogo = await pcomp.carregar(session)
    return ComposicoesOut(composicoes=_do_centro(catalogo.composicoes.values(), centro_custo_id))


@router.get("/modelos", response_model=ModelosOut)
async def modelos(
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
    centro_custo_id: Annotated[UUID | None, Query()] = None,
) -> ModelosOut:
    """M-208: o menu do campo Produto modelo do cadastro do Produtos 2 — os modelos (tipo de
    chave 'modelo'), por centro e nome (A–Z com o número na ordem), lidos agora. Com
    `centro_custo_id`, só os desse centro."""
    catalogo = await pcomp.carregar(session)
    return ModelosOut(modelos=_do_centro(catalogo.modelos.values(), centro_custo_id))


@router.get("/cores", response_model=CoresOut)
async def cores(
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CoresOut:
    """M-107: o menu do campo Cor do cadastro do Produtos 2 — só as cores cadastradas aqui (tipo
    de chave 'cor'), em ordem alfabética, lidas agora (cor nova já aparece)."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_COR)
        )
    ).all()
    return CoresOut(
        cores=[CorOut(id=i, nome=n) for i, n in sorted(linhas, key=lambda r: svc.ordem(r[1]))]
    )


@router.get("/condicoes", response_model=CondicoesOut)
async def condicoes(
    _user: Annotated[User, Depends(require_active_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CondicoesOut:
    """M-122: o menu de caixinhas do campo Condição do cadastro do Produtos 2 — só as condições
    cadastradas aqui (tipo de chave 'condicao'), em ordem alfabética (A–Z, sem acento/maiúsculas),
    lidas agora (condição nova já aparece)."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_CONDICAO)
        )
    ).all()
    return CondicoesOut(
        condicoes=[
            CondicaoOut(id=i, nome=n) for i, n in sorted(linhas, key=lambda r: svc.ordem(r[1]))
        ]
    )


@router.get("/{cadastro_id}/uso", response_model=UsoOut)
async def uso(
    cadastro_id: UUID,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UsoOut:
    """Para a tela avisar antes de excluir: quantos produtos usam (e se a exclusão é barrada).
    M-551: o uso da exclusão (com os produtos em Excluídos)."""
    cad = await _cadastro(session, cadastro_id)
    tipo = await _tipo(session, cad.tipo_id)
    return await _uso(tipo, cad.nome, session, cad.id, para_excluir=True)


# ---------------------------------------------------------------- tipos (só admin)


@router.post("/tipos", response_model=TipoOut, status_code=status.HTTP_201_CREATED)
async def criar_tipo(
    body: TipoIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TipoOut:
    nome = _nome(body.nome, "tipo")
    await _sem_repetir_tipo(session, nome)
    tipo = ProdutoCadastroTipo(nome=nome)
    session.add(tipo)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _repetido(e) from e
    return TipoOut(id=tipo.id, nome=tipo.nome, chave=tipo.chave)


@router.patch("/tipos/{tipo_id}", response_model=TipoOut)
async def renomear_tipo(
    tipo_id: UUID,
    body: TipoIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TipoOut:
    tipo = await _tipo(session, tipo_id)
    nome = _nome(body.nome, "tipo")
    await _sem_repetir_tipo(session, nome, menos=tipo.id)
    tipo.nome = nome
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _repetido(e) from e
    return TipoOut(id=tipo.id, nome=tipo.nome, chave=tipo.chave)


# ---------------------------------------------------------------- cadastros (só admin)


@router.post("", response_model=CadastroOut, status_code=status.HTTP_201_CREATED)
async def criar(
    body: CadastroIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CadastroOut:
    tipo = await _tipo(session, body.tipo_id)
    nome = _nome(body.nome, "cadastro")
    # M-361: a Cidade, só na Tag de envio.
    cidade = _cidade(body.cidade)
    grava_cidade = (
        cidade is not None
        and tipo.chave == CHAVE_TAG_ENVIO
        and await tag_cidade.tabela_existe(session)
    )
    # M-869: o Fornecedor, só na Tag de envio. M-1105: e a Empresa pagadora.
    fornecedor = empresa = None
    if (
        (body.fornecedor_id is not None or body.company_id is not None)
        and tipo.chave == CHAVE_TAG_ENVIO
        and await tag_fornecedor.tabela_existe(session)
    ):
        fornecedor = await _fornecedor(session, body.fornecedor_id)
        empresa = await _empresa(session, body.company_id)
    por_centro = tipo.chave in CHAVES_POR_CENTRO
    # M-208: na Composição e no Modelo o centro vem antes (o nome é único no centro).
    centro = await _centro_da_nova_categoria(session, body.centro_custo_id) if por_centro else None
    await _sem_repetir_nome(session, tipo, nome, centro_id=centro.id if centro else None)
    await _conferir_condicao_reservada(session, tipo, nome)
    # M-203: a Categoria nasce com o centro de custo escolhido (os outros tipos, sem centro).
    if tipo.chave == CHAVE_CATEGORIA:
        centro = await _centro_da_nova_categoria(session, body.centro_custo_id)
    centro_nome = centro.nome if centro is not None else None
    cad = ProdutoCadastro(
        tipo_id=tipo.id,
        nome=nome,
        centro_custo_id=centro.id if centro is not None else None,
        # M-208: a estrutura só na Composição.
        estrutura=_estrutura(body.estrutura) if tipo.chave == CHAVE_COMPOSICAO else None,
    )
    session.add(cad)
    try:
        if grava_cidade:
            # M-361: a cidade na mesma transação (o id da tag sai no flush).
            await session.flush()
            await tag_cidade.gravar(session, cad.id, cidade)
        if fornecedor is not None or empresa is not None:
            await session.flush()
            await tag_fornecedor.gravar(
                session,
                cad.id,
                fornecedor[0] if fornecedor else None,
                empresa[0] if empresa else None,
            )
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _repetido(e) from e
    return _cadastro_out(
        cad, tipo, centro_nome, cidade if grava_cidade else None, fornecedor, empresa
    )


@router.patch("/{cadastro_id}", response_model=CadastroOut)
async def editar(
    cadastro_id: UUID,
    body: CadastroPatch,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CadastroOut:
    cad = await _cadastro(session, cadastro_id)
    antes = await _tipo(session, cad.tipo_id)
    depois = await _tipo(session, body.tipo_id) if body.tipo_id else antes
    nome = _nome(body.nome, "cadastro") if body.nome is not None else cad.nome
    # M-208: o lápis da Composição troca também a estrutura (mandada = troca; vazia apaga).
    estrutura = (
        _estrutura(body.estrutura)
        if "estrutura" in body.model_fields_set and depois.chave == CHAVE_COMPOSICAO
        else cad.estrutura
    )
    # M-361: a Cidade da Tag de envio (mandada troca, vazia ou null apaga, ausente fica). Sair do
    # tipo Tag de envio apaga a cidade.
    cidade = _cidade(body.cidade)
    com_cidade = CHAVE_TAG_ENVIO in (antes.chave, depois.chave) and (
        await tag_cidade.tabela_existe(session)
    )
    cidade_atual = await tag_cidade.cidade_de(session, cad.id) if com_cidade else None
    if depois.chave != CHAVE_TAG_ENVIO:
        cidade = None
    elif "cidade" not in body.model_fields_set:
        cidade = cidade_atual
    muda_cidade = com_cidade and cidade != cidade_atual
    # M-869: o Fornecedor da Tag de envio, com as mesmas regras (mandado troca, null tira, ausente
    # fica; sair do tipo Tag de envio tira).
    com_fornecedor = CHAVE_TAG_ENVIO in (antes.chave, depois.chave) and (
        await tag_fornecedor.tabela_existe(session)
    )
    fornecedor_atual = (
        await tag_fornecedor.fornecedor_de(session, cad.id) if com_fornecedor else None
    )
    if depois.chave != CHAVE_TAG_ENVIO:
        fornecedor_id = None
    elif "fornecedor_id" not in body.model_fields_set:
        fornecedor_id = fornecedor_atual
    else:
        fornecedor_id = body.fornecedor_id
    muda_fornecedor = com_fornecedor and fornecedor_id != fornecedor_atual
    if muda_fornecedor and fornecedor_id is not None:
        await _fornecedor(session, fornecedor_id)
    # M-1105: a Empresa pagadora da Tag de envio, com as mesmas regras do Fornecedor.
    empresa_atual = await tag_fornecedor.empresa_de(session, cad.id) if com_fornecedor else None
    if depois.chave != CHAVE_TAG_ENVIO:
        company_id = None
    elif "company_id" not in body.model_fields_set:
        company_id = empresa_atual
    else:
        company_id = body.company_id
    muda_empresa = com_fornecedor and company_id != empresa_atual
    if muda_empresa and company_id is not None:
        await _empresa(session, company_id)

    async def fornecedor_de_agora(valor: UUID | None) -> tuple[UUID, str] | None:
        nome_f = await tag_fornecedor.nome_de(session, valor) if com_fornecedor else None
        return (valor, nome_f) if valor is not None and nome_f is not None else None

    async def empresa_de_agora(valor: UUID | None) -> tuple[UUID, str] | None:
        nome_e = await tag_fornecedor.nome_da_empresa(session, valor) if com_fornecedor else None
        return (valor, nome_e) if valor is not None and nome_e is not None else None

    # M-203: o lápis não muda o centro da Categoria (só o nome). M-208: nem o da Composição e o
    # do Modelo.
    centro_nome = await _nome_do_centro_da_categoria(session, cad)
    if (
        depois.id == antes.id
        and nome == cad.nome
        and estrutura == cad.estrutura
        and not muda_cidade
        and not muda_fornecedor
        and not muda_empresa
    ):
        return _cadastro_out(
            cad,
            antes,
            centro_nome,
            cidade_atual,
            await fornecedor_de_agora(fornecedor_atual),
            await empresa_de_agora(empresa_atual),
        )
    mudou_tipo = depois.id != antes.id
    # 30/11/2026: Novo e Salvado não trocam de nome nem de tipo (o sistema os procura
    # pelo nome). Só a grafia passa ("salvado" → "Salvado"): a chave continua a mesma.
    if mudou_tipo or pcond.chave_da_condicao(nome) != pcond.chave_da_condicao(cad.nome):
        _conferir_condicao_fixa(antes, cad.nome)
    await _sem_repetir_nome(session, depois, nome, menos=cad.id, centro_id=cad.centro_custo_id)
    await _conferir_condicao_reservada(session, depois, nome, menos=cad.id)
    # Trocar só maiúsculas ("celular" → "Celular") no mesmo tipo não tira o nome de ninguém.
    # M-107: renomear a cor também não (o produto guarda o id e mostra o nome novo); só sair do
    # tipo Cor confere o uso. M-122: a Condição, igual (o produto guarda o id). M-208: a
    # Composição e o Modelo, igual.
    cor_ou_condicao = antes.chave in (CHAVE_COR, CHAVE_CONDICAO, *CHAVES_POR_CENTRO)
    if cor_ou_condicao and mudou_tipo:
        await _pode_tirar(antes, cad.nome, body.confirmar, session, cad.id)
    if mudou_tipo and _tem_centro(depois):
        # M-203: toda Categoria tem centro de custo e o lápis não escolhe centro (só troca o nome):
        # a mesma recusa do Novo cadastro sem centro (sem texto novo). Vem depois da trava de uso
        # da Cor e da Condição (que barra mesmo confirmando: a resposta delas não muda) e antes de
        # a Tag de envio pedir confirmação (confirmar não adiantaria). M-208: a Composição e o
        # Modelo também têm centro obrigatório: a mesma recusa.
        await _centro_da_nova_categoria(session, None)
    if not cor_ou_condicao and (mudou_tipo or not svc.igual(nome, cad.nome)):
        if mudou_tipo and antes.chave == CHAVE_TAG_ENVIO:
            # M-357: a escolha da tag no Flex de uma conta espera esta troca (e vice-versa).
            preso = select(ProdutoCadastro.id).where(ProdutoCadastro.id == cad.id)
            await session.execute(preso.with_for_update())
        # M-357: só sair do tipo confere o Flex das contas (renomear a tag pode).
        await _pode_tirar(antes, cad.nome, body.confirmar, session if mudou_tipo else None, cad.id)
    cad.tipo_id = depois.id
    cad.nome = nome
    # M-208: a estrutura fica só na Composição.
    cad.estrutura = estrutura if depois.chave == CHAVE_COMPOSICAO else None
    if not _tem_centro(depois):
        # M-203: saiu do tipo Categoria (quando o uso deixou): o centro fica só na Categoria.
        # M-208: e na Composição e no Modelo.
        cad.centro_custo_id = None
        centro_nome = None
    try:
        if muda_cidade:
            # M-361: dentro do try porque a gravação descarrega antes o nome novo (o índice único
            # responde aqui).
            await tag_cidade.gravar(session, cad.id, cidade)
        if muda_fornecedor or muda_empresa:
            await session.flush()
            await tag_fornecedor.gravar(session, cad.id, fornecedor_id, company_id)
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise _repetido(e) from e
    return _cadastro_out(
        cad,
        depois,
        centro_nome,
        cidade if com_cidade else None,
        await fornecedor_de_agora(fornecedor_id),
        await empresa_de_agora(company_id),
    )


async def _excluir_um(
    session: AsyncSession,
    cad: ProdutoCadastro,
    tipo: ProdutoCadastroTipo,
    confirmar: bool,
    uso: UsoOut | None = None,
) -> None:
    """A exclusão de UM cadastro (o DELETE e cada item do POST /excluir-varios, M-551): confere o
    uso da exclusão (`_pode_tirar` com Excluídos), apaga e descarrega — quem chama faz o commit. A
    corrida que passa pela conferência (o FK RESTRICT segura no descarregar) volta como a recusa de
    hoje, com nada apagado."""
    await _pode_tirar(tipo, cad.nome, confirmar, session, cad.id, para_excluir=True, uso=uso)
    chave, nome, cadastro_id = tipo.chave, cad.nome, cad.id  # o rollback expira os objetos
    await session.delete(cad)
    try:
        await session.flush()
    except IntegrityError as e:
        # M-122: a condição foi marcada num produto entre a conferência e a exclusão (o FK
        # RESTRICT da 0522 segura): nada sai.
        await session.rollback()
        if chave in CHAVES_POR_CENTRO and "produto_regras" in str(e.orig):
            # M-210: a composição ou o modelo foi escolhido num produto entre a conferência e a
            # exclusão (o FK RESTRICT da 0539 segura): nada sai.
            n = await produtos_com_composicao_ou_modelo(session, chave, cadastro_id)
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "code": _code_em_uso(chave),
                    "produtos": n,
                    "mensagem": _msg_composicao_ou_modelo_em_uso(chave, max(n, 1), nome),
                },
            ) from e
        if chave == CHAVE_TAG_ENVIO and "tag_envio_id" in str(e.orig):
            # M-463: a tag foi escolhida num produto no meio (o FK RESTRICT da 0567).
            codigos = await produtos_com_tag_envio(session, cadastro_id)
            raise _tag_no_produto(max(len(codigos), 1), _msg_tag_no_produto(codigos, nome)) from e
        if store_info_flex.TABELA in str(e.orig):
            # M-357: a tag foi escolhida no Flex de uma conta no meio (o FK RESTRICT da 0557).
            contas = await store_info_flex.contas_com_a_tag(session, cadastro_id, nome)
            raise _tag_no_flex(store_info_flex.mensagem_em_uso(nome, contas)) from e
        if chave != CHAVE_CONDICAO or "produto_regra_condicoes" not in str(e.orig):
            raise
        n = await produtos_com_condicao(session, cadastro_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "condicao_em_uso",
                "produtos": n,
                "mensagem": _msg_condicao_em_uso(max(n, 1), nome),
            },
        ) from e


@router.delete("/{cadastro_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir(
    cadastro_id: UUID,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    confirmar: Annotated[bool, Query()] = False,
) -> Response:
    cad = await _cadastro(session, cadastro_id)
    tipo = await _tipo(session, cad.tipo_id)
    # M-551: a mesma exclusão de cada item do POST /excluir-varios (o uso com Excluídos).
    await _excluir_um(session, cad, tipo, confirmar)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- excluir vários (M-551)

# As sub-abas que excluem vários de uma vez (a Categoria de venda tem a lixeira dela).
CHAVES_LOTE: tuple[str, ...] = (
    CHAVE_CATEGORIA,
    CHAVE_COMPOSICAO,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_MODELO,
    CHAVE_TAG_ENVIO,
)
DETALHE_CONDICAO_FIXA = "condição fixa do sistema"


class ExcluirVariosIn(LoteIn):
    """M-551: o corpo do lote (ids, confirmados, vistos, so_conferir) e a sub-aba (o tipo)."""

    tipo_id: UUID


def _texto_uso(uso: UsoOut) -> str:
    """O uso de um item, como a janela mostra (e como a confirmação da tag compara)."""
    if uso.produtos is None:
        return "não deu para contar os produtos"
    return f"em uso em {_plural(uso.produtos)}" if uso.produtos else "sem uso"


async def _do_lote(
    session: AsyncSession, tipo_id: UUID, id_: str
) -> tuple[ProdutoCadastro, ProdutoCadastroTipo]:
    """O cadastro marcado e o tipo da sub-aba, conferidos: Categoria de venda e tipos sem sub-aba
    ficam fora; id que não existe, 404; id de outro tipo, recusado."""
    if tipo_id == cv.TIPO_ID:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "categoria_venda_fora",
                "mensagem": "Categoria de venda sai pela lixeira dela, uma de cada vez.",
            },
        )
    tipo = await session.get(ProdutoCadastroTipo, tipo_id)
    if tipo is None or tipo.chave not in CHAVES_LOTE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "tipo_fora_do_lote",
                "mensagem": "Este tipo não exclui vários de uma vez.",
            },
        )
    cad = await _cadastro(session, id_uuid(id_))
    if cad.tipo_id != tipo.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "outro_tipo", "mensagem": f"Não é do tipo {tipo.nome}."},
        )
    return cad, tipo


@router.post("/excluir-varios")
async def excluir_varios(
    body: ExcluirVariosIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """M-551: excluir vários cadastros da sub-aba de uma vez (contrato de services/excluir_varios).
    Cada id: a exclusão de um item de hoje (`_excluir_um`). `so_conferir`: o uso de cada um, sem
    apagar — texto ("em uso em 3 produtos", "sem uso", "condição fixa do sistema"); na tag, objeto
    com `texto` e `aviso` (a frase de hoje da contagem, para o "Excluir mesmo assim?"). O que hoje é
    recusado de cara (tag no Flex ou no cadastro de um produto, uso que não deu para conferir) já
    volta recusado na conferência, com a frase de hoje."""

    async def conferir_um(id_: str) -> str | dict:
        cad, tipo = await _do_lote(session, body.tipo_id, id_)
        if tipo.chave == CHAVE_CONDICAO and pcond.chave_da_condicao(cad.nome):
            return DETALHE_CONDICAO_FIXA
        uso = await _uso(tipo, cad.nome, session, cad.id, para_excluir=True)
        if tipo.chave == CHAVE_TAG_ENVIO:
            if uso.bloqueia:
                # Tag no Flex de uma conta ou no cadastro de um produto: recusada como hoje.
                await _pode_tirar(tipo, cad.nome, True, session, cad.id, uso=uso)
            return {"texto": _texto_uso(uso), "aviso": uso.mensagem}
        if uso.bloqueia and uso.produtos is None:
            # Sem resposta do ERP (Categoria, Composição com estrutura): recusada como hoje.
            await _pode_tirar(tipo, cad.nome, False, session, cad.id, uso=uso)
        return _texto_uso(uso)

    async def fazer_um(id_: str) -> None:
        cad, tipo = await _do_lote(session, body.tipo_id, id_)
        uso: UsoOut | None = None
        confirmar = False
        if tipo.chave == CHAVE_TAG_ENVIO:
            # A confirmação de hoje só para a tag cuja contagem a janela mostrou, e só com a
            # MESMA contagem (a que decide aqui embaixo).
            uso = await _uso(tipo, cad.nome, session, cad.id, para_excluir=True)
            confirmar = body.confirmado(id_, detalhe=_texto_uso(uso))
        await _excluir_um(session, cad, tipo, confirmar, uso=uso)

    async def nomes(ids: list[str]) -> dict[str, str]:
        validos: list[UUID] = []
        for i in ids:
            try:
                validos.append(UUID(i))
            except ValueError:
                continue
        if not validos:
            return {}
        linhas = await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome).where(ProdutoCadastro.id.in_(validos))
        )
        return {str(i): n for i, n in linhas.all()}

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session, nomes=nomes
    )


# ---------------------------------------------------------------- categorias de venda (M-75)
# O mesmo dado da aba Segmentos (segments): o que muda aqui aparece lá, na aba Contas e na
# coluna Tabela da Tabela de Preços › Produtos. Margem Mín, Condição Especial e DUIMP/mensagem
# continuam só na aba Segmentos.


@router.post("/categorias-venda", response_model=CadastroOut, status_code=status.HTTP_201_CREATED)
async def criar_categoria_venda(
    body: VendaIn,
    admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CadastroOut:
    centro, raiz = await cv.centro_para_nova_categoria(session, body.centro_custo_id)
    nome = _nome(body.nome, "cadastro")
    posicao = await cv.conferir_nova(session, raiz, nome)
    seg = Segment(
        user_id=admin.id,
        parent_id=raiz.id,
        name=nome,
        slug=await cv.slug_livre(session, raiz, nome),
        sort_order=posicao,
        active=True,
        # M-322: toda categoria nasce obedecendo à Margem mínima (o VendaIn nem tem o campo: um
        # false no corpo é ignorado). Depois, só o PATCH abaixo muda.
        obedece_margem_minima=True,
    )
    nome_centro = centro.nome  # o rollback abaixo expira os objetos da sessão
    session.add(seg)
    try:
        # Na mesma transação: as contas do centro com o slot{N} vazio passam a apontar
        # para ela (frete "Projetado" da página Margem).
        await cv.preencher_slots(session, raiz, seg)
        # M-86: uma coluna "marg" a mais na aba Contas → o Custo total das contas do centro
        # com Margem mínima é recalculado.
        await recalcular_contas_da_raiz(session, raiz.id)
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        if is_unique_violation(e):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "code": "nome_repetido",
                    "mensagem": (
                        f"Já existe uma categoria de venda com nome parecido em {nome_centro}."
                    ),
                },
            ) from e
        raise
    return _venda_out(seg, raiz, nome_centro)


@router.patch("/categorias-venda/{venda_id}", response_model=CadastroOut)
async def renomear_categoria_venda(
    venda_id: UUID,
    body: VendaPatch,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CadastroOut:
    """O nome, a marcação "Obedece a margem mínima" (M-322) ou os dois (o centro de custo e a
    posição não mudam por aqui). Ausente ou null não mexe. Só a marcação: o nome não é
    conferido. Nome recusado: nada grava (nem a marcação). Inativa também pode.

    Marcação mudou: na mesma transação, depois de gravá-la, o Custo total das contas do centro
    com Margem mínima é recalculado (como ao ativar e desativar na aba Segmentos); erro no
    recálculo: nada grava. Valor igual: não recalcula. Custo total que fica abaixo de Desconto +
    Afiliado/Ads não barra a troca nem muda Desconto, Afiliado e Ads (a aba Contas avisa)."""
    seg, raiz = await _venda(session, venda_id)
    centro_nome = await _nome_do_centro(session, raiz)
    novo_nome: str | None = None
    if body.nome is not None:
        nome = _nome(body.nome, "cadastro")
        if nome != seg.name:
            cv.conferir_troca_de_nome(seg.name, nome)
            await cv.sem_repetir_no_centro(session, raiz, nome, menos=seg.id)
            novo_nome = nome
    flag = body.obedece_margem_minima
    muda_flag = flag is not None and flag != seg.obedece_margem_minima
    if novo_nome is None and not muda_flag:
        return _venda_out(seg, raiz, centro_nome)
    if muda_flag:
        # Duas mudanças no mesmo centro ao mesmo tempo esperam uma pela outra (o recálculo de
        # cada uma vê a marcação da outra), como no ativar/desativar. A trava vem ANTES de
        # qualquer alteração na categoria (nem o nome): raiz → categoria, a mesma ordem de
        # excluir e de ativar/desativar; ao contrário, duas rotas no mesmo centro dão deadlock.
        await cv.travar_centro(session, raiz.id)
        # Relê a categoria já com a trava: outra troca da marcação pode ter gravado enquanto
        # esta esperava (recalcula só se ainda muda). Excluída nesse meio-tempo: 404.
        if await session.get(Segment, seg.id, populate_existing=True) is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "categoria_venda_nao_encontrada",
                    "mensagem": "Categoria de venda não encontrada.",
                },
            )
        muda_flag = flag != seg.obedece_margem_minima
        if novo_nome is None and not muda_flag:
            return _venda_out(seg, raiz, centro_nome)
    if novo_nome is not None:
        seg.name = novo_nome
    if muda_flag and flag is not None:  # muda_flag já garante o não-None (o mypy não sabe)
        seg.obedece_margem_minima = flag
        await session.flush()
        await recalcular_contas_da_raiz(session, raiz.id)
    await session.commit()
    return _venda_out(seg, raiz, centro_nome)


@router.get("/categorias-venda/{venda_id}/uso", response_model=UsoVendaOut)
async def uso_categoria_venda(
    venda_id: UUID,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UsoVendaOut:
    """Para a lixeira avisar antes: o uso na tabela dela, se a exclusão é barrada e, em uso
    (M-90), para quais categorias de venda dá para transferir."""
    seg, raiz = await _venda(session, venda_id)
    uso, bloqueio = await cv.bloqueio_exclusao(session, seg, raiz, pela_lixeira=True)
    precisa_destino = bloqueio is None and uso.em_uso
    opcoes = await cv.destinos(session, seg, raiz) if precisa_destino else []
    if bloqueio is not None:
        mensagem: str | None = bloqueio.mensagem
    elif precisa_destino:
        mensagem = cv.mensagem_em_uso(seg, raiz, uso)
    else:
        mensagem = None
    # M-91: a do meio sai e as seguintes andam uma posição (a janela lista quais).
    sobem, contas_centro = (
        await cv.previa_colunas(session, seg, raiz) if bloqueio is None else ([], 0)
    )
    return UsoVendaOut(
        regra=cv.CHAVE,
        produtos=uso.produtos,
        bloqueia=bloqueio is not None,
        mensagem=mensagem,
        contas=uso.contas,
        produtos_tela_produtos=uso.produtos_cadastro,
        precisa_destino=precisa_destino,
        destinos=[DestinoOut(id=s.id, nome=s.name) for s in opcoes],
        centro_custo=raiz.name,
        avisos=cv.avisos_exclusao(seg, uso) if bloqueio is None else [],
        sobem=sobem,
        contas_centro=contas_centro,
    )


@router.delete("/categorias-venda/{venda_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_categoria_venda(
    venda_id: UUID,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    destino_id: Annotated[UUID | None, Query()] = None,
) -> Response:
    """M-90: em uso na tabela dela, vai com `destino_id` (outra categoria de venda ativa do
    mesmo centro): produtos e contas passam para ela e a categoria sai — tudo num commit só.
    M-91: pode ser a do meio — as seguintes sobem uma posição e a margem/frete de cada conta do
    centro andam junto, no mesmo commit."""
    # M-579: a exclusão de UMA (cv_lote.excluir_uma) é a mesma do lote abaixo.
    await cv_lote.excluir_uma(session, venda_id, destino_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/categorias-venda/excluir-varios")
async def excluir_varias_categorias_venda(
    body: cv_lote.LoteVendaIn,
    _admin: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    """M-579 (Harry 06/12/2026): Cadastros › Categoria de venda exclui várias de uma vez (a peça
    da M-550), com UM destino para os produtos das em uso (`destino_id`; null = "Não
    transferir"). Só administrador, como o DELETE. Cada id passa pelas MESMAS conferências do
    DELETE de hoje (services/categorias_venda_lote.py): sem uso sai; em uso só com o destino (do
    mesmo centro, ativo, fora dos marcados) e com o uso que a janela mostrou; "Não transferir":
    recusada, "em uso: N produtos". `so_conferir`: o centro e o uso de cada uma, sem apagar."""
    return await cv_lote.excluir_varias(session, body)
