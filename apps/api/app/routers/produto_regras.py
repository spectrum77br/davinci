"""Produtos 2 › cadastro do produto: Margem mín, Condição especial e DUIMP padrão (M-74).

Pedido M-74 do Harry (26/11/2026). Os três valores passam a poder ser POR PRODUTO; em branco, o
produto usa o do segmento (a categoria de venda), como sempre. Guardados no DaVinci (migration
0516, models/produto_regras.py), pela numeração sem a tag de envio (`sku_base`; a tag é a da
lista "Tag de envio" de Cadastros › Produtos): o mesmo valor vale para dg019.ra, dg019.sp…; o kit
tem o seu; b001.12 e b001.24 (tamanhos) são produtos diferentes.

Quem chama é a tela do ERP (Produtos 2), com o login da pessoa (`credentials: 'same-origin'`).
São rotas do DaVinci: não passam pela trava do modo Consulta do ERP, então funcionam nele.

- GET  /api/produto-regras/{sku}: o que está gravado, o que o produto herda quando em branco e
  `pode_editar` (só administrador). Lê quem vê a Tabela de Preços › Produtos
  (`tabela_precos_produtos` view, como a rota de Fotos/Embalagem do mesmo cadastro): a resposta traz
  a margem mínima e a DUIMP do segmento, as condições especiais e a linha da Tabela de Preços, e a
  API é chamada direto, fora do /erp (revisão de 26/11: antes bastava estar logado). M-537
  (06/12/2026): a margem não herda mais nada — `margem_min_herdada` e `margem_min_origem` vêm
  sempre vazios (null).
- PUT  /api/produto-regras/{sku}: só administrador. Grava só os campos enviados; vazio (null ou
  "") volta a herdar. Margem em FRAÇÃO (0,12 = 12%), de 0 a 1; DUIMP com as regras do segmento
  (até 75 letras, sem "|").
- POST   /api/produto-regras/{sku}/condicoes: só administrador. Período (data do pedido) e piso.
- DELETE /api/produto-regras/{sku}/condicoes/{id}: só administrador.

M-73 (26/11/2026): o Centro de custo do produto (`centro_custo_id`, migration 0518) entra no
mesmo GET/PUT. Vazio = o departamento do produto, calculado e não copiado: o da linha da Tabela de
Preços; sem linha, o da categoria. Por isso todas as rotas aceitam, no endereço, `linha` (o
`pricing_id` que o ERP acha para o SKU) e `categoria` (a categoria do produto no ERP): a resposta
traz o centro herdado e a linha (categoria de venda atual e as opções do menu, que o ERP troca
pela rota da coluna "Tabela" da Tabela de Preços). O PUT só grava o centro escolhido; a categoria
de venda e a tag NÃO passam por aqui.

M-107 (27/11/2026): a Cor do produto (`cor_id`, migration 0521) entra no mesmo GET/PUT: o GET
devolve `cor_id` e `cor` (o nome de agora; renomear a cor em Cadastros › Produtos muda aqui); o PUT
grava `cor_id` (um id do tipo "Cor" de Cadastros › Produtos; vazio = sem cor), com a regra da
Margem mín (só administrador; rota do DaVinci, funciona no modo Consulta do ERP). Nada vem do nome
do produto e nada vai ao Bling.

M-122 (28/11/2026): a Condição do produto (Avulso, Novo, Salvado…; tabela `produto_regra_condicoes`,
migration 0522) entra no mesmo GET/PUT. O GET devolve `condicao_ids` e `condicao_nomes` (A–Z, em
lista); o PUT marca uma (`condicao_marcar`), desmarca uma (`condicao_desmarcar`) ou troca a lista
inteira (`condicao_ids`). M-201 (30/11/2026): UMA condição só (ou nenhuma), como a Cor — a lista
com mais de uma, ou marcar uma enquanto outra continua marcada, é recusada (400
`condicao_uma_so`, "Escolha uma condição só."); desmarcar sempre pode. A gravação mora em
services/produto_condicao.gravar_condicoes (a mesma das cargas). O campo e o formato não mudam.
Só administrador, a mesma chave sku_base, funciona no modo Consulta. NÃO é o
`condition` do Bling (novo/usado, no ERP) nem a Condição especial (rotas /condicoes abaixo, que
continuam só dela). A Margem mín sai só da TELA (M-122 item 3): `margem_min` continua no GET/PUT.

M-124 (28/11/2026): as medidas do ANÚNCIO (a caixa "Anúncio" ao lado da "Real" em DIMENSÕES;
colunas `comprimento_anuncio_cm`, `largura_anuncio_cm`, `altura_anuncio_cm`, `peso_anuncio_kg`,
migration 0523) entram no mesmo GET/PUT, com a regra da Margem mín (só administrador; rota do
DaVinci, funciona no modo Consulta; o Histórico registra). Número com vírgula ou ponto, maior ou
igual a zero, até 3 casas; vazio (null ou "") apaga; texto que não é número é recusado (400
`medida_invalida`). A medida "Real" é a do ERP (product.update, a importação do Bling e a API
compatível) e NÃO passa por aqui; nada copia uma na outra e, por enquanto, nada lê o Anúncio.

M-142 (28/11/2026): o MODELO digitado (`modelo`, migration 0525; vale quando o certificado do
produto não tem número e modelo) e o CERTIFICADO escolhido no menu (`certificado_id`: grava na
coluna SKU de Importação › Certificações pela família do código; vazio = "nenhum", sem certificado
mesmo com um na linha) entram no mesmo GET/PUT (services/produto_certificado). As opções do menu
vêm de GET /api/produto-regras/{sku}/certificacoes. Só administrador grava; kit não escolhe.

M-143 (28/11/2026): a CATEGORIA DE VENDA (`categoria_venda_id`, migration 0526) do produto SEM
linha na Tabela de Preços entra no mesmo GET/PUT (services/produto_categoria_venda): uma categoria
da tabela de contas do centro de custo que vale no produto; grava na hora e não muda preço. Com
linha, continua a da linha (PATCH /api/pricing/products/{id}). Trocar o centro de um produto sem
linha apaga a categoria guardada de outra tabela e o PUT devolve o aviso em `avisos`.

M-186 (30/11/2026): o EAN DIGITADO (`ean`, migration 0533; services/produto_ean) entra no mesmo
GET/PUT, no molde do Modelo da M-142: o GET devolve `ean` (o digitado), `ean_efetivo` (o digitado,
senão o da linha da Tabela de Preços pela regra do ERP, erp_local/price_table) e `ean_origem`
("digitado", "linha" ou None). O PUT {ean} grava só os algarismos (tira espaços e hífens; 8, 12, 13
ou 14 dígitos; dígito verificador GS1; tudo zero recusado — 400 `ean_invalido` com a mensagem da
tela, nada gravado); null ou vazio apaga. EAN que vale também em OUTRO código (sku_base) grava
assim mesmo e avisa em `ean_aviso` (e em `avisos`): "Atenção: o mesmo EAN está em b026.24 (…)."
Só administrador. Não é o GTIN do ERP (o da nota), nem a coluna EAN da Tabela de Preços.
M-529 (06/12/2026): com a carga do EAN da linha gravada (scripts/produto_ean_carga_m529.py, a marca
em `produto_regras_cargas`), `ean_efetivo` é só o digitado (o EAN da linha deixa de ser a reserva;
`ean_origem` "digitado" ou None) e o aviso de repetido olha só os EANs dos produtos.

M-187 (30/11/2026): a Garantia (meses) do cadastro, só leitura, é a da linha da Tabela de Preços:
`linha.garantia_meses` (com o nome da linha em `linha.nome`) e `garantia_origem` ("certificado"
quando o certificado DA LINHA tem garantia — ele a passa às linhas dele; o mesmo certificado de
pricing._garantia_e_validade_pelo_certificado, pelos códigos da linha —, "linha" com linha, None
sem linha), com o rótulo desse certificado em `garantia_certificado`. Toda resposta do GET/PUT
(também a da escolha do Certificado) traz os três.

Modelo da mala (30/11/2026): o GET/PUT e a lista devolvem também `modelo_linha` (o modelo da linha
da Tabela de Preços, mesmo quando o digitado ou o certificado vence) e `china` (o modelo, a cor e o
fornecedor da China que a Importação guarda para o código, ou herdados da família quando todas as
linhas dela concordam; None quando não há; services/produto_modelo_mala). Só leitura: o Modelo
NOSSO da mala (Lisa M2…) é o `modelo` digitado de sempre.

M-210 (01/12/2026, migration 0539): a COMPOSIÇÃO e o PRODUTO MODELO do produto
(services/produto_composicao), pela mesma chave sku_base (vale para o código em todas as tags):
- PUT {composicao_id, produto_modelo_id}: um ou nenhum de cada (null ou "" tira a escolha); só
  administrador, com Histórico, como a Cor. Confere o tipo do cadastro (400 `composicao_invalida` /
  `produto_modelo_invalido`, "… não encontrada(o)…") e se é do centro de custo que vale no produto
  (o escolhido — também o que vem no mesmo PUT —, senão o herdado): de outro centro, 400
  `composicao_outro_centro` "Escolha uma composição do centro de custo X." /
  `produto_modelo_outro_centro` "Escolha um modelo do centro de custo X."; produto sem centro,
  400 `composicao_sem_centro` / `produto_modelo_sem_centro` "Escolha o centro de custo antes.".
  Mandar de novo a que já está gravada passa (nada muda). Trocar o centro NÃO tira a composição
  nem o modelo de outro centro (a tela avisa);
- GET e POST /lista devolvem `composicao_id`, `composicao` (nome), `composicao_estrutura` (com a
  tag do produto principal em cada peça: "+a001.pi"), `composicao_origem` ("escolhida" |
  "reconhecida" | None), `composicao_centro_custo_id`, `composicao_centro_custo`,
  `produto_modelo_id`, `produto_modelo` (nome), `produto_modelo_centro_custo_id` e
  `produto_modelo_centro_custo`; o GET também `composicao_tag` (a tag do produto principal, ".pi";
  None sem tag) para o menu escrever a estrutura de cada opção com ela. Sem composição escolhida,
  vale a RECONHECIDA pelo código no centro que vale (regra viva, nunca gravada).
- Item 5: o MODELO (`modelo_efetivo` no GET, `modelo` na lista) é o "Modelo do certificado": em
  produto sem certificado fica vazio (services/produto_certificado.modelo_do_produto). O `modelo`
  DIGITADO continua no GET e no PUT.

M-250 (02/12/2026, migration 0546): o PRODUTO MODELO FABRICANTE (`produto_modelo_fabricante`),
texto livre pela mesma chave sku_base (vale para o código em todas as tags; o kit tem o seu). O GET
e a resposta do PUT devolvem o texto guardado (null sem texto ou sem registro); o PUT grava a chave
(texto ou null), só administrador, com Histórico, como a Cor: sem os espaços das pontas; vazio, só
espaços ou null apagam; até 60 letras (mais: 400 `produto_modelo_fabricante_invalido`, "O texto
pode ter até 60 letras.", nada gravado); o que não é texto nem null é recusado do mesmo jeito, e
também quebra de linha, tabulação ou outro caractere de controle no meio ("O texto não pode ter
quebra de linha nem tabulação.", o critério do Modelo digitado). Não
é o Produto modelo (menu), nem o Modelo do certificado, nem o `china.modelo` da Importação (que
continua como está; nada é copiado de lá). M-487: a lista (POST /lista) também o devolve, para o
Excel do Produtos 2.

M-273 (02/12/2026, migration 0550): o NCM do produto (`ncm`), pela mesma chave sku_base (vale para
o código em todas as tags, dg053.ci = dg053.sp; o kit tem o seu e não herda das peças). O GET e a
resposta do PUT devolvem só os 8 algarismos ("85171300") ou null (também sem registro). O PUT grava
a chave (texto ou null), só administrador, com Histórico ("NCM"), pela regra de
services/produto_ncm: tira pontos, espaços e hífens; têm de sobrar 8 algarismos, não todos zero;
"" ou null apagam; o resto (7 ou 9 números, letra, zeros, número em vez de texto) é recusado — 400
`ncm_invalido`, "NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00). Nada foi
gravado." — e nada do mesmo PUT é gravado. Sem a chave, o NCM fica. Nada lê o campo por enquanto
(nem a nota, que continua com o NCM do faturador, nem a etiqueta); a busca e o Layout do Estoque
não o têm (M-487: a lista, POST /lista, o devolve para o Excel). A carga única da Importação é
services/produto_ncm_carga (só preenche o vazio). M-278: a nota só o lê no faturador com "NCM do
produto" (desligado em todos ao publicar), por services/nf_ncm.

M-114…M-116 (27/11/2026): POST /api/produto-regras/lista — o que a LISTA do Produtos 2 mostra de
todos os produtos numa chamada só (Cor, Centro de custo, Categoria de venda, Margem mínima,
Condição especial, Foto, Embalagem), com as mesmas regras do cadastro (services/produto_regras.
lista). É leitura (POST só porque leva a lista de códigos com a linha e a categoria de cada um);
mesma permissão do GET de um produto. M-487 (05/12/2026): para o Excel, também `ean_efetivo`,
`ncm`, `duimp_padrao`, `duimp_herdada`, `produto_modelo_fabricante`, `videos_medidas_url` e as fotos
dos quadros (`fotos_salvado_count`, `fotos_medidas_count`), os mesmos valores do GET de um produto.

O Histórico registra quem mudou, o antes e o depois pelo gatilho do banco (as duas tabelas são
de negócio). Os nomes que aparecem lá ficam em historico/nomes.py.

M-292 (02/12/2026, migration 0551): a PRIORIDADE DE ESTOQUE do produto (`prioridade_estoque`, a
tag de venda sem o ponto), pela mesma chave sku_base (.sp gravada no a019.ci vale também no a019.pi
e no a019.ra); as regras moram em services/produto_prioridade:
- GET e resposta do PUT: `prioridade_estoque` ("sp"; null sem registro e no produto que já é da
  tag) e `prioridade_opcoes` (as OUTRAS tags de prioridade em que o número existe simples e ativo,
  A–Z: {tag, sku, estoque, ativo}; a guardada sem produto ativo vem com ativo false e estoque null,
  só para desmarcar). Só produto simples com tag de venda no fim; no resto (kit, z2826, .us, .cd,
  fora do cadastro), null e [].
- PUT {prioridade_estoque}: "sp", ".sp" ou "SP" guardam "sp"; null ou "" tiram; só administrador,
  com Histórico, cria o registro como a Cor. Recusas 400, nada gravado: `prioridade_fora` ("Só
  produto simples com o mesmo número em outra tag."), `prioridade_tag_invalida` ("Escolha uma tag
  de venda: .ci, .dv, .pi, .ra, .sa ou .sp."), `prioridade_tag_do_produto` ("Escolha uma tag
  diferente da deste produto.") e `prioridade_sem_ativo` ("Não há dg054.ra ativo no Estoque.").
- POST /lista: `prioridade_estoque` de cada código pela mesma regra, e null no produto inativo.
M-293 (02/12/2026): é ela que o robô da prioridade lê (services/prioridade_estoque): marcou, a
rodada seguinte (a cada 2 min) troca os pedidos Em aberto dos últimos 7 dias; desmarcou, não troca
mais (o já trocado fica). A da linha da Tabela de Preços (`pricing_products.prioridade_estoque`)
ficou parada: o PATCH da Tabela que a manda recebe 400 `prioridade_pelo_estoque`.

M-356 (03/12/2026, migration 0555): as REGRAS DE PRIORIDADE do produto, a geral com a ordem das
tags e as específicas por dia e horário (services/produto_prioridade_regras). O robô da prioridade
só troca por elas com a chave `prioridade_regras_modo` em "ativo" (M-367); antes disso, continua só
com `prioridade_estoque`, que é o 1º da regra geral.
- GET /api/produto-regras/{sku}/prioridade-regras: quem lê o cadastro lê as regras, pelo número (o
  kit, as da 1ª peça): `opcoes` (A–Z: tag, ativo, disponivel), `geral` ([".sp", ".ci"]),
  `especificas` (id, dias, de, ate, tag), `versao`, `modo`, `pode_editar` e `motivo` ("kit",
  "sem_outra_tag" ou "so_admin"; null para quem pode mudar).
- PUT no mesmo endereço, só administrador: `geral`, `especificas` e `versao`, os três
  obrigatórios; tudo ou nada; grava só a linha que mudou. Versão velha: 409 `regras_mudaram`.
  Recusas: 400 no formato `_erro`, com as frases da tela. Trocar o 1º vale na hora para o robô da
  prioridade, como no PUT do cadastro.

M-452 (04/12/2026, migration 0565): os VÍDEOS MEDIDAS (`videos_medidas_url`), o link de um vídeo,
pela mesma chave sku_base (vale para o código em todas as tags; o kit tem o seu). O GET e a resposta
do PUT devolvem o link ou null. O PUT grava a chave, só administrador, com Histórico: sem os espaços
das pontas; vazio, só espaços ou null apagam; só link https com nome de site, sem espaço, aspas, <,
> nem caractere de controle, até 500 letras. O resto é 400 `videos_medidas_url_invalido`, e nada do
mesmo PUT é gravado. Não confere se o link abre.

M-463 (04/12/2026, migration 0567): a TAG DE ENVIO (`tag_envio`, ".dv") do produto cujo código não
termina em tag de Cadastros (services/produto_tag_envio). O GET e a resposta do PUT devolvem a tag;
null no código com tag, no kit e sem escolha. O PUT grava (".dv", "dv" ou ".DV"; null ou "" apagam),
só administrador, com Histórico. Recusas 400, nada gravado: `tag_envio_kit`, `tag_envio_no_codigo` e
`tag_envio_invalida`.

M-518/M-525/M-530 (06/12/2026, migration 0580): os interruptores COMPRAS e VENDAS e a GARANTIA do
produto (services/produto_compras_vendas), pela mesma chave sku_base.
- GET e a resposta do PUT: `compras` (sem registro = false), `vendas` (sem registro = true, M-530),
  `compras_kit` (o número é kit: Compras não liga), `garantia_meses` (a que vale: a do produto com
  a carga de Vendas gravada, senão a da linha) e `garantia_do_produto` (a carga está gravada: a
  Garantia é digitada aqui e `garantia_origem` = "produto"). Com a carga gravada, a Categoria de
  venda é a do produto também com linha (caso "produto", o centro herdado é o da linha).
- PUT, só administrador, com Histórico: `compras` e `vendas` (true/false; outro valor é 400
  `compras_invalido`/`vendas_invalido`); ligar Compras no kit é 400 `compras_so_simples` ("Compras
  só vale para produto Simples."); `garantia_meses` de 0 a 120, vazio apaga (400
  `garantia_invalida`; antes da carga, 409 `garantia_da_linha`); `categoria_venda_id` com linha só
  depois da carga (antes, 409 `categoria_venda_da_linha`, como sempre). Recusa = nada do PUT grava.
  Mandar o padrão para produto sem registro (Compras false, Vendas true) não cria registro.
- M-518, revisão (06/12/2026): kit é também o número que é kit no Produtos 2 (o ERP, pela rede
  interna: o kit de malas criado lá, como o b026.12.24, não está em `products`). Ligar Compras
  pergunta ao ERP; sem resposta, 409 `compras_sem_conferir` e nada gravado. O `compras_kit` do GET
  e da lista também pergunta (sem resposta, só o cadastro daqui).
- M-530, revisão (06/12/2026), Copiar produto: a cópia é a mesma numeração com outra tag, então lê o
  registro do número e herda o Vendas dele (desligado à mão = a cópia nasce Não). A M-530, item 1,
  pede a cópia em Sim com o original em Não, o que contradiz "todas as tags do número juntas":
  fica a regra do número até o dono decidir.
- M-519: o PUT com `compras` limpa a leitura guardada da tela Compras (a troca aparece na próxima
  leitura).

M-532 (06/12/2026, migration 0581): a ORIGEM FISCAL do produto (`origem_fiscal`, o Código de 0 a 8
de Cadastros › Origem fiscal, rotas em routers/origens_fiscais.py), pela mesma chave sku_base e no
molde do NCM (services/produto_origem_fiscal):
- GET, resposta do PUT e POST /lista: `origem_fiscal` (o Código como texto, "0") e
  `origem_fiscal_texto` ("0 - Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8"). Antes da
  carga da M-532, o produto sem origem gravada vem com os dois null; com a carga gravada, a não
  gravada vale 0 (o produto novo nasce com a 0).
- PUT {origem_fiscal}: só administrador, com Histórico ("Origem fiscal"). 3, "3" ou " 3 "; tem de
  estar no cadastro. Vazio, fora de 0 a 8 ou fora do cadastro: 400 `origem_fiscal_invalida` e nada
  do mesmo PUT é gravado. Sem a chave, a origem fica.
- A nota fiscal não lê o campo.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any
from urllib.parse import urlparse
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, is_unique_violation
from app.deps.auth import require_admin, require_permission, user_scope
from app.models import (
    CentroCusto,
    FinanceiroSuprimentos,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoCondicaoEspecial,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Segment,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR
from app.models.produto_regras import (
    MEDIDA_ANUNCIO_CASAS,
    MEDIDA_ANUNCIO_MAX,
    MEDIDAS_ANUNCIO,
    PRODUTO_MODELO_FABRICANTE_MAX,
    VIDEOS_MEDIDAS_URL_MAX,
)
from app.schemas.segments import _limpar_duimp_padrao
from app.services import categorias_venda, importacao_estoque
from app.services import nf_emissao_gerar as nf
from app.services import produto_categoria_venda as cv
from app.services import produto_certificado as pc
from app.services import produto_composicao as pcomp
from app.services import produto_compras_vendas as pcv
from app.services import produto_condicao as pcond
from app.services import produto_ean as pe
from app.services import produto_modelo_mala as pmm
from app.services import produto_ncm as pncm
from app.services import produto_origem_fiscal as pof
from app.services import produto_prioridade as pprio
from app.services import produto_prioridade_regras as pregras
from app.services import produto_regras as svc
from app.services import produto_tag_envio as ptag
from app.services.certificacao_produto import carregar_ligacoes, certificado_efetivo
from app.services.pricing import linhas_do_cadastro_acerto as linhas_acerto
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.sku_tag_envio import tags_de_envio

router = APIRouter(prefix="/api/produto-regras", tags=["produto_regras"])

_SP = ZoneInfo("America/Sao_Paulo")

_MSG_DUIMP = {
    "duimp_padrao_sem_barra": 'A DUIMP padrão não pode ter "|" (ele separa as linhas da etiqueta).',
    "duimp_padrao_muito_longo": "A DUIMP padrão cabe em até 75 letras (é o que cabe na etiqueta).",
    "duimp_padrao_caractere_invalido": (
        "A DUIMP padrão tem um caractere que a etiqueta não imprime (emoji ou símbolo)."
    ),
}


def _hoje() -> date:
    return datetime.now(_SP).date()


def _erro(code: str, message: str, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message})


async def _base(session: AsyncSession, sku: str) -> str:
    """A chave do produto (sem a tag de envio). Recusa código vazio, longo demais, com peça vazia
    ("a++b") ou com peça que é só a tag (".ra")."""
    base = svc.base_valida(sku, await tags_de_envio(session))
    if base is None:
        raise _erro("sku_invalido", "Código do produto inválido.")
    return base


def _margem(v: Any) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise _erro("margem_invalida", "A margem mínima precisa ser um número.")
    try:
        d = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation as e:
        raise _erro("margem_invalida", "A margem mínima precisa ser um número.") from e
    if not d.is_finite() or d < 0 or d > 1:
        raise _erro("margem_invalida", "A margem mínima vai de 0 a 100%.")
    return d.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _piso(v: Any) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise _erro("piso_invalido", "A margem da condição precisa ser um número.")
    try:
        d = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation as e:
        raise _erro("piso_invalido", "A margem da condição precisa ser um número.") from e
    if not d.is_finite() or d < -1 or d > 1:
        raise _erro("piso_invalido", "A margem da condição vai de -100% a 100%.")
    return d.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _duimp(v: Any) -> str | None:
    try:
        return _limpar_duimp_padrao(v)
    except ValueError as e:
        code = str(e)
        raise _erro(code, _MSG_DUIMP.get(code, "DUIMP padrão inválida.")) from e


def _data(v: Any, campo: str) -> date:
    try:
        return date.fromisoformat(str(v))
    except (TypeError, ValueError) as e:
        raise _erro("periodo_invalido", f"Informe a data {campo} do período.") from e


_UMA_CASA = Decimal(1).scaleb(-MEDIDA_ANUNCIO_CASAS)  # 0.001


def _medida(v: Any, campo: str) -> Decimal | None:
    """M-124: uma medida do ANÚNCIO como a pessoa digitou ("100,00", "0.5", 20) → Decimal com 3
    casas; vazio (null ou "") → None (apaga). Vírgula ou ponto decimal; "1.234,5" (milhar com
    ponto) também vale. Recusa texto que não é número, negativo, mais de 3 casas e acima do teto
    das medidas do ERP (9.999.999)."""
    nome = MEDIDAS_ANUNCIO[campo]
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).")
    texto = str(v).strip().replace(" ", "")
    if "," in texto and "." in texto:
        if texto.rfind(",") < texto.rfind("."):
            raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).")
        texto = texto.replace(".", "")
    texto = texto.replace(",", ".")
    try:
        d = Decimal(texto)
    except InvalidOperation as e:
        raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).") from e
    if not d.is_finite():
        raise _erro("medida_invalida", f"{nome}: digite um número (ex.: 100,00).")
    if d < 0:
        raise _erro("medida_invalida", f"{nome}: não pode ser negativo.")
    if d != d.quantize(_UMA_CASA, rounding=ROUND_HALF_UP):
        raise _erro(
            "medida_invalida",
            f"{nome}: use no máximo {MEDIDA_ANUNCIO_CASAS} casas depois da vírgula.",
        )
    d = abs(d.quantize(_UMA_CASA))  # abs: "-0" vira 0
    if d > MEDIDA_ANUNCIO_MAX:
        raise _erro("medida_invalida", f"{nome}: o máximo é 9.999.999.")
    return d


def _produto_modelo_fabricante(v: Any) -> str | None:
    """M-250: o Produto modelo fabricante como a pessoa digitou, sem os espaços das pontas; vazio,
    só espaços ou null → None (apaga). Até 60 letras sem contar as pontas; o que não é texto nem
    null é recusado (400, nada gravado). 02/12/2026: caractere de controle no meio (quebra de linha,
    tabulação, NUL…) também é recusado, com o mesmo critério do Modelo digitado (pc.limpar_modelo) —
    o NUL virava erro 500 no Postgres."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise _erro(
            "produto_modelo_fabricante_invalido",
            "O Produto modelo fabricante precisa ser um texto.",
        )
    texto = v.strip()
    if not texto:
        return None
    if pc._CONTROLE.search(texto):
        raise _erro(
            "produto_modelo_fabricante_invalido",
            "O texto não pode ter quebra de linha nem tabulação.",
        )
    if len(texto) > PRODUTO_MODELO_FABRICANTE_MAX:
        raise _erro(
            "produto_modelo_fabricante_invalido",
            f"O texto pode ter até {PRODUTO_MODELO_FABRICANTE_MAX} letras.",
        )
    return texto


