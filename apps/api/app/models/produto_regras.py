"""Margem mín, DUIMP padrão e Condição especial POR PRODUTO (M-74, migration 0516).

Pedido M-74 do Harry (26/11/2026): os três valores, que eram só do segmento (Cadastros ›
Segmentos), passam a poder ser preenchidos no cadastro do produto (Produtos 2). Em branco, o
produto continua usando o do segmento, como sempre: no dia em que for ao ar as duas tabelas estão
VAZIAS e nada muda (Margem, robô que segura pedido, nota).

A chave é o `sku_base`: cada peça do código sem a TAG DE ENVIO do fim (a lista "Tag de envio" de
Cadastros › Produtos), em minúsculas (services/produto_regras.sku_base): dg019.ra → dg019;
dg019.ra+a020.ra → dg019+a020; b001.12.sp → b001.12; uaf001m1.110 → uaf001m1.110. O valor vale
para todas as tags da mesma numeração, e o kit tem o seu próprio valor. Tamanho de mala,
capacidade e voltagem continuam na chave (b001.12 e b001.24 são produtos diferentes).

  • `produto_regras` — uma linha por produto, criada no primeiro valor preenchido:
      - `margem_min`: em FRAÇÃO (0,12 = 12%), de 0 a 1. Entra na coluna min_margin da view
        vw_bling_pedidos ANTES do 9% (M-537, migration 0582: a Margem Mín do segmento saiu dali;
        desde a M-506 essa coluna não decide a Margem do pedido);
      - `duimp_padrao`: o texto que vai na nota quando o SKU não tem DUIMP na Importação, antes
        do texto do segmento (até 75 letras, sem "|", como no segmento);
      - `sku`: cópia gerada do `sku_base`, só para o Histórico mostrar o nome do produto (o
        gatilho do Histórico procura a coluna `sku`).
    Apagar o valor (vazio) deixa a coluna NULL: o produto volta a herdar do segmento.
  • `produto_condicoes_especiais` — a Condição especial do produto: período (data do pedido, no
    fuso de São Paulo, os dois dias inclusive) e piso (margem mínima especial, em fração; vazio =
    aprova qualquer margem). Quando o produto tem condição no dia do pedido, vale só a dele; sem
    condição do produto, valiam as do segmento (`segment_special_dates`) até a M-499 (05/12/2026),
    que as tirou: hoje é só a do produto (routers/margens._MARGEM_DATA_ESPECIAL_SQL).

M-73 (26/11/2026, migration 0518): `produto_regras.centro_custo_id`, o Centro de custo do produto
(Cadastros › Centro de custo). Vazio = o departamento do produto, calculado (não copiado).

M-107 (27/11/2026, migration 0521): `produto_regras.cor_id`, a Cor do produto (um nome do tipo
"Cor" de Cadastros › Produtos). Vazio = sem cor: não há cor herdada nem tirada do nome.

M-122 (28/11/2026, migration 0522): `produto_regra_condicoes`, a Condição do produto (nomes do tipo
"Condição" de Cadastros › Produtos: Avulso, Novo, Salvado…). Nasceu aceitando MAIS DE UMA, por isso
é uma tabela própria (uma linha por produto × condição marcada) e não uma coluna de
`produto_regras`; desde a M-201 (30/11/2026) é UMA condição só por produto (ou nenhuma) — a regra
mora no código (services/produto_condicao.gravar_condicoes e marcar_condicao, com a trava por
produto), não num índice do banco; a mesma chave `sku_base` (dg019.ra e dg019.sp têm a mesma
Condição). Nada vem do nome do produto. NÃO é o `condition` do Bling (novo/usado, no ERP) nem a
Condição especial (`produto_condicoes_especiais`, a "Condição de venda" da tela desde a M-123).

M-124 (28/11/2026, migration 0523): as medidas do ANÚNCIO (`comprimento_anuncio_cm`,
`largura_anuncio_cm`, `altura_anuncio_cm`, `peso_anuncio_kg`), a caixa "Anúncio" ao lado da "Real"
no grupo DIMENSÕES. A "Real" continua sendo a medida do ERP (length_cm, width_cm, height_cm,
gross_weight_kg, vindas do Bling), que nada daqui lê nem grava. Vazio = sem medida de anúncio (NÃO
herda o Real). Por enquanto nada lê estas colunas (nem anúncio, frete, nota, Excel ou lista).

M-126 (28/11/2026, migration 0524): `produto_midias`, os quadros "Fotos medidas" e "Fotos salvado"
do cadastro do produto, POR PRODUTO (sku_base) e não pela linha da Tabela de Preços: a pasta de
cada quadro no MEGA, o link dela e a contagem. Os quadros Fotos e Embalagem de hoje continuam na
linha da Tabela de Preços (pricing_products.fotos_*/embalagens_*), sem mudança.

M-142 (28/11/2026, migration 0525): `produto_regras.modelo`, o Modelo DIGITADO no cadastro (vale
quando o certificado do produto não tem número e modelo; services/produto_certificado), e
`produto_sem_certificado`, o código (a família, como a coluna SKU de Importação › Certificações)
que alguém DESMARCOU no menu Certificado do cadastro: fica sem certificado mesmo que a linha da
Tabela de Preços tenha um gravado. A escolha de um certificado continua indo para
`financeiro_suprimento_skus` (a coluna SKU), que nada daqui substitui.

M-143 (28/11/2026, migration 0526): `produto_regras.categoria_venda_id`, a Categoria de venda
guardada NO PRODUTO, só para produto SEM linha na Tabela de Preços (com linha vale a da linha,
`pricing_products.segment_id`, e esta não é lida). Nada de preço, conta, margem, DUIMP, nota ou
envio de preços lê esta coluna: só o cadastro e a lista do Produtos 2.

M-186 (30/11/2026, migration 0533): `produto_regras.ean`, o EAN DIGITADO no cadastro do Produtos 2
(só os algarismos: 8, 12, 13 ou 14, com o dígito verificador GS1 conferido pela rota;
services/produto_ean). Vazio = nada digitado: o cadastro mostra o da linha da Tabela de Preços
(`pricing_products.ean`). Fica só no DaVinci: NÃO é o GTIN do ERP (o da nota), nem a coluna EAN da
Tabela de Preços, nem o dos anúncios; só o cadastro lê.

M-210 (01/12/2026, migration 0539): `produto_regras.composicao_id` e `produto_modelo_id`, a
Composição ESCOLHIDA e o Produto modelo do produto (nomes dos tipos "Composição" e "Modelo" de
Cadastros › Produtos, do centro de custo que vale no produto; a rota confere). FK RESTRICT: em uso
não sai de Cadastros. Sem composição escolhida, vale a reconhecida pelo código, calculada na hora
(services/produto_composicao) e nunca gravada aqui.

M-250 (02/12/2026, migration 0546): `produto_regras.produto_modelo_fabricante`, o "Produto modelo
fabricante" digitado no cadastro do Produtos 2 (texto livre, até 60 letras, sem os espaços das
pontas; vazio = NULL). Só o administrador grava (PUT /api/produto-regras/{sku}). NÃO é o Produto
modelo (`produto_modelo_id`, o menu de Cadastros), nem o Modelo do certificado, nem o modelo da
China da Importação (`china.modelo`, só leitura): nada é copiado de lá.

M-273 (02/12/2026, migration 0550): `produto_regras.ncm`, o NCM do produto (só os 8 algarismos,
não todos zero; CHECK no banco; vazio = NULL). Só o administrador grava (PUT
/api/produto-regras/{sku}, services/produto_ncm). Vale em todas as tags; o kit tem o seu e não
herda das peças. Nada lê esta coluna por enquanto (nem a nota, nem a etiqueta, nem a lista do
Estoque): a nota continua com o NCM do faturador. A carga única da Importação
(services/produto_ncm_carga) só preenche o vazio.
M-278: a nota passa a ler esta coluna só no faturador com "NCM do produto" (desligado em todos ao
publicar) e na conferência do contador — services/nf_ncm, a única porta.
M-292 (02/12/2026, migration 0551): `produto_regras.prioridade_estoque`, a Prioridade de estoque
do produto: a tag de venda SEM o ponto ("sp"; vazio = NULL = sem prioridade), pela mesma chave
sku_base (.sp gravada no a019.ci vale também no a019.pi e no a019.ra). O banco só aceita ci, pi,
ra, sa ou sp (os LOTES_DE_VENDA de services/estoque_familia); quem confere se o produto é simples e
se o número existe ativo na tag escolhida é a rota (services/produto_prioridade). M-293
(02/12/2026): é ela que o robô da prioridade lê para trocar o item do pedido Em aberto
(services/prioridade_estoque._mapa_prioridades, só as preenchidas e sem "+"); a da linha da Tabela
de Preços (`pricing_products.prioridade_estoque`) ficou parada e não vale mais.
M-463 (04/12/2026, migration 0569): o banco aceita também o dv (LOTES_DE_PRIORIDADE).

M-356 (03/12/2026, migration 0555): `produto_prioridade_regras`, as regras de prioridade do produto
(a geral, com a ordem das tags, e as específicas por dia e horário), e `prioridade_regras_registro`,
o que elas mudariam em cada pedido. São tabelas próprias: nada muda em `produto_regras`, e o 1º da
regra geral continua sendo `prioridade_estoque`. O robô da prioridade só troca pelas regras com a
chave em "ativo" (M-367); em "observar" ele registra o que elas mudariam (M-360,
services/prioridade_regras_robo).

M-452 (04/12/2026, migration 0565): `produto_regras.videos_medidas_url`, o link do vídeo de medidas
do produto (https, até 500 letras; vazio = NULL). Só o administrador grava (PUT
/api/produto-regras/{sku}); as fotos continuam em `produto_midias`.

M-463 (04/12/2026, migration 0567): `produto_regras.tag_envio_id`, a Tag de envio do produto cujo
código não termina em tag de Cadastros (z0218 → .dv). No código com tag a coluna é ignorada:
z0218.sp tem a mesma chave e continua .sp. Regras em services/produto_tag_envio.

M-518/M-525/M-530 (06/12/2026, migration 0580): os interruptores `compras` (padrão Não; só produto
Simples, a rota recusa ligar no kit) e `vendas` (padrão Sim, M-530: produto novo nasce na tabela de
Vendas; Simples e kit), pela mesma chave sku_base (todas as tags do número juntas; o kit tem o seu),
e a `garantia_meses` do produto (0 a 120; vazia pode). Produto sem linha nesta tabela é lido com os
padrões (Compras Não, Vendas Sim). `produto_regras_cargas` guarda as cargas GRAVADAS: com a da M-525
gravada, a Garantia e a Categoria de venda do produto passam a valer no lugar das da linha da Tabela
de Preços (services/produto_compras_vendas.carga_vendas_gravada).

M-532 (06/12/2026, migration 0581): `produto_regras.origem_fiscal`, a Origem fiscal do produto: o
Código (0 a 8) de Cadastros › Origem fiscal (models/origem_fiscal; FK RESTRICT), pela mesma chave
sku_base (vale para o código em todas as tags; o kit tem a sua e não herda das peças), guardada e
lida como o NCM (GET/PUT /api/produto-regras, com Histórico). Vazio (NULL) = não gravada: antes da
carga da M-532 ela fica vazia; com a carga gravada (`CARGA_ORIGEM_M532` em `produto_regras_cargas`)
a não gravada é lida como 0 — o produto novo nasce com a 0 (services/produto_origem_fiscal). Nada
da nota lê este campo.

M-549 (06/12/2026, migration 0586): `produto_regras.vendas_desligado_pelo_sistema_em`, a marca de
que foi o SISTEMA que desligou o Vendas (a regra da queima de estoque: categoria de venda que não
obedece à margem mínima com o Disponível do número ≤ 0; services/vendas_queima), e o gatilho que a
apaga quando qualquer outro caminho muda o Vendas.
"""