def _videos_medidas_url(v: Any) -> str | None:
    """M-452: o link de Vídeos medidas, sem os espaços das pontas; vazio, só espaços ou null → None
    (apaga). Só https com nome de site; o resto é recusado (400, nada gravado)."""
    if v is None:
        return None
    texto = v.strip() if isinstance(v, str) else None
    if texto == "":
        return None
    if texto is None or not _link_https(texto):
        raise _erro("videos_medidas_url_invalido", "Cole um link que comece com https://")
    if len(texto) > VIDEOS_MEDIDAS_URL_MAX:
        raise _erro(
            "videos_medidas_url_invalido",
            f"Link muito longo (até {VIDEOS_MEDIDAS_URL_MAX} letras)",
        )
    return texto


def _link_https(texto: str) -> bool:
    # isprintable: fora quebra de linha, tabulação, NUL e os outros caracteres que não aparecem.
    if not texto.isprintable() or any(c in texto for c in " \"'<>"):
        return False
    try:
        partes = urlparse(texto)
        return partes.scheme == "https" and bool(partes.hostname)
    except ValueError:  # ex.: "https://[x"
        return False


_MSG_CERTIFICADO = (
    "Certificação não encontrada: ela pode ter sido excluída em Compras › Certificações. Feche "
    "e abra o produto de novo."
)


async def _certificado(session: AsyncSession, sku: str, v: Any) -> UUID | None:
    """M-142: a certificação escolhida no menu (id de Importação › Certificações); vazio =
    desmarcar ("nenhum"). Kit não escolhe (herda o da primeira peça)."""
    f = pc.familia(sku)
    if pc.e_kit(sku):
        raise _erro("certificado_do_kit", f"Certificado {pc.dica_do_kit(f)}.", 409)
    if not f:
        raise _erro("sku_invalido", "Código do produto inválido.")
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    cid = svc.uuid_ou_none(v) if isinstance(v, str) else None
    achou = (
        (
            await session.execute(
                select(FinanceiroSuprimentos.id).where(FinanceiroSuprimentos.id == cid)
            )
        ).first()
        if cid is not None
        else None
    )
    if achou is None:
        raise _erro("certificado_invalido", _MSG_CERTIFICADO)
    return cid


async def _categoria_venda(
    session: AsyncSession,
    v: Any,
    centro: CentroCusto | None,
    raiz: Segment | None,
    atual: UUID | None,
) -> UUID | None:
    """M-143: a categoria de venda do produto sem linha — uma categoria da tabela de contas do
    centro que vale (`centro`, `raiz`); vazio = sem categoria."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if centro is None:
        raise _erro("categoria_venda_sem_centro", "Escolha primeiro o centro de custo.")
    if raiz is None:
        raise _erro(
            "categoria_venda_sem_tabela",
            f"O centro de custo {centro.nome} não tem tabela de contas: sem categorias de venda "
            "para escolher.",
        )
    seg_id = svc.uuid_ou_none(v) if isinstance(v, str) else None
    seg = await session.get(Segment, seg_id) if seg_id is not None else None
    if seg is None or seg.parent_id != raiz.id:
        raise _erro(
            "categoria_venda_invalida",
            f"Essa categoria de venda não é de {cv.tabela_contas(centro.nome)} (o centro de custo "
            "do produto). Feche e abra o produto de novo.",
        )
    if not seg.active and seg.id != atual:
        raise _erro(
            "categoria_venda_invalida",
            f"A categoria de venda {seg.name} está inativa: escolha outra.",
        )
    return seg.id


async def _categoria_venda_sem_linha(
    session: AsyncSession,
    regra: ProdutoRegra | None,
    centro_escolhido: UUID | None,
    herdado: CentroCusto | None,
    com_linha: bool = False,
) -> cv.CategoriaVenda:
    """M-143, caso sem linha: o centro que vale (o escolhido ou o herdado), a tabela de contas
    dele e a categoria guardada no produto. M-525: também com linha depois da carga de Vendas
    (`com_linha`; o herdado é o da linha)."""
    centro = (
        await session.get(CentroCusto, centro_escolhido)
        if centro_escolhido is not None
        else herdado
    )
    raiz = (
        await session.get(Segment, centro.segment_id)
        if centro is not None and centro.segment_id is not None
        else None
    )
    filhas = await categorias_venda.filhas(session, raiz.id) if raiz is not None else []
    guardada = (
        await session.get(Segment, regra.categoria_venda_id)
        if regra is not None and regra.categoria_venda_id is not None
        else None
    )
    raiz_guardada = (
        await session.get(Segment, guardada.parent_id)
        if guardada is not None and guardada.parent_id is not None
        else None
    )
    return cv.do_produto_sem_linha(centro, raiz, filhas, guardada, raiz_guardada, com_linha)


async def _centro(session: AsyncSession, v: Any) -> UUID | None:
    """O centro de custo escolhido (id de Cadastros › Centro de custo); vazio = volta ao
    departamento do produto."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    centro_id = svc.uuid_ou_none(v) if isinstance(v, str) else None
    if centro_id is None or await session.get(CentroCusto, centro_id) is None:
        raise _erro(
            "centro_custo_invalido",
            "Centro de custo não encontrado: ele pode ter sido excluído em Cadastros › Centro "
            "de custo. Feche e abra o produto de novo.",
        )
    return centro_id