from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import DDL

from app.models.base import Base

DUIMP_PADRAO_MAX = 75

# FIXOS: a migration 0516 escreve os mesmos textos. A chave pode ter ponto (b001.12): só a tag de
# envio sai dela.
CHECK_SKU_BASE = "sku_base <> '' AND sku_base = lower(sku_base)"
CHECK_MARGEM_MIN = "margem_min BETWEEN 0 AND 1"
CHECK_DUIMP = "strpos(duimp_padrao, '|') = 0"
CHECK_PERIODO = "pedido_ate >= pedido_de"
CHECK_PISO = "piso BETWEEN -1 AND 1"

# M-124 (migration 0523): as medidas do ANÚNCIO, coluna → nome (o do Histórico e o das mensagens de
# recusa). Em cm e kg, com até 3 casas e o mesmo teto das medidas do ERP (core.number: 9.999.999),
# maiores ou iguais a zero. FIXOS: a migration 0523 escreve os mesmos CHECKs.
MEDIDAS_ANUNCIO: dict[str, str] = {
    "comprimento_anuncio_cm": "Comprimento anúncio (cm)",
    "largura_anuncio_cm": "Largura anúncio (cm)",
    "altura_anuncio_cm": "Altura anúncio (cm)",
    "peso_anuncio_kg": "Peso anúncio (kg)",
}
MEDIDA_ANUNCIO_CASAS = 3
MEDIDA_ANUNCIO_MAX = Decimal("9999999.999")