_MSG_COR = (
    "Cor não encontrada: ela pode ter sido excluída em Cadastros › Estoque cor. Feche e abra o "
    "produto de novo."
)


async def _cor(session: AsyncSession, v: Any) -> UUID | None:
    """M-107: a cor escolhida (id de um nome do tipo "Cor" de Cadastros › Produtos); vazio = sem
    cor. Id de outro tipo (uma Categoria, uma Tag de envio) é recusado como cor que não existe."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    cor_id = svc.uuid_ou_none(v) if isinstance(v, str) else None
    achou = (
        (
            await session.execute(
                select(ProdutoCadastro.id)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastro.id == cor_id, ProdutoCadastroTipo.chave == CHAVE_COR)
            )
        ).first()
        if cor_id is not None
        else None
    )
    if achou is None:
        raise _erro("cor_invalida", _MSG_COR)
    return cor_id


_MSG_CONDICAO = (
    "Condição não encontrada: ela pode ter sido excluída em Cadastros › Estoque condições. "
    "Feche e abra o produto de novo."
)
# Quantas condições cabem num pedido de troca da lista inteira (o tipo tem 3 hoje).
CONDICOES_MAX = 50


def _uuid_condicao(v: Any) -> UUID:
    """Um id de condição como veio no corpo (texto uuid); o resto é recusado."""
    u = svc.uuid_ou_none(v) if isinstance(v, str) and v.strip() else None
    if u is None:
        raise _erro("condicao_invalida", _MSG_CONDICAO)
    return u


async def _condicoes_validas(session: AsyncSession, ids: set[UUID]) -> None:
    """M-122: todos os ids precisam ser nomes do tipo "Condição" de Cadastros › Produtos. Id de
    outro tipo (uma Cor, uma Categoria) é recusado como condição que não existe."""
    if not ids:
        return
    achados = set(
        (
            await session.execute(
                select(ProdutoCadastro.id)
                .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
                .where(ProdutoCadastro.id.in_(ids), ProdutoCadastroTipo.chave == CHAVE_CONDICAO)
            )
        ).scalars()
    )
    if achados != ids:
        raise _erro("condicao_invalida", _MSG_CONDICAO)


def _lista_condicoes(v: Any) -> set[UUID]:
    if not isinstance(v, list) or len(v) > CONDICOES_MAX:
        raise _erro("condicao_invalida", "As condições vão numa lista de ids.")
    return {_uuid_condicao(x) for x in v}


async def _condicoes_do_produto(session: AsyncSession, base: str) -> list[tuple[UUID, str]]:
    """As condições marcadas no produto, (id, nome de agora), em ordem A–Z do nome."""
    linhas = (
        await session.execute(
            select(ProdutoCadastro.id, ProdutoCadastro.nome)
            .join(ProdutoRegraCondicao, ProdutoRegraCondicao.condicao_id == ProdutoCadastro.id)
            .where(ProdutoRegraCondicao.sku_base == base)
        )
    ).all()
    return [(i, n) for i, n in sorted(linhas, key=lambda r: ordem_nome(r[1]))]


def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


# M-73: o que a tela do ERP sabe do produto e o DaVinci não (o endereço de todas as rotas aceita).
# A linha vem como texto: um id que não é uuid (cópia antiga do ERP) vale como "sem linha", e o
# resto da resposta (Margem mín, DUIMP…) não deixa de vir por causa dele.
Linha = Annotated[
    str | None, Query(max_length=64, description="pricing_id da linha da Tabela de Preços")
]
Categoria = Annotated[str | None, Query(max_length=120, description="categoria do produto")]


async def _saida(
    session: AsyncSession,
    sku: str,
    base: str,
    user: User,
    linha: str | None = None,
    categoria: str | None = None,
    avisos: list[str] | None = None,
    ean_aviso: str | None = None,
) -> dict:
    regra = await session.get(ProdutoRegra, base, populate_existing=True)
    # M-277: o cinza (duimp_herdada) e a da Importação pela regra das chaves da DUIMP do faturador
    # (nf_emissao_gerar.duimp_do_cadastro; desligadas, como antes).
    duimp = await nf.duimp_do_cadastro(session, sku)
    hoje = _hoje()
    conds = await svc.condicoes(session, base)
    a_linha = await svc.linha_da_tabela(session, svc.uuid_ou_none(linha) if linha else None)
    herdado = await svc.centro_herdado(session, a_linha, categoria)
    escolhido = (
        await session.get(CentroCusto, regra.centro_custo_id)
        if regra is not None and regra.centro_custo_id is not None
        else None
    )
    cor = (
        await session.get(ProdutoCadastro, regra.cor_id, populate_existing=True)
        if regra is not None and regra.cor_id is not None
        else None
    )
    condicoes_produto = await _condicoes_do_produto(session, base)
    # M-210: a Composição (a escolhida; senão a reconhecida pelo código no centro que vale: o
    # escolhido, senão o herdado) e o Produto modelo.
    tags = await tags_de_envio(session)
    catalogo = await pcomp.carregar(session, tags)
    centro_vale = escolhido if escolhido is not None else herdado.centro
    composicao = pcomp.composicao_do_produto(
        sku,
        base,
        regra.composicao_id if regra is not None else None,
        centro_vale.id if centro_vale is not None else None,
        catalogo,
    )
    produto_modelo = (
        catalogo.modelos.get(regra.produto_modelo_id)
        if regra is not None and regra.produto_modelo_id is not None
        else None
    )
    # M-142: o certificado do produto (pela família; a escolha deste menu, a coluna SKU, o
    # "nenhum" ou o gravado na linha) e o modelo que vale.
    ligacoes = await carregar_ligacoes(session)
    pp = a_linha.produto if a_linha is not None else None
    cert = pc.certificado_do_produto(sku, pp.certificacao_id if pp is not None else None, ligacoes)
    modelo = pc.modelo_do_produto(
        cert.cert, regra.modelo if regra else None, pp.model if pp is not None else None
    )
    # M-186: o EAN que vale (o digitado, senão o da linha pela regra do ERP). M-529: com a carga do
    # EAN gravada, só o digitado (a linha deixa de ser a reserva).
    ean = pe.efetivo(
        regra.ean if regra else None,
        None if await pe.carga_gravada(session) else pe.ean_da_linha(pp, sku),
    )
    # M-187: a garantia é a da linha; o certificado com garantia a passa às linhas dele. O que conta
    # é o certificado DA LINHA (`certificado_efetivo` pelos códigos dela: o mesmo de
    # pricing._garantia_e_validade_pelo_certificado e de produtos_do_certificado), não o do produto
    # pela família (`cert`, o do menu): com os códigos da linha em certificados diferentes na coluna
    # SKU, o da linha é o gravado nela, e todas as cores da linha têm a mesma origem.
    cert_da_linha = (
        certificado_efetivo(pp.certificacao_id, pp.sku, ligacoes)[0] if pp is not None else None
    )
    garantia_cert = (
        cert_da_linha
        if cert_da_linha is not None and cert_da_linha.garantia_meses is not None
        else None
    )
    garantia_origem = (
        None if pp is None else "certificado" if garantia_cert is not None else "linha"
    )
    # M-525 (06/12/2026): com a carga de Vendas gravada, a Garantia e a Categoria de venda são as
    # do produto (a da linha e o certificado da linha deixam de ser lidos aqui).
    carga = await pcv.carga_vendas_gravada(session)
    # M-532: a Origem fiscal (a gravada; sem ela, a 0 depois da carga da M-532).
    origem = pof.campos(
        regra.origem_fiscal if regra is not None else None,
        await pof.carga_gravada(session),
        await pof.cadastro(session),
    )
    if carga:
        garantia_origem, garantia_cert = "produto", None
    # M-143: a categoria de venda (da linha; sem linha, a guardada no produto).
    categoria_venda = (
        cv.da_linha(
            regra.centro_custo_id if regra is not None else None,
            a_linha.centro,
            a_linha.raiz,
            a_linha.segmento,
            a_linha.opcoes,
        )
        if a_linha is not None and not carga
        else await _categoria_venda_sem_linha(
            session,
            regra,
            regra.centro_custo_id if regra is not None else None,
            herdado.centro,
            com_linha=a_linha is not None,
        )
    )
    return {
        "sku": sku.strip(),
        "sku_base": base,
        "margem_min": _f(regra.margem_min) if regra else None,
        # M-537 (06/12/2026): sem margem herdada (a Margem Mín da categoria de venda, a da Queima
        # de estoque e o 9% saíram); as duas chaves ficam, sempre vazias.
        "margem_min_herdada": None,
        "margem_min_origem": None,
        "duimp_padrao": regra.duimp_padrao if regra else None,
        "duimp_herdada": duimp.herdada,
        "duimp_importacao": duimp.importacao,
        # M-277: de onde vem o cinza (Segmento, Importação ou Peças; None sem cinza). A dica da
        # caixa só diz "a da categoria de venda" quando é do Segmento (product-details.js).
        "duimp_herdada_origem": duimp.origem,
        "condicoes": [svc.condicao_out(c, hoje) for c in conds],
        "condicao_resumo": svc.resumo_condicao(conds, hoje),
        # M-73: o centro escolhido (vazio = o herdado, que vem sempre junto, como a margem).
        "centro_custo_id": str(escolhido.id) if escolhido is not None else None,
        "centro_custo": escolhido.nome if escolhido is not None else None,
        "centro_custo_herdado": (
            {"id": str(herdado.centro.id), "nome": herdado.centro.nome}
            if herdado.centro is not None
            else None
        ),
        "centro_custo_origem": herdado.origem,
        "linha": svc.linha_out(a_linha),
        # M-107: a cor escolhida (vazio = sem cor; não há cor herdada).
        "cor_id": str(cor.id) if cor is not None else None,
        "cor": cor.nome if cor is not None else None,
        # M-122: as condições marcadas (lista vazia = nenhuma; M-201: uma só, mas continua lista —
        # o produto que ainda tem duas, de antes, mostra as duas), em ordem A–Z do nome; os dois
        # na mesma ordem. Não confundir com `condicoes`/`condicao_resumo` (a
        # Condição especial, "Condição de venda" na tela).
        "condicao_ids": [str(i) for i, _ in condicoes_produto],
        "condicao_nomes": [n for _, n in condicoes_produto],
        # M-210: a Composição (`composicao_origem` "escolhida" | "reconhecida" | None; a estrutura
        # com a tag do produto principal) e o Produto modelo; `composicao_tag` = a tag do produto
        # principal (".pi"; None sem tag), para o menu escrever a estrutura das opções.
        **pcomp.campos(composicao, produto_modelo),
        "composicao_tag": composicao.tag,
        # M-250: o Produto modelo fabricante digitado (None = vazio ou sem registro). Nunca o
        # modelo da Importação (`china.modelo`, abaixo, que a tela mostra em cinza como sugestão).
        "produto_modelo_fabricante": regra.produto_modelo_fabricante if regra else None,
        # M-452: o link de Vídeos medidas (None = vazio ou sem registro).
        "videos_medidas_url": regra.videos_medidas_url if regra else None,
        # M-463: a Tag de envio do código sem tag no fim (".dv"; None sem escolha).
        "tag_envio": ptag.tag_gravada(sku, tags, await ptag.tags_gravadas(session)),
        # M-273: o NCM do produto, só os 8 algarismos (None = vazio ou sem registro). Nada lê.
        "ncm": regra.ncm if regra else None,
        # M-532: a Origem fiscal ("0" e "0 - Nacional, exceto…"; None antes da carga, sem gravada).
        **origem,
        # M-124: as medidas do ANÚNCIO (cm e kg; None = vazio). A medida Real é a do ERP.
        **{c: _f(getattr(regra, c)) if regra else None for c in MEDIDAS_ANUNCIO},
        # M-142: `modelo` = o DIGITADO (None = nada digitado); `modelo_efetivo` = o que a caixa
        # mostra (certificado com número e modelo > digitado > o da linha), `modelo_origem` =
        # "certificado" | "digitado" | "linha" | None e `modelo_travado` = vem do certificado.
        # M-210 item 5: é o "Modelo do certificado" — sem certificado, `modelo_efetivo` vazio.
        "modelo": regra.modelo if regra else None,
        "modelo_efetivo": modelo.valor,
        "modelo_origem": modelo.origem,
        "modelo_travado": modelo.travado,
        # Modelo da mala (30/11/2026): `modelo_linha` = o modelo da linha da Tabela de Preços (o
        # que a regra acima recebe como o da linha); `china` = {"modelo", "cor", "fornecedor"} da
        # Importação (do código ou herdado da família) ou None. Os mesmos da lista.
        "modelo_linha": pc.modelo_linha(pp),
        "china": (await pmm.carregar_china(session)).do_produto(sku).out(),
        "certificado": pc.certificado_out(sku, cert),
        # M-186: `ean` = o DIGITADO (None = nada digitado); `ean_efetivo` = o que a caixa mostra (o
        # digitado, senão — antes da carga da M-529 — o da linha); `ean_origem` = "digitado" |
        # "linha" | None; `ean_aviso` = o aviso de EAN repetido do PUT (None no GET e sem repetido).
        "ean": regra.ean if regra else None,
        "ean_efetivo": ean.valor,
        "ean_origem": ean.origem,
        "ean_aviso": ean_aviso,
        # M-187: a Garantia (meses) é `linha.garantia_meses` (o nome da linha em `linha.nome`);
        # `garantia_origem` = "certificado" | "linha" | None e `garantia_certificado` = o rótulo
        # (o do menu Certificado) do certificado da linha que dá a garantia (None fora dele). Pode
        # não ser o `certificado` do produto: esse é o da família do código.
        "garantia_origem": garantia_origem,
        "garantia_certificado": pc.rotulo(garantia_cert) if garantia_cert is not None else None,
        # M-525: a Garantia que vale (a do produto com a carga gravada; senão a da linha, a mesma de
        # `linha.garantia_meses`) e se ela é digitada aqui (`garantia_do_produto`).
        "garantia_meses": (
            (regra.garantia_meses if regra is not None else None)
            if carga
            else (pp.garantia_meses if pp is not None else None)
        ),
        "garantia_do_produto": carga,
        # M-518/M-525/M-530: os interruptores (sem registro = Compras Não, Vendas Sim) e se o número
        # é kit (Compras apagado em Não).
        "compras": bool(regra.compras) if regra is not None else False,
        "compras_kit": await pcv.eh_kit(session, base),
        "vendas": bool(regra.vendas) if regra is not None else True,
        # M-143: a categoria de venda do cadastro (o caso, a que vale, as opções em A–Z e o texto).
        "categoria_venda": cv.out(categoria_venda),
        # M-292: a Prioridade de estoque (`prioridade_estoque` "sp" ou None) e as opções
        # (`prioridade_opcoes`, A–Z); fora do produto simples com tag de venda, None e [].
        **(
            await pprio.do_produto(session, sku, regra.prioridade_estoque if regra else None)
        ).campos(),
        # Avisos do PUT (M-143: a categoria de venda apagada ao trocar o centro). [] no GET.
        "avisos": list(avisos or []),
        "pode_editar": user.role == UserRole.ADMIN,
    }


@router.get("/{sku}")
async def ler(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    return await _saida(session, sku, await _base(session, sku), user, linha, categoria)


@router.put("/{sku}")
async def gravar(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    base = await _base(session, sku)
    sobra = set(corpo) - {
        "margem_min",
        "duimp_padrao",
        "centro_custo_id",
        "cor_id",
        "condicao_ids",
        "condicao_marcar",
        "condicao_desmarcar",
        *MEDIDAS_ANUNCIO,
        "modelo",  # M-142
        "certificado_id",  # M-142
        "categoria_venda_id",  # M-143
        "ean",  # M-186
        "prioridade_estoque",  # M-292
        "composicao_id",  # M-210
        "produto_modelo_id",  # M-210
        "produto_modelo_fabricante",  # M-250
        "ncm",  # M-273
        "videos_medidas_url",  # M-452
        "tag_envio",  # M-463
        "compras",  # M-518
        "vendas",  # M-525
        "garantia_meses",  # M-525
        "origem_fiscal",  # M-532
    }
    if sobra:
        raise _erro("campo_desconhecido", f"Campo que não existe aqui: {', '.join(sorted(sobra))}.")
    # M-122: as condições — a lista inteira OU uma marca/desmarca (não os dois juntos). M-201: uma
    # só (a lista com mais de uma é recusada aqui; marcar por cima de outra, na gravação).
    marcar: UUID | None = None
    desmarcar: UUID | None = None
    lista_nova: set[UUID] | None = None
    if "condicao_ids" in corpo:
        if "condicao_marcar" in corpo or "condicao_desmarcar" in corpo:
            raise _erro(
                "condicao_invalida",
                "Mande a lista inteira (condicao_ids) ou uma marca/desmarca, não os dois.",
            )
        lista_nova = _lista_condicoes(corpo["condicao_ids"])
        if len(lista_nova) > 1:
            raise _erro("condicao_uma_so", pcond.MSG_UMA_SO)
        await _condicoes_validas(session, lista_nova)
    if "condicao_marcar" in corpo:
        marcar = _uuid_condicao(corpo["condicao_marcar"])
        await _condicoes_validas(session, {marcar})
    if "condicao_desmarcar" in corpo:
        desmarcar = _uuid_condicao(corpo["condicao_desmarcar"])
        if marcar == desmarcar:
            raise _erro("condicao_invalida", "Marcar e desmarcar a mesma condição de uma vez.")
    mexe_condicao = lista_nova is not None or marcar is not None or desmarcar is not None
    novos: dict[str, Any] = {}
    if "margem_min" in corpo:
        novos["margem_min"] = _margem(corpo["margem_min"])
    if "duimp_padrao" in corpo:
        novos["duimp_padrao"] = _duimp(corpo["duimp_padrao"])
    if "centro_custo_id" in corpo:
        novos["centro_custo_id"] = await _centro(session, corpo["centro_custo_id"])
    if "cor_id" in corpo:
        novos["cor_id"] = await _cor(session, corpo["cor_id"])
    for campo in MEDIDAS_ANUNCIO:  # M-124
        if campo in corpo:
            novos[campo] = _medida(corpo[campo], campo)
    if "produto_modelo_fabricante" in corpo:  # M-250: texto livre; vazio apaga.
        novos["produto_modelo_fabricante"] = _produto_modelo_fabricante(
            corpo["produto_modelo_fabricante"]
        )
    if "videos_medidas_url" in corpo:  # M-452: link https; vazio apaga.
        novos["videos_medidas_url"] = _videos_medidas_url(corpo["videos_medidas_url"])
    if "ncm" in corpo:  # M-273: só os 8 algarismos; "" ou null apaga.
        try:
            novos["ncm"] = pncm.limpar(corpo["ncm"])
        except pncm.NcmInvalidoError as e:
            raise _erro("ncm_invalido", str(e)) from e
    if "origem_fiscal" in corpo:  # M-532: um Código do cadastro (0 a 8); vazio é recusado.
        try:
            novos["origem_fiscal"] = await pof.conferir(session, corpo["origem_fiscal"])
        except pof.OrigemRecusadaError as e:
            raise _erro(e.code, e.mensagem, e.status) from e
    if "ean" in corpo:  # M-186: só os algarismos; vazio apaga o digitado.
        try:
            novos["ean"] = pe.limpar(corpo["ean"])
        except pe.EanInvalidoError as e:
            raise _erro("ean_invalido", str(e)) from e
    if "prioridade_estoque" in corpo:  # M-292: só tag de venda com o número simples e ativo nela.
        try:
            novos["prioridade_estoque"] = await pprio.conferir(
                session, sku, corpo["prioridade_estoque"]
            )
        except pprio.PrioridadeRecusadaError as e:
            raise _erro(e.code, e.mensagem) from e
    if "tag_envio" in corpo:  # M-463: só código sem tag no fim; vazio apaga.
        try:
            novos["tag_envio_id"] = await ptag.conferir(session, sku, corpo["tag_envio"])
        except ptag.TagEnvioRecusadaError as e:
            raise _erro(e.code, e.mensagem) from e
    # M-518/M-525/M-530: os interruptores e a Garantia. Recusa = 400 e nada do PUT grava.
    carga = await pcv.carga_vendas_gravada(session)
    try:
        for campo, nome in (("compras", "Compras"), ("vendas", "Vendas")):
            if campo in corpo:
                novos[campo] = pcv.interruptor(corpo[campo], nome)
        if "garantia_meses" in corpo:
            novos["garantia_meses"] = pcv.garantia(corpo["garantia_meses"])
    except pcv.CompraVendaRecusadaError as e:
        raise _erro(e.code, e.mensagem) from e
    if "garantia_meses" in corpo and not carga:
        raise _erro("garantia_da_linha", pcv.MSG_GARANTIA_ANTES_DA_CARGA, 409)
    if novos.get("compras"):
        # Revisão M-518 (06/12/2026): o kit que só existe no Produtos 2 (b026.12.24) também é
        # recusado; sem resposta do ERP, 409 (não liga sem conferir).
        try:
            await pcv.conferir_ligar_compras(session, base)
        except pcv.CompraVendaRecusadaError as e:
            raise _erro(e.code, e.mensagem, e.status) from e
    regra = await session.get(ProdutoRegra, base)
    if regra is None:
        # Sem registro já vale o padrão (Compras Não, Vendas Sim): mandá-lo não cria registro.
        if novos.get("compras") is False:
            del novos["compras"]
        if novos.get("vendas") is True:
            del novos["vendas"]
    avisos: list[str] = []
    a_linha = (
        await svc.linha_da_tabela(session, svc.uuid_ou_none(linha) if linha else None)
        if {
            "modelo",
            "certificado_id",
            "categoria_venda_id",
            "centro_custo_id",
            "composicao_id",
            "produto_modelo_id",
        }
        & set(corpo)
        else None
    )
    # M-210: a composição e o modelo escolhidos, do tipo certo e do centro que vale no produto (o
    # escolhido — também o deste mesmo PUT —, senão o herdado).
    escolhas = [c for c in (pcomp.COMPOSICAO, pcomp.MODELO) if c.coluna in corpo]
    if escolhas:
        escolhido_depois = novos.get(
            "centro_custo_id", regra.centro_custo_id if regra is not None else None
        )
        centro_vale = (
            await session.get(CentroCusto, escolhido_depois)
            if escolhido_depois is not None
            else (await svc.centro_herdado(session, a_linha, categoria)).centro
        )
        for campo in escolhas:
            try:
                novos[campo.coluna] = await pcomp.conferir_escolha(
                    session,
                    campo,
                    corpo[campo.coluna],
                    centro_vale,
                    getattr(regra, campo.coluna) if regra is not None else None,
                )
            except pcomp.EscolhaRecusadaError as e:
                raise _erro(e.code, e.mensagem) from e
    # M-142: o certificado escolhido (antes do modelo: o modelo trava pelo certificado novo).
    pediu_certificado = "certificado_id" in corpo
    certificado_novo = (
        await _certificado(session, sku, corpo["certificado_id"]) if pediu_certificado else None
    )
    if "modelo" in corpo:
        try:
            novos["modelo"] = pc.limpar_modelo(corpo["modelo"])
        except pc.ModeloInvalidoError as e:
            raise _erro("modelo_invalido", str(e)) from e
        ligacoes = await carregar_ligacoes(session)
        cert = (
            (ligacoes.por_id.get(certificado_novo) if certificado_novo is not None else None)
            if pediu_certificado
            else pc.certificado_do_produto(
                sku,
                a_linha.produto.certificacao_id if a_linha is not None else None,
                ligacoes,
            ).cert
        )
        if pc.tem_numero_e_modelo(cert) and novos["modelo"] != (regra.modelo if regra else None):
            assert cert is not None
            raise _erro(
                "modelo_do_certificado",
                f"O modelo vem do certificado ({pc.rotulo(cert)}) e trava: para digitar, tire o "
                "certificado.",
                409,
            )
    # M-143: a categoria de venda guardada no produto (só sem linha) e o que a troca do centro
    # faz com ela. M-525: com a carga de Vendas gravada, também com linha (o herdado é o da linha).
    if a_linha is not None and "categoria_venda_id" in corpo and not carga:
        lock = cv.da_linha(
            regra.centro_custo_id if regra is not None else None,
            a_linha.centro,
            a_linha.raiz,
            a_linha.segmento,
            a_linha.opcoes,
        )
        raise _erro(
            "categoria_venda_da_linha",
            lock.nota
            if lock.caso == cv.CASO_LINHA_OUTRO_CENTRO
            else (
                "Este produto tem linha na tela Vendas: a categoria de venda é a da linha "
                "inteira (troque pela linha, com confirmação)."
            ),
            409,
        )
    if (a_linha is None or carga) and {"categoria_venda_id", "centro_custo_id"} & set(corpo):
        herdado = (await svc.centro_herdado(session, a_linha, categoria)).centro
        herdado_id = herdado.id if herdado is not None else None
        escolhido_antes = regra.centro_custo_id if regra is not None else None
        escolhido_depois = novos.get("centro_custo_id", escolhido_antes)
        centro_antes = escolhido_antes or herdado_id
        centro_depois_id = escolhido_depois or herdado_id
        centro_depois = (
            await session.get(CentroCusto, centro_depois_id)
            if centro_depois_id is not None
            else None
        )
        raiz_depois = (
            await session.get(Segment, centro_depois.segment_id)
            if centro_depois is not None and centro_depois.segment_id is not None
            else None
        )
        atual = regra.categoria_venda_id if regra is not None else None
        if "categoria_venda_id" in corpo:
            novos["categoria_venda_id"] = await _categoria_venda(
                session, corpo["categoria_venda_id"], centro_depois, raiz_depois, atual
            )
        elif atual is not None and centro_antes != centro_depois_id:
            # Item 5: o centro que vale mudou → a categoria guardada de outra tabela sai (mesmo
            # com o nome igual: "Acessórios" é um registro em cada tabela).
            guardada = await session.get(Segment, atual)
            if guardada is not None and (
                raiz_depois is None or guardada.parent_id != raiz_depois.id
            ):
                novos["categoria_venda_id"] = None
                raiz_guardada = (
                    await session.get(Segment, guardada.parent_id)
                    if guardada.parent_id is not None
                    else None
                )
                avisos.append(cv.aviso_apagada(guardada, raiz_guardada))
    try:
        gravar_agora = svc.gravar_campos(session, base, regra, novos, user.id)
        # M-122: só o que muda vira linha (e Histórico): marcar a já marcada ou desmarcar a que
        # não está marcada não grava nada. Mesma transação dos outros campos. M-201: uma só
        # (services/produto_condicao.gravar_condicoes; recusa → nada gravado, nem os outros).
        if mexe_condicao and await pcond.gravar_condicoes(
            session,
            base,
            ator=user.id,
            lista=lista_nova,
            marcar=marcar,
            desmarcar=desmarcar,
        ):
            gravar_agora = True
        # M-142: a escolha do certificado (a coluna SKU da Certificações / o "nenhum"), na mesma
        # transação.
        if pediu_certificado and await pc.escolher(session, sku, certificado_novo, user):
            gravar_agora = True
        if gravar_agora:
            await session.commit()
    except pcond.CondicaoUmaSoError as e:
        # M-201: ficaria com mais de uma condição (marcar por cima de outra): nada gravado.
        await session.rollback()
        raise _erro("condicao_uma_so", pcond.MSG_UMA_SO) from e
    except IntegrityError as e:
        # A cor, a condição, o centro, a categoria de venda ou a certificação saiu entre a
        # conferência e a gravação: nada gravado.
        await session.rollback()
        if "cor_id" in novos and "cor_id" in str(e.orig):
            raise _erro("cor_invalida", _MSG_COR) from e
        if (marcar or lista_nova) and "produto_regra_condicoes" in str(e.orig):
            raise _erro("condicao_invalida", _MSG_CONDICAO) from e
        if "categoria_venda_id" in novos and "categoria_venda_id" in str(e.orig):
            raise _erro(
                "categoria_venda_invalida",
                "Categoria de venda não encontrada: ela pode ter sido excluída. Feche e abra o "
                "produto de novo.",
            ) from e
        if pediu_certificado and "financeiro_suprimento_skus" in str(e.orig):
            raise _erro("certificado_invalido", _MSG_CERTIFICADO) from e
        for campo in (pcomp.COMPOSICAO, pcomp.MODELO):  # M-210: saiu de Cadastros no meio
            if campo.coluna in novos and campo.coluna in str(e.orig):
                raise _erro(campo.code_invalido, campo.nao_encontrado) from e
        if "origem_fiscal" in novos and "origem_fiscal" in str(e.orig):  # M-532: idem
            raise _erro(
                "origem_fiscal_invalida",
                pof.MSG_FORA_DO_CADASTRO.format(codigo=novos["origem_fiscal"]),
            ) from e
        raise
    # M-519: a tela Compras lê o interruptor de novo na próxima leitura (sem esperar os 60 s em que
    # a leitura do Estoque fica guardada).
    if "compras" in corpo:
        importacao_estoque.limpar_cache()
    # M-526 item 7: mudou o que monta a linha da tela Vendas (Vendas, Centro de custo, Categoria
    # de venda, Produto modelo, Composição, Condição, Cor, Garantia) → o acerto sozinho da linha
    # na fila, daqui a uns segundos (só com a carga da M-526 gravada; o cron de 5 min é a rede).
    if gravar_agora and linhas_acerto.CAMPOS_DA_LINHA & set(corpo):
        await linhas_acerto.pedir(session)
    # M-186: o EAN que vale também em outro código grava assim mesmo e avisa.
    ean_aviso = (
        pe.aviso_repetido(
            await pe.repetidos(session, base, novos["ean"], await tags_de_envio(session))
        )
        if novos.get("ean")
        else None
    )
    if ean_aviso:
        avisos.append(ean_aviso)
    return await _saida(session, sku, base, user, linha, categoria, avisos, ean_aviso)


@router.get("/{sku}/certificacoes")
async def certificacoes(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    """M-142: as opções do menu Certificado (todas as certificações de Importação ›
    Certificações, A–Z, uma linha cada) e qual está marcada para este produto (pela família do
    código). Ler a cada vez que o menu abre."""
    await _base(session, sku)
    ligacoes = await carregar_ligacoes(session)
    a_linha = await svc.linha_da_tabela(session, svc.uuid_ou_none(linha) if linha else None)
    cert = pc.certificado_do_produto(
        sku, a_linha.produto.certificacao_id if a_linha is not None else None, ligacoes
    )
    kit = pc.e_kit(sku)
    return {
        "sku": sku.strip(),
        "familia": cert.familia,
        "marcado": str(cert.cert.id) if cert.cert is not None else None,
        "origem": cert.origem,
        "kit": kit,
        "dica_kit": pc.dica_do_kit(cert.familia) if kit else None,
        "nota": pc.nota_do_menu(cert.familia),
        "opcoes": pc.opcoes(ligacoes),
        "pode_editar": user.role == UserRole.ADMIN and not kit,
    }


# --------------------------------------------------------------- M-356: as regras de prioridade


async def _numero(session: AsyncSession, sku: str) -> tuple[pregras.Numero, list[str]]:
    numero, tags = await pregras.numero_da_rota(session, sku)
    if numero is None:
        raise _erro("sku_invalido", "Código do produto inválido.")
    return numero, tags


@router.get("/{sku}/prioridade-regras")
async def ler_prioridade_regras(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))],
) -> dict:
    numero, tags = await _numero(session, sku)
    return await pregras.ler(session, numero, tags, admin=user.role == UserRole.ADMIN)


@router.put("/{sku}/prioridade-regras")
async def gravar_prioridade_regras(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
) -> dict:
    campos = {"geral", "especificas", "versao"}
    if sobra := set(corpo) - campos:
        raise _erro("campo_desconhecido", f"Campo que não existe aqui: {', '.join(sorted(sobra))}.")
    if falta := campos - set(corpo):
        raise _erro("campo_obrigatorio", f"Faltou mandar: {', '.join(sorted(falta))}.")
    numero, tags = await _numero(session, sku)
    ator = user.id
    for volta in (1, 2):
        try:
            if await pregras.gravar(session, numero, tags, **corpo, ator=ator):
                await session.commit()
            break
        except pregras.PrioridadeRecusadaError as e:
            await session.rollback()
            raise _erro(e.code, e.mensagem) from e
        except pregras.RegrasMudaramError as e:
            await session.rollback()
            raise _erro(pregras.CODE_MUDARAM, pregras.MSG_MUDARAM, 409) from e
        except IntegrityError as e:
            # O cadastro criou a linha deste número no meio: relê e deixa a versão decidir.
            await session.rollback()
            if volta == 2 or not is_unique_violation(e):
                raise
    return await pregras.ler(session, numero, tags, admin=True)


# --------------------------------------------------------------- M-114…M-116: a lista

LISTA_MAX = 20000


class ItemListaIn(BaseModel):
    sku: str = Field(max_length=svc.SKU_MAX)
    linha: str | None = Field(default=None, max_length=64)
    categoria: str | None = Field(default=None, max_length=120)


class ListaIn(BaseModel):
    produtos: list[ItemListaIn] = Field(max_length=LISTA_MAX)


@router.post("/lista")
async def lista(
    corpo: ListaIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_permission("tabela_precos_produtos", "view"))],
) -> dict:
    """O que a lista do Produtos 2 mostra de cada produto (Cor, Centro de custo, Categoria de
    venda, Margem mínima, Condição especial, Foto, Embalagem), todos de uma vez. Cada produto vai
    com a `linha` e a `categoria` que o GET de um produto recebe no endereço. A resposta é por
    código (como veio); código que não serve de chave sai em `ignorados`."""
    produtos, ignorados = await svc.lista(
        session,
        [svc.ItemLista(i.sku, i.linha, i.categoria) for i in corpo.produtos],
        _hoje(),
        # M-982: sem a cerca dos centros de custo nas linhas — a lista de Pedidos (que "não muda")
        # lê daqui o Centro de custo e as condições dos produtos de todos os centros, e a linha
        # só entra na conta da regra; quais produtos a pessoa vê, cerca o Estoque › Produtos.
        user_scope(PricingProduct, user, centros_de_custo=False),
    )
    return {
        "produtos": produtos,
        "ignorados": ignorados,
        "pode_editar": user.role == UserRole.ADMIN,
    }


@router.post("/{sku}/condicoes", status_code=status.HTTP_201_CREATED)
async def criar_condicao(
    sku: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(require_admin)],
    corpo: Annotated[dict[str, Any], Body()],
    linha: Linha = None,
    categoria: Categoria = None,
) -> dict:
    base = await _base(session, sku)
    de = _data(corpo.get("pedido_de"), "inicial")
    ate = _data(corpo.get("pedido_ate"), "final")
    if ate < de:
        raise _erro("periodo_invalido", "A data final não pode ser antes da inicial.")
    session.add(
        ProdutoCondicaoEspecial(
            sku_base=base,
            pedido_de=de,
            pedido_ate=ate,
            piso=_piso(corpo.get("piso")),
            criado_por=user.id,
        )
    )
    await session.commit()
    return await _saida(session, sku, base, user, linha, categoria)


@router.delete("/{sku}/condicoes/{condicao_id}", status_code=status.HTTP_204_NO_CONTENT)
async def apagar_condicao(
    sku: str,
    condicao_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _u: Annotated[User, Depends(require_admin)],
) -> Response:
    base = await _base(session, sku)
    cond = (
        await session.execute(
            select(ProdutoCondicaoEspecial).where(
                ProdutoCondicaoEspecial.id == condicao_id,
                ProdutoCondicaoEspecial.sku_base == base,
            )
        )
    ).scalar_one_or_none()
    if cond is None:
        raise _erro("condicao_nao_encontrada", "Esta condição já foi removida.", 404)
    await session.delete(cond)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