def check_medida_anuncio(coluna: str) -> str:
    return f"{coluna} >= 0"


# M-142 (migration 0525): o Modelo digitado (até 120 letras, como cabe numa etiqueta/nota com folga;
# o modelo das certificações é texto livre e o maior de hoje tem 11).
MODELO_MAX = 120
# M-250 (migration 0546): o Produto modelo fabricante digitado (até 60 letras, sem contar os espaços
# das pontas, que a rota tira).
PRODUTO_MODELO_FABRICANTE_MAX = 60
# M-452 (migration 0565): o link de Vídeos medidas, sem contar os espaços das pontas.
VIDEOS_MEDIDAS_URL_MAX = 500
# M-292 (migration 0551): a Prioridade de estoque, a tag de venda sem o ponto. M-463 (0569): e o dv.
# FIXOS: a 0551 escreve o mesmo tamanho e a 0569 o mesmo CHECK (as tags são os LOTES_DE_PRIORIDADE
# de services/estoque_familia, em ordem A–Z; o teste confere).
PRIORIDADE_ESTOQUE_MAX = 2
PRIORIDADE_ESTOQUE_TAGS = ("ci", "dv", "pi", "ra", "sa", "sp")
CHECK_PRIORIDADE_ESTOQUE = "prioridade_estoque IN ('ci', 'dv', 'pi', 'ra', 'sa', 'sp')"
# M-186 (migration 0533): o EAN digitado, só algarismos (8, 12, 13 ou 14; GTIN-8/12/13/14). A rota
# confere o dígito verificador; o CHECK só garante o formato. FIXO: a migration 0533 escreve o mesmo
# texto.
EAN_MAX = 14
CHECK_EAN = "ean ~ '^([0-9]{8}|[0-9]{12,14})$'"
# M-273 (migration 0550): o NCM do produto, só os 8 algarismos e não todos zero (a rota tira pontos,
# espaços e hífens). FIXO: a migration 0550 escreve o mesmo texto.
NCM_TAMANHO = 8
CHECK_NCM = "ncm ~ '^[0-9]{8}$' AND ncm <> '00000000'"
# M-142: o código sem certificado (a família: sem tag, sem voltagem, sem "+"), como a coluna SKU de
# Importação › Certificações guarda (services/certificacao_produto.familia). FIXO: a migration 0525
# escreve o mesmo texto.
CHECK_FAMILIA = (
    "sku <> '' AND sku = lower(btrim(sku)) AND strpos(sku, '.') = 0 AND strpos(sku, '+') = 0"
)

# M-525 (migration 0580): a Garantia (meses) digitada no produto, de 0 a 120 (0 = sem garantia;
# vazia = não cadastrada). FIXO: a migration 0580 escreve o mesmo texto.
GARANTIA_MESES_MAX = 120
CHECK_GARANTIA_MESES = "garantia_meses BETWEEN 0 AND 120"
# M-525 (migration 0580): o nome da carga da M-525 em `produto_regras_cargas` (o roteiro
# scripts/produto_vendas_carga_m525.py grava o mesmo).
CARGA_VENDAS_M525 = "vendas_m525"

# M-126 (migration 0524): os quadros novos de fotos do cadastro do produto (chave → título).
QUADROS_FOTOS: dict[str, str] = {"medidas": "Fotos medidas", "salvado": "Fotos salvado"}
CHECK_QUADRO = "quadro IN ('medidas', 'salvado')"


class ProdutoRegra(Base):
    __tablename__ = "produto_regras"
    __table_args__ = (
        CheckConstraint(CHECK_SKU_BASE, name="sku_base"),
        CheckConstraint(CHECK_MARGEM_MIN, name="margem_min"),
        CheckConstraint(CHECK_DUIMP, name="duimp_padrao"),
        *(CheckConstraint(check_medida_anuncio(c), name=c) for c in MEDIDAS_ANUNCIO),
        CheckConstraint(CHECK_EAN, name="ean"),
        CheckConstraint(CHECK_NCM, name="ncm"),
        CheckConstraint(CHECK_PRIORIDADE_ESTOQUE, name="prioridade_estoque"),  # M-292
        CheckConstraint(CHECK_GARANTIA_MESES, name="garantia_meses"),  # M-525
    )

    sku_base: Mapped[str] = mapped_column(Text, primary_key=True)
    sku: Mapped[str | None] = mapped_column(Text, Computed("sku_base", persisted=True))
    margem_min: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    duimp_padrao: Mapped[str | None] = mapped_column(String(DUIMP_PADRAO_MAX), nullable=True)
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # M-73 (migration 0518): o Centro de custo escolhido para o produto. Vazio = o departamento
    # do produto, calculado e não copiado (services/produto_regras.centro_herdado). RESTRICT: um
    # centro que algum produto escolheu não sai (a aba Centro de custo já recusa antes).
    centro_custo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("centros_custo.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # M-107 (migration 0521): a Cor do produto (produto_cadastros do tipo de chave 'cor'; o
    # servidor confere o tipo ao gravar). SET NULL: a cor excluída deixa o produto sem cor (a aba
    # Cadastros › Produtos já recusa excluir cor em uso; o SET NULL cobre só a corrida).
    cor_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # M-124 (migration 0523): as medidas do ANÚNCIO (a caixa "Anúncio" do grupo DIMENSÕES). Vazio =
    # sem medida de anúncio; nunca copiadas da medida Real (a do ERP/Bling).
    comprimento_anuncio_cm: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    largura_anuncio_cm: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    altura_anuncio_cm: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    peso_anuncio_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    # M-142 (migration 0525): o Modelo digitado no cadastro. Vazio = sem modelo digitado (o cadastro
    # mostra o da linha da Tabela de Preços). Quando o certificado do produto tem número e modelo, o
    # modelo é o dele e este fica guardado (volta se o certificado sair).
    modelo: Mapped[str | None] = mapped_column(String(MODELO_MAX), nullable=True)
    # M-143 (migration 0526): a Categoria de venda guardada no produto (uma categoria, segmento
    # filho, da tabela de contas do centro de custo que vale no produto). Só vale SEM linha na
    # Tabela de Preços. SET NULL: a categoria excluída por fora da lixeira deixa o produto sem
    # categoria (a lixeira de Cadastros › Produtos a leva para o destino escolhido,
    # services/categorias_venda).
    categoria_venda_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # M-186 (migration 0533): o EAN digitado no cadastro (só algarismos). Vazio = nada digitado (o
    # cadastro mostra o da linha da Tabela de Preços). Não vai para nota, Tabela de Preços nem
    # anúncio.
    ean: Mapped[str | None] = mapped_column(String(EAN_MAX), nullable=True)
    # M-210 (migration 0539): a Composição ESCOLHIDA (tipo de chave 'composicao'; vazia = vale a
    # reconhecida pelo código, que não é gravada) e o Produto modelo (tipo de chave 'modelo'). A
    # rota confere o tipo e o centro de custo. RESTRICT: composição ou modelo em uso não sai (a
    # aba Cadastros recusa antes, dizendo quantos usam; o RESTRICT segura a corrida).
    composicao_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    produto_modelo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # M-250 (migration 0546): o Produto modelo fabricante, texto livre digitado no cadastro (vazio =
    # NULL). Não é o Produto modelo acima nem o modelo da China da Importação (nada é copiado).
    produto_modelo_fabricante: Mapped[str | None] = mapped_column(
        String(PRODUTO_MODELO_FABRICANTE_MAX), nullable=True
    )
    # M-273 (migration 0550): o NCM do produto (8 algarismos; vazio = NULL). A nota só o lê no
    # faturador com "NCM do produto" (M-278, services/nf_ncm); nos outros, o NCM do faturador.
    ncm: Mapped[str | None] = mapped_column(String(NCM_TAMANHO), nullable=True)
    # M-292 (migration 0551): a Prioridade de estoque, a tag de venda sem o ponto ("sp"; vazio =
    # NULL). Vale para o número inteiro; só produto simples grava (a rota confere). M-293: é a que o
    # robô da prioridade lê para trocar o item do pedido Em aberto.
    prioridade_estoque: Mapped[str | None] = mapped_column(
        String(PRIORIDADE_ESTOQUE_MAX), nullable=True
    )
    # M-452 (migration 0565): o link de Vídeos medidas (vazio = NULL).
    videos_medidas_url: Mapped[str | None] = mapped_column(
        String(VIDEOS_MEDIDAS_URL_MAX), nullable=True
    )
    # M-463 (migration 0567): a Tag de envio do código sem tag no fim (tipo de chave 'tag_envio').
    # RESTRICT: a tag escolhida num produto não sai de Cadastros.
    tag_envio_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # M-518 (migration 0580): o interruptor Compras (Sim = o produto aparece na tela Compras). Só
    # produto Simples liga (a rota recusa no kit); padrão Não, também para o produto novo.
    compras: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # M-525/M-530 (migration 0580): o interruptor Vendas (Sim = o produto aparece na tela Vendas),
    # do Simples e do kit; padrão Sim (M-530: produto novo nasce na tabela de Vendas).
    vendas: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # M-525 (migration 0580): a Garantia (meses) digitada no produto, 0 a 120 (vazia = não
    # cadastrada). Só vale depois da carga da M-525 gravada; antes, a da linha da Tabela de Preços.
    garantia_meses: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # M-532 (migration 0581): a Origem fiscal, o Código (0 a 8) de Cadastros › Origem fiscal. Vazia
    # = não gravada (depois da carga da M-532, lida como 0: services/produto_origem_fiscal).
    # RESTRICT: origem que algum produto usa não sai do cadastro.
    origem_fiscal: Mapped[int | None] = mapped_column(
        SmallInteger,
        ForeignKey("origens_fiscais.codigo", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # M-549 (migration 0586): quando o SISTEMA desligou o Vendas (a regra da queima de estoque,
    # services/vendas_queima: categoria que não obedece à margem mínima e Disponível ≤ 0). Vazia =
    # não foi o sistema (ligado, ou desligado por uma pessoa). Só a regra grava; ela só religa quem
    # tem a marca. Qualquer outro caminho que muda o Vendas apaga a marca (o gatilho
    # GATILHO_VENDAS_MARCA, abaixo).
    vendas_desligado_pelo_sistema_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# M-549 (migration 0586): mexer no Vendas por QUALQUER caminho (a tela do Produtos 2, um lote, um
# roteiro, um robô) apaga a marca "desligado pelo sistema": a pessoa decidiu, a regra da queima não
# religa mais (se ela ligar com Disponível ≤ 0, a próxima rodada desliga de novo, com a marca). A
# regra grava as duas colunas juntas (desliga: Não + agora; religa: Sim + vazia), então a marca dela
# fica. FIXOS: a migration 0586 escreve a mesma função e o mesmo gatilho (o teste confere). Nos
# testes o schema nasce do create_all: o `after_create` abaixo cria os dois.
GATILHO_VENDAS_MARCA = "produto_regras_vendas_marca_m549"


def sql_gatilho_vendas_marca(schema: str) -> tuple[str, str]:
    """(a função, o gatilho) no `schema`."""
    funcao = (
        f'CREATE OR REPLACE FUNCTION "{schema}".{GATILHO_VENDAS_MARCA}() RETURNS trigger '
        "LANGUAGE plpgsql AS $$ BEGIN "
        "IF NEW.vendas IS DISTINCT FROM OLD.vendas AND NEW.vendas_desligado_pelo_sistema_em "
        "IS NOT DISTINCT FROM OLD.vendas_desligado_pelo_sistema_em THEN "
        "NEW.vendas_desligado_pelo_sistema_em := NULL; END IF; RETURN NEW; END $$"
    )
    gatilho = (
        f"CREATE TRIGGER {GATILHO_VENDAS_MARCA} BEFORE UPDATE OF vendas "
        f'ON "{schema}".produto_regras FOR EACH ROW '
        f'EXECUTE FUNCTION "{schema}".{GATILHO_VENDAS_MARCA}()'
    )
    return funcao, gatilho


for _comando in sql_gatilho_vendas_marca("%(schema)s"):
    event.listen(ProdutoRegra.__table__, "after_create", DDL(_comando))


class ProdutoRegraCarga(Base):
    """M-525 (migration 0580): uma carga GRAVADA do Produtos 2 (a da M-525, `CARGA_VENDAS_M525`, e,
    desde a M-532, a da Origem fiscal, models/origem_fiscal.CARGA_ORIGEM_M532). A linha entra na
    mesma transação em que a carga grava e sai na mesma em que ela é desfeita: é ela que diz se a
    Garantia e a Categoria de venda já são lidas do produto
    (services/produto_compras_vendas.carga_vendas_gravada) e se a Origem fiscal não gravada já é
    lida como 0 (services/produto_origem_fiscal.carga_gravada). `copia` = a tabela com a cópia de
    antes."""

    __tablename__ = "produto_regras_cargas"
    __table_args__ = (CheckConstraint("nome <> ''", name="nome"),)

    nome: Mapped[str] = mapped_column(Text, primary_key=True)
    copia: Mapped[str] = mapped_column(Text, nullable=False)
    gravada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ProdutoSemCertificado(Base):
    """M-142: um código (a família, como a coluna SKU de Importação › Certificações) que alguém
    DESMARCOU no menu Certificado do cadastro do Produtos 2: o produto fica sem certificado mesmo
    que a linha da Tabela de Preços tenha um gravado (`pricing_products.certificacao_id`). A linha
    sai sozinha quando o código ganha um certificado (no cadastro ou na coluna SKU da
    Certificações, services/certificacao_produto.gravar_skus). Nunca existe para um código que
    está na coluna SKU. `sku` já é o nome que o Histórico lê para mostrar o produto."""

    __tablename__ = "produto_sem_certificado"
    __table_args__ = (CheckConstraint(CHECK_FAMILIA, name="sku"),)

    sku: Mapped[str] = mapped_column(Text, primary_key=True)
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ProdutoCondicaoEspecial(Base):
    __tablename__ = "produto_condicoes_especiais"
    __table_args__ = (
        CheckConstraint(CHECK_SKU_BASE, name="sku_base"),
        CheckConstraint(CHECK_PERIODO, name="periodo"),
        CheckConstraint(CHECK_PISO, name="piso"),
        Index("ix_produto_condicoes_especiais_sku_base", "sku_base"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    sku_base: Mapped[str] = mapped_column(Text, nullable=False)
    sku: Mapped[str | None] = mapped_column(Text, Computed("sku_base", persisted=True))
    pedido_de: Mapped[date] = mapped_column(Date, nullable=False)
    pedido_ate: Mapped[date] = mapped_column(Date, nullable=False)
    piso: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ProdutoRegraCondicao(Base):
    """M-122: uma Condição marcada num produto (a linha existe = marcada; desmarcar apaga a linha).

    RESTRICT na condição: uma condição em uso não sai de Cadastros › Produtos (a tela recusa antes,
    409 `condicao_em_uso`; o RESTRICT segura também a corrida — nenhum produto perde a condição
    sem alguém desmarcar). `sku` é a cópia gerada do sku_base para o Histórico mostrar o produto."""

    __tablename__ = "produto_regra_condicoes"
    __table_args__ = (CheckConstraint(CHECK_SKU_BASE, name="sku_base"),)

    sku_base: Mapped[str] = mapped_column(Text, primary_key=True)
    condicao_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("produto_cadastros.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )
    sku: Mapped[str | None] = mapped_column(Text, Computed("sku_base", persisted=True))
    criado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


# M-356 (migration 0555): as regras de prioridade por produto. FIXOS: a migration 0555 escreve os
# mesmos textos, e a 0569 o das tags (as de PRIORIDADE_ESTOQUE_TAGS; o teste confere).
PRIORIDADE_REGRA_GERAL = "geral"
PRIORIDADE_REGRA_ESPECIFICA = "especifica"
CHECK_PRIORIDADE_REGRA_TIPO = "tipo IN ('geral', 'especifica')"
CHECK_PRIORIDADE_REGRA_TAGS = (
    "cardinality(tags) >= 1 AND tags <@ ARRAY['ci', 'dv', 'pi', 'ra', 'sa', 'sp']::text[]"
)
# A geral não tem dia nem hora; a específica tem os três e uma tag só.
CHECK_PRIORIDADE_REGRA_FORMA = (
    "(tipo = 'geral' AND dias IS NULL AND hora_inicio IS NULL AND hora_fim IS NULL) OR "
    "(tipo = 'especifica' AND dias IS NOT NULL AND hora_inicio IS NOT NULL "
    "AND hora_fim IS NOT NULL AND cardinality(tags) = 1)"
)
CHECK_PRIORIDADE_REGRA_DIAS = (
    "cardinality(dias) >= 1 AND dias <@ ARRAY[0, 1, 2, 3, 4, 5, 6]::smallint[]"
)
CHECK_PRIORIDADE_REGRA_HORARIO = "hora_fim >= hora_inicio"


class ProdutoPrioridadeRegra(Base):
    """M-356: uma regra de prioridade de um produto (pelo número, `sku_base`).

    * `geral` (uma por número, sem dia nem hora): as tags do 2º em diante, em ordem. O 1º da regra
      geral é a própria `produto_regras.prioridade_estoque` e não fica aqui.
    * `especifica`: os dias (0 = segunda … 6 = domingo), das `hora_inicio` às `hora_fim` (hora de
      São Paulo, as duas pontas contam) e uma tag.

    As tags vão sem o ponto, como `produto_regras.prioridade_estoque` ("sp"). Quem grava é a rota
    PUT /api/produto-regras/{sku}/prioridade-regras (services/produto_prioridade_regras, com a
    trava por número); o robô da prioridade só troca por elas com a chave em "ativo" (M-367). `sku`
    é a cópia gerada do sku_base para o Histórico mostrar o produto."""

    __tablename__ = "produto_prioridade_regras"
    __table_args__ = (
        CheckConstraint(CHECK_SKU_BASE, name="sku_base"),
        CheckConstraint(CHECK_PRIORIDADE_REGRA_TIPO, name="tipo"),
        CheckConstraint(CHECK_PRIORIDADE_REGRA_TAGS, name="tags"),
        CheckConstraint(CHECK_PRIORIDADE_REGRA_FORMA, name="forma"),
        CheckConstraint(CHECK_PRIORIDADE_REGRA_DIAS, name="dias"),
        CheckConstraint(CHECK_PRIORIDADE_REGRA_HORARIO, name="horario"),
        Index("ix_produto_prioridade_regras_sku_base", "sku_base"),
        Index(
            "uq_produto_prioridade_regras_geral",
            "sku_base",
            unique=True,
            postgresql_where=text("tipo = 'geral'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    sku_base: Mapped[str] = mapped_column(Text, nullable=False)
    sku: Mapped[str | None] = mapped_column(Text, Computed("sku_base", persisted=True))
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    dias: Mapped[list[int] | None] = mapped_column(ARRAY(SmallInteger), nullable=True)
    hora_inicio: Mapped[time | None] = mapped_column(Time, nullable=True)
    hora_fim: Mapped[time | None] = mapped_column(Time, nullable=True)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class PrioridadeRegraRegistro(Base):
    """M-356: o que as regras de prioridade mudariam em cada pedido. Só o robô da prioridade escreve
    (pedido à parte), uma linha por pedido e produto; fora do Histórico (historico/sql.EXCLUIDAS).

    `sku` é o código do item na 1ª vez que o robô o viu (não a cópia do sku_base, como nas outras
    tabelas daqui); `entrada_em` é a hora em que o pedido entrou, também a da 1ª vez; `tag_hoje` e
    `tag_regras` são a tag em que a conta de hoje e a das regras deixariam o item (com a chave em
    "ativo", a segunda é a tag em que ele ficou), e `regra` é o texto da regra que valeu. No kit,
    `sku_base` é o código inteiro sem as tags."""

    __tablename__ = "prioridade_regras_registro"
    __table_args__ = (Index("ix_prioridade_regras_registro_entrada_em", "entrada_em"),)

    bling_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    sku_base: Mapped[str] = mapped_column(Text, primary_key=True)
    numero: Mapped[str | None] = mapped_column(Text, nullable=True)
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    entrada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tag_hoje: Mapped[str | None] = mapped_column(Text, nullable=True)
    tag_regras: Mapped[str | None] = mapped_column(Text, nullable=True)
    regra: Mapped[str | None] = mapped_column(Text, nullable=True)
    visto_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ProdutoMidia(Base):
    """M-126: um quadro de fotos POR PRODUTO ("Fotos medidas" ou "Fotos salvado"), pelo sku_base
    (dg115.ci e dg115.sp dividem as mesmas fotos). A linha nasce no primeiro envio; sem linha = o
    quadro vazio ("+ Adicionar").

    `pasta_mega` = a pasta do quadro dentro da conta MEGA (services/produto_midias.pasta_padrao no
    primeiro envio; depois fica a gravada), `link_mega` = o link público dela (mega-export),
    `fotos_count`/`videos_count` = a contagem do sidecar (NULL = nunca contado) e
    `midias_contadas_em` = quando (o Histórico ignora esta coluna, como em pricing_products). `sku`
    é a cópia gerada do sku_base para o Histórico mostrar o produto."""

    __tablename__ = "produto_midias"
    __table_args__ = (
        CheckConstraint(CHECK_SKU_BASE, name="sku_base"),
        CheckConstraint(CHECK_QUADRO, name="quadro"),
    )

    sku_base: Mapped[str] = mapped_column(Text, primary_key=True)
    quadro: Mapped[str] = mapped_column(Text, primary_key=True)
    sku: Mapped[str | None] = mapped_column(Text, Computed("sku_base", persisted=True))
    pasta_mega: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_mega: Mapped[str | None] = mapped_column(Text, nullable=True)
    fotos_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    videos_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    midias_contadas_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    atualizado_por: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
