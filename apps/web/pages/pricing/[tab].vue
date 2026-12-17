<script setup lang="ts">
import {
  Plus, RefreshCw, X, AlertCircle, Loader2,
  Check, Link2, Copy, Minus,
  ChevronDown, Download, Search, Tags,
} from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { onKeyStroke } from '@vueuse/core'
import { isoToday } from '~/lib/date'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { PLATAFORMAS_RESERVA, usePlataformas } from '~/composables/usePlataformas'
import { FORA_DA_VENDAS, codigoNaVendas, plataformasVendas } from '~/lib/plataformasVendas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import {
  MOTIVO_ANUNCIO, cartoesDaGrade, celulaComparavel, divergenciasDaConferencia, margemDaResposta,
  tipoSemAnuncio, variacoesDaPergunta,
  type CelulaConferida, type Divergencia, type MargemConferencia, type SalvadoCelulaCartao,
} from '~/lib/cartaoVermelho'
import {
  calcularReposicao, explicarReposicao, prazoDias, reposicaoPorPeca, textoFormulaReposicao,
} from '~/utils/reposicao'
import { origensDoGerente, origensParaAbrir, podeVerResumo, podeVerTarefas, temChamados } from '~/lib/gerentes'

definePageMeta({
  middleware: [
    // A aba Concorrência saiu em 13/11/2026 (Organização do DaVinci, item 4).
    // O link antigo /pricing/concorrencia abre a Tabela de Preços, mantendo o
    // ?dept=, em vez de cair numa aba vazia. M-529 (06/12/2026): a sub-aba
    // Produtos também saiu; o link antigo /pricing/produtos abre Vendas.
    (to) => {
      if (to.params.tab !== 'concorrencia' && to.params.tab !== 'produtos') return
      return navigateTo({ path: '/pricing/tabela', query: to.query, hash: to.hash }, { replace: true })
    },
    'permission',
    // Faturamento (13/11/2026, item 6) é um botão da linha de cima, em
    // /pricing/faturamento (M-797, 11/12/2026: Gerente | Celular | Eletro |
    // Faturamento | Mala — o Gerente primeiro, o resto em A–Z). Quem só tem a permissão
    // Faturamento entra direto nele (sem os departamentos); quem não tem Faturamento e
    // abre o link dele cai na Tabela de Preços.
    // 04/12/2026: a Conferência (antes Marketing › Conferência) é a sub-aba
    // /pricing/conferencia e continua na permissão `marketing`. Quem só tem
    // ela entra direto nela e não vê mais nada da Tabela de Preços; quem não a
    // tem e abre o link dela cai no que pode ver.
    (to) => {
      const u = useAuthStore().user
      if (!u || u.role === 'admin') return
      const tem = (r: 'tabela_precos' | 'faturamento' | 'marketing') => u.permissions?.[r]?.view === true
      const query = to.query
      const ir = (tab: string) => navigateTo({ path: `/pricing/${tab}`, query }, { replace: true })
      // Para onde vai quem não pode ver a aba pedida: a 1ª que ele vê.
      const outra = tem('tabela_precos') ? 'tabela' : tem('faturamento') ? 'faturamento' : 'conferencia'
      const tab = to.params.tab
      // M-984 (correção da revisão, 16/12/2026): quem tem centros de custo que não abrem nenhum
      // departamento (só Insumos, ou um centro que saiu do cadastro: o /me manda
      // `centros_departamentos` = []) caía no Celular. Sem Vendas, Contas nem Ads, vai ao Faturamento,
      // se o tem (o `tab` da página faz o mesmo; aqui o endereço acompanha); senão a página mostra a
      // frase de vazio. null (todos os centros) não entra aqui.
      const semDepartamento = u.centros_departamentos?.length === 0
      if (semDepartamento && tab !== 'faturamento' && tab !== 'comissao' && tem('faturamento')) return ir('faturamento')
      if (tab === 'conferencia') return tem('marketing') ? undefined : ir(outra)
      // M-956 (15/12/2026): a Comissão é a outra subaba do Faturamento, com a mesma regra daqui (ela é só do
      // administrador: quem não é, e tem o Faturamento, vê o Faturamento — o `tab`, abaixo).
      if (tab === 'faturamento' || tab === 'comissao') return tem('faturamento') ? undefined : ir(outra)
      if (!tem('tabela_precos')) return ir(outra)
    },
  ],
  // Até 13/11/2026 só tabela_precos. O Faturamento saiu do menu e virou botão
  // daqui, então quem tinha só Faturamento continua chegando nele. 04/12/2026:
  // o mesmo para quem só tem a Conferência (`marketing`).
  permissionAny: [
    { resource: 'tabela_precos', action: 'view' },
    { resource: 'faturamento', action: 'view' },
    { resource: 'marketing', action: 'view' },
  ],
})

// Concorrência (busca na API pública do ML) saiu em 13/11/2026; a rota da API
// e a permissão tabela_precos_concorrencia continuam, só a aba some.
// 'faturamento' não é sub-aba: é o botão da linha dos departamentos, e as
// sub-abas (TABS) somem enquanto ele está escolhido.
// M-395 (03/12/2026): as abas só com o nome — sem símbolo e sem contagem.
// Tarefas e Resumo compartilham o botão Gerente (o nome desde a M-717; antes Tarefas) e mantêm
// seus endereços próprios.
// Ambos mostram todos os departamentos, com filtro dentro de cada tela.
// M-529 (06/12/2026): a sub-aba "Produtos" saiu nas três abas (as linhas nascem do cadastro do
// produto desde a M-526; o Catálogo virou coluna da grade de Vendas, o MEGA e as fotos foram para o
// Produtos 2, a Validade fica na Certificações): ficam Vendas | Contas | Conferência.
// M-914 (15/12/2026): a Conferência passa a se chamar "Ads". Só o nome: a key, o endereço
// /pricing/conferencia (o link do aviso do Threema) e a permissão `marketing` ficam.
// M-823 (Eduardo 12/12/2026): + a sub-aba Chamados do Gerente (/pricing/chamados).
// M-956 (Prévia 168, 15/12/2026): + a Comissão (/pricing/comissao), subaba do Faturamento.
type Tab = 'tabela' | 'contas' | 'conferencia' | 'tarefas' | 'resumo' | 'chamados' | 'faturamento' | 'comissao'

const TABS: { key: Tab; label: string }[] = [
  { key: 'tabela', label: 'Vendas' },
  { key: 'contas', label: 'Contas' },
  { key: 'conferencia', label: 'Ads' },
]
// Quem vê o quê na linha dos botões: os departamentos (e as sub-abas Vendas e
// Contas) são da Tabela de Preços; o botão Faturamento, da permissão Faturamento.
const podePrecos = useCan('tabela_precos', 'view')
const podeFaturamento = useCan('faturamento', 'view')
// M-823 (Eduardo 12/12/2026): o Gerente inteiro (Tarefas, Resumo e Chamados) é SÓ do administrador, em todas
// as telas (lib/gerentes.ts; o servidor dá 403 admin_only a quem não é). Até 12/12 a lista exigia a caixinha
// "Vendas — Tarefas" (tabela_precos_tarefas, que saiu do cadastro de grupos) e o Resumo era de quem vê a Vendas.
const auth = useAuthStore()
const verTarefas = computed(() => podePrecos.value && podeVerTarefas(auth.user, 'vendas'))
const verResumo = computed(() => podePrecos.value && podeVerResumo(auth.user, 'vendas'))
// A sub-aba Chamados: os chamados de origem Margem e Vendas (lib/gerentes.ts, ORIGENS_DO_GERENTE).
const verChamados = computed(() => (verTarefas.value || verResumo.value) && temChamados('vendas'))
// M-956: a Comissão é só do administrador (o servidor dá 403 aos outros).
const verComissao = computed(() => podeFaturamento.value && auth.user?.role === 'admin')
// A Conferência continua na permissão dela (`marketing`, a mesma da API): quem
// via em Marketing › Conferência vê aqui, e quem vê a Tabela de Preços sem ela
// não ganha a aba.
const podeConferencia = useCan('marketing', 'view')
// M-984 (correção da revisão, 16/12/2026): Vendas, Contas e Ads são do departamento. Quem tem centros de
// custo que não abrem nenhum (só Insumos, ou um centro que saiu do cadastro: o /me manda
// `centros_departamentos` = []) não tem nenhuma delas; null (todos os centros) não entra aqui.
const abasVisiveis = computed(() => (auth.user?.centros_departamentos?.length === 0
  ? []
  : TABS.filter((t) => (t.key === 'conferencia' ? podeConferencia.value : podePrecos.value))))

const route = useRoute()
const router = useRouter()
const { api } = useApi()

// null (M-984, correção): nenhuma aba — a pessoa sem departamento e sem o Faturamento (a frase de vazio).
const tab = computed<Tab | null>(() => {
  const t = route.params.tab as string
  if (t === 'faturamento') return 'faturamento'
  // Quem não é administrador e abre o link da Comissão vê o Faturamento.
  if (t === 'comissao') return verComissao.value ? 'comissao' : 'faturamento'
  // /pricing/tarefas sem a permissão cai na Tabela, como uma aba que não existe.
  if (t === 'tarefas' && verTarefas.value) return 'tarefas'
  if (t === 'resumo' && verResumo.value) return 'resumo'
  if (t === 'chamados' && verChamados.value) return 'chamados'
  // M-984 (correção da revisão, 16/12/2026): sem departamento nenhum (o /me manda
  // `centros_departamentos` = []), a pessoa caía no Celular: as contas e os Ads dele e a grade em 403.
  // Agora o Faturamento, se ela o tem; senão nenhuma aba (null): nenhuma seção monta e nada com
  // ?department= é lido. O middleware acima leva o endereço junto.
  if (auth.user?.centros_departamentos?.length === 0) return podeFaturamento.value ? 'faturamento' : null
  // Aba que não existe (ou que a pessoa não vê): a 1ª que ela vê.
  return (abasVisiveis.value.find((x) => x.key === t)?.key ?? abasVisiveis.value[0]?.key ?? 'tabela') as Tab
})
const naAreaTarefas = computed(() => tab.value === 'tarefas' || tab.value === 'resumo' || tab.value === 'chamados')
const naAreaFaturamento = computed(() => tab.value === 'faturamento' || tab.value === 'comissao')
const abaDeCima = computed(() => naAreaTarefas.value || naAreaFaturamento.value)

// O que só vale dentro da Conferência (o marketplace, o relatório aberto e a
// conta dos Horários): sai do link junto com ela.
const SO_DA_CONFERENCIA = ['conf', 'execucao', 'horario', 'seg']
function queryPara(t: Tab): Record<string, any> {
  const query: Record<string, any> = { ...route.query }
  if (t !== 'conferencia') for (const k of SO_DA_CONFERENCIA) delete query[k]
  return query
}

function setTab(t: Tab) {
  // Preserve the active department (?dept=) when switching sub-tabs.
  router.push({ path: `/pricing/${t}`, query: queryPara(t) })
}

// Ajuda da tela (M-18, 23/11/2026): o "?" da barra do topo abre este texto num
// painel à direita. Abas Tabela de Preços e Contas (M-59), nas três categorias.
// O Faturamento registra a dele (FaturamentoPainel).
const AJUDA_TABELA = {
  titulo: 'Vendas',
  conteudo: [
    {
      titulo: 'Para que serve',
      itens: [
        'Mostra o preço de venda de cada produto (linhas) em cada conta (colunas), calculado a partir do custo do kit, da comissão, da margem e do frete.',
        'Os custos (kits) vêm do cadastro do produto (Estoque › Produtos 2); o Catálogo é digitado na coluna Catálogo; a comissão, a margem e o frete ficam na aba Contas.',
      ],
    },
    {
      titulo: 'Como ler uma célula',
      itens: [
        { termo: 'Número', texto: 'é o preço da Tabela; clique nele para enviar ao anúncio (pede confirmação).' },
        { termo: '"—"', texto: 'não dá para calcular: falta o custo do produto ou a comissão/margem da conta.' },
        // M-864 (14/12/2026): as três condições juntas (a regra é do servidor).
        { termo: 'Linha SUCATA', texto: 'Condição Salvado, Categoria de venda Avulso e nome terminando em SUCATA: fica em "—" em todas as contas, porque não tem preço, e nada é enviado ao anúncio.' },
        { termo: 'Cartão vermelho', texto: 'passe o mouse para ver o motivo; clique para conferir só aquela célula. Motivos: conta sem integração, sem anúncio vinculado, anúncio pausado/encerrado, último envio com erro ou preço do anúncio fora da margem.' },
        // M-335 (03/12/2026): o "(!)" sem a palavra "anúncio"; embaixo, o verde do preço projetado.
        { termo: '"(!) 3863 +2"', texto: 'o preço desse anúncio e de mais 2 anúncios está fora da margem.' },
        { termo: '"(1) 1175"', texto: 'em verde: variação com outros acessórios no preço projetado (1 = quantos preços; 1175 = o do anúncio).' },
        // M-291 (02/12/2026): saiu o item "Olho" (o botão "Comparar com preço real" saiu da tela).
        { termo: 'Condição', texto: 'a mesma da tela Estoque; linha com mais de um código mostra todas; passe o mouse para ver a de cada um.' },
        // M-547 (06/12/2026): a Cor, logo depois da Condição.
        { termo: 'Cor', texto: 'a do Produtos 2; linha com mais de um código mostra todas, em ordem alfabética; passe o mouse para ver a de cada código. Em Layout › Cor › Filtrar, "Sem cor" mostra as linhas com algum código sem cor.' },
        // M-289 (02/12/2026): as três colunas novas, na ordem da tela (depois da Condição).
        { termo: 'Produto modelo', texto: 'o da tela Estoque; passe o mouse para ver por código.' },
        { termo: 'Categoria de venda', texto: 'a da linha.' },
        { termo: 'Condição de venda (ADM)', texto: 'a da tela Estoque, enquanto vale.' },
        // M-528 (06/12/2026): as colunas do cadastro, na ordem da tela.
        { termo: 'Código', texto: 'os códigos da linha; "+2" = mais 2 códigos; passe o mouse para ver todos.' },
        { termo: 'Dimensões', texto: 'comprimento, largura, altura (cm) e peso (kg) reais do cadastro do produto, não os do anúncio.' },
        { termo: 'Certificado', texto: 'o certificado, o modelo dele e a garantia em meses, os da tela Estoque.' },
        { termo: 'Centro de custo e Categoria', texto: 'os do cadastro do produto.' },
        // M-529 (06/12/2026): os kits e o Catálogo, que antes ficavam na sub-aba Produtos.
        { termo: 'kit 1 a kit 8 e custo', texto: 'o custo do produto: vem do cadastro do produto (Estoque › Produtos 2); aqui é só leitura.' },
        // M-704 (09/12/2026): o ML Catálogo calcula sobre o custo da linha, não sobre o Catálogo.
        { termo: 'Catálogo', texto: 'o preço de catálogo guardado da linha; clique para digitar. As colunas do grupo ML Catálogo não calculam com ele: calculam sobre o custo da linha (kit 1), igual ao ML kit 1.' },
        { termo: 'Valor em cinza', texto: 'os códigos da linha têm valores diferentes: aparece o mais comum; passe o mouse para ver quem difere.' },
        { termo: 'Cor de fundo', texto: 'mostra só a plataforma.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura o produto por SKU ou nome.' },
        { termo: 'Plataforma e Contas', texto: 'escolhem quais colunas aparecem.' },
        // M-528 (06/12/2026): uma linha por coluna, por kit e por grupo de contas, todas com "Filtrar" pelos valores.
        { termo: 'Layout', texto: 'uma linha por coluna (cada kit e cada grupo de contas também): a caixinha mostra ou esconde a coluna e "Filtrar" escolhe os valores das linhas; Pendências filtra pelo cartão vermelho; as colunas ficam lembradas neste navegador. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.' },
        // M-290 (02/12/2026): o filtro por kit (só administrador, só Celular) tira contas, não linhas.
        { termo: 'Filtro por kit (ADM)', texto: 'em Layout › Kit das contas › Filtrar, mostra só as contas dos kits marcados (Celular).' },
        { termo: 'Excel', texto: 'baixa as colunas e os grupos de contas marcados no Layout, na ordem da tela; as linhas seguem a busca e os filtros do Layout.' },
        { termo: 'Atualizar', texto: 'planilha, conferir ou atualizar anúncio — Geral ou Por conta.' },
        { termo: 'Reposição (ADM)', texto: 'dias de reposição; muda também a tela Compras.' },
        { termo: 'Margem (ADM)', texto: 'a diferença aceita entre o preço do anúncio e o da Tabela.' },
      ],
    },
    {
      titulo: 'Passo a passo',
      numerada: true,
      itens: [
        'Confira o custo no cadastro do produto (Estoque › Produtos 2) e o Catálogo na coluna Catálogo.',
        'Confira a comissão, a margem e o frete na aba Contas.',
        'Escolha a plataforma e as contas.',
        'Clique em Atualizar › Conferir.',
        'Resolva os cartões vermelhos e use Atualizar anúncio.',
      ],
    },
    {
      titulo: 'Observação',
      itens: ['Enviar preço exige a permissão de editar a tela Vendas.'],
    },
  ],
}
// Ajuda da aba Contas (M-59, 25/11/2026): o mesmo painel e o mesmo formato da
// Tabela de Preços. "(ADM)": colunas que só o administrador muda (Kit, Comissão,
// marg/frete e Margem mínima ele também é o único que vê; Custo total todos veem).
// M-323 (03/12/2026): a Margem mínima usa só as categorias marcadas em "Obedece a margem
// mínima" (Cadastros › Categoria de venda).
// M-536 (06/12/2026): a Margem mínima é a que segura o pedido na Margem (M-497/M-506); a frase
// que dizia que era "diferente da Margem Mín da categoria e da do produto" saiu.
// M-572 (07/12/2026): "Adicionar Conta" virou "+ Incluir" (barra, passo a passo e observação) e
// entrou "Caixinhas e lixeira" (excluem várias contas de uma vez).
const AJUDA_CONTAS = {
  titulo: 'Contas',
  conteudo: [
    {
      titulo: 'Para que serve',
      itens: [
        'Guarda, para cada conta de marketplace, a comissão, as margens e os fretes que a tela Vendas usa para calcular o preço.',
        'Cada linha é uma conta; a do Mercado Livre vale para Clássico e Premium.',
      ],
    },
    {
      titulo: 'Colunas',
      itens: [
        { termo: 'Plataforma e Conta', texto: 'o marketplace e o nome da conta. Com muitas categorias a tabela rola para o lado e estas duas, com a caixinha da frente, ficam fixas à esquerda.' },
        { termo: 'Catálogo ML', texto: 'uma caixinha, só nas contas do Mercado Livre (nas outras fica travada). Marcada = catálogo ligado. Marcar liga na hora; desmarcar pede confirmação, porque apaga os preços fixados à mão e as margens próprias do catálogo. As margens próprias, só o ADM muda: passe o mouse na conta marcada e clique em Margens.' },
        { termo: 'Salvado', texto: 'uma caixinha por conta. Marcada = os produtos de Condição Salvado precisam ter anúncio nesta conta; sem anúncio, viram pendência (cartão vermelho "Salvado sem anúncio nesta conta"), mesmo sem preço. Desmarcada = produto Salvado não precisa de anúncio aqui: não acende "sem anúncio" nem "sem integração"; se tiver anúncio, os outros avisos continuam. Produto Novo continua como hoje; não mexe na margem salvado. No ML vale para o Clássico e o Premium (e o Catálogo ML da conta). Marcar ou desmarcar grava na hora. Exige a permissão de editar Contas.' },
        { termo: 'Equipe', texto: 'nome da equipe que vê a conta (o Nome de Cadastros › Venda › Equipe); vem da conta em Cadastros › Contas ou da integração ligada a ela. Sem nenhuma, aparece "—".' },
        { termo: 'Kit (ADM)', texto: 'qual dos kits de custo do produto (kit 1 a kit 8 da tela Vendas) a conta usa.' },
        { termo: 'Comissão (ADM)', texto: '% da plataforma. No ML aparece Clássico · Premium; clique para mudar.' },
        { termo: 'marg e frete (ADM)', texto: 'margem (%) e frete (R$) de cada categoria de venda ativa, na ordem (até 10); são eles que formam o preço. Categoria nova começa com "—" em todas as contas: os produtos dela ficam sem preço calculado até a marg ser preenchida.' },
        { termo: 'Afiliado e Desconto', texto: '% de afiliado e de desconto da conta; são só anotação.' },
        { termo: 'Ads', texto: 'a caixinha mostra o % Geral; clique nela e marque Geral (um % e um gasto por dia para a conta toda) ou Produto (um % e um gasto por dia para cada produto; produto sem % fica sem Ads). Vale um ou outro; trocar não apaga o que foi digitado. Com Produto, a lista mostra a categoria de venda de cada produto; o botão Categoria de venda mostra só os produtos das categorias marcadas (nenhuma marcada = todos) e a caixinha Ads só os que têm % ou gasto por dia nesta conta. Os dois somam com a busca, não gravam nada e voltam zerados ao abrir a janela.' },
        { termo: 'Custo total (ADM)', texto: 'teto de Desconto + Afiliado ou de Desconto + Ads (vale o maior dos dois): a venda vem por Ads ou por afiliado, nunca pelos dois. Se passar, o sistema não grava e mostra a conta que passou. Todos veem. Com a Margem mínima preenchida, ele é calculado e não se digita (fica cinza).' },
        { termo: 'Margem mínima (ADM)', texto: 'margem mínima (%) da conta; só o administrador vê e muda. É a menor margem aceita nos pedidos desta conta neste centro de custo: o item de pedido com margem abaixo dela não é liberado na tela Margem, salvo produto com Condição de venda vigente. Não vale para a categoria de venda com a caixinha Obedece a margem mínima desmarcada, que tem piso de 0%. Também entra no cálculo do Custo total. Preenchida, o Custo total sai do caso mais apertado da conta: a folga entre a menor marg das categorias que obedecem à margem mínima e a Margem mínima, tirada a comissão (no ML, a maior entre Clássico e Premium) e dividida por 1 mais a menor marg; arredondado para baixo, nunca abaixo de 0. Frete não entra. Ex. (números de exemplo): conta com menor marg 40%, comissão 15% e Margem mínima 25%: (40% − 25%) × (1 − 15%) ÷ 1,40 = 9,1% → Custo total 9%. Sem nenhuma marg, o Custo total fica vazio. Muda sozinho quando mudam a Margem mínima, uma marg, a comissão ou a marcação da categoria. Apagando a Margem mínima, o Custo total fica com o último valor e volta a ser digitado. Se ficar abaixo de Desconto + o maior entre Afiliado e Ads, grava assim mesmo e a caixinha do Custo total fica com a borda vermelha até alguém corrigir: enquanto isso, dá para baixar Afiliado, Desconto ou Ads um de cada vez, mesmo que a soma ainda não caiba; o que aumenta a soma continua recusado. Categoria desmarcada em Cadastros › Venda categoria fica fora deste cálculo.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura a conta pelo nome, plataforma ou e-mail.' },
        { termo: 'Plataforma e Contas', texto: 'escolhem quais linhas aparecem.' },
        { termo: 'Equipes', texto: 'mostra só as contas das equipes marcadas (ou "Sem equipe").' },
        { termo: 'Layout', texto: 'mostra ou esconde Catálogo ML, Salvado, Equipe, Kit, Comissão e Obs; fica lembrado neste navegador. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.' },
        { termo: 'Excel', texto: 'baixa as contas que estão na tela (busca e filtros), só com as colunas à mostra.' },
        { termo: 'Vincular Integrações', texto: 'liga as contas sem integração à conexão do marketplace; não troca vínculo que já existe.' },
        { termo: '+ Incluir', texto: 'cria uma conta nova; no ML ela já nasce com Clássico e Premium, com a comissão usual da categoria.' },
        { termo: 'Caixinhas e lixeira', texto: 'excluem várias contas de uma vez: marque a caixinha na frente de cada conta (ou Selecionar todos, que marca as contas da tela) e clique na lixeira. A janela lista as marcadas e, no ML, avisa que saem o Clássico e o Premium (e o Catálogo ML, se estiver ligado); nada sai antes do Excluir. A conta que não puder sair continua marcada, com o motivo. Mudar a busca, um filtro ou trocar Celular, Eletro e Mala desmarca tudo. Exige a permissão de excluir Contas.' },
      ],
    },
    {
      titulo: 'Passo a passo',
      numerada: true,
      itens: [
        'Crie a conta em + Incluir.',
        'Preencha kit, comissão, margens e fretes (ADM).',
        'Clique em Vincular Integrações.',
        'Confira se a Equipe apareceu.',
        'Volte à aba Vendas e use Atualizar › Conferir.',
      ],
    },
    {
      titulo: 'Observação',
      itens: [
        'Afiliado, Desconto, Ads, Custo total e Margem mínima não mudam o preço da Tabela.',
        'Conta sem integração não envia preço e acende o cartão vermelho.',
        'Mudar as contas, Vincular Integrações e + Incluir exigem a permissão de editar Contas.',
      ],
    },
  ],
}
useAjuda(() => (tab.value === 'tabela' ? AJUDA_TABELA : tab.value === 'contas' ? AJUDA_CONTAS : null))

const canEditContas = useCan('tabela_precos_contas', 'edit')
const canDeleteContas = useCan('tabela_precos_contas', 'delete')
// M-529 (06/12/2026): a permissão tabela_precos_produtos continua (o MEGA, as fotos e a leitura do
// Produtos 2 dependem dela); aqui o "editar" dela é quem digita o Catálogo (e os kits, antes da
// carga da M-526). O "excluir" saiu com a lixeira da sub-aba Produtos.
const canEditProdutos = useCan('tabela_precos_produtos', 'edit')
// "Atualizar anúncio" do botão Atualizar ▾ (M-14, 18/11/2026): a mesma regra
// do envio de sempre (o POST /api/pricing/push pede tabela_precos editar).
// Sem ela a opção não aparece. M-197 (30/11/2026): é também quem vê o número
// da célula clicável (o aviãozinho saiu); sem ela o número é só texto.
const podeEnviarPreco = useCan('tabela_precos', 'edit')
// Conferência de preços dos anúncios (02/11/2026): o botão "Margem" é só do
// administrador. Desde o M-3 (17/11/2026) o resultado — cartão vermelho e
// "(!) X" — aparece para todos que veem a Tabela; desde o M-7
// (18/11/2026) "Conferir anúncios" também é de todos e o campo "Reposição
// [N] dias" da barra é só do administrador. O useCan libera tudo para admin,
// então aqui é o papel mesmo.
const isAdmin = useIsAdmin()

// Departments + their subtypes are loaded from /api/segments at boot.
// M-395 (03/12/2026): o botão é só o nome, sem símbolo (saiu o DEPT_ICONS).
type DeptKey = string

// Categorias que não aparecem mais na barra. "Catálogo" saiu em 06/10/2026:
// o catálogo do ML virou o grupo "ML Catálogo" dentro de cada categoria
// (ligado por conta na aba Contas). O segmento continua no banco, só some
// daqui — vale para a lista da API e para a lista fixa abaixo.
const DEPTS_FORA_DA_BARRA = new Set(['catalogo'])

// M-23 (23/11/2026): os botões em ordem alfabética — Celular, Eletro, Mala (lib/categorias.ts, a
// lista de todas as telas). M-797 (11/12/2026): o Faturamento entra no meio deles, em A–Z, e o
// Gerente vem antes de todos (abasDeCimaAZ).
const DEPARTMENTS_FALLBACK = [
  { value: 'celular', label: 'Celular' },
  { value: 'eletro', label: 'Eletro' },
  { value: 'mala', label: 'Mala' },
]

// M-153: `semLinhas` = o botão de um centro de custo novo (marcado em Cadastros › Centro de custo):
// etapa 1, a tabela dele abre sem linhas (o servidor recusa a linha; o "Adicionar Produto" saiu com
// a sub-aba Produtos na M-529).
const DEPARTMENTS_TODOS = ref<{ value: string; label: string; semLinhas?: boolean }[]>([...DEPARTMENTS_FALLBACK])
// M-984 (Prévia 173, 16/12/2026): os botões só dos departamentos que os centros de custo da pessoa
// abrem (o /me, `centros_departamentos`; null = todos: administrador e quem tem todos os centros). O
// servidor recusa os outros (M-982).
const DEPARTMENTS = computed(() => {
  const meus = auth.user?.centros_departamentos
  return meus == null ? DEPARTMENTS_TODOS.value : DEPARTMENTS_TODOS.value.filter((d) => meus.includes(d.value))
})

// M-797 (11/12/2026, regra do dono: "o Gerente é a 1ª aba e é ela que abre ao entrar; as demais em
// ordem alfabética"): depois do Gerente, os departamentos (cada um com a sua permissão) e o
// Faturamento (com a dele) numa lista só, em A–Z pelo nome — Celular | Eletro | Faturamento | Mala.
// Departamento novo entra no lugar dele.
type AbaDeCima = { chave: string; rotulo: string; faturamento: boolean; departamento: string }
const abasDeCimaAZ = computed<AbaDeCima[]>(() => {
  const abas: AbaDeCima[] = []
  if (podePrecos.value || podeConferencia.value) {
    for (const d of DEPARTMENTS.value) abas.push({ chave: `dept:${d.value}`, rotulo: d.label, faturamento: false, departamento: d.value })
  }
  if (podeFaturamento.value) abas.push({ chave: 'faturamento', rotulo: 'Faturamento', faturamento: true, departamento: '' })
  return abas.sort((a, b) => a.rotulo.localeCompare(b.rotulo, 'pt-BR'))
})

// "Queima de estoque" saiu da Mala em 07/10/2026 (segmento desativado; era o
// último tipo, os outros não mudam de posição).
const TYPE_HEADERS_FALLBACK: Record<string, string[]> = {
  celular: ['Acessórios', 'Diversos', 'Regular', 'Robusto', 'Apple'],
  eletro: ['1', '2', '3', '4', '5'],
  mala: ['Acessórios', '12"', '18" e 20"', '24" acima'],
}

const TYPE_HEADERS = ref<Record<string, string[]>>({ ...TYPE_HEADERS_FALLBACK })

// M-93 (26/11/2026): cada tabela de Contas (Celular, Eletro, Mala) aceita até 10
// categorias de venda — o mesmo número do servidor (MAX_CATEGORIAS_VENDA em
// services/pricing/posicoes.py). Cada conta guarda margin1..10, shipping1..10 e
// slot1..10_segment_id; a N-ésima categoria ativa fica sobre o par N. Tudo que
// lê as posições (aba Contas, cálculo, Catálogo ML, slots, Excel) vai até aqui.
const MAX_CATEGORIAS_VENDA = 10

type SegmentRow = {
  id: string
  parent_id: string | null
  name: string
  slug: string
  sort_order: number
  active: boolean
  // M-153: a raiz de um centro de custo novo e os filhos dela (fora da linha, etapa 1).
  fora_do_produto?: boolean
}

// Raw segments list — kept alongside TYPE_HEADERS because the slot editor
// popover needs to resolve `account.segment_id` (department root) to its
// ordered children for the per-slot dropdowns.
const allSegments = ref<SegmentRow[]>([])

async function loadSegments() {
  try {
    const rows = await api<SegmentRow[]>('/api/segments')
    allSegments.value = rows
    // M-23 (23/11/2026): a barra segue a ordem alfabética (Celular, Eletro,
    // Mala), não o sort_order do banco (Celular, Mala, Eletro). M-153
    // (28/11/2026): TODOS os botões em A–Z pelo nome — o centro de custo novo
    // marcado em Cadastros › Centro de custo entra no lugar dele ("Brinquedos"
    // antes de "Celular"), igual aos outros, só com o nome (M-395). Os TIPOS de
    // cada categoria (as colunas/slots) continuam no sort_order — isso é dado.
    const roots = rows
      .filter((r) => r.parent_id === null && r.active && !DEPTS_FORA_DA_BARRA.has(r.slug))
      .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'))
    if (roots.length === 0) return

    DEPARTMENTS_TODOS.value = roots.map((r) => ({
      value: r.slug,
      label: r.name,
      semLinhas: !!r.fora_do_produto,
    }))

    const next: Record<string, string[]> = {}
    for (const root of roots) {
      const children = rows
        .filter((r) => r.parent_id === root.id && r.active)
        .sort((a, b) => a.sort_order - b.sort_order)
        .map((r) => r.name)
      next[root.slug] = children.length
        ? children
        : (TYPE_HEADERS_FALLBACK[root.slug] ?? [])
    }
    TYPE_HEADERS.value = next
  } catch {
    /* keep fallback */
  }
}

// ============================================================ slot editor
// Compact per-account popover that lets the user pick which segment
// slot{1..10}_segment_id points to. Default mapping mirrors the department
// children's sort_order; this popover only matters when the user wants to
// remap (e.g. swap Acessórios/Diversos for one specific account).
const slotPopoverAccountId = ref<string | null>(null)
const slotPopoverValues = ref<Array<string | null>>([])
// Como a janela abriu (para mandar só o que a pessoa mudou) e, na conta ML com
// par, em que campos o Clássico e o Premium estão diferentes.
const slotPopoverAbertos = ref<Array<string | null>>([])
const slotPopoverDiferentes = ref<boolean[]>([])
const slotPopoverSaving = ref(false)
const slotPopoverError = ref<string | null>(null)

// Quantos slots a janela mostra (M-93): os 5 de sempre, ou mais quando a aba
// da conta tem mais categorias ativas ou já há slot gravado depois do 5º —
// nunca mais que MAX_CATEGORIAS_VENDA. Celular e Mala (até 5) não mudam.
function nSlotsDaConta(acc: Account): number {
  let n = Math.max(5, (TYPE_HEADERS.value[acc.department as DeptKey] ?? []).length)
  for (let i = MAX_CATEGORIAS_VENDA; i > n; i--) {
    if ((acc as any)[`slot${i}_segment_id`] != null) {
      n = i
      break
    }
  }
  return Math.min(n, MAX_CATEGORIAS_VENDA)
}

// Conta ML com par (M-53): cada campo abre com o slot do Clássico, ou o do
// Premium se o do Clássico está vazio (atlas/fiore têm o Clássico sem slots e
// o Premium preenchido). Os dois preenchidos e diferentes → aviso no campo.
function openSlotPopover(acc: Account) {
  const par = parDe(acc)
  const valores: Array<string | null> = []
  const diferentes: boolean[] = []
  const n = Math.max(nSlotsDaConta(acc), par ? nSlotsDaConta(par.premium) : 0)
  for (let i = 1; i <= n; i++) {
    const k = `slot${i}_segment_id`
    const c: string | null = ((par ? par.classico : acc) as any)[k] ?? null
    const p: string | null = par ? ((par.premium as any)[k] ?? null) : null
    valores.push(c ?? p)
    diferentes.push(c != null && p != null && c !== p)
  }
  slotPopoverAccountId.value = acc.id
  slotPopoverValues.value = valores
  slotPopoverAbertos.value = [...valores]
  slotPopoverDiferentes.value = diferentes
  slotPopoverError.value = null
}
function closeSlotPopover() {
  slotPopoverAccountId.value = null
  slotPopoverError.value = null
}
function segmentChildrenFor(acc: Account): SegmentRow[] {
  if (!acc.segment_id) return []
  return allSegments.value
    .filter((s) => s.parent_id === acc.segment_id && s.active)
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
}
// Conta ML com par: só vão os slots que a pessoa mudou (o servidor copia para
// o Premium; mandar todos apagaria os do Premium que a janela não mostrou) e,
// nada mudado, não grava nada. Conta sem par: todos os da janela, como sempre.
async function saveSlotPopover(accId: string) {
  const acc = accounts.value.find((a) => a.id === accId)
  const par = acc ? parDe(acc) : null
  const body: Record<string, string | null> = {}
  for (let i = 0; i < slotPopoverValues.value.length; i++) {
    if (!par || slotPopoverValues.value[i] !== slotPopoverAbertos.value[i]) {
      body[`slot${i + 1}_segment_id`] = slotPopoverValues.value[i]
    }
  }
  if (!Object.keys(body).length) {
    closeSlotPopover()
    return
  }
  slotPopoverSaving.value = true
  slotPopoverError.value = null
  try {
    const updated = await api<Account>(`/api/pricing/accounts/${accId}`, {
      method: 'PATCH',
      body,
    })
    const idx = accounts.value.findIndex((a) => a.id === accId)
    if (idx >= 0) accounts.value[idx] = updated
    // O servidor gravou os mesmos slots no Premium: a cópia local acompanha.
    if (par) {
      const campos = Object.keys(body).flatMap((k) => [k, k.replace('_id', '_name')])
      espelharNaIrma(idx >= 0 ? accounts.value[idx] : updated, campos)
    }
    closeSlotPopover()
  } catch (e: any) {
    slotPopoverError.value = e?.data?.detail?.code ?? 'save_failed'
  } finally {
    slotPopoverSaving.value = false
  }
}

// M-768 (11/12/2026): as plataformas vêm do cadastro (Cadastros › Contas › Plataforma, M-756) pela
// peça comum da Vendas (lib/plataformasVendas.ts): o código gravado continua o da Vendas
// ('mercadolivre' é o "ml" do cadastro); só o NOME vem do cadastro; o Site fica fora. Plataforma
// incluída ou renomeada no cadastro aparece na hora.
const { plataformasDaVendas, nomeNaVendas, ordemNaVendas } = plataformasVendas(usePlataformas())
// Os menus Plataforma (célula da conta e "+ Incluir"): as do cadastro, sem o Site, em A–Z pelo nome.
const PLATFORMS = computed(() => plataformasDaVendas().slice().sort((a, b) =>
  a.label.localeCompare(b.label, 'pt-BR', { sensitivity: 'base' })))

// Troca de plataforma na célula: conta ML só nasce pelo "+ Incluir" (M-572; antes "+ Adicionar Conta")
// (com Clássico e Premium juntos), então "ML" só aparece para quem já é do ML
// (o servidor recusa a troca para ML com 400 tipo_obrigatorio).
function plataformasDaTroca(acc: Account) {
  return PLATFORMS.value.filter((p) => p.value !== 'mercadolivre' || acc.platform === 'mercadolivre')
}

// Recusa do servidor na troca de plataforma: a mensagem dele, no campo.
const erroPlataforma = ref<{ id: string; mensagem: string } | null>(null)

// M-768: o nome do cadastro; código fora dele mostra o próprio código.
function platformLabel(p: string) {
  return nomeNaVendas(p)
}

function comparePlatformLabels(a: string, b: string) {
  return platformLabel(a).localeCompare(platformLabel(b), 'pt-BR', { sensitivity: 'base' })
}

// Department lives in the URL (?dept=mala) so it survives the [tab].vue
// re-mount that happens when the user clicks a different sub-tab. Default
// is 'celular' when the query is absent.
// ?dept= que não está na barra (link antigo ?dept=catalogo, slug digitado
// errado) também abre o Celular, em vez de uma tela vazia sem botão marcado.
// M-984: quem não tem o Celular entre os centros abre o 1º departamento dela (a marrocos, a Mala).
const department = computed<DeptKey>({
  get() {
    // M-984 (correção da revisão, 16/12/2026): sem departamento nenhum na barra (os centros da pessoa não
    // abrem nenhum), nenhum: '' e não o Celular — nem o ?dept= de fora abre um que ela não tem.
    if (!DEPARTMENTS.value.length) return ''
    const q = route.query.dept
    const padrao = DEPARTMENTS.value.some((d) => d.value === 'celular') ? 'celular' : (DEPARTMENTS.value[0]?.value ?? 'celular')
    const v = typeof q === 'string' && q ? q : padrao
    return DEPARTMENTS.value.some((d) => d.value === v) ? v : padrao
  },
  set(v) {
    // Com o Faturamento, as Tarefas ou o Resumo abertos, escolher um
    // departamento volta para a Tabela de Preços daquele departamento (quem só
    // vê a Conferência, para ela).
    if (abaDeCima.value) {
      const destino = abasVisiveis.value[0]?.key ?? 'tabela'
      router.push({ path: `/pricing/${destino}`, query: { ...queryPara(destino), dept: v } })
      return
    }
    router.replace({ path: route.path, query: { ...route.query, dept: v } })
  },
})

// Os departamentos para as Tarefas e o Resumo (04/12/2026: as duas subiram e
// mostram todos, com o filtro Departamento ▾) e para o Layout da Conferência
// (M-427): o slug do botão, com que as listas leem — quem vê a Tabela de Preços
// sem a permissão segmentos não lê /api/segments e fica sem o id —, o nome do
// botão e o id da raiz em /api/segments (o segment_id das contas, para criar a
// tarefa).
const departamentosDasTarefas = computed(() => DEPARTMENTS.value.map((d) => ({
  slug: d.value,
  nome: d.label,
  segmentId: allSegments.value.find((s) => s.parent_id === null && s.slug === d.value)?.id ?? '',
})))

// M-395 (03/12/2026): saiu o "Tarefas (N)" — a leitura da lista de tarefas ao
// abrir a página só servia a esse número. A aba aparece para o administrador
// (verTarefas, M-823) e a lista é lida pelo PrecosTarefas.

// Composição de cada kit do Celular (anotação do Eduardo, 2026-08-21).
// Só informativo: aparece no hover das colunas "kit N" da grade (M-529: a
// sub-aba Produtos, que a mostrava embaixo do "Kit N", saiu). Mala e eletro
// têm um kit só, sem nome — ficam sem legenda.
// Kit 8 (Eduardo, 30/09/2026): "agora é celular + fone + óculos + airtag".
// Os custos já estavam nessa conta (A17 12.128: 560 + 40 + 320 + 22 = 942);
// só o nome tinha ficado em "Celular + Airtag".
const KIT_NOMES_CELULAR: Record<number, string> = {
  1: 'Celular + Fone c/ fio',
  2: 'Celular + Fone',
  3: 'Celular + Relógio',
  4: 'Celular + Fone + Relógio',
  5: 'Celular + Relógio + Airtag',
  6: 'Celular + Fone + Airtag',
  7: 'Celular + Óculos',
  8: 'Celular + Fone + Óculos + Airtag',
}
function kitTitulo(k: number): string {
  const nome = department.value === 'celular' ? KIT_NOMES_CELULAR[k] : undefined
  return nome ? `Kit ${k} = ${nome}` : `Kit ${k}`
}

// Colunas fixas da grade (02/11/2026): Descrição (antes Produto, M-289
// 02/12/2026) · Código (M-528) · Condição (M-195) · Cor (M-547) · Produto modelo · Dimensões ·
// Certificado · Centro de custo · Categoria (M-528) · Categoria de venda ·
// Condição de venda (ADM; M-289) · Estoque · 7d · 30d · Reposição · kit 1..8
// (celular) ou custo (mala/eletro). A posição (left) de cada uma sai da soma das
// larguras anteriores — antes eram números soltos no template. Menu "Layout ▾"
// da barra (M-2, 17/11/2026; antes era o botão "Mostrar kits"): uma caixa por
// coluna (M-528, 06/12/2026: também cada kit e cada grupo de contas; antes uma
// caixa "Kit" para os 8). O Excel segue o Layout (M-528). A escolha fica lembrada
// neste navegador. M-529 (06/12/2026): + Catálogo, depois do kit 8 ou do custo.
// Descrição: mantém os 216px mínimos; M-657 amplia para o maior nome da lista.
const LARGURA_PRODUTO = 216
// M-657: a lista inteira determina a largura, antes de qualquer busca ou filtro.
const larguraDescricao = ref(LARGURA_PRODUTO)
const larguraDescricaoAds = ref(LARGURA_PRODUTO)
function medirDescricao(textos: readonly string[], minimo: number, recuo = 16): number {
  const contexto = document.createElement('canvas').getContext('2d')
  if (contexto) contexto.font = `12px ${getComputedStyle(document.body).fontFamily || 'sans-serif'}`
  return Math.max(minimo, ...textos.map((texto) => Math.ceil(contexto ? contexto.measureText(texto).width : texto.length * 12) + recuo + 2))
}
const estiloListaAds = computed(() => ({ gridTemplateColumns: `${larguraDescricaoAds.value}px 6rem 5rem 4rem 6rem` }))
const LARGURA_FIXA = 56
const LARGURA_REPOSICAO = 64
// Condição (M-195, 30/11/2026): 72px fixos — largura mínima e máxima iguais;
// o texto que não cabe corta com "…" (o texto inteiro fica na dica).
const LARGURA_CONDICAO = 72
// M-289 (02/12/2026): Produto modelo, Categoria de venda e Condição de venda
// (esta só do administrador), logo depois da Condição e com a largura travada
// dela; o texto corta com "…" na largura da coluna menos 8px.
const LARGURA_MODELO = 112
const LARGURA_CATEGORIA_VENDA = 100
const LARGURA_CONDICAO_VENDA = 88
// M-196 (30/11/2026): Estoque, 7d, 30d e Reposição viraram caixas separadas
// no Layout (antes a caixa "Estoque" escondia as quatro).
const ocultarEstoque = ref(false)
const ocultar7d = ref(false)
const ocultar30d = ref(false)
const ocultarReposicao = ref(false)
// M-195: a caixa "Condição" do Layout (começa marcada; lembrada neste navegador).
const ocultarCondicao = ref(false)
// M-289 (02/12/2026): uma caixa para cada coluna nova (começa marcada; lembrada
// neste navegador, cada uma na sua chave).
const ocultarModelo = ref(false)
const ocultarCategoriaVenda = ref(false)
const ocultarCondicaoVenda = ref(false)
// M-528 (06/12/2026): as caixas das colunas novas (Código, Dimensões, Certificado, Centro de
// custo, Categoria), de cada kit (kit 1…kit 8), do custo (Mala e Eletro) e de cada grupo de contas
// ("grupo:shopee-kit1") ficam nesta lista das ESCONDIDAS, lembrada neste navegador
// (precos.colunasOcultas): a coluna que a pessoa nunca escondeu aparece — o Layout guardado antes
// desta mudança continua valendo e as colunas novas entram no padrão.
const colunasOcultas = ref<Set<string>>(new Set())
// As colunas do menu Layout, na ordem de fábrica (a da tabela). As caixas são "mostrar"
// (marcada = aparece). Pendências não tem coluna, só "Filtrar".
type ColunaKit = `kit${1 | 2 | 3 | 4 | 5 | 6 | 7 | 8}`
// M-528: as colunas que vêm do cadastro do produto (o /grid manda {valor, divergente, diferentes}).
type ColunaCadastro = 'comprimento' | 'largura' | 'altura' | 'peso' | 'certificado' | 'modeloCertificado' | 'garantia'
  | 'centroCusto' | 'categoria'
type ColunaLayout = 'codigo' | 'condicao' | 'cor' | 'modelo' | ColunaCadastro | 'categoriaVenda' | 'condicaoVenda' | 'estoque' | 'v7'
  | 'v30' | 'reposicao' | ColunaKit | 'custo' | 'catalogo'
// M-528: os grupos do cabeçalho (o nome na 2ª linha, por cima das colunas dele, e 16px de espaço
// antes e depois). Uma coluna do grupo levada para longe dele leva o nome por cima dela também.
type GrupoDeColunas = 'dimensoes' | 'certificado'
type ColunaDoLayout = { chave: ColunaLayout; rotulo: string; largura: number; grupo?: GrupoDeColunas }
const COLUNAS_LAYOUT: ColunaDoLayout[] = [
  // M-528: Código com 152px fixos (os códigos inteiros que couberem, até 2, e " +N").
  { chave: 'codigo', rotulo: 'Código', largura: 152 },
  { chave: 'condicao', rotulo: 'Condição', largura: LARGURA_CONDICAO },
  // M-547 (06/12/2026): a Cor logo depois da Condição, 240px fixos (as cores da linha, ", ";
  // corta com "…"). Numa ordem guardada antes desta mudança ela entra logo depois da Condição.
  { chave: 'cor', rotulo: 'Cor', largura: 240 },
  { chave: 'modelo', rotulo: 'Produto modelo', largura: LARGURA_MODELO },
  // M-528: as medidas REAIS do cadastro (não as de anúncio), 64px (Comprimento 80px: a palavra cabe).
  { chave: 'comprimento', rotulo: 'Comprimento real cm', largura: 80, grupo: 'dimensoes' },
  { chave: 'largura', rotulo: 'Largura real cm', largura: 64, grupo: 'dimensoes' },
  { chave: 'altura', rotulo: 'Altura real cm', largura: 64, grupo: 'dimensoes' },
  { chave: 'peso', rotulo: 'Peso real kg', largura: 64, grupo: 'dimensoes' },
  { chave: 'certificado', rotulo: 'Certificado', largura: 80, grupo: 'certificado' },
  { chave: 'modeloCertificado', rotulo: 'Modelo do certificado', largura: 88, grupo: 'certificado' },
  { chave: 'garantia', rotulo: 'Garantia meses', largura: 64, grupo: 'certificado' },
  { chave: 'centroCusto', rotulo: 'Centro de custo', largura: 88 },
  { chave: 'categoria', rotulo: 'Categoria', largura: 88 },
  { chave: 'categoriaVenda', rotulo: 'Categoria de venda', largura: LARGURA_CATEGORIA_VENDA },
  { chave: 'condicaoVenda', rotulo: 'Condição de venda', largura: LARGURA_CONDICAO_VENDA },
  { chave: 'estoque', rotulo: 'Estoque', largura: LARGURA_FIXA },
  { chave: 'v7', rotulo: '7d', largura: LARGURA_FIXA },
  { chave: 'v30', rotulo: '30d', largura: LARGURA_FIXA },
  { chave: 'reposicao', rotulo: 'Reposição', largura: LARGURA_REPOSICAO },
  // M-528: um custo de kit por linha do Layout (só Celular) e o custo da Mala e do Eletro.
  ...([1, 2, 3, 4, 5, 6, 7, 8] as const).map((k): ColunaDoLayout => ({ chave: `kit${k}`, rotulo: `kit ${k}`, largura: LARGURA_FIXA })),
  { chave: 'custo', rotulo: 'Custo', largura: LARGURA_FIXA },
  // M-529 (06/12/2026): o Catálogo (preco_catalogo), digitado na grade desde que a sub-aba Produtos
  // saiu — logo depois do kit 8 (Celular; o custo não aparece lá) e do custo (Mala e Eletro); nos 3
  // departamentos. Numa ordem guardada antes desta mudança ele entra logo depois do custo.
  { chave: 'catalogo', rotulo: 'Catálogo', largura: 64 }, // 64px: a palavra cabe
]
// kit1…kit8 (a coluna do custo de um kit do Celular) e o número dela.
function ehColunaKit(chave: string): chave is ColunaKit {
  return /^kit[1-8]$/.test(chave)
}
function numeroDaColunaKit(chave: string): number {
  return Number(chave.slice(3))
}
// M-476 (04/12/2026): a ordem das colunas, arrastando a linha no Layout ▾ (peça comum, M-470);
// fica neste navegador, uma para os 3 departamentos. Marcar e desmarcar não mexem nela.
const CHAVE_COLUNAS_ORDEM = 'precos.colunasOrdem'
// M-528: a ordem guardada antes desta mudança tinha "kit" (os 8 custos juntos): vira kit1…kit8
// no mesmo lugar, e o custo (Mala e Eletro), que antes ficava sempre no fim das fixas, entra no
// fim. Roda antes da leitura da peça comum (o onMounted dela vem logo abaixo); as outras colunas
// novas a peça comum põe no lugar de fábrica.
function ordemComKitsSeparados(texto: string | null): string | null {
  let lida: unknown = null
  try {
    lida = texto ? JSON.parse(texto) : null
  } catch { /* estragada: a peça comum volta a de fábrica */ }
  if (!Array.isArray(lida) || !lida.includes('kit')) return null
  const nova = lida.flatMap((c) => (c === 'kit' ? [1, 2, 3, 4, 5, 6, 7, 8].map((k) => `kit${k}`) : [c]))
  if (!nova.includes('custo')) nova.push('custo')
  return JSON.stringify(nova)
}
onMounted(() => {
  try {
    const nova = ordemComKitsSeparados(localStorage.getItem(CHAVE_COLUNAS_ORDEM))
    if (nova) localStorage.setItem(CHAVE_COLUNAS_ORDEM, nova)
  } catch { /* navegador sem armazenamento: a de fábrica */ }
})
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS_LAYOUT, { chave: CHAVE_COLUNAS_ORDEM })
// As colunas que a pessoa tem: a Condição de venda (coluna, caixinha, "Filtrar" e Excel) só existe
// para o administrador — a mesma checagem do "Reposição [N] dias" e da "Margem" da barra (isAdmin);
// para os outros a caixa lembrada não conta. Os kits só no Celular; o custo só na Mala e no Eletro.
const colunasDoLayout = computed(() => colunasOrdenadas.value.filter((c) =>
  (c.chave !== 'condicaoVenda' || isAdmin.value)
  && (!ehColunaKit(c.chave) || department.value === 'celular')
  && (c.chave !== 'custo' || department.value !== 'celular')))
// Os itens do menu: as colunas na ordem da tabela; depois (M-528) os grupos de contas, na ordem
// deles; e no fim, sem coluna, o filtro por kit das contas e Pendências. `coluna` = tem a caixa;
// `filtro` = tem "Filtrar"; `ordem` = a chave da alça (null = sem alça); `grupoContas` = um
// grupo de contas (a outra lista de arrasto). M-290 (02/12/2026): o filtro por kit (os kits de
// Cadastros › Produtos composição) só existe para o administrador, no Celular, com
// kits_cadastrados não vazio no /grid (filtroKitExiste). M-528: ele virou "Kit das contas" (antes
// o "Filtrar" da caixa Kit, que se dividiu em kit 1…kit 8).
type ItemLayout = {
  chave: string
  rotulo: string
  coluna: boolean
  filtro: FiltroLinha | null
  ordem: string | null
  grupoContas?: boolean
}
const itensLayout = computed<ItemLayout[]>(() => [
  ...colunasDoLayout.value.map(({ chave, rotulo }): ItemLayout => ({ chave, rotulo, coluna: true, filtro: chave, ordem: chave })),
  ...gruposDoLayout.value.map(({ chave, rotulo }): ItemLayout => (
    { chave: `grupo:${chave}`, rotulo, coluna: true, filtro: `grupo:${chave}`, ordem: chave, grupoContas: true })),
  ...(filtroKitExiste.value ? [{ chave: 'kitContas', rotulo: 'Kit das contas', coluna: false, filtro: 'kit', ordem: null } as ItemLayout] : []),
  { chave: 'pendencias', rotulo: 'Pendências', coluna: false, filtro: 'pendencias', ordem: null },
])
// M-528: o menu em duas listas de arrasto (cada uma só reordena as dela): as colunas fixas e, sob
// "Contas", os grupos de contas (seguidos do Kit das contas e de Pendências, sem alça).
const secoesLayout = computed(() => [
  { chave: 'colunas', titulo: '', itens: itensLayout.value.filter((i) => i.coluna && !i.grupoContas) },
  { chave: 'contas', titulo: 'Contas', itens: itensLayout.value.filter((i) => !i.coluna || i.grupoContas) },
])
function pegarItemLayout(item: ItemLayout, e: PointerEvent) {
  if (!item.ordem) return
  if (item.grupoContas) pegarGrupo(item.ordem, e)
  else pegarColuna(item.ordem, e)
}
function classeDoItemLayout(item: ItemLayout) {
  if (!item.ordem) return undefined
  return item.grupoContas ? classeDoGrupo(item.ordem) : classeDaColuna(item.ordem)
}
function estiloDoItemLayout(item: ItemLayout) {
  if (!item.ordem) return undefined
  return item.grupoContas ? estiloDoGrupo(item.ordem) : estiloDaColuna(item.ordem)
}
// "Ordem original" do alto do menu: as colunas e os grupos de contas.
function voltarOrdemOriginal() {
  ordemOriginal()
  ordemOriginalGrupos()
}
// As caixas de antes (cada uma na sua chave); as outras na lista colunasOcultas (M-528).
const OCULTAR_COLUNA: Partial<Record<ColunaLayout, { value: boolean }>> = {
  v7: ocultar7d,
  v30: ocultar30d,
  condicao: ocultarCondicao,
  modelo: ocultarModelo,
  categoriaVenda: ocultarCategoriaVenda,
  condicaoVenda: ocultarCondicaoVenda,
  estoque: ocultarEstoque,
  reposicao: ocultarReposicao,
}
function colunaLayoutVisivel(chave: string): boolean {
  if (chave === 'pendencias' || chave === 'kitContas') return false
  const antiga = OCULTAR_COLUNA[chave as ColunaLayout]
  return antiga ? !antiga.value : !colunasOcultas.value.has(chave)
}
function mostrarColunaLayout(chave: string, mostrar: boolean) {
  if (chave === 'pendencias' || chave === 'kitContas') return
  const antiga = OCULTAR_COLUNA[chave as ColunaLayout]
  if (antiga) {
    antiga.value = !mostrar
    return
  }
  if (colunasOcultas.value.has(chave) === !mostrar) return
  const s = new Set(colunasOcultas.value)
  if (mostrar) s.delete(chave)
  else s.add(chave)
  colunasOcultas.value = s
}
// "Marcar todas · Limpar" do alto do menu: só as colunas (não os filtros).
function marcarColunasLayout(mostrar: boolean) {
  for (const item of itensLayout.value) if (item.coluna) mostrarColunaLayout(item.chave, mostrar)
}
// Fechar o menu fecha também a caixa de opções aberta.
function aoAbrirFecharLayout(aberto: boolean) {
  if (!aberto) filtroLayoutAberto.value = null
}
// M-476: as colunas do menu à vista, na ordem. O colunasFixas, a linha 3 do cabeçalho e as células
// andam por esta lista: a posição (left) de cada fixa acompanha a ordem. M-290 (02/12/2026): com o
// filtro por kit ligado (Kit das contas), só os custos dos kits marcados (kitsMarcadosFiltro).
const colunasNaGrade = computed(() => {
  const kits = kitsMarcadosFiltro.value
  return colunasDoLayout.value.filter((c) => colunaLayoutVisivel(c.chave)
    && (!kits || !ehColunaKit(c.chave) || kits.has(numeroDaColunaKit(c.chave))))
})
// Os custos de kit à vista (Celular), na ordem da tela: os números (1 a 8).
const kitsNaGrade = computed<number[]>(() =>
  colunasNaGrade.value.filter((c) => ehColunaKit(c.chave)).map((c) => numeroDaColunaKit(c.chave)))
// M-528: 16px de espaço antes da 1ª coluna de um grupo (Dimensões, Certificado) e antes da coluna
// que vem logo depois dele — entram na largura e no recuo esquerdo da coluna (o conteúdo fica igual).
const ESPACO_GRUPO = 16
const colunasComEspaco = computed(() => {
  const s = new Set<string>()
  const lista = colunasNaGrade.value
  lista.forEach((c, i) => {
    const antes = i > 0 ? lista[i - 1]!.grupo ?? null : null
    const grupo = c.grupo ?? null
    if (grupo !== antes && (grupo || antes)) s.add(c.chave)
  })
  return s
})
// Descrição sempre no começo. Só as visíveis: as que saem fazem as da direita encostar, e o colspan
// das 2 linhas de cima (colunasFixas.length) conta só elas.
const colunasFixas = computed(() => {
  const colunas: [string, number][] = [['produto', larguraDescricao.value]]
  const espaco = colunasComEspaco.value
  for (const { chave, largura } of colunasNaGrade.value) colunas.push([chave, largura + (espaco.has(chave) ? ESPACO_GRUPO : 0)])
  let left = 0
  return colunas.map(([chave, largura]) => {
    const coluna = { chave, largura, left }
    left += largura
    return coluna
  })
})
const colunaFixaPorChave = computed(() => new Map(colunasFixas.value.map((c) => [c.chave, c])))
// Tela estreita (02/12/2026, junto da M-289): com as colunas novas marcadas a
// parte fixa chega a 1.268px e, num notebook de 1366–1470px, cobria todas as
// colunas de conta — nem rolando dava para ver um preço. Quando sobra menos que
// 2 colunas de conta (152px) ao lado das fixas, só a Descrição continua presa;
// as outras fixas rolam junto com as contas. Tela larga: igual a antes.
const gradeScroll = ref<HTMLElement | null>(null)
const larguraGrade = ref(0)
let observadorGrade: ResizeObserver | null = null
watch(gradeScroll, (el) => {
  observadorGrade?.disconnect()
  observadorGrade = null
  if (!el || typeof ResizeObserver === 'undefined') return
  observadorGrade = new ResizeObserver(() => { larguraGrade.value = el.clientWidth })
  observadorGrade.observe(el)
  larguraGrade.value = el.clientWidth
})
onBeforeUnmount(() => observadorGrade?.disconnect())
const fixasSoltas = computed(() => {
  if (larguraGrade.value <= 0) return false
  const total = colunasFixas.value.reduce((soma, c) => soma + c.largura, 0)
  return total > larguraGrade.value - 152
})
// Linhas 1 e 2 do cabeçalho na tela estreita: a parte vazia sobre as fixas soltas.
const restoFixasSoltas = computed(() => (fixasSoltas.value ? colunasFixas.value.length - 1 : 0))
// M-528: a 2ª linha do cabeçalho sobre as fixas, em pedaços: o nome do grupo (Dimensões,
// Certificado) por cima das colunas dele que estão juntas, e o resto vazio. Na tela estreita a
// Descrição fica num pedaço só dela (a única presa).
const ROTULO_GRUPO: Record<GrupoDeColunas, string> = { dimensoes: 'Dimensões', certificado: 'Certificado' }
const segmentosCabecalho = computed(() => {
  const grupoDe = new Map(colunasNaGrade.value.map((c) => [c.chave as string, c.grupo ?? null]))
  const soltas = fixasSoltas.value
  const segs: { chave: string; grupo: GrupoDeColunas | null; colspan: number; left: number }[] = []
  for (const c of colunasFixas.value) {
    const grupo = grupoDe.get(c.chave) ?? null
    const ultimo = segs[segs.length - 1]
    if (ultimo && ultimo.grupo === grupo && !(soltas && ultimo.chave === 'produto')) ultimo.colspan++
    else segs.push({ chave: c.chave, grupo, colspan: 1, left: c.left })
  }
  return segs.map((s) => {
    const fixa = !soltas || s.chave === 'produto'
    const estilo: Record<string, string> = fixa ? { left: `${s.left}px` } : { position: 'static' }
    if (colunasComEspaco.value.has(s.chave)) estilo.paddingLeft = `${4 + ESPACO_GRUPO}px`
    return { chave: s.chave, colspan: s.colspan, rotulo: s.grupo ? ROTULO_GRUPO[s.grupo] : '', fixa, estilo }
  })
})
// As que têm largura exata (Condição, M-195; as três da M-289; Código e as do cadastro, M-528)
// ganham também width e maxWidth: o conteúdo nunca alarga a coluna (o left das da direita
// depende disso).
const COLUNAS_LARGURA_EXATA = new Set(['produto', 'codigo', 'condicao', 'cor', 'modelo', 'comprimento', 'largura', 'altura', 'peso', 'certificado',
  'modeloCertificado', 'garantia', 'centroCusto', 'categoria', 'categoriaVenda', 'condicaoVenda'])
function estiloFixa(chave: string): Record<string, string> {
  const c = colunaFixaPorChave.value.get(chave)
  if (!c) return {}
  const largura = `${c.largura}px`
  // Tela estreita: a fixa (menos a Descrição) deixa de ficar presa.
  const solta = fixasSoltas.value && chave !== 'produto'
  const posicao: Record<string, string> = solta ? { position: 'static' } : { left: `${c.left}px` }
  // M-528: o espaço de 16px do grupo fica no recuo esquerdo (4px + 16px).
  if (colunasComEspaco.value.has(chave)) posicao.paddingLeft = `${4 + ESPACO_GRUPO}px`
  return COLUNAS_LARGURA_EXATA.has(chave)
    ? { ...posicao, minWidth: largura, width: largura, maxWidth: largura }
    : { ...posicao, minWidth: largura }
}

// =========================================================== accounts state

type Account = {
  id: string
  user_id: string
  name: string
  platform: string
  listing_type: string | null
  department: string
  // Kit, comissão, margens e fretes: null para quem não é ADM (M-10,
  // 18/11/2026) — o /accounts e o /grid não mandam; o preço vem pronto.
  kit_number: number | null
  commission: string | number | null
  margin1: string | number | null
  shipping1: string | number | null
  margin2: string | number | null
  shipping2: string | number | null
  margin3: string | number | null
  shipping3: string | number | null
  margin4: string | number | null
  shipping4: string | number | null
  margin5: string | number | null
  shipping5: string | number | null
  // M-93 (migration 0520): as posições 6..10, mesmos nomes; vazias (null) até
  // alguém preencher — categoria nova começa com "—" em todas as contas.
  margin6?: string | number | null
  shipping6?: string | number | null
  margin7?: string | number | null
  shipping7?: string | number | null
  margin8?: string | number | null
  shipping8?: string | number | null
  margin9?: string | number | null
  shipping9?: string | number | null
  margin10?: string | number | null
  shipping10?: string | number | null
  email: string | null
  phone: string | null
  observation: string | null
  discount: string | null
  affiliate: string | null
  ads: string | null
  coupon: string | null
  offer: string | null
  // M-11 (18/11/2026): campos próprios da aba Contas (% de 0 a 100; vem como
  // texto decimal do servidor, "4.00"). Desconto até, Cupom até e Oferta
  // limite saíram da tela na M-55 (25/11/2026); ficam no banco, fora da tela.
  afiliado_pct: string | number | null
  // M-55: Desconto (%), só anotação como o Afiliado. M-56: Custo total (%) =
  // teto de Desconto + o maior entre Afiliado e Ads (M-94), conferido no servidor; todos veem, só o
  // ADM muda. Nenhum dos dois entra no preço.
  desconto_pct?: string | number | null
  custo_total_pct?: string | number | null
  // M-85 (26/11/2026, migration 0519): Margem mínima (%) da conta, só o ADM vê e
  // muda (para os outros o servidor manda null). M-86: preenchida, o Custo total
  // acima é calculado pelo servidor e não se digita.
  margem_minima_pct?: string | number | null
  // M-586 (07/12/2026, migration 0587): a caixinha Salvado (Clássico e Premium
  // juntos; na coluna de catálogo, a da base). Marcada = a linha Salvado precisa
  // de anúncio nesta conta (cartão vermelho sem ele, mesmo sem preço).
  exige_anuncio_salvado?: boolean
  // M-53 (25/11/2026, migration 0511): o mesmo valor no Clássico e no Premium
  // da mesma conta ML de kit; nas outras linhas, null.
  par_id?: string | null
  has_password: boolean
  integration_id: string | null
  segment_id: string | null
  sort_order: number
  created_at: string
  updated_at: string
  // Slot ↔ segment binding. Each slot{N}_segment_id pins which segment the
  // margin{N}/shipping{N} pair applies to. The router resolves and returns
  // the segment name alongside for read-only display.
  slot1_segment_id: string | null
  slot2_segment_id: string | null
  slot3_segment_id: string | null
  slot4_segment_id: string | null
  slot5_segment_id: string | null
  slot1_segment_name: string | null
  slot2_segment_name: string | null
  slot3_segment_name: string | null
  slot4_segment_name: string | null
  slot5_segment_name: string | null
  // M-93: slot6..10 (mesma FK dos de cima).
  slot6_segment_id?: string | null
  slot7_segment_id?: string | null
  slot8_segment_id?: string | null
  slot9_segment_id?: string | null
  slot10_segment_id?: string | null
  slot6_segment_name?: string | null
  slot7_segment_name?: string | null
  slot8_segment_name?: string | null
  slot9_segment_name?: string | null
  slot10_segment_name?: string | null
  // Catálogo ML (06/10/2026): 'kit' = conta normal; 'catalogo' = coluna de
  // catálogo ligada numa conta ML de kit ("filha", conta_base_id = a conta de
  // kit). A filha herda comissão, margens, fretes e anotações da base na hora
  // do cálculo — por isso a tela sempre lê esses números da base.
  canal?: 'kit' | 'catalogo'
  conta_base_id?: string | null
  // Na conta de kit: id da coluna de catálogo dela (catálogo ligado), ou null.
  conta_catalogo_id?: string | null
  // Margem própria do catálogo (07/10/2026), só na conta de catálogo:
  // {"1".."10": margem do tipo, ou null = usa a da conta de kit} (até "5"
  // antes da M-93). Os margin1..10 dela continuam vindo com os da base.
  margens_catalogo?: Record<string, string | number | null> | null
  // Coluna "Equipe" da aba Contas (03/11/2026): as equipes de vendas que veem
  // a conta (o Nome de Cadastros › Venda › Equipe, M-929), pela régua da cerca.
  // Vazia = sem equipe. A coluna de catálogo vem com as da base.
  equipes?: EquipeDaConta[]
}

type EquipeDaConta = { numero: number; nome: string }

// Global toast feedback for push / auto-match outcomes. Rendered by
// <AppToastStack /> in app.vue, so we just call success/error/warning here.
const toast = useToasts()

const accounts = ref<Account[]>([])
const accountsLoading = ref(false)
const accountsErr = ref<string | null>(null)

async function loadAccounts() {
  accountsLoading.value = true
  accountsErr.value = null
  try {
    accounts.value = await api<Account[]>('/api/pricing/accounts')
  } catch (e: any) {
    accountsErr.value = e?.data?.detail?.code ?? 'load_failed'
  } finally {
    accountsLoading.value = false
  }
}

// =========================================================== integrations
type Integration = { id: string; name: string; platform: string }
const integrations = ref<Integration[]>([])

async function loadIntegrations() {
  try {
    integrations.value = await api<Integration[]>('/api/integrations')
  } catch {
    integrations.value = []
  }
}

const PRICING_TO_INTEG_PLATFORM: Record<string, string> = {
  mercadolivre: 'ml',
  shopee: 'shopee',
  amazon: 'amazon',
  tiktok: 'tiktok',
  temu: 'temu',
  magalu: 'magalu',
}

function integrationsForPricingPlatform(p: string): Integration[] {
  const target = PRICING_TO_INTEG_PLATFORM[p]
  if (!target) return []
  return integrations.value
    .filter((i) => i.platform === target)
    .slice()
    .sort((a, b) => a.name.localeCompare(b.name))
}

function integrationName(id: string | null): string {
  if (!id) return '—'
  return integrations.value.find((i) => i.id === id)?.name ?? '—'
}

async function setAccountIntegration(acc: Account, integration_id: string | null) {
  try {
    const updated = await api<Account>(`/api/pricing/accounts/${acc.id}`, {
      method: 'PATCH',
      body: { integration_id },
    })
    Object.assign(acc, updated)
    flash(acc.id, 'integration_id')
  } catch (e: any) {
    accountsErr.value = e?.data?.detail?.code ?? 'save_failed'
  }
}

// Conta de catálogo ("filha") não é conta própria: na aba Contas ela aparece
// como o controle "Catálogo ML" na linha da conta de kit, e não entra nos
// contadores. Na Tabela de Preços ela vira o grupo "ML Catálogo".
function ehCatalogo(a: Account): boolean {
  return a.canal === 'catalogo'
}

// conta de kit (id) → conta de catálogo dela
const catalogoPorBase = computed(() => {
  const m = new Map<string, Account>()
  for (const a of accounts.value) {
    if (ehCatalogo(a) && a.conta_base_id) m.set(a.conta_base_id, a)
  }
  return m
})

function catalogoAtivo(acc: Account): boolean {
  return catalogoPorBase.value.has(acc.id) || !!acc.conta_catalogo_id
}

// O Catálogo ML só existe em conta de kit do Mercado Livre.
function podeTerCatalogo(acc: Account): boolean {
  return acc.platform === 'mercadolivre' && !ehCatalogo(acc)
}

function temMargemPropria(acc: Account): boolean {
  const filha = catalogoPorBase.value.get(acc.id)
  if (!filha) return false
  for (let t = 1; t <= MAX_CATEGORIAS_VENDA; t++) if (margemPropria(filha, t) != null) return true
  return false
}

// =========================================================== conta ML em uma linha (M-53)
// Clássico e Premium da mesma conta do ML são duas linhas em pricing_accounts
// com o mesmo par_id. A aba Contas mostra UMA linha (a do Clássico) e grava
// nela; o servidor repete na do Premium — menos a comissão, que é de cada tipo
// e vai pela janela da Comissão. A grade da Tabela de Preços continua com as
// duas colunas (ela lê o /grid, não esta lista).
const linhasPorPar = computed(() => {
  const m = new Map<string, Account[]>()
  for (const a of accounts.value) {
    if (ehCatalogo(a) || !a.par_id) continue
    const linhas = m.get(a.par_id)
    if (linhas) linhas.push(a)
    else m.set(a.par_id, [a])
  }
  for (const linhas of m.values()) linhas.sort((a, b) => ordemTipo(a) - ordemTipo(b))
  return m
})

type ParMl = { classico: Account; premium: Account }

// As duas linhas da conta (Clássico primeiro). null = conta sem par na lista:
// aparece sozinha, como antes, com o tipo dela ao lado de "ML".
function parDe(acc: Account): ParMl | null {
  if (!acc.par_id || ehCatalogo(acc)) return null
  const linhas = linhasPorPar.value.get(acc.par_id)
  if (!linhas || linhas.length < 2) return null
  return { classico: linhas[0], premium: linhas[1] }
}

// A linha do Premium não aparece na aba Contas (nem nos contadores).
function escondidaNaAba(acc: Account): boolean {
  const par = parDe(acc)
  return !!par && par.classico.id !== acc.id
}

function irmaDe(acc: Account): Account | null {
  const par = parDe(acc)
  if (!par) return null
  return par.classico.id === acc.id ? par.premium : par.classico
}

// Título das janelas da conta (Comissão, Catálogo, Ads): plataforma + conta,
// com o nome como está cadastrado — "ML forpaper", "Amazon kfa".
function tituloConta(acc: Account): string {
  return `${platformLabel(acc.platform)} ${acc.name}`
}

// Conta do ML sem par na lista: a coluna Tipo ML saiu (M-53), então o tipo
// dela aparece ao lado de "ML" na coluna Plataforma.
function tipoDaContaSolta(acc: Account): string {
  if (acc.platform !== 'mercadolivre' || ehCatalogo(acc) || parDe(acc)) return ''
  const t = rotuloTipo(acc)
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : 'sem tipo'
}

// Com que comissão a conta ML nasce (o servidor decide pela categoria e
// ignora a do corpo; a linha de adicionar conta só mostra).
function comissaoPadraoMl(dept: string): string {
  return dept === 'mala' ? '14% · 19%' : '11% · 16%'
}

// O servidor repete na linha do Premium o que foi gravado no Clássico (menos
// comissão e ordem): a cópia local acompanha, para a irmã não ficar velha.
const CAMPOS_SO_DA_LINHA = new Set(['commission', 'sort_order', 'listing_type', 'platform'])
function espelharNaIrma(acc: Account, campos: string[]) {
  const irma = irmaDe(acc)
  if (!irma) return
  for (const k of campos) if (!CAMPOS_SO_DA_LINHA.has(k)) (irma as any)[k] = (acc as any)[k]
}

// ---------- Comissão da conta ML (M-53): "14% · 19%" (Clássico · Premium).
// O ADM clica e abre a janelinha "ML forpaper" com os dois campos; só grava no
// Salvar, pelo PUT /comissao-ml (frações, as duas linhas numa transação).
const TIPOS_COMISSAO_ML = [
  { chave: 'classico', rotulo: 'Clássico' },
  { chave: 'premium', rotulo: 'Premium' },
] as const
const comissaoMlId = ref<string | null>(null) // a linha do Clássico
const comissaoMlValores = reactive({ classico: '', premium: '' })
const comissaoMlSalvando = ref(false)
const comissaoMlErro = ref('')

// 0.14 → "14"; 0.165 → "16,5"; vazio → "".
function textoComissao(v: string | number | null): string {
  const n = v == null || v === '' ? null : Number(v)
  if (n == null || Number.isNaN(n)) return ''
  return (n * 100).toFixed(2).replace(/\.?0+$/, '').replace('.', ',')
}

// A célula do par: "14% · 19%" (Clássico · Premium); com decimal, "15,5%".
function textoComissaoPar(par: ParMl): string {
  const pct = (v: string | number | null) => (textoComissao(v) ? `${textoComissao(v)}%` : '—')
  return `${pct(par.classico.commission)} · ${pct(par.premium.commission)}`
}

function abrirComissaoMl(acc: Account) {
  const par = parDe(acc)
  if (!par || !isAdmin.value) return
  comissaoMlValores.classico = textoComissao(par.classico.commission)
  comissaoMlValores.premium = textoComissao(par.premium.commission)
  comissaoMlErro.value = ''
  comissaoMlId.value = acc.id
}

function fecharComissaoMl() {
  if (comissaoMlSalvando.value) return
  comissaoMlId.value = null
  comissaoMlErro.value = ''
}

function alternarJanelaComissao(acc: Account, aberta: boolean) {
  if (aberta) abrirComissaoMl(acc)
  else fecharComissaoMl()
}

function textoErroComissaoMl(e: any): string {
  const d = e?.data?.detail
  const status = e?.status ?? e?.response?.status
  if (d?.code === 'sem_par') return 'Esta conta não tem Clássico e Premium juntos — recarregue a página.'
  if (status === 403) return 'Só o administrador muda a comissão.'
  if (status === 422) return 'Use um número de 0 a 99,99, ex.: 14 ou 16,5.'
  return d?.mensagem || d?.message || 'Não foi possível salvar; tente de novo.'
}

async function salvarComissaoMl() {
  const acc = accounts.value.find((a) => a.id === comissaoMlId.value)
  const par = acc ? parDe(acc) : null
  if (!par || !isAdmin.value || comissaoMlSalvando.value) return
  const body: { classico: number | null; premium: number | null } = { classico: null, premium: null }
  for (const tipo of ['classico', 'premium'] as const) {
    // 100% (ou o que arredonda para 100%) o servidor recusa: a comissão é
    // menor que o preço.
    const v = lerPct(comissaoMlValores[tipo].replace('%', ''))
    const fracao = v == null ? null : Number((v / 100).toFixed(4))
    if (v === undefined || (fracao != null && fracao >= 1)) {
      comissaoMlErro.value = `${tipo === 'classico' ? 'Clássico' : 'Premium'}: use um número de 0 a 99,99, ex.: 14 ou 16,5.`
      return
    }
    body[tipo] = fracao
  }
  const igual = (v: string | number | null, novo: number | null) =>
    (v == null || v === '' ? null : Number(Number(v).toFixed(4))) === novo
  if (igual(par.classico.commission, body.classico) && igual(par.premium.commission, body.premium)) {
    fecharComissaoMl()
    return
  }
  comissaoMlSalvando.value = true
  comissaoMlErro.value = ''
  try {
    const r = await api<{ classico: Account; premium: Account }>(
      `/api/pricing/accounts/${par.classico.id}/comissao-ml`,
      { method: 'PUT', body },
    )
    Object.assign(par.classico, r.classico)
    Object.assign(par.premium, r.premium)
    flash(par.classico.id, 'commission')
    comissaoMlSalvando.value = false
    fecharComissaoMl()
  } catch (e: any) {
    comissaoMlErro.value = textoErroComissaoMl(e)
  } finally {
    comissaoMlSalvando.value = false
  }
}

const accountsByDept = computed(() => {
  const m: Record<DeptKey, Account[]> = { celular: [], mala: [], eletro: [] }
  for (const a of accounts.value) {
    // A coluna de catálogo e a linha do Premium de uma conta ML com par não
    // são contas próprias na aba Contas (nem nos contadores — M-53).
    if (ehCatalogo(a) || escondidaNaAba(a)) continue
    const k = a.department as DeptKey
    if (!m[k]) m[k] = []
    m[k].push(a)
  }
  for (const k of Object.keys(m) as DeptKey[]) {
    m[k].sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
  }
  return m
})

const accountsCurrent = computed(() => accountsByDept.value[department.value] ?? [])

// Pares marg/frete da aba Contas: um por tipo ATIVO do departamento (os
// títulos do cabeçalho). Desenhar sempre 5 desalinhava a tabela quando um
// tipo é desativado (Mala sem "Queima de estoque", 07/10/2026).
// M-93: até MAX_CATEGORIAS_VENDA (10) — o servidor não deixa passar disso; o
// corte aqui só garante que cabeçalho, células, Excel e Catálogo ML nunca
// apontem para um margin11 que não existe.
const tiposAba = computed(() => (TYPE_HEADERS.value[department.value] ?? []).slice(0, MAX_CATEGORIAS_VENDA))
const nTiposAba = computed(() => tiposAba.value.length)

// Layout ▾ da aba Contas (M-51, 25/11/2026): caixas para mostrar ou esconder
// colunas, como o Layout da Tabela de Preços (marcada = aparece; lembrado
// neste navegador). Kit e Comissão só entram na lista de quem já vê essas
// colunas (ADM, M-10). Desconto e Custo total (M-55/M-56) ficam sempre à mostra,
// e a Margem mínima também (só para o ADM, M-85).
// O menu mostra só a caixa e o nome (M-61); a explicação fica na Ajuda.
const COLUNAS_LAYOUT_CONTAS = [
  { chave: 'catalogo', rotulo: 'Catálogo ML', soAdmin: false },
  // M-586 (07/12/2026): logo depois do Catálogo ML.
  { chave: 'salvado', rotulo: 'Salvado', soAdmin: false },
  { chave: 'equipe', rotulo: 'Equipe', soAdmin: false },
  { chave: 'kit', rotulo: 'Kit', soAdmin: true },
  { chave: 'comissao', rotulo: 'Comissão', soAdmin: true },
  { chave: 'obs', rotulo: 'Obs', soAdmin: false },
]
const CHAVE_COLUNAS_OCULTAS_CONTAS = 'precos.contas.colunasOcultas'
// Guarda as DESMARCADAS: vazio = tudo à mostra (o começo).
const colunasOcultasContas = ref<string[]>([])
// M-477 (04/12/2026): as linhas do menu na ordem da tabela, marcadas ou não.
const opcoesLayoutContas = computed(() => colunasContasOrdenadas.value.flatMap(({ chave }) =>
  COLUNAS_LAYOUT_CONTAS.filter((c) => c.chave === chave && (!c.soAdmin || isAdmin.value))))

function mostraColunaConta(chave: string): boolean {
  return !colunasOcultasContas.value.includes(chave)
}

// O que veio do navegador ("kit,obs"): só as chaves que existem.
function lerColunasOcultasContas(texto: string | null): string[] {
  const validas = new Set(COLUNAS_LAYOUT_CONTAS.map((c) => c.chave))
  return (texto || '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
}

// Colunas da tabela da aba Contas (o colspan das linhas de grupo e de aviso):
// a caixinha de seleção (M-572, a 1ª; antes, no lugar dela, a lixeira, a última),
// Plataforma, Conta, Catálogo ML, Equipe, [Kit, Comissão e os pares
// marg/frete — só ADM, M-10] e as anotações (a Margem mínima só ADM, M-85).
// (Tipo ML saiu na M-53.) Menos as que o Layout esconde (M-51).
const colunasContas = computed(() =>
  1
  + 2
  + (mostraColunaConta('catalogo') ? 1 : 0)
  + (mostraColunaConta('salvado') ? 1 : 0)
  + (mostraColunaConta('equipe') ? 1 : 0)
  + (isAdmin.value
    ? (mostraColunaConta('kit') ? 1 : 0) + (mostraColunaConta('comissao') ? 1 : 0) + nTiposAba.value * 2
    : 0)
  + camposAnotacao.value.length - (mostraColunaConta('obs') ? 0 : 1),
)

// SSH-style contas filters
const contasSearch = ref('')
// Filtros Plataforma ▾ e Equipe ▾ (M-9, 18/11/2026; antes eram select):
// caixas de marcar, com "Marcar todas" e "Limpar". Guardam o que está
// DESMARCADO: vazio = tudo marcado (o começo, e como voltam ao recarregar a
// página); opção que aparece ao trocar de aba já vem marcada.
const contasPlataformasDesmarcadas = ref<string[]>([])
// Equipe: o número da equipe ('101'...) ou 'sem' = contas sem equipe. Uma
// conta vista por duas equipes aparece se qualquer uma delas estiver marcada.
const SEM_EQUIPE = 'sem'
const contasEquipesDesmarcadas = ref<string[]>([])
// Contas ▾ (M-51, 25/11/2026): pelo nome da conta, como o Contas ▾ da Tabela
// de Preços ("atlas" vale para a atlas de todas as plataformas). Guarda o nome
// (minúsculo) DESMARCADO: vazio = tudo marcado = sem filtro.
const contasNomesDesmarcados = ref<string[]>([])
const buscaNomesContas = ref('')

function chaveNomeConta(a: Account): string {
  return (a.name || '').trim().toLocaleLowerCase('pt-BR')
}

// Marca/desmarca uma opção do filtro (devolve a lista nova).
function alternarNaLista(lista: string[], valor: string): string[] {
  return lista.includes(valor) ? lista.filter((v) => v !== valor) : [...lista, valor]
}

function equipesDaConta(a: Account): EquipeDaConta[] {
  return a.equipes ?? []
}

// O Nome do cadastro como vem do servidor (M-929, 15/12/2026; da M-9 até aqui, só o
// número), em A–Z com o número pelo valor (Equipe 2 antes de Equipe 10).
function rotuloEquipes(a: Account): string {
  const nomes = equipesDaConta(a).map((e) => e.nome)
  return nomes.sort((x, y) => x.localeCompare(y, 'pt-BR', { numeric: true, sensitivity: 'base' })).join(' / ') || '—'
}

// As chaves da conta no filtro: o número de cada equipe, ou 'sem'.
function chavesEquipe(a: Account): string[] {
  const eq = equipesDaConta(a)
  return eq.length ? eq.map((e) => String(e.numero)) : [SEM_EQUIPE]
}

function passaFiltroEquipe(a: Account, desmarcadas: string[]): boolean {
  if (!desmarcadas.length) return true
  return chavesEquipe(a).some((k) => !desmarcadas.includes(k))
}

// As opções do filtro: as equipes das contas desta aba (celular/mala/eletro),
// pelo nome, na ordem da coluna, e "Sem equipe" no fim se houver conta sem nenhuma.
function opcoesEquipe(contas: Account[]): { valor: string; rotulo: string }[] {
  const porNumero = new Map<number, string>()
  let semEquipe = false
  for (const a of contas) {
    const eq = equipesDaConta(a)
    if (!eq.length) semEquipe = true
    for (const e of eq) porNumero.set(e.numero, e.nome)
  }
  const out = Array.from(porNumero.entries())
    .map(([numero, rotulo]) => ({ valor: String(numero), rotulo }))
    .sort((x, y) => x.rotulo.localeCompare(y.rotulo, 'pt-BR', { numeric: true, sensitivity: 'base' }))
  if (semEquipe) out.push({ valor: SEM_EQUIPE, rotulo: 'Sem equipe' })
  return out
}

const equipesPresentesNoDept = computed(() => opcoesEquipe(accountsCurrent.value))

// Só aparece quando há mais de uma opção (como no Faturamento): quem é de uma
// equipe só vê as contas dela. Com uma opção desta aba desmarcada continua na
// tela, para dar para marcar de novo (o filtro sobrevive à troca de aba).
const mostrarFiltroEquipe = computed(() => {
  const opcoes = equipesPresentesNoDept.value
  return opcoes.length > 1 || opcoes.some((o) => contasEquipesDesmarcadas.value.includes(o.valor))
})

// Opções do Contas ▾: os nomes das contas desta aba, sem repetir, em ordem.
const opcoesNomesContas = computed<{ valor: string; rotulo: string }[]>(() => {
  const porChave = new Map<string, string>()
  for (const a of accountsCurrent.value) {
    const chave = chaveNomeConta(a)
    if (!porChave.has(chave)) porChave.set(chave, (a.name || '').trim())
  }
  return Array.from(porChave, ([valor, rotulo]) => ({ valor, rotulo })).sort((x, y) =>
    x.rotulo.localeCompare(y.rotulo, 'pt-BR', { sensitivity: 'base' }),
  )
})

// Lista do Contas ▾ depois da busca do próprio menu.
const opcoesNomesContasBuscadas = computed(() => {
  const q = buscaNomesContas.value.trim().toLocaleLowerCase('pt-BR')
  return q ? opcoesNomesContas.value.filter((o) => o.valor.includes(q)) : opcoesNomesContas.value
})

// "Contas (2)": com filtro parcial, o botão mostra quantas estão marcadas.
const rotuloNomesContas = computed(() => {
  const total = opcoesNomesContas.value.length
  const marcadas = opcoesNomesContas.value.filter((o) => !contasNomesDesmarcados.value.includes(o.valor)).length
  return marcadas < total ? `Contas (${marcadas})` : 'Contas'
})

// "Marcar todas" / "Limpar" valem para a lista à vista (com busca, só as encontradas).
function marcarNomesContas(marcar: boolean) {
  const visiveis = opcoesNomesContasBuscadas.value.map((o) => o.valor)
  contasNomesDesmarcados.value = marcar
    ? contasNomesDesmarcados.value.filter((v) => !visiveis.includes(v))
    : Array.from(new Set([...contasNomesDesmarcados.value, ...visiveis]))
}

const accountsFiltered = computed(() => {
  const q = contasSearch.value.trim().toLowerCase()
  const pd = contasPlataformasDesmarcadas.value
  const ed = contasEquipesDesmarcadas.value
  const nd = contasNomesDesmarcados.value
  return accountsCurrent.value.filter((a) => {
    if (pd.includes(a.platform)) return false
    if (!passaFiltroEquipe(a, ed)) return false
    if (nd.length && nd.includes(chaveNomeConta(a))) return false
    if (!q) return true
    return (
      a.name.toLowerCase().includes(q) ||
      (a.platform || '').toLowerCase().includes(q) ||
      (a.email || '').toLowerCase().includes(q)
    )
  })
})

const accountsGrouped = computed<{ platform: string; label: string; rows: Account[] }[]>(() => {
  const groups = new Map<string, Account[]>()
  for (const a of accountsFiltered.value) {
    const key = a.platform || 'outros'
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(a)
  }
  // M-768 (11/12/2026): os grupos na ordem do cadastro de Plataforma; código fora dele no fim, em
  // A–Z pelo que aparece. Só grupo com conta (nada vazio).
  return Array.from(groups.entries())
    .sort(([a], [b]) => (ordemNaVendas(a) - ordemNaVendas(b)) || comparePlatformLabels(a, b))
    .map(([platform, rows]) => ({
      platform,
      label: platformLabel(platform).toUpperCase(),
      rows: rows.slice().sort((a, b) =>
        (a.name || '').localeCompare(b.name || '', 'pt-BR', { sensitivity: 'base' }) ||
        ordemTipo(a) - ordemTipo(b),
      ),
    }))
})

const platformsPresentInDept = computed(() => {
  const set = new Set<string>()
  for (const a of accountsCurrent.value) set.add(a.platform)
  return Array.from(set).sort(comparePlatformLabels)
})

// =========================================================== products state

type PricingProduct = {
  id: string
  user_id: string
  product_id: string | null
  sku: string
  name: string
  department: string
  product_type: number
  bling_cost_price: string | number | null
  cost_kit1: string | number
  cost_kit2: string | number | null
  cost_kit3: string | number | null
  cost_kit4: string | number | null
  cost_kit5: string | number | null
  cost_kit6: string | number | null
  cost_kit7: string | number | null
  cost_kit8: string | number | null
  // Preço base do anúncio de catálogo do ML (custo, como os kits). NULL =
  // sem preço de catálogo: as colunas ML Catálogo mostram "—" e não enviam.
  preco_catalogo: string | number | null
  description: string | null
  model: string | null
  ean: string | null
  is_active: boolean
  fotos_url: string | null
  fotos_path: string | null
  fotos_count: number | null
  videos_count: number | null
  // Embalagens (caixa, arte em PDF…) = subpasta "Embalagens" dentro da pasta
  // de fotos no MEGA. count NULL = nunca contado (≠ 0 = pasta vazia).
  embalagens_url: string | null
  embalagens_path: string | null
  embalagens_count: number | null
  midias_contadas_em: string | null
  // Coluna Prioridade da sub-aba Produtos, só leitura (M-296, 02/12/2026; a sub-aba saiu na
  // M-529): a prioridade do produto no Estoque para os números da linha, texto pronto do servidor
  // (".sp", ".sp (2 de 4)", ".ci (1 de 4) · .sp (2 de 4)"). A prioridade é escolhida no Estoque,
  // dentro do produto: a tela não mostra mais nem grava.
  prioridade_produto?: string | null
  // Colunas Modelo / Nº do certificado / Validade da sub-aba Produtos (05/11/2026;
  // a sub-aba saiu na M-529, a grade mostra o certificado pelo /grid). Desde a M-69
  // (26/11/2026): o certificado ligado ao código sem a tag (desde a M-142,
  // escolhido em Produtos 2 › cadastro do produto › Certificado; sem ligação,
  // o gravado na linha, certificacao_id). Modelo só leitura.
  certificacao?: CertificacaoDoProduto | null
  certificacao_id?: string | null
  // Os códigos da linha estão ligados a certificados DIFERENTES: os nomes
  // deles. O sistema não escolhe sozinho (vale o gravado) e a tela avisa.
  certificacao_conflito?: string[]
  // Prazo da garantia do produto, em meses (0..120; 0 = sem garantia, "se for
  // avulso não tem garantia"; NULL = sem prazo cadastrado). Era a coluna
  // "Garantia (meses)" da sub-aba Produtos (06/11/2026; saiu na M-529 — desde a
  // M-525 a Garantia é digitada no cadastro do produto).
  garantia_meses: number | null
  created_at: string
  updated_at: string
}
type CertificacaoDoProduto = {
  id: string
  produto: string | null
  modelo: string | null
  certificado: string | null
  numero: string | null
  fim: string | null
  // Garantia (meses) do certificado (06/11/2026). Com valor, a coluna
  // Garantia (meses) do produto vem dele; null = o produto tem a dele.
  garantia_meses?: number | null
}

// M-526 item 9 (06/12/2026): depois da carga das linhas pelo cadastro, a linha de Vendas nasce,
// muda e sai só pelo cadastro do produto (Estoque › Produtos 2) — o acerto sozinho grava o SKU, o
// Produto, a Tabela (categoria de venda) e os Kits, que ficam só leitura na grade (kits e custo). O
// servidor diz se já vale (GET /api/pricing/linhas-do-cadastro) e recusa de qualquer jeito (409
// linhas_do_cadastro, também no PATCH desses campos) — sem a resposta, a tela fica como era.
// M-529 (06/12/2026): a sub-aba Produtos saiu; a marca é lida com a grade e as pendências do último
// acerto aparecem acima dela.
const CODE_LINHAS_DO_CADASTRO = 'linhas_do_cadastro'
const LINHAS_DO_CADASTRO = 'As linhas de Vendas nascem do cadastro do produto (Estoque › Produtos 2).'
const DICA_DO_CADASTRO = 'Vem do cadastro do produto (Estoque › Produtos 2): muda lá, e a linha se acerta sozinha.'
const CAMPOS_DO_CADASTRO = new Set(['sku', 'name', 'product_type', 'department', ...Array.from({ length: 8 }, (_, i) => `cost_kit${i + 1}`)])
type AcertoDasLinhas = { situacao: string; feito: Record<string, number>; pendencias: string[]; em: string }
type LinhasDoCadastro = { ligado: boolean; mensagem: string; ultimo: AcertoDasLinhas | null }
const linhasDoCadastro = ref<LinhasDoCadastro | null>(null)
const linhasDoCadastroLigado = computed(() => !!linhasDoCadastro.value?.ligado)
const pendenciasDoCadastro = computed(() => linhasDoCadastro.value?.ultimo?.pendencias ?? [])
function soLeituraDoCadastro(field: string): boolean {
  return linhasDoCadastroLigado.value && CAMPOS_DO_CADASTRO.has(field)
}
async function loadLinhasDoCadastro() {
  try {
    linhasDoCadastro.value = await api<LinhasDoCadastro>('/api/pricing/linhas-do-cadastro')
  } catch {
    // Sem a resposta: a tela fica como estava (o servidor recusa o que não pode).
  }
}

// M-529 (06/12/2026): o Catálogo (preco_catalogo) é digitado na coluna Catálogo da grade (antes,
// na sub-aba Produtos). Vazio, ou 0, = "—". M-704 (09/12/2026): as contas ML Catálogo não calculam
// mais sobre ele, e sim sobre o custo da linha (kit 1) — a coluna continua só para ver e guardar.
const TITULO_CATALOGO = 'Preço base do anúncio de catálogo do Mercado Livre (R$), um por linha. As colunas do grupo ML Catálogo calculam sobre o custo da linha (kit 1), igual ao ML kit 1 — não sobre este valor.'
function textoCatalogo(p: PricingProduct): string {
  const v = p.preco_catalogo
  if (v == null || v === '') return '—'
  const n = Number(v)
  return Number.isFinite(n) && n > 0 ? n.toFixed(0) : '—'
}

// =========================================================== inline-edit infra

type EditKey = { id: string; field: string }
const editing = ref<EditKey | null>(null)
const editValue = ref<string>('')
const editInputRef = ref<HTMLInputElement | HTMLSelectElement | null>(null)
function setEditInputRef(el: any) {
  if (el) editInputRef.value = el
}
const savedFlash = ref<Set<string>>(new Set())

function flash(id: string, field: string) {
  const k = `${id}::${field}`
  savedFlash.value.add(k)
  setTimeout(() => savedFlash.value.delete(k), 1200)
}

function isEditing(id: string, field: string) {
  return editing.value?.id === id && editing.value?.field === field
}

function isFlashed(id: string, field: string) {
  return savedFlash.value.has(`${id}::${field}`)
}

function cancelEdit() {
  editing.value = null
  editValue.value = ''
}

async function focusEditInput() {
  await nextTick()
  const el = editInputRef.value
  if (el) {
    el.focus()
    if ('select' in el) (el as HTMLInputElement).select?.()
    return
  }
  // Fallback: setEditInputRef sometimes hasn't been called yet on the
  // first tick when the v-if just remounted the input — retry once on
  // the next macrotask before giving up.
  setTimeout(() => {
    const el2 = editInputRef.value
    if (!el2) return
    el2.focus()
    if ('select' in el2) (el2 as HTMLInputElement).select?.()
  }, 0)
}

// =========================================================== account inline edit

// Anotações da conta na aba Contas, nesta ordem (M-55, 25/11/2026): Afiliado |
// Desconto | Ads | Custo total | Margem mínima | Obs. `observation` é a "Obs";
// Ads abre o painel do M-12 (gravado à parte, não no texto `ads`). Afiliado,
// Desconto, Custo total e Margem mínima são % próprios, fora do cálculo do preço.
// Desconto até, Cupom até e Oferta limite saíram da tela (ficam no banco), e os
// textos antigos discount/affiliate/coupon/offer também ficam só no banco.
// `soAdmin`: só o ADM muda (Custo total, M-56; Margem mínima, M-85).
// `soAdminVe`: só o ADM vê — a coluna nem aparece para os outros, na tela e no
// Excel (Margem mínima, M-85; o servidor também não manda o valor).
// `cabecalho`: o título em linhas ("Margem" / "mínima"); sem ele, `label`.
type CampoAnotacao = {
  key: string
  label: string
  tipo?: 'pct'
  soAdmin?: boolean
  soAdminVe?: boolean
  titulo?: string
  cabecalho?: string[]
}
const STORE_NOTE_FIELDS: CampoAnotacao[] = [
  { key: 'afiliado_pct', label: 'Afiliado', tipo: 'pct', titulo: 'Quanto pode gastar com afiliado (%)' },
  { key: 'desconto_pct', label: 'Desconto', tipo: 'pct', titulo: 'Desconto da conta (%) — só anotação, fora do cálculo do preço' },
  { key: 'ads', label: 'Ads', titulo: '% Geral que a conta pode gastar em Ads — clique para abrir o Ads (gasto por dia e % por produto)' },
  {
    key: 'custo_total_pct', label: 'Custo total', tipo: 'pct', soAdmin: true,
    titulo: 'Teto de Desconto + Afiliado ou de Desconto + Ads (vale o maior dos dois). Vazio = sem teto. Só o administrador muda',
  },
  {
    key: 'margem_minima_pct', label: 'Margem mínima', tipo: 'pct', soAdmin: true, soAdminVe: true,
    cabecalho: ['Margem', 'mínima'],
    titulo: 'Margem mínima da conta (%). Só o administrador vê e muda.',
  },
  { key: 'observation', label: 'Obs' },
]

// As anotações que esta pessoa vê (M-85): a Margem mínima só para o ADM. É a
// lista do colspan e do Excel (a da tabela é colunasContasNaTela, M-477).
const camposAnotacao = computed(() => STORE_NOTE_FIELDS.filter((f) => !f.soAdminVe || isAdmin.value))

// M-477 (04/12/2026): as colunas da tabela de contas, na ordem de fábrica (Plataforma e Conta ficam
// no começo e os botões no fim). Arrastando a linha no Layout ▾ (peça comum, M-470) mudam de lugar
// as 5 dele; as outras ficam paradas. Fica neste navegador, uma para os 3 departamentos, com as só
// do ADM na lista de todos. `campos` = a anotação da coluna (a Obs é "obs" aqui e `observation` lá).
type ColunaConta = { chave: string; soAdmin?: boolean; campos: CampoAnotacao[] }
const COLUNAS_CONTAS: ColunaConta[] = [
  { chave: 'catalogo', campos: [] },
  { chave: 'salvado', campos: [] }, // M-586
  { chave: 'equipe', campos: [] },
  { chave: 'kit', soAdmin: true, campos: [] },
  { chave: 'comissao', soAdmin: true, campos: [] },
  { chave: 'margem-frete', soAdmin: true, campos: [] }, // os pares marg/frete, juntos
  ...STORE_NOTE_FIELDS.map((f) => ({ chave: f.key === 'observation' ? 'obs' : f.key, soAdmin: f.soAdminVe, campos: [f] })),
]
const CHAVE_COLUNAS_ORDEM_CONTAS = 'precos.contas.colunasOrdem'
const {
  lista: colunasContasOrdenadas,
  original: ordemOriginalContas,
  pegar: pegarColunaConta,
  classe: classeDaColunaConta,
  estilo: estiloDaColunaConta,
  cabecalho: cabecalhoDaColunaConta,
} = useOrdemColunas(COLUNAS_CONTAS, { chave: CHAVE_COLUNAS_ORDEM_CONTAS })
// As que a pessoa vê: o cabeçalho, a linha de adicionar e as das contas andam por esta lista.
const colunasContasNaTela = computed(() => colunasContasOrdenadas.value.filter((c) =>
  (!c.soAdmin || isAdmin.value) && mostraColunaConta(c.chave)))

// Quem muda o campo: Custo total e Margem mínima só o ADM; os outros, quem
// edita Contas.
function podeEditarAnotacao(f: CampoAnotacao): boolean {
  return f.soAdmin ? isAdmin.value : canEditContas.value
}

// M-86 (26/11/2026): com a Margem mínima preenchida, o Custo total é calculado
// pelo servidor e fica travado para todos, inclusive o ADM (fundo transparente,
// texto cinza, sem digitar). Quem não é ADM não recebe a Margem mínima: vê o
// Custo total travado como sempre, sem saber que é calculado.
function calculadoPelaMargemMinima(acc: Account, f: CampoAnotacao): boolean {
  return f.key === 'custo_total_pct' && acc.margem_minima_pct != null && acc.margem_minima_pct !== ''
}

function anotacaoTravada(acc: Account, f: CampoAnotacao): boolean {
  return !podeEditarAnotacao(f) || calculadoPelaMargemMinima(acc, f)
}

// O título da caixinha; com o aviso do Custo total abaixo da soma, ele vai junto.
function tituloAnotacao(acc: Account, f: CampoAnotacao): string | undefined {
  let titulo = f.titulo
  if (calculadoPelaMargemMinima(acc, f)) titulo = 'Calculado pela Margem mínima'
  else if (f.soAdmin && !podeEditarAnotacao(f)) titulo = 'Só o administrador muda o Custo total'
  const aviso = avisoNoCampo(acc, f)
  return aviso ? `${titulo}. ${aviso}` : titulo
}

function textoAnotacao(acc: Account, f: CampoAnotacao): string {
  const v = (acc as any)[f.key]
  if (v == null || v === '') return ''
  return f.tipo === 'pct' ? String(Number(v)).replace('.', ',') : String(v)
}

// M-56: o servidor recusa (422 custo_total_estourado) a gravação que faria
// Desconto + o maior entre Afiliado e Ads (M-94) passar do Custo total; o aviso
// mostra só a dupla que passou. O campo fica com a borda
// vermelha, o aviso do servidor aparece junto dele e o valor volta ao anterior.
// Conta que já está acima do teto (M-86): o servidor aceita o que não aumenta a
// soma (baixar um campo por vez), mesmo sem caber ainda.
type ErroCustoTotal = { id: string; campo: string; mensagem: string }
const erroCustoTotal = ref<ErroCustoTotal | null>(null)

function erroCustoTotalDe(e: any): string | null {
  const d = e?.data?.detail
  if (d?.code !== 'custo_total_estourado') return null
  return d.mensagem || 'Passa do Custo total. Não gravado.'
}

function estourouCustoTotal(acc: Account, campo: string): string | null {
  const e = erroCustoTotal.value
  return e && e.id === acc.id && e.campo === campo ? e.mensagem : null
}

// Campos próprios: gravam ao sair do campo (o Enter tira o foco), com o
// `lerPct` da margem (só número de 0 a 100, com decimal). Valor inválido volta
// ao que estava, com aviso; igual ao atual não grava.
function gravarAnotacao(acc: Account, f: CampoAnotacao, ev: Event) {
  if (anotacaoTravada(acc, f)) return
  const el = ev.target as HTMLInputElement
  const valor = lerPct(el.value)
  if (valor === undefined) {
    toast.error(`${f.label}: valor inválido`, 'Use só número de 0 a 100, ex.: 4 ou 4,5')
    el.value = textoAnotacao(acc, f)
    return
  }
  el.value = valor == null ? '' : String(valor).replace('.', ',')
  if (el.value === textoAnotacao(acc, f)) return
  if (estourouCustoTotal(acc, f.key)) erroCustoTotal.value = null
  void _patchAccount(acc.id, f.key, el.value)
}

function desfazerAnotacao(acc: Account, f: CampoAnotacao, ev: Event) {
  const el = ev.target as HTMLInputElement
  el.value = textoAnotacao(acc, f)
  el.blur()
}

// ---------- Ads da aba Contas (M-12, 18/11/2026; migration 0503)
// A célula Ads é a caixinha com o % Geral (M-55, 25/11/2026) e abre o painel
// "Amazon kfa" (M-57): cabeçalho Produto | Pode gastar (%) | ROAS mínimo |
// Gasto por dia (R$), a linha [x] Geral na mesma grade (ROAS mínimo = 100 ÷ %
// calculado) e [x] Por produto (% e gasto por dia de cada produto do
// departamento; % vazio = usa a Geral). O "% gasto real" e o "ROAS real"
// continuam no Marketing, fora da janela. Grava no servidor ao sair do campo,
// com Enter ou ao fechar; quem não edita Contas só vê. Fora do cálculo de
// preço. O texto antigo (`ads`) fica no banco.
// M-78 (26/11/2026): logo abaixo do título, a linha [x] Geral [x] Produto (o
// antigo "Por produto"), UM OU OUTRO (marcar uma desmarca a outra; clicar na
// marcada desmarca = conta sem Ads). Geral: só a linha "Todos os produtos"
// com o % Geral, o ROAS mínimo e o gasto por dia. Produto: só a busca e a
// lista; produto sem % próprio fica sem Ads ("—"), não usa mais o Geral.
// Trocar não apaga nada. Conta sem nada gravado = Geral.
// M-79 + M-80 (26/11/2026): com Produto marcado, a mesma linha ganha, depois
// de um traço fino, o filtro "Categoria de venda ▾" e a caixinha "Ads" (só os
// produtos com Ads nesta conta); a lista ganha a coluna "Categoria de venda"
// depois do nome (janela de 40rem). Os dois filtros são só da tela: somam com
// a busca, não gravam e voltam zerados ao abrir a janela ou trocar de
// departamento.
type AdsValores = { pode_gastar_pct: number | null; gasto_dia: number | null }
type AdsConta = AdsValores & {
  ads_geral_ligada: boolean
  ads_por_produto_ligada: boolean
  produtos: Record<string, AdsValores>
  real: { pct_gasto: number | null; roas: number | null }
}
// M-79: categoria de venda = o segmento do produto (filho do centro de custo da aba).
type AdsCategoria = { id: string; name: string }
type AdsResposta = {
  department: string
  pode_editar: boolean
  produtos: { id: string; sku: string; name: string; categoria: AdsCategoria | null }[]
  // As opções do filtro "Categoria de venda", na ordem das colunas da aba.
  categorias: AdsCategoria[]
  contas: Record<string, AdsConta>
}
// Conta sem nada gravado (ou criada depois da leitura): o padrão do servidor.
const ADS_PADRAO: AdsConta = {
  ads_geral_ligada: true,
  pode_gastar_pct: null,
  gasto_dia: null,
  ads_por_produto_ligada: false,
  produtos: {},
  real: { pct_gasto: null, roas: null },
}
const ads = ref<AdsResposta | null>(null)
const adsErro = ref(false)
const buscaAdsProduto = ref('')
// Os filtros da lista do Produto (M-79 e M-80), como a busca: uma só para
// todas as contas, só da tela (não gravam, não ficam lembrados) e zerados a
// cada abertura da janela e a cada troca de departamento.
// M-79: ids das categorias de venda marcadas (nenhuma = todas).
const filtroCategoriaAds = ref<string[]>([])
const menuCategoriaAdsAberto = ref(false)
// M-80: caixinha "Ads" = só os produtos com Ads nesta conta (% próprio ou
// gasto por dia = têm linha em pricing_ads_produto; a mesma regra que os põe
// no topo). Não usa gasto real nem campanha (o Marketing só tem por conta).
const soComAds = ref(false)
// Produtos limpos com a caixinha "Ads" ligada: continuam na lista (a linha não
// some debaixo do cursor) até a caixinha ser desligada e ligada ou a janela reabrir.
const adsMantidosNoFiltro = ref(new Set<string>())
const podeEditarAds = computed(() => !!ads.value?.pode_editar)
let seqAds = 0
// Por conta: só a resposta da última gravação vale (duas no ar ao mesmo tempo).
const seqAdsConta: Record<string, number> = {}

async function carregarAds() {
  if (import.meta.server) return
  const dep = department.value
  const seq = ++seqAds
  ads.value = null
  adsErro.value = false
  try {
    const r = await api<AdsResposta>(`/api/pricing/ads?department=${encodeURIComponent(dep)}`)
    if (seq === seqAds) ads.value = r
  } catch {
    if (seq === seqAds) adsErro.value = true
  }
}

function adsDa(accId: string): AdsConta {
  return ads.value?.contas[accId] ?? ADS_PADRAO
}

// A Geral que vale: com a caixa ligada e % gravado; senão nenhuma ("—").
function pctGeralAds(c: AdsConta): number | null {
  return c.ads_geral_ligada ? c.pode_gastar_pct : null
}

// Qual das duas vale (M-78: um ou outro; o servidor já manda só uma, a Geral
// ganha se vierem as duas). null = conta sem Ads.
function modoAds(c: AdsConta): 'geral' | 'produto' | null {
  if (c.ads_geral_ligada) return 'geral'
  return c.ads_por_produto_ligada ? 'produto' : null
}

// O % do produto: só o próprio, com "Produto" marcado; sem ele, sem Ads.
function pctDoProdutoAds(c: AdsConta, prodId: string): number | null {
  return modoAds(c) === 'produto' ? (c.produtos[prodId]?.pode_gastar_pct ?? null) : null
}

// ---------- Custo total abaixo de Desconto + o maior entre Afiliado e Ads (M-86, item 7)
// O Custo total calculado pela Margem mínima pode ficar abaixo do que já está
// gravado: o servidor grava assim mesmo (não barra quem mexeu na Margem mínima,
// na marg ou na comissão) e a caixinha do Custo total fica com a borda vermelha
// e o aviso até alguém corrigir. A conta é a da trava do servidor
// (services/pricing/custo_total.py). M-94: a venda vem por Ads OU por afiliado,
// então é Desconto + o MAIOR entre Afiliado e Ads — o Ads é o MAIOR que vale
// (com "Geral", o % Geral; com "Produto", o maior % próprio dos produtos da aba).

// O maior Ads que vale na conta; sem Ads, 0.
function maiorAdsDaConta(c: AdsConta, produtos: string[]): number {
  const modo = modoAds(c)
  if (modo === 'geral') return Number(c.pode_gastar_pct ?? 0)
  if (modo !== 'produto') return 0
  let maior = 0
  for (const id of produtos) {
    const v = c.produtos[id]?.pode_gastar_pct
    if (v != null && Number(v) > maior) maior = Number(v)
  }
  return maior
}

// Só a dupla que passou (a maior; empate, a do Afiliado, como o servidor):
// "Desconto 2% + Ads 7% = 9% passa do Custo total (6%)" ou "Afiliado 7% +
// Desconto 2% = 9% passa do Custo total (6%)"; null se cabe (ou se a conta não
// tem Custo total). Conta em centésimos: os % têm 2 casas.
function avisoSomaAcimaDoCustoTotal(acc: Account, adsPct: number): string | null {
  const teto = acc.custo_total_pct
  if (teto == null || teto === '') return null
  const centesimos = (v: unknown) => Math.round(Number(v || 0) * 100)
  const afiliado = centesimos(acc.afiliado_pct)
  const desconto = centesimos(acc.desconto_pct)
  const adsC = centesimos(adsPct)
  const soma = desconto + Math.max(afiliado, adsC)
  const limite = centesimos(teto)
  if (soma <= limite) return null
  const pct = (c: number) => String(c / 100).replace('.', ',')
  const dupla = adsC > afiliado
    ? `Desconto ${pct(desconto)}% + Ads ${pct(adsC)}%`
    : `Afiliado ${pct(afiliado)}% + Desconto ${pct(desconto)}%`
  return `${dupla} = ${pct(soma)}% passa do Custo total (${pct(limite)}%)`
}

// conta → aviso, das contas da aba (o Ads só depois que a janela de Ads carrega).
const avisosCustoTotal = computed(() => {
  const m = new Map<string, string>()
  const produtos = ads.value?.produtos.map((p) => p.id) ?? []
  for (const acc of accountsCurrent.value) {
    const aviso = avisoSomaAcimaDoCustoTotal(acc, ads.value ? maiorAdsDaConta(adsDa(acc.id), produtos) : 0)
    if (aviso) m.set(acc.id, aviso)
  }
  return m
})

function avisoNoCampo(acc: Account, f: CampoAnotacao): string | null {
  return f.key === 'custo_total_pct' ? (avisosCustoTotal.value.get(acc.id) ?? null) : null
}

// O X fecha a caixinha do aviso (a borda vermelha fica); outro valor reabre.
const avisosFechados = ref<Record<string, string>>({})
function avisoAberto(acc: Account, f: CampoAnotacao): string | null {
  const aviso = avisoNoCampo(acc, f)
  return aviso && avisosFechados.value[acc.id] !== aviso ? aviso : null
}
function fecharAvisoCustoTotal(acc: Account) {
  const aviso = avisosCustoTotal.value.get(acc.id)
  if (aviso) avisosFechados.value = { ...avisosFechados.value, [acc.id]: aviso }
}

// Clique numa das caixas: marcar uma desmarca a outra; clicar na marcada
// desmarca (as duas desmarcadas = conta sem Ads). Nada é apagado.
function trocarModoAds(accId: string, modo: 'geral' | 'produto') {
  const atual = modoAds(adsDa(accId))
  const mudanca: Partial<AdsConta> =
    atual === modo
      ? modo === 'geral'
        ? { ads_geral_ligada: false }
        : { ads_por_produto_ligada: false }
      : modo === 'geral'
        ? { ads_geral_ligada: true, ads_por_produto_ligada: false }
        : { ads_por_produto_ligada: true, ads_geral_ligada: false }
  void gravarAds(accId, mudanca)
}

// Ajuda do botão da caixinha de Ads na tabela de Contas.
function tituloBotaoAds(c: AdsConta): string {
  const modo = modoAds(c)
  if (modo === 'produto') return 'Ads por produto — clique para ver o % e o gasto por dia de cada produto'
  if (modo === 'geral') return 'Ads da conta: % Geral — clique para ver o gasto por dia ou trocar para Produto'
  return 'Conta sem Ads — clique para escolher Geral ou Produto'
}

// ROAS mínimo = 100 ÷ % (2% → 50); sem % ou com 0% não há ("—").
function roasMinimo(pct: number | null): number | null {
  return pct ? 100 / pct : null
}

function fmtRoas(v: number | null): string {
  return v == null ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: 1 })
}

function fmtGasto(v: number | null | undefined): string {
  return v == null ? '' : v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// Gasto por dia: "50", "50,90", "1.234,56", "3.000" → reais com centavos;
// vazio → null; outra coisa ou negativo → undefined (não grava). Ponto sem
// vírgula em grupos de 3 é milhar ("3.000" = 3 mil, não 3,00).
function lerGasto(texto: string): number | null | undefined {
  const t = texto.trim()
  if (!t) return null
  if (/^\d{1,3}(\.\d{3})+$/.test(t)) return Number(t.replace(/\./g, ''))
  const n = parseDec(texto)
  return Number.isFinite(n) && n >= 0 ? Math.round(n * 100) / 100 : undefined
}

// Os filtros só valem com "Produto" marcado (é quando o botão e a caixinha
// aparecem); com Geral ficam guardados até a janela fechar.
function filtroCategoriaAdsDe(c: AdsConta): string[] {
  return modoAds(c) === 'produto' ? filtroCategoriaAds.value : []
}

function filtroAdsLigado(c: AdsConta): boolean {
  return soComAds.value && modoAds(c) === 'produto'
}

// Lista do Produto: os produtos do departamento que passam na busca (SKU ou
// nome), no filtro Categoria de venda (M-79) e na caixinha Ads (M-80) — passa
// quem passa em todos —, primeiro os que têm valor próprio, como na Margem.
// `ate` para antes de um filtro ('busca' = só a busca; 'categoria' = busca +
// categoria): é com isso que a lista vazia diz qual filtro a esvaziou.
function produtosDoAds(c: AdsConta, ate: 'busca' | 'categoria' | 'ads' = 'ads') {
  const q = buscaAdsProduto.value.trim().toLowerCase()
  const cats = ate === 'busca' ? [] : filtroCategoriaAdsDe(c)
  const soAds = ate === 'ads' && filtroAdsLigado(c)
  const achados = (ads.value?.produtos ?? []).filter(
    (p) =>
      (!q || p.sku.toLowerCase().includes(q) || p.name.toLowerCase().includes(q)) &&
      (!cats.length || (!!p.categoria && cats.includes(p.categoria.id))) &&
      (!soAds || !!c.produtos[p.id] || adsMantidosNoFiltro.value.has(p.id)),
  )
  return [...achados.filter((p) => c.produtos[p.id]), ...achados.filter((p) => !c.produtos[p.id])]
}

// Lista vazia: diz o que a esvaziou — a caixinha Ads, o filtro de categoria,
// a busca ou o departamento sem produto.
function textoListaAdsVazia(c: AdsConta): string {
  if (produtosDoAds(c, 'categoria').length) return 'Nenhum produto com Ads nesta conta.'
  if (produtosDoAds(c, 'busca').length) return 'Nenhum produto com esse filtro.'
  return buscaAdsProduto.value.trim() ? 'Nenhum produto encontrado.' : 'Nenhum produto neste departamento.'
}

// M-79: marca ou desmarca uma categoria no filtro (só na tela).
function alternarCategoriaAds(id: string) {
  const atual = filtroCategoriaAds.value
  filtroCategoriaAds.value = atual.includes(id) ? atual.filter((x) => x !== id) : [...atual, id]
}

// M-79: clique na janela fora do botão/menu do filtro fecha o menu.
function fecharMenuCategoriaAdsFora(ev: Event) {
  const el = ev.target as Element | null
  if (menuCategoriaAdsAberto.value && !el?.closest?.('[data-filtro-ads-categoria]')) {
    menuCategoriaAdsAberto.value = false
  }
}

// M-80: liga ou desliga a caixinha "Ads"; os produtos limpos que estavam
// presos na lista saem.
function alternarFiltroAds() {
  soComAds.value = !soComAds.value
  adsMantidosNoFiltro.value = new Set()
}

// Zera os dois filtros e o menu (ao abrir a janela e ao trocar de departamento).
function zerarFiltrosAds() {
  filtroCategoriaAds.value = []
  menuCategoriaAdsAberto.value = false
  soComAds.value = false
  adsMantidosNoFiltro.value = new Set()
}

function textoErroAds(e: any): string {
  const status = e?.status ?? e?.response?.status
  if (status === 422) return 'Use % de 0 a 100 e gasto em reais (não negativo).'
  if (status === 403) return 'Só quem edita Contas altera o Ads.'
  if (status === 404) return 'Conta ou produto não encontrado — recarregue a página.'
  return 'Tente de novo; voltou ao que está salvo.'
}

// Custo total estourado na janela de Ads (M-56): o aviso fica junto do campo
// que foi recusado. `chave` = "geral:<campo>" ou "produto:<id>:<campo>".
const erroAds = ref<{ accId: string; chave: string; mensagem: string } | null>(null)

function chaveAds(mudanca: Partial<AdsConta>, prodId?: string): string {
  return `${prodId ? `produto:${prodId}` : 'geral'}:${Object.keys(mudanca).join(',')}`
}

// Aviso para mostrar num lugar da janela: a chave exata ou um começo dela.
function erroAdsEm(accId: string, chave: string, comeco = false): string | null {
  const e = erroAds.value
  if (!e || e.accId !== accId) return null
  return (comeco ? e.chave.startsWith(chave) : e.chave === chave) ? e.mensagem : null
}

// O aviso da troca Geral / Produto (M-78): fica embaixo da linha das caixas.
function erroAdsDoModo(accId: string): string | null {
  return erroAdsEm(accId, 'geral:ads_', true)
}

// O aviso da linha "Todos os produtos" (% ou gasto por dia da Geral).
function erroAdsDaLinhaGeral(accId: string): string | null {
  return erroAdsDoModo(accId) ? null : erroAdsEm(accId, 'geral:', true)
}

// A linha do Ads (a do produto, a da Geral ou a das caixas) está na janela
// aberta desta conta?
function linhaAdsNaTela(accId: string, prodId?: string, modo = false): boolean {
  if (typeof document === 'undefined') return false
  const painel = document.querySelector(`[data-ads-painel="${accId}"]`)
  if (!painel) return false
  const seletor = prodId ? `[data-ads-produto-linha="${prodId}"]` : modo ? '[data-ads-modo]' : '[data-ads-geral]'
  return !!painel.querySelector(seletor)
}

async function gravarAds(accId: string, mudanca: Partial<AdsConta>, prodId?: string) {
  const r = ads.value
  if (!r?.pode_editar) return
  const antes = adsDa(accId)
  const dep = r.department
  // M-80: com a caixinha "Ads" ligada, o produto mexido fica na lista mesmo
  // que fique sem Ads (até desligar e ligar a caixinha ou reabrir a janela).
  if (prodId && filtroAdsLigado(antes)) adsMantidosNoFiltro.value.add(prodId)
  // Já na tela; volta ao salvo se o servidor recusar.
  r.contas[accId] = prodId
    ? {
        ...antes,
        produtos: {
          ...antes.produtos,
          [prodId]: { pode_gastar_pct: null, gasto_dia: null, ...antes.produtos[prodId], ...mudanca },
        },
      }
    : { ...antes, ...mudanca }
  const seq = (seqAdsConta[accId] ?? 0) + 1
  seqAdsConta[accId] = seq
  const url = prodId
    ? `/api/pricing/ads/${encodeURIComponent(accId)}/produto/${encodeURIComponent(prodId)}`
    : `/api/pricing/ads/${encodeURIComponent(accId)}`
  try {
    const salvo = await api<AdsConta>(url, { method: 'PUT', body: mudanca })
    if (ads.value?.department === dep && seqAdsConta[accId] === seq) ads.value.contas[accId] = salvo
    if (erroAds.value?.accId === accId) erroAds.value = null
    flash(accId, 'ads')
  } catch (e: any) {
    // M-80: recusado com a caixinha "Ads" ligada — mesmo que ela tenha sido
    // ligada com o pedido no ar — a linha fica na lista com o aviso. A volta
    // ao salvo (logo abaixo) pode tirar o Ads do produto, e aí o filtro
    // esconderia a linha junto com o aviso, depois de linhaAdsNaTela já ter
    // visto a linha na tela (e não ter mandado o aviso solto).
    if (prodId && filtroAdsLigado(adsDa(accId))) adsMantidosNoFiltro.value.add(prodId)
    const estouro = erroCustoTotalDe(e)
    if (estouro) {
      erroAds.value = { accId, chave: chaveAds(mudanca, prodId), mensagem: estouro }
      // O aviso junto do campo só basta se a linha recusada está na janela
      // aberta. Janela fechada (gravou ao fechar) ou produto escondido pela
      // busca ou pelos filtros Categoria de venda / Ads: vai também no aviso solto.
      const ehModo = 'ads_geral_ligada' in mudanca || 'ads_por_produto_ligada' in mudanca
      if (!linhaAdsNaTela(accId, prodId, ehModo)) toast.error('Não salvou o Ads', estouro)
    } else {
      toast.error('Não salvou o Ads', textoErroAds(e))
    }
    if (ads.value?.department === dep && seqAdsConta[accId] === seq) ads.value.contas[accId] = antes
  }
}

// Campo de % ou de gasto do painel (Geral ou produto): o input diz de qual
// conta, campo e produto é (data-ads-*). Vazio apaga; inválido volta ao salvo.
function gravarCampoAds(ev: Event) {
  const el = ev.target as HTMLInputElement
  const { adsConta: accId, adsCampo, adsProduto: prodId } = el.dataset
  if (!accId || !podeEditarAds.value) return
  const campo = adsCampo === 'gasto_dia' ? 'gasto_dia' : 'pode_gastar_pct'
  const c = adsDa(accId)
  const salvo = (prodId ? c.produtos[prodId]?.[campo] : c[campo]) ?? null
  const valor = campo === 'gasto_dia' ? lerGasto(el.value) : lerPct(el.value)
  if (valor === undefined) {
    toast.error(
      'Valor inválido',
      campo === 'gasto_dia' ? 'Use o valor em reais, ex.: 50 ou 50,90; vazio apaga.' : 'Use um número de 0 a 100; vazio apaga.',
    )
    el.value = campo === 'gasto_dia' ? fmtGasto(salvo) : salvo == null ? '' : fmtPct(salvo)
    return
  }
  if (valor === salvo) return
  void gravarAds(accId, { [campo]: valor }, prodId)
}

// Esc ou clique fora fecham o painel com o campo ainda focado, sem change
// (igual ao menu da Margem): ao fechar, grava o campo que está com o foco.
// Ao abrir, a busca de produto começa vazia e os filtros Categoria de venda e
// Ads (M-79/M-80) zerados; o menu de categorias fecha junto com a janela.
function abrirOuFecharAds(aberto: boolean) {
  menuCategoriaAdsAberto.value = false
  if (aberto) {
    buscaAdsProduto.value = ''
    zerarFiltrosAds()
    erroAds.value = null
    return
  }
  if (typeof document === 'undefined') return
  const el = document.activeElement as HTMLInputElement | null
  if (el?.closest?.('[data-menu-ads]') && el.dataset.adsConta) gravarCampoAds({ target: el } as unknown as Event)
}

function startEditAccount(acc: Account, field: string) {
  if (!canEditContas.value) return
  // Flush any pending edit BEFORE overwriting editing.value. commitEditAccount
  // is now synchronous — it captures + clears in the same tick and dispatches
  // the PATCH fire-and-forget — so calling it here cannot race with the new
  // edit we're about to start.
  if (
    editing.value &&
    (editing.value.id !== acc.id || editing.value.field !== field)
  ) {
    commitEditAccount()
  }
  editing.value = { id: acc.id, field }
  if (field === 'platform' && erroPlataforma.value?.id === acc.id) erroPlataforma.value = null
  // Na coluna de catálogo a margem editada é a própria (vazio = a da conta).
  const raw = ehCatalogo(acc) && field.startsWith('margin')
    ? acc.margens_catalogo?.[field.slice('margin'.length)] ?? null
    : (acc as any)[field]
  if (field === 'commission' || field.startsWith('margin')) {
    const n = raw == null || raw === '' ? null : Number(raw)
    editValue.value = n == null || Number.isNaN(n) ? '' : (n * 100).toFixed(2).replace(/\.?0+$/, '')
  } else if (field.startsWith('shipping')) {
    editValue.value = raw == null || raw === '' ? '' : String(raw)
  } else if (field === 'kit_number') {
    editValue.value = String(raw ?? 1)
  } else {
    editValue.value = raw == null ? '' : String(raw)
  }
  focusEditInput()
}

// Aceita decimal BRASILEIRO nos campos numéricos digitados: "674,50" →
// 674.5 e "1.234,56" → 1234.56 (com vírgula, pontos são milhar). Number()
// puro devolvia NaN pra vírgula: o cadastro de produto mandava "NaN" pro
// backend (422 → banner create_failed, Eduardo 2026-08-24) e as edições
// inline simplesmente não salvavam.
function parseDec(raw: unknown): number {
  const s = String(raw ?? '').trim()
  if (!s) return NaN
  const norm = s.includes(',') ? s.replace(/\./g, '').replace(',', '.') : s
  return Number(norm)
}

// SSH parity: commit is SYNCHRONOUS. Reads editing.value + editValue.value
// the moment blur/enter fires, clears them immediately, then dispatches
// the PATCH fire-and-forget. Keeping this sync (not async) guarantees the
// snapshot can't be reassigned by another scheduled microtask between
// capture and clear — we're already running synchronously inside the
// blur callback.
function commitEditAccount(): void {
  const snap = editing.value
  if (!snap) return
  const { id, field } = snap
  const raw = editValue.value.trim()
  editing.value = null
  editValue.value = ''
  void _patchAccount(id, field, raw)
}

async function _patchAccount(id: string, field: string, raw: string) {
  const acc = accounts.value.find((x) => x.id === id)
  if (!acc) return
  // Coluna de catálogo: só a margem própria dos tipos se edita.
  if (ehCatalogo(acc)) {
    if (field.startsWith('margin')) await _patchMargemCatalogo(acc, field, raw)
    return
  }

  const payload: Record<string, unknown> = {}

  if (field === 'name') {
    if (!raw) return
    payload.name = raw
  } else if (field === 'platform') {
    // Conta ML com Clássico e Premium não troca de plataforma por aqui (o par
    // ficaria meio ML, meio outra plataforma).
    if (!raw || raw === acc.platform || parDe(acc)) return
    // Sair do ML apaga a coluna de catálogo da conta no servidor (e os preços
    // fixados à mão nela): pede confirmação, igual ao Desligar.
    if (
      raw !== 'mercadolivre' &&
      catalogoAtivo(acc) &&
      !confirm(
        `Trocar a plataforma de "${acc.name}"?\n\n` +
          'O Catálogo ML desta conta sai da tela Vendas; os preços fixados à mão e as margens próprias do catálogo são apagados.',
      )
    ) return
    payload.platform = raw
  } else if (field === 'kit_number') {
    const n = parseInt(raw)
    if (!Number.isFinite(n) || n < 1 || n > 8) return
    payload.kit_number = n
  } else if (field === 'commission') {
    if (!raw) {
      payload.commission = null
    } else {
      const pct = parseDec(raw)
      if (Number.isNaN(pct)) return
      payload.commission = (pct / 100).toFixed(4)
    }
  } else if (field.startsWith('margin')) {
    if (!raw || raw === '-' || raw === '—') {
      payload[field] = null
    } else {
      const pct = parseDec(raw)
      if (Number.isNaN(pct)) return
      payload[field] = (pct / 100).toFixed(4)
    }
  } else if (field.startsWith('shipping')) {
    if (!raw || raw === '-' || raw === '—') {
      payload[field] = null
    } else {
      const n = parseDec(raw)
      if (Number.isNaN(n)) return
      payload[field] = n
    }
  } else if (field.startsWith('observation') || field === 'discount' || field === 'affiliate' || field === 'ads' || field === 'coupon' || field === 'offer' || field === 'email' || field === 'phone') {
    payload[field] = raw || null
  } else if (field === 'afiliado_pct' || field === 'desconto_pct' || field === 'custo_total_pct' || field === 'margem_minima_pct') {
    const v = lerPct(raw)
    if (v === undefined) return
    payload[field] = v
  } else {
    return
  }

  // Optimistic update: paint the new value before the round-trip.
  const antes: Record<string, unknown> = {}
  for (const k of Object.keys(payload)) antes[k] = (acc as any)[k]
  Object.assign(acc, payload)

  try {
    const updated = await api<Account>(`/api/pricing/accounts/${id}`, {
      method: 'PATCH',
      body: payload,
    })
    Object.assign(acc, updated)
    // Conta ML com par: o servidor gravou o mesmo no Premium (M-53) — e o
    // Custo total que ele recalculou pela Margem mínima (M-86), nas duas.
    espelharNaIrma(acc, [...Object.keys(payload), 'custo_total_pct'])
    // O servidor apagou a coluna de catálogo (conta saiu do ML): tira ela da
    // lista local, senão o controle continua "Ligado" quando a conta volta
    // para o ML.
    if (!updated.conta_catalogo_id) {
      accounts.value = accounts.value.filter((x) => !(ehCatalogo(x) && x.conta_base_id === id))
    }
    if (erroCustoTotal.value?.id === id) erroCustoTotal.value = null
    if (field === 'platform' && erroPlataforma.value?.id === id) erroPlataforma.value = null
    flash(id, field)
  } catch (e: any) {
    // M-56: passou do Custo total — nada gravado; o campo volta ao anterior,
    // com a borda vermelha e o aviso do servidor junto dele.
    const estouro = erroCustoTotalDe(e)
    if (estouro) {
      Object.assign(acc, antes)
      erroCustoTotal.value = { id, campo: field, mensagem: estouro }
      return
    }
    // Troca de plataforma recusada (ex.: 400 tipo_obrigatorio, para ML): o
    // valor volta e a mensagem do servidor fica na célula.
    const d = e?.data?.detail
    if (field === 'platform' && (e?.status ?? e?.response?.status) === 400 && (d?.message || d?.mensagem)) {
      Object.assign(acc, antes)
      erroPlataforma.value = { id, mensagem: d.message || d.mensagem }
      return
    }
    accountsErr.value = e?.data?.detail?.code ?? 'save_failed'
    // Reload to revert the optimistic update on failure.
    await loadAccounts()
  }
}

// Margem própria do catálogo (07/10/2026): PATCH na conta de catálogo só com
// a margem do tipo. Vazio grava null = volta a usar a margem da conta de kit.
async function _patchMargemCatalogo(filha: Account, field: string, raw: string) {
  const t = field.slice('margin'.length)
  let valor: string | null = null
  if (raw && raw !== '-' && raw !== '—') {
    const pct = parseDec(raw)
    if (Number.isNaN(pct)) return
    valor = (pct / 100).toFixed(4)
  }
  const antes = filha.margens_catalogo ?? {}
  const atual = antes[t] == null || antes[t] === '' ? null : Number(antes[t])
  if (atual === (valor == null ? null : Number(valor))) return
  // Pinta já; a resposta do servidor confirma.
  filha.margens_catalogo = { ...antes, [t]: valor }
  try {
    const updated = await api<Account>(`/api/pricing/accounts/${filha.id}`, {
      method: 'PATCH',
      body: { [field]: valor },
    })
    Object.assign(filha, updated)
    flash(filha.id, field)
  } catch (e: any) {
    accountsErr.value = e?.data?.detail?.message ?? e?.data?.detail?.code ?? 'save_failed'
    await loadAccounts()
  }
}

// =========================================================== excluir várias (M-572)
// M-572 (Harry 07/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO, a peça da M-550:
// composables/useSelecaoLote.ts e components/SelecaoLote*.vue): saiu a coluna Ações (a lixeira de
// cada linha, com o confirm). Cada conta tem a caixinha na 1ª coluna (só marca; editar continua na
// célula); à direita da barra, Selecionar todos | lixeira | "37 contas · 0 selecionadas" ×. O
// contador é o "N conta(s)" de antes: as contas da tela com a busca e os filtros de agora.
// A lixeira abre a janela "Excluir selecionadas" com a plataforma e a conta de cada marcada e os
// avisos de hoje (no ML, saem o Clássico e o Premium e, se ligado, o Catálogo ML); sem detalhe do
// servidor, o Excluir liga logo. Vai 1 id por linha, o da lixeira de hoje (na ML, o do Clássico,
// nunca os 2 do par) para a rota de lote, que confere CADA conta como o DELETE de hoje (excluir
// Contas, a cerca de equipe, os mesmos efeitos). Recusada continua marcada, com o motivo.
// Sem guardar entre páginas: a busca, os filtros e a troca de Celular/Eletro/Mala limpam a
// seleção (nunca exclui conta escondida). Caixinhas, Selecionar todos e lixeira pela permissão de
// excluir Contas (sem ela, desligados com a dica); o + Incluir, pela de editar. Ninguém ganha nem
// perde acesso: o servidor decide como antes.
const SEM_PERMISSAO_EXCLUIR_CONTAS = 'Sem a permissão de excluir Contas'
const SEM_PERMISSAO_INCLUIR_CONTAS = 'Sem a permissão de editar Contas'

// "ML forpaper", "Amazon kfa", "ML Premium nexus" (conta do ML sem par: o tipo, como na coluna).
function nomeDaContaNaSelecao(a: Account): string {
  return [platformLabel(a.platform), tipoDaContaSolta(a), (a.name || '').trim()].filter(Boolean).join(' ')
}

// A linha da janela "Excluir selecionadas": plataforma e conta, com os avisos de hoje.
function linhaDaJanelaExcluir(a: Account): string {
  const par = parDe(a)
  const catalogo = (par ? [par.classico, par.premium] : [a]).some(catalogoAtivo)
  const nome = nomeDaContaNaSelecao(a)
  if (par) return `${nome}: saem o Clássico e o Premium${catalogo ? ' e o Catálogo ML' : ''}`
  return catalogo ? `${nome}: sai também o Catálogo ML` : nome
}

// As contas da tela (a busca e os filtros de agora) na ordem das linhas (por plataforma, A–Z): a
// janela lista as marcadas nessa ordem. São as mesmas do contador de antes (accountsFiltered).
const contasNaOrdemDaTela = computed(() => accountsGrouped.value.flatMap((g) => g.rows))

const selecaoContas = useSelecaoLote<Account>({
  itens: contasNaOrdemDaTela,
  idDe: (a) => a.id,
  nomeDe: nomeDaContaNaSelecao,
  singular: 'conta',
  plural: 'contas',
  genero: 'a',
  // A busca, os 3 filtros (Plataforma, Contas, Equipes), Celular/Eletro/Mala e a sub-aba.
  limparAo: [contasSearch, contasPlataformasDesmarcadas, contasNomesDesmarcados, contasEquipesDesmarcadas, department, tab],
  excluir: {
    pode: canDeleteContas,
    dica: SEM_PERMISSAO_EXCLUIR_CONTAS,
    lista: false, // a janela tem a lista própria (com os avisos do ML), no slot
    lote: rotaDeLote<Account>({ api, url: '/api/pricing/accounts/excluir-varios', idDe: (a) => a.id }).lote,
  },
  // Relê a lista: as que saíram somem (com o Premium e os catálogos); as recusadas seguem marcadas.
  aoTerminar: () => loadAccounts(),
})

async function autoMatchAccounts() {
  try {
    const r = await api<{ matched?: number; skipped?: number; updated?: number }>(
      '/api/pricing/accounts/auto-match',
      { method: 'POST' },
    )
    await loadAccounts()
    // Backend may report either `matched` (new field) or `updated` (legacy).
    const matched = r.matched ?? r.updated ?? 0
    const skipped = r.skipped ?? 0
    if (matched > 0) {
      toast.success(
        `${matched} conta(s) vinculada(s) com sucesso!`,
        skipped > 0 ? `${skipped} sem match` : undefined,
      )
    } else {
      toast.info('Todas as contas já estão vinculadas.', skipped > 0 ? `${skipped} sem match` : undefined)
    }
  } catch (e: any) {
    accountsErr.value = e?.data?.detail?.code ?? 'auto_match_failed'
    toast.error('Erro ao vincular integrações', accountsErr.value || undefined)
  }
}

// =========================================================== Salvado da conta (M-586)

// M-586 (07/12/2026): a caixinha "Salvado" da aba Contas. Marcada = a linha
// Salvado (todos os códigos com a Condição Salvado) precisa de anúncio nesta
// conta: sem anúncio, cartão vermelho mesmo sem preço. Desmarcada = a linha
// Salvado não acende "sem anúncio" nem "sem integração" aqui (a regra:
// lib/cartaoVermelho.ts). Grava na hora pelo PATCH da conta (no ML, pelo
// Clássico; o servidor grava o Premium junto) e relê a grade. Sem a permissão
// de editar Contas: travada, no estado de hoje.
const DICA_SALVADO = 'Condição Salvado: marcada = os produtos de Condição Salvado precisam ter anúncio nesta conta; sem anúncio, viram pendência (cartão vermelho), mesmo sem preço. Desmarcada = produto Salvado não precisa de anúncio aqui: não acende "sem anúncio" nem "sem integração"; se tiver anúncio, os outros avisos continuam. Produto Novo continua como hoje. Não mexe na margem salvado.'
const salvadoGravando = ref<{ id: string; ativo: boolean } | null>(null)

function salvadoMarcadoNaTela(acc: Account): boolean {
  const g = salvadoGravando.value
  return g && g.id === acc.id ? g.ativo : !!acc.exige_anuncio_salvado
}

function caixaSalvadoTravada(acc: Account): boolean {
  return !canEditContas.value || salvadoGravando.value != null || ehCatalogo(acc)
}

function dicaCaixaSalvado(_acc: Account): string {
  return canEditContas.value ? DICA_SALVADO : `${DICA_SALVADO} (sem permissão para mudar)`
}

// O clique: o DOM volta ao estado da tela (quem muda é o dado) e grava.
function alternarCaixaSalvado(acc: Account, ev: Event) {
  const el = ev.target as HTMLInputElement | null
  const marcar = !!el?.checked
  if (el) el.checked = salvadoMarcadoNaTela(acc)
  if (caixaSalvadoTravada(acc) || marcar === !!acc.exige_anuncio_salvado) return
  void gravarSalvado(acc, marcar)
}

async function gravarSalvado(acc: Account, ativo: boolean) {
  if (!canEditContas.value || salvadoGravando.value) return
  salvadoGravando.value = { id: acc.id, ativo }
  try {
    await api(`/api/pricing/accounts/${acc.id}`, { method: 'PATCH', body: { exige_anuncio_salvado: ativo } })
  } catch {
    // Volta ao estado anterior (nada foi gravado) e avisa.
    salvadoGravando.value = null
    toast.error('Não foi possível gravar. Tente de novo.')
    return
  }
  // Gravou: a tela já fica com o valor novo (no ML, o par junto), mesmo se a
  // releitura falhar; depois relê as contas e a grade de Vendas.
  for (const a of accounts.value) {
    if (a.id === acc.id || (acc.par_id && a.par_id === acc.par_id)) a.exige_anuncio_salvado = ativo
  }
  try {
    await loadAccounts()
    if (grid.value) await loadGrid()
    flash(acc.id, 'exige_anuncio_salvado')
  } finally {
    salvadoGravando.value = null
  }
}

// =========================================================== Catálogo ML da conta (M-54, M-585)

// M-585 (07/12/2026): a célula "Catálogo ML" é uma caixinha. Marcada = catálogo
// ligado (Clássico e Premium juntos: grava pelo id do Clássico e o servidor faz
// o mesmo no Premium). Marcar liga na hora; desmarcar abre a confirmação, porque
// desligar APAGA as colunas de catálogo, com os preços fixados à mão e as
// margens próprias. Conta que não é do ML: desmarcada e travada. Sem a
// permissão de editar Contas: travada, no estado de hoje.
const catalogoGravando = ref<{ id: string; ativo: boolean } | null>(null)
const catalogoDesligarId = ref<string | null>(null) // a confirmação aberta (Clássico)

// O que a caixinha mostra: durante a gravação, o que está sendo gravado.
function catalogoMarcadoNaTela(acc: Account): boolean {
  const g = catalogoGravando.value
  return g && g.id === acc.id ? g.ativo : catalogoAtivo(acc)
}

function caixaCatalogoTravada(acc: Account): boolean {
  return !canEditContas.value || !podeTerCatalogo(acc) || catalogoGravando.value != null
}

function dicaCaixaCatalogo(acc: Account): string {
  if (!podeTerCatalogo(acc)) return 'Catálogo só existe em conta do ML'
  const estado = catalogoAtivo(acc) ? 'Catálogo ML ligado' : 'Catálogo ML desligado'
  if (!canEditContas.value) return `${estado} (sem permissão para mudar)`
  return catalogoAtivo(acc) ? `${estado} — desmarque para desligar` : `${estado} — marque para ligar`
}

// O clique na caixinha: o DOM volta ao estado da tela (quem muda é o dado).
function alternarCaixaCatalogo(acc: Account, ev: Event) {
  const el = ev.target as HTMLInputElement | null
  const marcar = !!el?.checked
  if (el) el.checked = catalogoMarcadoNaTela(acc)
  if (caixaCatalogoTravada(acc)) return
  if (marcar && !catalogoAtivo(acc)) void gravarCatalogo(acc, true)
  else if (!marcar && catalogoAtivo(acc)) catalogoDesligarId.value = acc.id
}

function textoErroCatalogo(e: any): string {
  const d = e?.data?.detail
  const status = e?.status ?? e?.statusCode ?? e?.response?.status
  if (status === 409 && d?.code === 'tipo_obrigatorio') {
    return 'Preencha o tipo da conta (Clássico ou Premium) antes de ligar o catálogo.'
  }
  return 'Não foi possível gravar. Tente de novo.'
}

// Liga/desliga pelo Clássico; depois relê as contas e a grade de Vendas.
async function gravarCatalogo(acc: Account, ativo: boolean) {
  if (!canEditContas.value || !podeTerCatalogo(acc) || catalogoGravando.value) return
  catalogoGravando.value = { id: acc.id, ativo }
  try {
    await api(`/api/pricing/accounts/${acc.id}/catalogo`, { method: 'POST', body: { ativo } })
    await loadAccounts()
    if (grid.value) await loadGrid()
    flash(acc.id, 'catalogo')
    toast.success(
      ativo ? 'Catálogo ML ligado' : 'Catálogo ML desligado',
      `${tituloConta(acc)}${ativo ? ': colunas novas no grupo ML Catálogo da tela Vendas' : ''}`,
    )
  } catch (e: any) {
    toast.error(textoErroCatalogo(e))
  } finally {
    catalogoGravando.value = null
  }
}

// A confirmação de desligar (título, nome da conta e centro de custo).
const contaCatalogoDesligar = computed(() =>
  catalogoDesligarId.value ? accounts.value.find((a) => a.id === catalogoDesligarId.value) ?? null : null,
)

function rotuloDeptDaConta(acc: Account): string {
  const d = acc.department || department.value
  return DEPARTMENTS.value.find((x) => x.value === d)?.label ?? String(d ?? '')
}

// "kit malas 5,0% · Regular 25,0%" (as margens próprias de hoje) ou "nenhuma".
function margensPropriasHojeTexto(acc: Account): string {
  const filha = catalogoPorBase.value.get(acc.id)
  if (!filha || !temMargemPropria(acc)) return 'nenhuma'
  return resumoMargemPropria(filha).replace(/(\d)\.(\d)/g, '$1,$2')
}

function cancelarDesligarCatalogo() {
  catalogoDesligarId.value = null
}

// Esc: fecha a confirmação ou a janela das margens (sem gravar).
onKeyStroke('Escape', () => {
  if (catalogoDesligarId.value) cancelarDesligarCatalogo()
  else if (catalogoJanelaId.value) fecharMargensCatalogo()
})

async function confirmarDesligarCatalogo() {
  const acc = contaCatalogoDesligar.value
  catalogoDesligarId.value = null
  if (acc && catalogoAtivo(acc)) await gravarCatalogo(acc, false)
}

// ---- Margens próprias do catálogo (só o ADM, conta com catálogo ligado)
// "Margens" aparece ao passar o mouse na célula marcada e abre a janela só com
// as margens: [x] Usar as margens da conta + um % por tipo da categoria. Nada
// grava antes do Salvar. Margem em branco (ou "Usar as margens da conta") grava
// null = o catálogo usa a margem da conta; comissão e frete são sempre os da
// conta. Grava na coluna de catálogo do Clássico; o servidor copia para a do
// Premium.
const catalogoJanelaId = ref<string | null>(null) // a linha (Clássico) da janela aberta
const catalogoJanelaUsarDaConta = ref(true)
const catalogoJanelaValores = ref<string[]>([])
// Como a janela abriu: Salvar só manda as margens dos campos cujo texto mudou
// (ou todas, se a caixa "Usar as margens da conta" mudou). Nada mudou = nada
// de margem vai ao servidor.
let catalogoJanelaUsarAberto = true
let catalogoJanelaValoresAbertos: string[] = []
const catalogoJanelaSalvando = ref(false)
const catalogoJanelaErro = ref('')

// 0.44 → "44"; 0.4425 → "44,25"; 0.445 → "44,5" (até 2 casas, sem zeros à
// direita: abrir e salvar não arredonda a margem gravada); sem margem → "".
function textoMargemCatalogo(m: number | null): string {
  return m == null ? '' : (m * 100).toFixed(2).replace(/\.?0+$/, '').replace('.', ',')
}

// A margem da conta de kit, em cinza nos campos travados ("44,0" ou "—").
function margemDaContaTexto(acc: Account, t: number): string {
  return fmtMargin((acc as any)[`margin${t}`]).replace('%', '').replace('.', ',')
}

function podeAbrirMargensCatalogo(acc: Account): boolean {
  return isAdmin.value && canEditContas.value && podeTerCatalogo(acc) && catalogoAtivo(acc)
}

function abrirMargensCatalogo(acc: Account) {
  if (!podeAbrirMargensCatalogo(acc)) return
  const filha = catalogoPorBase.value.get(acc.id)
  catalogoJanelaUsarDaConta.value = !temMargemPropria(acc)
  catalogoJanelaValores.value = Array.from({ length: nTiposAba.value }, (_, i) =>
    textoMargemCatalogo(filha ? margemPropria(filha, i + 1) : null),
  )
  catalogoJanelaUsarAberto = catalogoJanelaUsarDaConta.value
  catalogoJanelaValoresAbertos = [...catalogoJanelaValores.value]
  catalogoJanelaErro.value = ''
  catalogoJanelaId.value = acc.id
}

// Fechar (Cancelar, Fechar, Esc, clique fora) descarta o que não foi salvo.
function fecharMargensCatalogo() {
  if (catalogoJanelaSalvando.value) return
  catalogoJanelaId.value = null
  catalogoJanelaErro.value = ''
}

const contaMargensCatalogo = computed(() =>
  catalogoJanelaId.value ? accounts.value.find((a) => a.id === catalogoJanelaId.value) ?? null : null,
)

function textoErroMargensCatalogo(e: any): string {
  const d = e?.data?.detail
  if ((e?.status ?? e?.response?.status) === 403) return 'Sem permissão para mudar as margens do catálogo.'
  return d?.mensagem || d?.message || 'Não foi possível gravar. Tente de novo.'
}

async function salvarMargensCatalogo() {
  const acc = contaMargensCatalogo.value
  if (!acc || !podeAbrirMargensCatalogo(acc) || catalogoJanelaSalvando.value) return
  const filha = catalogoPorBase.value.get(acc.id)
  if (!filha) return
  // "Usar as margens da conta" grava null em todos os tipos; desmarcada, o
  // campo vazio também é null.
  const margens: Record<string, string | null> = {}
  const nomes = TYPE_HEADERS.value[department.value] ?? []
  const mudouCaixa = catalogoJanelaUsarDaConta.value !== catalogoJanelaUsarAberto
  for (let i = 0; i < catalogoJanelaValores.value.length; i++) {
    // Caixa igual: só os campos que a pessoa mexeu (com a caixa marcada os
    // campos estão travados, então nenhum).
    if (!mudouCaixa && (catalogoJanelaUsarDaConta.value || catalogoJanelaValores.value[i] === catalogoJanelaValoresAbertos[i])) continue
    let valor: string | null = null
    const raw = catalogoJanelaUsarDaConta.value ? '' : (catalogoJanelaValores.value[i] || '').replace('%', '').trim()
    if (raw) {
      const pct = parseDec(raw)
      if (Number.isNaN(pct)) {
        catalogoJanelaErro.value = `Margem inválida em ${nomes[i] ?? `tipo ${i + 1}`}`
        return
      }
      valor = (pct / 100).toFixed(4)
    }
    margens[`margin${i + 1}`] = valor
  }
  const body: Record<string, string | null> = {}
  for (const [campo, valor] of Object.entries(margens)) {
    const atual = margemPropria(filha, Number(campo.slice('margin'.length)))
    if ((atual == null ? null : atual.toFixed(4)) !== valor) body[campo] = valor
  }
  catalogoJanelaSalvando.value = true
  catalogoJanelaErro.value = ''
  try {
    if (Object.keys(body).length) {
      await api(`/api/pricing/accounts/${filha.id}`, { method: 'PATCH', body })
      await loadAccounts()
      flash(acc.id, 'catalogo')
    }
    catalogoJanelaSalvando.value = false
    fecharMargensCatalogo()
  } catch (e: any) {
    catalogoJanelaErro.value = textoErroMargensCatalogo(e)
  } finally {
    catalogoJanelaSalvando.value = false
  }
}

// =========================================================== add account row

const showAddAcc = ref(false)
const newAcc = reactive({ name: '', platform: 'mercadolivre', kit_number: 1, commission: '' })
const addingAcc = ref(false)

function openAddAcc() {
  if (!canEditContas.value) return
  newAcc.name = ''
  newAcc.platform = 'mercadolivre'
  newAcc.kit_number = 1
  newAcc.commission = ''
  showAddAcc.value = true
  nextTick(() => {
    const el = document.getElementById('new-acc-name') as HTMLInputElement | null
    el?.focus()
  })
}

async function submitNewAcc() {
  if (!newAcc.name.trim()) return
  addingAcc.value = true
  try {
    const body: Record<string, unknown> = {
      name: newAcc.name.trim(),
      platform: newAcc.platform,
      department: department.value,
    }
    // ML (M-53): a conta nasce com Clássico e Premium, sem ninguém escolher
    // tipo, e com a comissão usual da categoria em cada um (o servidor decide;
    // o ADM troca depois na janela da Comissão).
    const ehMl = newAcc.platform === 'mercadolivre'
    // Kit e comissão só o ADM manda (M-10): sem eles a conta nasce no Kit 1.
    if (isAdmin.value) {
      body.kit_number = newAcc.kit_number || 1
      if (newAcc.commission && !ehMl) body.commission = (parseDec(newAcc.commission) / 100).toFixed(4)
    }
    const created = await api<Account>('/api/pricing/accounts', { method: 'POST', body })
    // ML: a resposta é o Clássico; o Premium vem relendo a lista.
    if (ehMl) await loadAccounts()
    if (!accounts.value.some((a) => a.id === created.id)) accounts.value.push(created)
    // Conta nova nasce sem loja (= sem equipe): se os filtros a esconderiam,
    // "Sem equipe" e a plataforma dela voltam a ficar marcados para ela aparecer.
    if (!passaFiltroEquipe(created, contasEquipesDesmarcadas.value)) {
      contasEquipesDesmarcadas.value = contasEquipesDesmarcadas.value.filter((v) => !chavesEquipe(created).includes(v))
    }
    if (contasPlataformasDesmarcadas.value.includes(created.platform)) {
      contasPlataformasDesmarcadas.value = alternarNaLista(contasPlataformasDesmarcadas.value, created.platform)
    }
    // Mesmo nome de uma conta desmarcada no Contas ▾ (M-51): volta a marcar.
    if (contasNomesDesmarcados.value.includes(chaveNomeConta(created))) {
      contasNomesDesmarcados.value = alternarNaLista(contasNomesDesmarcados.value, chaveNomeConta(created))
    }
    showAddAcc.value = false
  } catch (e: any) {
    accountsErr.value = e?.data?.detail?.code ?? 'create_failed'
  } finally {
    addingAcc.value = false
  }
}

// =========================================================== edição de célula da grade
// M-529 (06/12/2026): a sub-aba Produtos saiu (o MEGA, as fotos e o filtro Mídias foram para o
// Produtos 2; incluir e excluir linha saíram com a M-526; a Validade é editada só na Certificações;
// a Garantia, a Categoria de venda, o SKU e o nome vêm do cadastro do produto). Na grade sobram as
// células de custo — kit 1…kit 8 (Celular) e custo (Mala e Eletro), só leitura depois da carga da
// M-526 — e o Catálogo, todas pelo mesmo PATCH /api/pricing/products/{id}.

function startEditProduct(p: PricingProduct, field: string) {
  if (!canEditProdutos.value) return
  // M-526 item 9: com a carga gravada, o que vem do cadastro não abre para edição (nenhuma célula).
  if (soLeituraDoCadastro(field)) return
  // Flush any pending edit BEFORE overwriting editing.value. commitEditProduct
  // is now synchronous (PATCH dispatched fire-and-forget inside) so this
  // call cannot race with the new edit we're about to start below.
  if (
    editing.value &&
    (editing.value.id !== p.id || editing.value.field !== field)
  ) {
    commitEditProduct()
  }
  editing.value = { id: p.id, field }
  const raw = (p as any)[field]
  editValue.value = raw == null ? '' : String(raw)
  focusEditInput()
}

// SSH parity: commit is SYNCHRONOUS. Captures editing.value + editValue.value
// the moment blur/enter fires and dispatches the PATCH fire-and-forget. See
// `commitEditAccount` for the rationale (no async = no window for other
// microtasks to rewrite the refs between read and clear).
function commitEditProduct(): void {
  const snap = editing.value
  if (!snap) return
  const { id, field } = snap
  const raw = editValue.value.trim()
  editing.value = null
  editValue.value = ''
  void _patchProduct(id, field, raw)
}

// O aviso de quando a célula não grava (o que a célula é, para o título e as frases).
function nomeDaCelula(field: string): string {
  return field === 'preco_catalogo' ? 'o Catálogo' : 'o custo'
}

async function _patchProduct(id: string, field: string, raw: string) {
  const p = grid.value?.products.find((x) => x.id === id)
  if (!p) return

  const payload: Record<string, unknown> = {}

  if (field.startsWith('cost_kit')) {
    if (!raw || raw === '-' || raw === '—') {
      if (field === 'cost_kit1') payload[field] = '0'
      else payload[field] = null
    } else {
      const n = parseDec(raw)
      if (Number.isNaN(n)) return
      payload[field] = n.toFixed(2)
    }
  } else if (field === 'preco_catalogo') {
    // Coluna Catálogo: vazio (ou 0) = sem preço de catálogo (NULL), nunca 0.
    if (!raw || raw === '-' || raw === '—') {
      payload.preco_catalogo = null
    } else {
      const n = parseDec(raw)
      if (Number.isNaN(n) || n < 0) {
        toast.error('Não salvou o Catálogo', `Preço inválido ("${raw}") — use só números, ex.: 674,50. Vazio tira o preço de catálogo.`)
        return
      }
      payload.preco_catalogo = n > 0 ? n.toFixed(2) : null
    }
    // Sem mudança não manda PATCH.
    const antes = p.preco_catalogo == null || p.preco_catalogo === '' ? null : Number(p.preco_catalogo)
    const depois = payload.preco_catalogo == null ? null : Number(payload.preco_catalogo)
    if (antes === depois || (antes === 0 && depois === null)) return
  } else {
    return
  }

  // Optimistic update: paint the new value immediately so the user sees the change (and the
  // dependent prices: the kit columns for a kit, the ML Catálogo columns for the Catálogo) without
  // waiting on the network. Failures revert via loadGrid below.
  Object.assign(p, payload)
  recomputeCellsForProduct(id)

  try {
    const updated = await api<PricingProduct>(`/api/pricing/products/${id}`, {
      method: 'PATCH',
      body: payload,
    })
    Object.assign(p, updated)
    flash(id, field)
    // SSH parity: do NOT reload the whole grid after a cost edit. The
    // server response already carries the canonical row, and recomputing
    // cells in-memory from the new cost is enough to repaint dependent
    // prices. A full loadGrid() here used to occasionally overwrite the
    // freshly-saved value with stale data, producing the "I typed 20 and
    // it snapped back to 4000" bug.
    // M-529 (revisão): o Catálogo muda também o que só o servidor sabe da célula de catálogo — o
    // bloqueio "sem preço de catálogo" e a disputa de anúncio entre linhas ("mesmo anúncio"). Sem
    // reler, a célula recalculada continuava bloqueada (não enviava) até recarregar a página: a
    // grade é relida também para o administrador (o número já foi recalculado aqui).
    if (isAdmin.value) recomputeCellsForProduct(id)
    if (grid.value && (!isAdmin.value || field === 'preco_catalogo')) void loadGrid()
  } catch (e: any) {
    // M-526 (fechamento): a recusa da célula de custo/kit (409 "vem do cadastro") e as outras
    // recusas saem em português no aviso "Não salvou …", como as outras células da grade que
    // gravam (Ads, margem, prazo) — nunca o código ("save_failed").
    const code = e?.data?.detail?.code
    const status = e?.status ?? e?.response?.status
    const oQue = nomeDaCelula(field)
    let texto = 'Tente de novo; voltou ao que está salvo.'
    if (code === CODE_LINHAS_DO_CADASTRO) {
      // A carga foi gravada com a tela aberta: a frase, e a marca é relida (a célula passa a ser
      // só leitura).
      void loadLinhasDoCadastro()
      texto = LINHAS_DO_CADASTRO
    } else if (status === 403) {
      texto = `Sem permissão para alterar ${oQue}.`
    } else if (status === 404) {
      texto = 'Produto não encontrado — recarregue a página.'
    }
    toast.error(`Não salvou ${oQue}`, texto)
    // Revert the optimistic update on failure by re-fetching.
    if (grid.value) await loadGrid()
  }
}

// =========================================================== overrides / grid

type CellColor = 'red' | 'orange' | 'yellow' | 'green' | 'blue' | 'purple' | 'pink' | 'gray'
// Célula de conta de catálogo: o /grid diz quais anúncios de catálogo a
// célula atinge e se o envio está bloqueado (o servidor decide; a tela só
// mostra e não manda célula bloqueada).
type CatalogoAnuncio = {
  external_id: string
  status: string | null
  listing_type: string | null
  // MLBs dos anúncios comuns presos a este anúncio de catálogo (item_relations)
  sincronizado_com: string[]
  // Por que ESTE anúncio não recebe: 'mesmo_anuncio' (outra linha da tabela
  // também casa com ele) | 'sincronizado' | 'pausado' | 'em_revisao' |
  // 'encerrado' | 'so_catalogo' (célula de Kit) (null = recebe o preço)
  bloqueio?: string | null
  // M-330: estoque do produto (a cor) do anúncio e se há outro ativo do mesmo
  // produto na célula — o cartão vermelho usa (lib/cartaoVermelho.ts).
  estoque_produto?: number | null
  outro_ativo?: boolean | null
}
// Também vem na célula de KIT de conta com o catálogo ligado quando o único
// anúncio que casa é de catálogo (bloqueio 'so_catalogo'): não envia (o
// número não fica clicável — M-197; antes o aviãozinho ficava apagado —; o
// motivo está no balão da célula).
type CatalogoCelula = {
  anuncios: CatalogoAnuncio[]
  // null = pode enviar; 'sem_anuncio' | 'mesmo_anuncio' | 'sincronizado' |
  // 'pausado' | 'em_revisao' | 'encerrado' | 'sem_tipo' | 'sem_preco_catalogo' |
  // 'so_catalogo'
  bloqueio: string | null
  texto: string | null
}
type GridCell = {
  pricing_account_id: string
  pricing_product_id: string
  price: string | number | null
  source: string
  cell_status: 'auto' | 'manual' | 'locked' | 'disabled' | 'NA' | 'SV' | 'error' | 'no_link'
  has_override: boolean
  cell_color: CellColor | null
  catalogo?: CatalogoCelula | null
  // M-586: só na linha Salvado × conta de Kit com a caixinha Salvado marcada.
  salvado?: SalvadoCelulaCartao | null
}
// M-195 (30/11/2026): a linha da grade traz a Condição (a do Produtos 2) —
// `condicao_nomes` = as da linha (soma das peças, sem repetir, A–Z) e
// `condicao_codigos` = as de cada código da linha (a dica). A grade traz
// também `condicoes_cadastradas` (o tipo Condição de Cadastros › Produtos, A–Z).
type CondicaoDoCodigo = { codigo: string; nomes: string[] }
// M-289 (02/12/2026): as colunas Produto modelo, Categoria de venda e Condição
// de venda vêm prontas do /grid (M-288); campo ausente = "—" na tela.
// `modelo_codigos` = um por código da linha (a ordem de `condicao_codigos`);
// `condicao_venda_*` só chegam cheios para o administrador (os outros recebem
// [] e null); `condicao_venda_piso` = o maior piso das peças que valem, em %.
type ModeloDoCodigo = { codigo: string; nomes: string[] }
type CondicaoVendaDoCodigo = { codigo: string; resumo: string }
type GridProduct = PricingProduct & {
  condicao_nomes?: string[]
  condicao_codigos?: CondicaoDoCodigo[]
  modelo_nomes?: string[]
  modelo_codigos?: ModeloDoCodigo[]
  categoria_venda?: string | null
  condicao_venda_resumos?: string[]
  condicao_venda_codigos?: CondicaoVendaDoCodigo[]
  condicao_venda_piso?: number | string | null
  // M-528 (06/12/2026): os códigos do sku da linha (A–Z, o número na ordem) e as colunas do
  // cadastro (campo ausente = "—": o servidor de antes não manda).
  codigos?: string[]
  comprimento_cm?: CampoDoCadastro
  largura_cm?: CampoDoCadastro
  altura_cm?: CampoDoCadastro
  peso_kg?: CampoDoCadastro
  certificado?: CampoDoCadastro
  modelo_certificado?: CampoDoCadastro
  garantia?: CampoDoCadastro
  centro_custo?: CampoDoCadastro
  categoria?: CampoDoCadastro
  // M-547 (06/12/2026): as cores de todos os códigos da linha (sem repetir, A–Z sem acento) e a de
  // cada código (null = sem cor). Campo ausente (servidor de antes) = "—".
  cores?: string[]
  cores_por_codigo?: Record<string, string | null>
}
// M-528: uma coluna do cadastro na linha — o valor que vale (o mais comum entre os códigos da
// linha), se os códigos discordam e a dica pronta de quem difere ("dg115: sem medida").
type CampoDoCadastro = { valor: number | string | null; divergente: boolean; diferentes: string[] }
type GridResponse = {
  accounts: Account[]
  products: GridProduct[]
  cells: GridCell[]
  condicoes_cadastradas?: string[]
  // M-289: as opções dos filtros (Cadastros › Produtos modelo do centro do
  // departamento e as categorias de venda ativas), A–Z.
  modelos_cadastrados?: string[]
  categorias_venda_cadastradas?: string[]
  // M-290 (02/12/2026): Cadastros › Produtos composição do centro do
  // departamento (M-288) — só chega cheio para o administrador; [] ou ausente
  // = o "Filtrar" do Kit não existe.
  kits_cadastrados?: string[]
  // M-528: false = o cadastro do ERP não respondeu (Dimensões e Categoria vieram vazias por isso).
  cadastro_erp_lido?: boolean
}
type PushResult = {
  pricing_account_id: string
  pricing_product_id: string
  ok: boolean
  code: string
  detail: string | null
  price: string | null
  item_id: string | null
  variation_id: string | null
  cached: boolean
  // Um item por anúncio que recebeu (ou pulou) o preço. `message`: o texto do
  // servidor para o anúncio (também o "não enviado: …"); `texto` aceito também
  // (M-335: a célula enviada por variação mostra o de cada item).
  payload?: { links?: { success?: boolean; skipped?: boolean; message?: string | null; texto?: string | null }[] } | null
}

const grid = ref<GridResponse | null>(null)
onMounted(() => {
  if (typeof document === 'undefined' || typeof document.createElement !== 'function') return
  const medir = () => {
    larguraDescricao.value = medirDescricao((grid.value?.products ?? []).map((p) => p.name || ''), LARGURA_PRODUTO)
    larguraDescricaoAds.value = medirDescricao((ads.value?.produtos ?? []).map((p) => p.name || ''), LARGURA_PRODUTO)
  }
  watch([() => grid.value?.products.map((p) => p.name), () => ads.value?.produtos.map((p) => p.name)], medir, { immediate: true })
  document.fonts?.ready.then(medir)
})

const gridLoading = ref(false)
const gridErr = ref<string | null>(null)
// O preço manual (disquete/Enter na célula) saiu no M-3 (17/11/2026): a
// Tabela usa só o preço calculado e o servidor recusa preço manual novo.
const pushing = ref(false)
const lastPushResults = ref<PushResult[]>([])
// SSH-style per-cell feedback while pushItemsBatch walks the queue.
// `pushStates` is keyed by `${productId}:${accountId}` and ticks through
// pushing → success/error/no_link. `bulkPushProgress` shows "3/173" while
// the loop runs. Success states fade out 5s after the run finishes; errors
// and no_link stick around so the user can review them.
type PushCellState = 'pushing' | 'success' | 'error' | 'no_link'
const pushStates = ref<Map<string, PushCellState>>(new Map())
const bulkPushProgress = ref<string>('')

function pushCellKey(productId: string, accountId: string): string {
  return `${productId}:${accountId}`
}

// ---------- Feature 7: grid search
const gridSearch = ref('')

// ---------- Feature 7b: filtros Plataforma ▾ e Contas ▾ (M-8, 18/11/2026)
// Caixas de marcar (antes era um select só de plataforma). Guardamos as
// DESMARCADAS: vazio = tudo marcado, e plataforma/conta nova já aparece.
// Não ficam lembrados: recarregar a página ou trocar de departamento volta
// com tudo marcado — veja o watch(department) lá embaixo.
const plataformasDesmarcadas = ref<Set<string>>(new Set())
const contasDesmarcadas = ref<Set<string>>(new Set())
const buscaContas = ref('')
// Filtro "Equipes ▾" (M-26, 23/11/2026): a mesma regra dos dois de cima. Guarda
// o número da equipe desmarcada ('101' = Equipe 1...); vazio = sem filtro.
const equipesDesmarcadas = ref<Set<string>>(new Set())

// ---------- Feature 8: botão Atualizar ▾ (M-14, 18/11/2026; era o Enviar ▾)
// O painel junta Atualizar planilha (o antigo Recarregar), Conferir (o antigo
// Conferir anúncios) e Atualizar anúncio (o antigo Enviar). Contas: Geral =
// as colunas visíveis; Por conta = as marcadas na lista. As duas não andam
// juntas. Tudo volta ao padrão cada vez que o painel abre (abrirPainelAtualizar).
const painelAtualizarAberto = ref(false)
const atualizarPlanilha = ref(true)
const atualizarConferir = ref(false)
const atualizarAnuncio = ref(false)
const atualizarModoContas = ref<'geral' | 'conta' | null>('geral')
const atualizarContasMarcadas = ref<Set<string>>(new Set())
const buscaAtualizarContas = ref('')
// Enquanto executa: o botão mostra a etapa e o andamento.
const atualizando = ref(false)
const atualizandoEtapa = ref<'' | 'anuncio' | 'conferir' | 'planilha'>('')

// ---------- Feature 11: keyboard nav
// Só o anel azul e as setas: a paleta "Cor:" (M-2) e o Enter que abria o
// preço manual (M-3) saíram em 17/11/2026. As cores já gravadas no banco
// (pricing_overrides.cell_color) só deixaram de aparecer.
const selectedCell = ref<{ row: number; col: number } | null>(null)

// ---------- Feature 12 (olho "Comparar com preço real"): saiu na M-291
// (02/12/2026), com as variáveis e a função dele, a linha do preço real nas
// células e o aviso amarelo. A tela não lê mais o preço no ar dos anúncios
// por ele (a rota do servidor e os testes dela ficam).

// A grade é do departamento da última carga pedida: resposta atrasada de
// outro departamento (troca rápida de aba) é descartada. `gridDepartamento`
// diz de qual departamento são as células na tela (a conferência só compara
// com a grade certa).
let seqGrid = 0
const gridDepartamento = ref<string | null>(null)
// 03/12/2026 (revisão): um contador só, que anda quando a conferência (ou o
// clique no cartão) SAI e quando uma grade CHEGA; `grade` é o número da
// chegada da grade que está na tela. A lista de marcas que a conferência
// devolve ("sem anúncio vinculado", "o último envio de preço deu erro") é do
// momento em que o servidor a montou, e só tira marca da grade que já tinha
// CHEGADO antes do pedido sair — essa o servidor com certeza leu antes. A
// grade que chega no meio (pedida antes ou depois) pode ter lido o banco
// depois da lista, com uma marca gravada no meio (ex.: o envio em lote que
// falhou enquanto a conferência carregava): a lista velha não mexe nela.
// Terceira revisão: contar a SAÍDA da grade deixava passar esse caso (o
// servidor atende os dois ao mesmo tempo). Lista descartada assim: a tela
// relê a conferência UMA vez, já com a grade nova na tela (se de novo chegar
// grade no meio, o cartão vencido fica até a próxima leitura). Um cartão de
// verdade nunca some.
const ordemDosPedidos = { ultimo: 0, grade: 0 }

async function loadGrid() {
  const dep = department.value
  const seq = ++seqGrid
  gridLoading.value = true
  gridErr.value = null
  try {
    const qs = dep ? `?department=${dep}` : ''
    const r = await api<GridResponse>(`/api/pricing/grid${qs}`)
    if (seq !== seqGrid) return
    grid.value = r
    gridDepartamento.value = dep
    ordemDosPedidos.grade = ++ordemDosPedidos.ultimo
  } catch (e: any) {
    if (seq !== seqGrid) return
    gridErr.value = e?.data?.detail?.code ?? 'load_failed'
  } finally {
    if (seq === seqGrid) gridLoading.value = false
  }
  if (seq !== seqGrid) return
  // Stock + sales maps load in the background; failures don't break the grid.
  loadStockMap()
  loadSalesMaps()
}

// No mesmo departamento a grade velha vale enquanto recarrega (depois de cada
// edição): os (!) e os cartões vermelhos não piscam.
const gradePronta = computed(() => !!grid.value && gridDepartamento.value === department.value)

// Maps: pricing_product_id -> integer (stock or units sold)
// M-548: no stockMap a linha sem número (saldo que o Estoque não sabe) fica de
// fora — a célula mostra "—".
const stockMap = ref<Record<string, number>>({})
const salesMap7d = ref<Record<string, number>>({})
const salesMap30d = ref<Record<string, number>>({})
// Parcelas do Estoque. M-548 (06/12/2026): o Disponível do Estoque › Produtos
// (GET /api/pricing/estoque-vendas, uma leitura por aba): cada código soma ele
// e as tags dele; o balão da célula mostra de onde veio o número.
// `peca` = a peça da linha (a string da linha), para a Reposição item a item.
// `conjunto` = linha só de kits (conjunto de mala, kit com acessório): ali a
// Reposição não se aplica.
type ParteEstoque = { sku: string; estoque: number | null; peca?: string }
type EstoqueDetalhe = { total: number | null; partes: ParteEstoque[]; conjunto?: boolean }
const stockPartes = ref<Record<string, ParteEstoque[]>>({})
const stockConjunto = ref<Record<string, boolean>>({})
const salesPecas30d = ref<Record<string, Record<string, number>>>({})
// A Reposição só é calculada com estoque e vendas carregados: mapa que falhou
// ou ainda não chegou daria um negativo falso. O contador descarta a resposta
// atrasada de outro departamento. O loadGrid relê os mapas depois de cada
// edição: no mesmo departamento os números ficam na tela enquanto atualiza
// (sem piscar "…"), e uma releitura que falha mantém os anteriores.
type EstadoMapa = 'carregando' | 'ok' | 'erro'
const estoqueEstado = ref<EstadoMapa>('carregando')
const vendas7Estado = ref<EstadoMapa>('carregando')
const vendasEstado = ref<EstadoMapa>('carregando')
let seqEstoque = 0
let seqVendas = 0
let estoqueDoDepartamento: string | null = null
let vendas7DoDepartamento: string | null = null
let vendasDoDepartamento: string | null = null

async function loadStockMap() {
  const dep = department.value
  const seq = ++seqEstoque
  const temDados = estoqueDoDepartamento === dep && estoqueEstado.value === 'ok'
  if (!temDados) estoqueEstado.value = 'carregando'
  try {
    const qs = dep ? `?department=${dep}` : ''
    const r = await api<Record<string, EstoqueDetalhe>>(`/api/pricing/estoque-vendas${qs}`)
    if (seq !== seqEstoque) return
    const totais: Record<string, number> = {}
    const partes: Record<string, ParteEstoque[]> = {}
    const conjunto: Record<string, boolean> = {}
    for (const [id, v] of Object.entries(r)) {
      if (typeof v.total === 'number') totais[id] = v.total
      if (v.partes?.length) partes[id] = v.partes
      if (v.conjunto) conjunto[id] = true
    }
    stockMap.value = totais
    stockPartes.value = partes
    stockConjunto.value = conjunto
    estoqueDoDepartamento = dep
    estoqueEstado.value = 'ok'
  } catch {
    if (seq !== seqEstoque || temDados) return
    stockMap.value = {}
    stockPartes.value = {}
    stockConjunto.value = {}
    estoqueDoDepartamento = null
    estoqueEstado.value = 'erro'
  }
}

async function loadSalesMaps() {
  const dep = department.value
  const seq = ++seqVendas
  const tem7 = vendas7DoDepartamento === dep && vendas7Estado.value === 'ok'
  const tem30 = vendasDoDepartamento === dep && vendasEstado.value === 'ok'
  if (!tem7) vendas7Estado.value = 'carregando'
  if (!tem30) vendasEstado.value = 'carregando'
  const qs = dep ? `&department=${dep}` : ''
  type Vendas30 = Record<string, number | { total: number; pecas?: Record<string, number> }>
  const [m7, m30] = await Promise.all([
    api<Record<string, number>>(`/api/pricing/sales-map?days=7${qs}`).catch(() => null),
    api<Vendas30>(`/api/pricing/sales-map?days=30&detalhe=1${qs}`).catch(() => null),
  ])
  if (seq !== seqVendas) return
  if (m7) {
    salesMap7d.value = m7
    vendas7DoDepartamento = dep
    vendas7Estado.value = 'ok'
  } else if (!tem7) {
    salesMap7d.value = {}
    vendas7DoDepartamento = null
    vendas7Estado.value = 'erro'
  }
  if (m30) {
    const totais: Record<string, number> = {}
    const pecas: Record<string, Record<string, number>> = {}
    for (const [id, v] of Object.entries(m30)) {
      if (typeof v === 'number') {
        totais[id] = v
      } else {
        totais[id] = Number(v.total) || 0
        if (v.pecas) pecas[id] = v.pecas
      }
    }
    salesMap30d.value = totais
    salesPecas30d.value = pecas
    vendasDoDepartamento = dep
    vendasEstado.value = 'ok'
  } else if (!tem30) {
    salesMap30d.value = {}
    salesPecas30d.value = {}
    vendasDoDepartamento = null
    vendasEstado.value = 'erro'
  }
}

function textoVendas(estado: EstadoMapa, valor: number | undefined): string {
  if (estado === 'carregando') return '…'
  if (estado === 'erro') return '—'
  return (valor ?? 0) === 0 ? '—' : String(valor)
}

function tituloVendas(estado: EstadoMapa, dias: number): string {
  if (estado === 'erro') return 'As vendas não carregaram — recarregue a tabela.'
  if (estado === 'carregando') return 'carregando…'
  return `Unidades vendidas nos últimos ${dias} dias (sem cancelados nem transferências internas; peça de kit conta)`
}

// M-548: "Disponível no Estoque: z0217 9" ou, com mais de uma parte,
// "Disponível no Estoque, soma: a001.cd 200 + a001.ci 414 + … = 1782".
const ESTOQUE_INDISPONIVEL = 'Estoque indisponível agora'

function tituloEstoque(prodId: string): string {
  if (estoqueEstado.value === 'carregando') return 'carregando…'
  if (estoqueEstado.value === 'erro') return ESTOQUE_INDISPONIVEL
  const partes = stockPartes.value[prodId]
  const total = stockMap.value[prodId]
  if (total == null) return ESTOQUE_INDISPONIVEL
  if (!partes?.length) return `Disponível no Estoque: ${total}`
  if (partes.length === 1) return `Disponível no Estoque: ${partes[0].sku} ${partes[0].estoque ?? '—'}`
  return `Disponível no Estoque, soma: ${partes.map((p) => `${p.sku} ${p.estoque ?? '—'}`).join(' + ')} = ${total}`
}

// ---------- Reposição (02/11/2026, tarefas do Eduardo)
// Mesma conta da Importação (utils/reposicao.ts) e com o MESMO prazo dela,
// por departamento (import_config): mudar aqui muda lá. Só quem edita a
// Importação muda o prazo (o PATCH é o da Importação).
// M-2 (17/11/2026), igual à Importação no M-4: um campo só, "Reposição [N]
// dias" na barra, e a conta usa só ele —
//   Reposição = Estoque − vendas 30d × Reposição ÷ 30
// O tempo de estoque saiu da tela e da conta (vai 0); continua no banco e
// no GET /reposicao-config, que a tela ignora.
type PrazosReposicao = {
  department: string
  tempo_reposicao: number | null
  pode_editar: boolean
}
type CampoPrazo = 'tempo_reposicao'
const prazos = ref<PrazosReposicao | null>(null)
const prazosErro = ref(false)
const salvandoPrazos = ref(false)
let seqPrazos = 0

async function carregarPrazos() {
  if (import.meta.server) return
  const dep = department.value
  const seq = ++seqPrazos
  try {
    const r = await api<PrazosReposicao>(`/api/pricing/reposicao-config?department=${encodeURIComponent(dep)}`)
    if (seq !== seqPrazos) return
    prazos.value = r
    prazosErro.value = false
  } catch {
    if (seq !== seqPrazos) return
    prazos.value = null
    prazosErro.value = true
  }
}

// Manda SÓ o prazo da Reposição (a Importação mexe na mesma linha: mandar o
// tempo de estoque junto regravaria um valor velho) e mostra o que voltou
// do servidor.
async function salvarPrazos(campo: CampoPrazo) {
  const p = prazos.value
  if (!p?.pode_editar) return
  const valor = p[campo] as unknown
  if (!Number.isInteger(valor) || (valor as number) < 0 || (valor as number) > 999) {
    toast.error('Prazo inválido', 'Use um número inteiro de dias, de 0 a 999.')
    await carregarPrazos()
    return
  }
  salvandoPrazos.value = true
  const seq = ++seqPrazos
  try {
    const r = await api<{ tempo_reposicao: number }>(
      `/api/importacao/config?categoria=${encodeURIComponent(p.department)}`,
      { method: 'PATCH', body: { [campo]: valor } },
    )
    if (seq === seqPrazos && prazos.value?.department === p.department) {
      prazos.value = { ...prazos.value, tempo_reposicao: r.tempo_reposicao }
    }
  } catch {
    toast.error('Não salvou o prazo', 'Tente de novo; o valor voltou ao que está salvo.')
    await carregarPrazos()
  } finally {
    salvandoPrazos.value = false
  }
}

const formulaReposicao = computed(() => textoFormulaReposicao(prazos.value?.tempo_reposicao))

// Balão do campo "Reposição [N] dias" da barra: a conta, o que cada parte
// quer dizer (era a explicação da caixa amarela, que saiu no M-2) e quem
// pode mudar. Carregando/erro/sem prazo também aparecem aqui.
const tituloPrazos = computed(() => {
  const quem = prazos.value?.pode_editar
    ? 'O mesmo prazo da tela Compras deste departamento: mudar aqui muda lá.'
    : 'O prazo é o da tela Compras; só quem edita Compras pode mudar.'
  const estoque = 'Disponível no Estoque (o mesmo de Estoque › Produtos), somando cada código da linha e as tags dele'
  const estado = prazosErro.value
    ? 'O prazo da Reposição não carregou — recarregue a página.'
    : !prazos.value
      ? 'carregando o prazo…'
      : prazos.value.tempo_reposicao == null
        ? 'Este departamento não tem prazo de reposição em Compras.'
        : ''
  return [
    estado,
    `${formulaReposicao.value}.`,
    'Negativo = falta estoque para o prazo: é quanto comprar (linha com várias cores ou voltagens: soma só as que faltam).',
    `Estoque = ${estoque}; 30d = vendas dos últimos 30 dias (sem cancelados; kit e conjunto contam em cada peça).`,
    'Não desconta o que já está em lote aberto em Compras.',
    quem,
  ].filter(Boolean).join('\n')
})

// Uma célula de Reposição. Na linha com várias peças (cores, voltagens) a
// conta é peça a peça: a sobra de uma não cobre a falta de outra — a célula
// mostra a soma só das faltas (quanto comprar) e o balão lista as peças.
type ReposicaoCelula =
  | { tipo: 'carregando' }
  | { tipo: 'erro' }
  | { tipo: 'sem_prazo' }
  | { tipo: 'conjunto' }
  | { tipo: 'ok'; valor: number; titulo: string }

const PECAS_NO_BALAO = 10

function estoquePorPeca(prodId: string): Record<string, number> | null {
  const partes = stockPartes.value[prodId]
  if (!partes?.length) return {}
  if (partes.some((p) => !p.peca)) return null
  const m: Record<string, number> = {}
  for (const p of partes) m[p.peca!] = (m[p.peca!] ?? 0) + (Number(p.estoque) || 0)
  return m
}

function calcularCelulaReposicao(prodId: string): ReposicaoCelula {
  if (
    estoqueEstado.value === 'carregando'
    || vendasEstado.value === 'carregando'
    || !prazos.value
    || prazos.value.department !== department.value
  ) {
    return { tipo: prazosErro.value ? 'erro' : 'carregando' }
  }
  if (estoqueEstado.value === 'erro' || vendasEstado.value === 'erro') return { tipo: 'erro' }
  // Um prazo só (M-2): o tempo de estoque vai 0, como na Importação.
  const tr = prazos.value.tempo_reposicao
  if (prazoDias(tr) == null) return { tipo: 'sem_prazo' }
  if (stockConjunto.value[prodId]) return { tipo: 'conjunto' }
  // M-548: linha sem número no Estoque (saldo desconhecido): sem conta.
  if (stockMap.value[prodId] == null) return { tipo: 'erro' }
  const formula = textoFormulaReposicao(tr)
  const porEstoque = estoquePorPeca(prodId)
  const porVendas = salesPecas30d.value[prodId]
  if (porEstoque && porVendas) {
    const linha = reposicaoPorPeca(porEstoque, porVendas, tr, 0)
    if (linha && linha.pecas.length > 1) {
      const ordem = [...linha.pecas].sort((a, b) => a.r.valor - b.r.valor)
      const linhas = [
        linha.faltando.length
          ? `Faltam ${-linha.valor} no total, somando só os itens da linha que faltam (a sobra de um não cobre a falta de outro):`
          : `Nenhum item da linha falta; sobram ${linha.valor} no total:`,
        ...ordem.slice(0, PECAS_NO_BALAO).map((p) => {
          const res = p.r.valor < 0 ? `faltam ${-p.r.valor}` : p.r.valor > 0 ? `sobram ${p.r.valor}` : 'exato'
          return `${p.peca}: estoque ${p.estoque}, ${p.vendas30d} vendidos em 30 dias → ${res}`
        }),
      ]
      if (ordem.length > PECAS_NO_BALAO) linhas.push(`… e mais ${ordem.length - PECAS_NO_BALAO} itens`)
      linhas.push(formula)
      return { tipo: 'ok', valor: linha.valor, titulo: linhas.join('\n') }
    }
  }
  const estoque = stockMap.value[prodId] ?? 0
  const vendas = salesMap30d.value[prodId] ?? 0
  const r = calcularReposicao(estoque, vendas, tr, 0)
  if (!r) return { tipo: 'sem_prazo' }
  return { tipo: 'ok', valor: r.valor, titulo: `${explicarReposicao(r, estoque, vendas)}\n${formula}` }
}

// Calculado uma vez por mudança (o template só consulta o mapa).
const reposicoes = computed(() => {
  const m = new Map<string, ReposicaoCelula>()
  for (const p of grid.value?.products ?? []) m.set(p.id, calcularCelulaReposicao(p.id))
  return m
})

function reposicaoDe(prodId: string): number | null {
  const c = reposicoes.value.get(prodId)
  return c?.tipo === 'ok' ? c.valor : null
}

function textoReposicao(prodId: string): string {
  const c = reposicoes.value.get(prodId)
  if (!c || c.tipo === 'carregando') return '…'
  if (c.tipo !== 'ok') return '—'
  return c.valor < 0 ? `−${-c.valor}` : String(c.valor)
}

function tituloReposicao(prodId: string): string {
  const c = reposicoes.value.get(prodId)
  if (!c || c.tipo === 'carregando') return 'carregando…'
  if (c.tipo === 'erro') return 'Estoque, vendas ou o prazo da Reposição não carregaram — recarregue a tabela.'
  if (c.tipo === 'sem_prazo') return 'Sem prazo de reposição para este departamento (o prazo vem de Compras).'
  if (c.tipo === 'conjunto') {
    return 'Linha de conjunto/kit (kit no Estoque): a compra é feita pelos itens avulsos, que têm a Reposição na linha deles. Somar aqui contaria a mesma demanda duas vezes.'
  }
  return c.titulo
}

// ---------- Conferência dos anúncios (02/11/2026)
// O servidor lê o preço VIVO de cada anúncio (job no worker, só na produção)
// e guarda; aqui a célula ganha (!) quando algum anúncio dela foge da
// margem de erro em relação ao preço da Tabela. Mudar a margem não relê
// nada: só recalcula na tela.
// M-2/M-3 (17/11/2026): a leitura vale para todos que veem a Tabela (o
// servidor só manda as células das contas que a pessoa vê na grade); o
// botão "Margem" continua só do administrador. A margem saiu do navegador e
// foi para o servidor (Geral + por produto). M-7 (18/11/2026): "Conferir
// anúncios" é de todos; quem não é administrador vê no balão a data e o
// andamento, sem as contas que não leram (o servidor não manda o resumo).
// Os tipos da conferência (AnuncioConferido, CelulaConferida, MargemConferencia,
// Divergencia) e a regra do cartão vermelho moram em lib/cartaoVermelho.ts
// desde a M-22 (24/11/2026): o Faturamento conta as Pendências com ela.
// POST /api/pricing/conferencia/celula (M-15): a célula como ficou gravada
// (null = não manda mais preço e saiu) ou o erro da leitura (nada gravado).
type ConferirCelulaResposta = {
  celula: CelulaConferida | null
  erro: string | null
  // 19/11/2026: a marca "sem anúncio vinculado" não vale nesta célula (o
  // servidor já tirou). Vem também com `erro` (a leitura falhou, a marca saiu).
  tem_vinculo?: boolean
  // 23/11/2026: a marca "o último envio de preço deu erro" não está mais no
  // banco nesta célula (o preço lido confere com a Tabela e o servidor tirou,
  // ou ela já não estava). Só quando a leitura deu certo.
  sem_erro_de_envio?: boolean
}
type JobConferencia = {
  id: string
  status: BatchJob['status']
  total: number
  processed: number
  created_at: string
  finished_at: string | null
  error: string | null
  result: {
    celulas?: number
    anuncios?: number
    lidos?: number
    sem_leitura?: number
    contas_com_erro?: { conta: string; motivo: string }[]
  } | null
  // Revisão M-14: conferência só de algumas contas → quantas; null = inteira.
  parcial?: number | null
}
// `ultimo_concluido`: o último job do departamento que terminou bem.
// `margem` e `pode_conferir` vêm desde o M-2 (pode_conferir = todos desde o M-7).
type ConferenciaResposta = {
  job: JobConferencia | null
  ultimo_concluido: string | null
  celulas: CelulaConferida[]
  margem?: Partial<MargemConferencia> | null
  pode_conferir?: boolean
  // 19/11/2026: células com "sem anúncio vinculado" gravado agora (só com as
  // células); a grade aberta tira a marca das que não estão mais aqui.
  sem_vinculo?: { pricing_account_id: string; pricing_product_id: string }[] | null
  // 23/11/2026: o mesmo para "o último envio de preço deu erro" (error).
  erro_de_envio?: { pricing_account_id: string; pricing_product_id: string }[] | null
}

// A caixa "Kit" de antes da M-528 ('1' = os 8 custos escondidos): só leitura, para quem ainda não
// tem a lista nova (vira kit1…kit8 escondidos).
const CHAVE_OCULTAR_KITS = 'precos.ocultarKits'
// M-528 (06/12/2026): as colunas escondidas que não têm chave própria (colunasOcultas), separadas
// por vírgula ("codigo,kit3,grupo:shopee-kit2").
const CHAVE_COLUNAS_OCULTAS = 'precos.colunasOcultas'
// Até a M-196 a caixa "Estoque" escondia as quatro colunas: quem a tinha
// desmarcada ('1') começa com as quatro caixas novas desmarcadas (só leitura;
// não é mais gravada).
const CHAVE_OCULTAR_ESTOQUE_ANTIGA = 'precos.ocultarEstoque'
// M-196: uma chave por coluna ('1' = escondida).
const CHAVE_OCULTAR_COLUNA_ESTOQUE = 'precos.ocultarColunaEstoque'
const CHAVE_OCULTAR_COLUNA_7D = 'precos.ocultarColuna7d'
const CHAVE_OCULTAR_COLUNA_30D = 'precos.ocultarColuna30d'
const CHAVE_OCULTAR_COLUNA_REPOSICAO = 'precos.ocultarColunaReposicao'
// M-195: a caixa "Condição" do Layout ('1' = escondida).
const CHAVE_OCULTAR_CONDICAO = 'precos.ocultarCondicao'
// M-289 (02/12/2026): uma chave nova por coluna ('1' = escondida).
const CHAVE_OCULTAR_MODELO = 'precos.ocultarModelo'
const CHAVE_OCULTAR_CATEGORIA_VENDA = 'precos.ocultarCategoriaVenda'
const CHAVE_OCULTAR_CONDICAO_VENDA = 'precos.ocultarCondicaoVenda'
const conferencia = ref<ConferenciaResposta | null>(null)
// 'carregando' até a 1ª resposta do departamento; 'erro' se ela falhou (aí o
// balão do "Conferir anúncios" não diz "ainda não conferido", que levaria a
// conferir de novo à toa).
const conferenciaEstado = ref<EstadoMapa>('carregando')
const conferenciaIniciando = ref(false)
// A releitura falhou com dados na tela (ex.: a do fim da conferência): eles
// podem ser de antes do fim — o balão do botão avisa e a tela tenta de novo
// algumas vezes ('tentando') antes de pedir para recarregar ('desistiu').
const releitura = ref<'ok' | 'tentando' | 'desistiu'>('ok')
const TENTATIVAS_RELEITURA = 5
let tentativasReleitura = 0
let seqConferencia = 0
let timerConferencia: ReturnType<typeof setTimeout> | null = null
let desmontado = false
// A margem do departamento (null até a conferência carregar). `seqMargem`
// conta as gravações: uma leitura da conferência que saiu antes de uma
// gravação não desfaz a margem que acabou de ser gravada.
const margem = ref<MargemConferencia | null>(null)
const salvandoMargem = ref(false)
let seqMargem = 0
// Conferir uma célula só (M-15, 18/11/2026): as células sendo lidas
// (produto::conta), o erro da última leitura de cada uma (o balão do cartão
// mostra) e os resultados que chegaram, com a ordem em que chegaram — uma
// leitura inteira da conferência que saiu antes não volta a célula para o
// dado mais antigo.
const celulasConferindo = ref<Set<string>>(new Set())
const errosDaCelula = ref<Record<string, string>>({})
let seqCelula = 0
const celulasRecentes = new Map<string, { seq: number; celula: CelulaConferida | null }>()

const conferenciaRodando = computed(() => {
  const s = conferencia.value?.job?.status
  return s === 'pending' || s === 'running'
})

// A margem como a tela usa (margemDaResposta, lib/cartaoVermelho.ts).

async function carregarConferencia(relendoMarcas = false) {
  if (import.meta.server || desmontado) return
  const dep = department.value
  const seq = ++seqConferencia
  const margemAntes = seqMargem
  const celulasAntes = seqCelula
  const ordem = ++ordemDosPedidos.ultimo
  let descartada = false
  try {
    const r = await api<ConferenciaResposta>(`/api/pricing/conferencia?department=${encodeURIComponent(dep)}`)
    if (seq !== seqConferencia || desmontado) return
    r.celulas = comCelulasRecentes(r.celulas ?? [], celulasAntes)
    conferencia.value = r
    if (ordemDosPedidos.grade < ordem) {
      aplicarSemVinculo(r.sem_vinculo, dep)
      aplicarErroDeEnvio(r.erro_de_envio, dep)
    } else {
      descartada = true
    }
    conferenciaEstado.value = 'ok'
    releitura.value = 'ok'
    tentativasReleitura = 0
    if (margemAntes === seqMargem || margem.value?.department !== dep) margem.value = margemDaResposta(r.margem, dep)
  } catch {
    if (seq !== seqConferencia || desmontado) return
    // Falha passageira com dados do mesmo departamento: fica com os últimos,
    // avisa e relê daqui a pouco (algumas vezes).
    if (!conferencia.value) {
      conferenciaEstado.value = 'erro'
    } else if (tentativasReleitura < TENTATIVAS_RELEITURA) {
      tentativasReleitura++
      releitura.value = 'tentando'
      if (timerConferencia) clearTimeout(timerConferencia)
      timerConferencia = setTimeout(() => void carregarConferencia(), 10000)
      return
    } else {
      releitura.value = 'desistiu'
    }
  }
  agendarConferencia()
  // Chegou grade no meio (ela pode ter lido o banco depois da lista): a lista
  // não mexeu nela. Relê uma vez, com essa grade já na tela.
  if (descartada && !relendoMarcas) void carregarConferencia(true)
}

// Administrador, com o job rodando: a cada 4 s só o andamento (leve,
// /api/jobs/{id}/status); as células (resposta grande, MBs na mala) a cada 5
// voltas e no fim — as contas vão chegando aos poucos.
// M-7 (18/11/2026): no resto do tempo, e para quem não é administrador (o
// /api/jobs não mostra a conferência a ele), a consulta de 30 s. Só com a
// aba Tabela aberta: fora dela (ou fora da página) o timer para.
const VOLTAS_ATE_RELER_CELULAS = 5
const INTERVALO_CONSULTA = 30000
let voltasConferencia = 0
function agendarConferencia() {
  if (timerConferencia) clearTimeout(timerConferencia)
  timerConferencia = null
  if (desmontado || !import.meta.client || tab.value !== 'tabela') return
  timerConferencia = conferenciaRodando.value && isAdmin.value
    ? setTimeout(() => void acompanharConferencia(), 4000)
    : setTimeout(() => void consultarConferencia(), INTERVALO_CONSULTA)
}

// A consulta de 30 s (M-7): leve, só o último job (`celulas=false`). Vale
// para a conferência de qualquer pessoa. Rodando: atualiza o andamento do
// balão. Quando a que rodava termina, ou aparece outra já terminada, relê a
// conferência inteira: os (!) e os cartões se atualizam sozinhos, sem
// recarregar a página nem a grade.
async function consultarConferencia() {
  const antes = conferencia.value
  // Sem dados ou com a releitura falhando: relê tudo.
  if (!antes || releitura.value !== 'ok') return carregarConferencia()
  const seq = seqConferencia
  try {
    const r = await api<ConferenciaResposta>(
      `/api/pricing/conferencia?department=${encodeURIComponent(department.value)}&celulas=false`,
    )
    // Uma leitura inteira (troca de departamento, clique) passou na frente.
    if (desmontado || seq !== seqConferencia || conferencia.value !== antes) return
    const job = r.job
    const rodando = job?.status === 'pending' || job?.status === 'running'
    const terminou = !rodando && (job?.id !== antes.job?.id || job?.status !== antes.job?.status)
    if (terminou || r.ultimo_concluido !== antes.ultimo_concluido) {
      await carregarConferencia()
      return
    }
    antes.job = job
  } catch {
    /* rede piscou: tenta de novo na próxima volta */
  }
  agendarConferencia()
}

async function acompanharConferencia() {
  const job = conferencia.value?.job
  if (!job || desmontado) return
  const dep = department.value
  try {
    const atual = await api<{ status: BatchJob['status']; total: number; processed: number; error?: string | null }>(
      `/api/jobs/${job.id}/status`,
    )
    if (desmontado || dep !== department.value || conferencia.value?.job?.id !== job.id) return
    conferencia.value.job = {
      ...conferencia.value.job,
      status: atual.status,
      total: atual.total,
      processed: atual.processed,
      error: atual.error ?? null,
    }
    voltasConferencia++
    const terminou = atual.status !== 'pending' && atual.status !== 'running'
    if (terminou || voltasConferencia % VOLTAS_ATE_RELER_CELULAS === 0) {
      await carregarConferencia()
      return
    }
  } catch {
    /* rede piscou: tenta de novo na próxima volta */
  }
  agendarConferencia()
}
onBeforeUnmount(() => {
  desmontado = true
  if (timerConferencia) clearTimeout(timerConferencia)
})

// M-14 (18/11/2026): `contas` = só estas colunas (as das outras ficam com a
// leitura anterior); sem `contas`, todas as colunas que a pessoa vê (o
// departamento inteiro para o administrador). `dep`: o departamento de
// quando o Atualizar foi clicado (revisão M-14).
// 03/12/2026 (conferência automática de 2 em 2 h): a conferência pedida com
// outra rodando (a automática ou a de outra pessoa) não se perde mais em
// silêncio — fica guardada e começa sozinha quando a outra terminar. Ex.: o
// Atualizar anúncio + Conferir que atravessa as xx:10; a automática pode ter
// lido a conta antes do envio terminar.
const conferenciaGuardada = ref<{ contas?: string[]; dep: string } | null>(null)
// Quantas vezes a guardada saiu e esbarrou de novo (409) sem nenhuma começar:
// 3 = desiste. Zera no pedido de gente e na conferência que começou (segunda
// revisão: antes só zerava no primeiro guardar, e a 4ª guardada do dia sumia
// em silêncio).
let tentativasGuardada = 0
const AVISO_GUARDADA = 'A sua começa sozinha assim que ela terminar (deixe a tela Vendas aberta).'

function guardarConferencia(contas: string[] | undefined, dep: string) {
  conferenciaGuardada.value = { contas, dep }
  toast.warning('Já há uma conferência rodando', AVISO_GUARDADA)
}

async function rodarConferenciaGuardada() {
  const g = conferenciaGuardada.value
  if (!g || desmontado || conferenciaIniciando.value || conferenciaRodando.value) return
  // Trocou de departamento: a guardada era do outro.
  if (g.dep !== department.value || tentativasGuardada >= 3) {
    conferenciaGuardada.value = null
    return
  }
  tentativasGuardada++
  conferenciaGuardada.value = null
  await conferirAnuncios(g.contas, g.dep, true)
}

async function conferirAnuncios(contas?: string[], dep = department.value, daGuardada = false) {
  if (!daGuardada) tentativasGuardada = 0
  if (conferenciaIniciando.value || conferenciaRodando.value) {
    guardarConferencia(contas, dep)
    return
  }
  conferenciaIniciando.value = true
  try {
    const body = contas ? { department: dep, contas } : { department: dep }
    await api('/api/pricing/conferencia', { method: 'POST', body })
    tentativasGuardada = 0
    toast.success('Conferência começou', 'Os anúncios estão sendo lidos nos marketplaces.')
  } catch (e: any) {
    const code = e?.data?.detail?.code
    if (code === 'so_no_servidor') {
      toast.warning('A conferência só roda no servidor', 'Ela lê os anúncios ao vivo nos marketplaces.')
    } else if (code === 'conferencia_em_andamento') {
      // A tela ainda não sabia (a consulta é de 30 s): guarda igual.
      guardarConferencia(contas, dep)
    } else {
      toast.error('A conferência não começou', textoErroConferencia(code) || 'erro desconhecido')
    }
  } finally {
    conferenciaIniciando.value = false
  }
  await carregarConferencia()
  // A que segurou (409) já terminou entre o pedido e a releitura: não haverá
  // a virada "rodando → parada" para soltar a guardada.
  if (conferenciaGuardada.value && !conferenciaRodando.value) void rodarConferenciaGuardada()
}

// Códigos de job.error da conferência, em português de gente.
const ERROS_CONFERENCIA: Record<string, string> = {
  so_no_servidor: 'só roda no servidor',
  tempo_esgotado: 'passou de 1 hora e parou — confira de novo',
  interrompida: 'o servidor reiniciou no meio (ex.: atualização) — confira de novo',
  worker_nao_executou: 'o servidor não pegou a tarefa — confira de novo',
  parou_sem_sinal: 'parou sem dar sinal — confira de novo',
  orphan_no_heartbeat: 'parou sem dar sinal — confira de novo',
  fila_indisponivel: 'a fila do servidor não respondeu — confira de novo',
  conferencia_em_andamento: 'já havia outra conferência rodando',
  invalid_department: 'departamento inválido',
  contas_invalidas: 'alguma conta escolhida não está mais neste departamento — atualize a planilha',
}
// Código desconhecido (ex.: o texto de uma exceção do servidor) não aparece
// cru: o balão mostra o texto genérico e o código entre parênteses.
function textoErroConferencia(codigo: string | null | undefined): string {
  return codigo ? ERROS_CONFERENCIA[codigo] ?? 'erro inesperado no servidor — confira de novo' : ''
}

// ---------- Conferir só uma célula (M-15, 18/11/2026)
// Clique no cartão vermelho: o servidor lê na hora só os anúncios vinculados
// daquela célula (aquele produto naquela conta) e grava só ela, sem mexer no
// job nem na data da última conferência do departamento. A célula atualiza
// aqui sem reler a conferência inteira. Mesma permissão do "Conferir
// anúncios" (`pode_conferir`); conta sem integração não tem o que ler.
const ERROS_CELULA: Record<string, string> = {
  so_no_servidor: 'a conferência só roda no servidor',
  celula_em_conferencia: 'esta célula já está sendo conferida',
  account_not_found: 'esta conta não aparece mais na sua tela Vendas',
  product_not_found: 'este produto não existe mais',
  produto_sem_departamento: 'este produto não está em nenhuma aba',
}
function textoErroCelula(codigo: string | null | undefined): string {
  return (codigo && ERROS_CELULA[codigo]) || 'não deu para ler agora — tente de novo'
}

// A lista da conferência com a célula `chave` (produto::conta) trocada pela
// nova, ou sem ela (null: a célula não manda mais preço).
function trocarCelula(celulas: CelulaConferida[], chave: string, nova: CelulaConferida | null): CelulaConferida[] {
  const outras = celulas.filter((c) => `${c.pricing_product_id}::${c.pricing_account_id}` !== chave)
  return nova ? [...outras, nova] : outras
}

// A célula conferida sozinha DEPOIS que uma leitura inteira saiu (`desde`) é
// mais nova que a resposta dela: fica a da célula. As de antes já vieram do
// servidor e saem da lista.
function comCelulasRecentes(celulas: CelulaConferida[], desde: number): CelulaConferida[] {
  let lista = celulas
  for (const [chave, r] of celulasRecentes) {
    if (r.seq > desde) lista = trocarCelula(lista, chave, r.celula)
    else celulasRecentes.delete(chave)
  }
  return lista
}

// O balão do cartão: os motivos, o erro da última leitura da célula e, quando
// dá para clicar, o convite.
function tituloDoCartao(motivos: string, clicavel: boolean, erro: string | null): string {
  const linhas = [motivos]
  if (erro) linhas.push(`A conferência desta célula falhou: ${erro}`)
  if (clicavel) linhas.push('Clique para conferir só esta célula')
  return linhas.join('\n')
}

// ---------- "Sem anúncio vinculado" vencido (19/11/2026)
// O envio que não acha vínculo grava `no_link` na célula, e só um envio com
// sucesso tirava: vínculo criado depois deixava o cartão vermelho preso. Hoje
// o servidor tira na conferência (inteira ou do clique); aqui a grade aberta
// acompanha, sem relê-la inteira (o loadGrid de fora de hora desfaria um custo
// recém-digitado pelo administrador). Tira também o cinza do envio que ficou.
function tirarSemVinculoDaGrade(prodId: string, accId: string) {
  const c = cellOf(prodId, accId)
  if (c?.cell_status === 'no_link') c.cell_status = 'auto'
  const ck = pushCellKey(prodId, accId)
  if (pushStates.value.get(ck) === 'no_link') {
    const m = new Map(pushStates.value)
    m.delete(ck)
    pushStates.value = m
  }
}

// `lista`: as células com no_link gravado agora (GET da conferência). A grade
// do mesmo departamento tira a marca das que não estão mais nela.
function aplicarSemVinculo(
  lista: ConferenciaResposta['sem_vinculo'],
  dep: string,
) {
  if (!lista || !grid.value || gridDepartamento.value !== dep) return
  const ainda = new Set(lista.map((c) => `${c.pricing_product_id}::${c.pricing_account_id}`))
  for (const c of grid.value.cells) {
    if (c.cell_status === 'no_link' && !ainda.has(`${c.pricing_product_id}::${c.pricing_account_id}`)) {
      tirarSemVinculoDaGrade(c.pricing_product_id, c.pricing_account_id)
    }
  }
}

// ---------- "O último envio de preço deu erro" vencido (23/11/2026)
// Auditoria dos cartões vermelhos, item 7: o envio em que nenhum anúncio
// recebeu grava `error`, e só um envio com sucesso tirava — os TikTok
// eron/barbosa/jlas ficaram vermelhos desde 10/09 com o anúncio já no preço
// da Tabela. Hoje o servidor tira quando a conferência lê o preço IGUAL ao da
// Tabela em todos os anúncios da célula; aqui a grade aberta acompanha, como
// o "sem anúncio vinculado". O ✗ vermelho de um envio feito nesta página
// fica: é o resultado daquele envio, e nem todo ✗ grava `error` no banco.
function tirarErroDeEnvioDaGrade(prodId: string, accId: string) {
  const c = cellOf(prodId, accId)
  if (c?.cell_status === 'error') c.cell_status = 'auto'
}

function aplicarErroDeEnvio(
  lista: ConferenciaResposta['erro_de_envio'],
  dep: string,
) {
  if (!lista || !grid.value || gridDepartamento.value !== dep) return
  const ainda = new Set(lista.map((c) => `${c.pricing_product_id}::${c.pricing_account_id}`))
  for (const c of grid.value.cells) {
    if (c.cell_status === 'error' && !ainda.has(`${c.pricing_product_id}::${c.pricing_account_id}`)) {
      tirarErroDeEnvioDaGrade(c.pricing_product_id, c.pricing_account_id)
    }
  }
}

function conferindoCelula(prodId: string, accId: string): boolean {
  return celulasConferindo.value.has(`${prodId}::${accId}`)
}

function erroDaCelula(prodId: string, accId: string): string | null {
  return errosDaCelula.value[`${prodId}::${accId}`] ?? null
}

// Dá para conferir a célula: quem pode conferir, e a conta tem integração
// (na coluna de catálogo, a conta de kit dela).
function celulaConferivel(prodId: string, acc: Account): boolean {
  if (!conferencia.value?.pode_conferir) return false
  if (contaParametros(acc).integration_id == null) return false
  const cat = cellOf(prodId, acc.id)?.catalogo
  return !(cat?.bloqueio === 'sem_anuncio' && tipoSemAnuncio(cat.texto) === 'sem_integracao')
}

function trocarErroDaCelula(chave: string, erro: string | null) {
  const erros = { ...errosDaCelula.value }
  if (erro) erros[chave] = erro
  else delete erros[chave]
  errosDaCelula.value = erros
}

async function conferirCelula(prodId: string, acc: Account) {
  const chave = `${prodId}::${acc.id}`
  // Dois cliques seguidos: uma leitura só.
  if (celulasConferindo.value.has(chave) || !celulaConferivel(prodId, acc)) return
  const dep = department.value
  celulasConferindo.value = new Set([...celulasConferindo.value, chave])
  trocarErroDaCelula(chave, null)
  const ordem = ++ordemDosPedidos.ultimo
  try {
    const r = await api<ConferirCelulaResposta>('/api/pricing/conferencia/celula', {
      method: 'POST',
      body: { pricing_account_id: acc.id, pricing_product_id: prodId },
    })
    if (desmontado || dep !== department.value) return
    // A marca "sem anúncio vinculado" não vale (o servidor tirou antes de ler):
    // sai da grade aberta mesmo se a leitura falhou.
    if (ordemDosPedidos.grade < ordem) {
      if (r.tem_vinculo) tirarSemVinculoDaGrade(prodId, acc.id)
      if (r.sem_erro_de_envio) tirarErroDeEnvioDaGrade(prodId, acc.id)
    } else if (r.tem_vinculo || r.sem_erro_de_envio) {
      // Chegou grade no meio: a resposta não mexe nela; a lista da
      // conferência (relida uma vez) diz o estado de agora.
      void carregarConferencia(true)
    }
    if (r.erro) {
      // A leitura não foi gravada: o cartão continua e o balão mostra o erro.
      trocarErroDaCelula(chave, r.erro)
      return
    }
    const celula = r.celula ?? null
    celulasRecentes.set(chave, { seq: ++seqCelula, celula })
    if (conferencia.value) conferencia.value.celulas = trocarCelula(conferencia.value.celulas, chave, celula)
  } catch (e: any) {
    if (desmontado || dep !== department.value) return
    trocarErroDaCelula(chave, textoErroCelula(e?.data?.detail?.code))
  } finally {
    const s = new Set(celulasConferindo.value)
    s.delete(chave)
    celulasConferindo.value = s
  }
}

// Balão da conferência (desde o M-14 na linha Conferir do Atualizar ▾; antes
// no botão "Conferir anúncios"): o que antes ficava escrito na faixa roxa
// (última conferência, andamento, não terminou, contas que não leram, não
// carregou). A faixa e o resumo saíram no M-2.
const tituloConferir = computed(() => {
  const linhas = ['Lê agora o preço de cada anúncio deste departamento nos marketplaces e compara com a Tabela.']
  const conf = conferencia.value
  const job = conf?.job
  if (!conf) {
    linhas.push(conferenciaEstado.value === 'erro'
      ? 'A última conferência não carregou — recarregue a página antes de conferir de novo.'
      : 'Carregando a última conferência…')
  } else if (!job) {
    linhas.push('Ainda não conferido.')
  } else if (conferenciaRodando.value) {
    linhas.push(`Lendo os anúncios: ${job.processed} de ${job.total || '…'} contas.`)
  } else {
    // Revisão M-14: a parcial não é o departamento inteiro — as outras contas
    // ficaram com a leitura anterior (e o aviso delas continua abaixo).
    const parcial = job.parcial != null ? ` — parcial (${job.parcial === 1 ? '1 conta' : `${job.parcial} contas`})` : ''
    linhas.push(`Última conferência: ${fmtQuando(job.finished_at || job.created_at)}${parcial}.`)
    if (job.status === 'failed' || job.status === 'cancelled') {
      const cru = job.error && !ERROS_CONFERENCIA[job.error] ? ` (${job.error})` : ''
      linhas.push(`Não terminou${job.error ? `: ${textoErroConferencia(job.error)}${cru}` : ''}.`)
    }
    const contas = job.result?.contas_com_erro ?? []
    if (contas.length) {
      linhas.push(`${contas.length} conta(s) não leram:`, ...contas.map((c) => `• ${c.conta}: ${c.motivo}`))
    }
  }
  if (releitura.value !== 'ok') {
    linhas.push(releitura.value === 'tentando'
      ? 'O resultado mais recente não carregou — tentando de novo…'
      : 'O resultado mais recente não carregou — recarregue a página.')
  }
  return linhas.join('\n')
})

// O balão tem um aviso (não carregou, não terminou, conta que não leu):
// o botão ganha um alerta para a pessoa saber que vale passar o mouse.
const conferirComAviso = computed(() => {
  const job = conferencia.value?.job
  if (!conferencia.value) return conferenciaEstado.value === 'erro'
  if (releitura.value !== 'ok') return true
  if (!job || conferenciaRodando.value) return false
  return job.status === 'failed' || job.status === 'cancelled' || !!job.result?.contas_com_erro?.length
})

// Linha "Conferir" do Atualizar ▾ (M-14): aparece para quem pode conferir (o
// servidor diz; todos que veem a Tabela desde o M-7). Enquanto a resposta
// não chega, aparece, como o botão de antes.
const podeConferir = computed(() => conferencia.value?.pode_conferir !== false)

// À direita da linha "Conferir": "última 18/11 12:06" ou o andamento.
const textoUltimaConferencia = computed(() => {
  const conf = conferencia.value
  const job = conf?.job
  if (!conf) return conferenciaEstado.value === 'erro' ? 'não carregou' : '…'
  if (!job) return 'nunca'
  if (conferenciaRodando.value) return `lendo ${job.processed}/${job.total || '…'}`
  return `última ${fmtQuando(job.finished_at || job.created_at).replace(',', '')}`
})

const conferenciaPorCelula = computed(() => {
  const m = new Map<string, CelulaConferida>()
  for (const c of conferencia.value?.celulas ?? []) {
    m.set(`${c.pricing_product_id}::${c.pricing_account_id}`, c)
  }
  return m
})

// Margem da linha, (!) e cartão vermelho: lib/cartaoVermelho.ts (M-22).
// A célula que a grade mostra com preço que vai para o marketplace.
function celulaComparavelDaGrade(prodId: string, accId: string): GridCell | null {
  return celulaComparavel(cellOf(prodId, accId))
}

// Compara com o preço ATUAL da célula (o da Tabela agora), não com o da hora
// da conferência, e com a margem da linha. Só com a grade e a margem do
// departamento certo carregadas.
// Calculado uma vez para a grade inteira (a célula só consulta o mapa).
const divergencias = computed(() => {
  const mg = margem.value
  if (!mg || mg.department !== department.value || !gradePronta.value) return new Map<string, Divergencia>()
  return divergenciasDaConferencia(conferencia.value?.celulas ?? [], mg, celulaComparavelDaGrade)
})

function divergenciaDe(prodId: string, accId: string): Divergencia | null {
  return divergencias.value.get(`${prodId}::${accId}`) ?? null
}

// Os motivos de cada célula da grade (produto::conta), já juntos para o
// balão. Calculado uma vez para a grade inteira, como `divergencias`; vale
// também para célula sem preço (conta sem integração: cartão em todas). A
// regra (motivosDoCartao) é a de lib/cartaoVermelho.ts, a mesma das
// Pendências do Faturamento (M-22).
const cartoes = computed(() => {
  if (!gradePronta.value || !grid.value) return new Map<string, string>()
  return cartoesDaGrade({
    contas: grid.value.accounts,
    produtos: grid.value.products,
    contaParametros: (acc) => contaParametros(acc as Account),
    celulaDe: (chave) => cellMap.value.get(chave),
    conferidaDe: (chave) => conferenciaPorCelula.value.get(chave),
    divergenciaDe: (chave) => divergencias.value.get(chave),
  })
})

function cartaoDe(prodId: string, accId: string): string | null {
  return cartoes.value.get(`${prodId}::${accId}`) ?? null
}

const fmtReal = (v: number) => v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
const fmtPct = (v: number) => v.toLocaleString('pt-BR', { maximumFractionDigits: 2 })
// Um formatador só: a data entra no balão de milhares de células a cada
// recálculo (toLocaleString com opções é ~20× mais lento).
const FMT_QUANDO = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
const fmtQuando = (iso: string | null | undefined) => (iso ? FMT_QUANDO.format(new Date(iso)) : '—')

// M-335 (03/12/2026): a variação projetada diz "do projetado 1092" (e não "da
// Tabela"); com sem_projecao, o porquê no fim da linha.
function tituloDivergencia(d: Divergencia): string {
  const linhas = d.fora.map((a, i) => {
    const r = d.referencias?.[i]
    const regua = r?.tipo === 'projetado' ? r.projetado! : d.tabela
    const dif = ((a.preco! - regua) / regua) * 100
    const sinal = dif > 0 ? '+' : ''
    const promo = a.preco_promocional != null ? ` · em promoção por ${fmtReal(a.preco_promocional)}` : ''
    const pausado = a.ativo === false ? ' · anúncio pausado' : ''
    const obs = a.motivo && a.motivo !== 'em promoção' ? ` · ${a.motivo}` : ''
    const variacao = a.variacao ? ` (variação ${a.variacao})` : ''
    const nomeRegua = r?.tipo === 'projetado' ? `do projetado ${regua}` : 'da Tabela'
    const porque = r?.sem_projecao ? ` (${r.sem_projecao})` : ''
    return `Anúncio ${a.anuncio}${variacao}: ${fmtReal(a.preco!)}, ${sinal}${dif.toFixed(1).replace('.', ',')}% ${nomeRegua}${promo}${pausado}${obs}${porque}`
  })
  return [
    `Fora da margem de ${fmtPct(d.margem)}%: Tabela ${fmtReal(d.tabela)}`,
    ...linhas,
    ...(d.naoLidos ? [`${d.naoLidos} de ${d.anuncios} anúncios desta célula sem preço lido`] : []),
    `Conferido em ${fmtQuando(d.conferidoEm)}`,
  ].join('\n')
}

// M-335: o balão do "(1) 1175" verde — uma linha por variação projetada
// ("Preto: anúncio 1175 × projetado 1177").
function tituloVerde(d: Divergencia): string {
  return (d.verde?.linhas ?? []).join('\n')
}

// ---------- Botão "Margem N% ▾" (M-2, 17/11/2026; só administrador)
// Menu igual ao do Layout: [x] Geral [n] % e [x] Por produto (busca + um %
// por produto). Cada mudança grava na hora no servidor; recusa → aviso e
// volta ao que está salvo. Campo de % por produto vazio = sem % próprio
// (usa a Geral).
const rotuloMargem = computed(() => {
  const m = margem.value
  if (!m) return 'Margem …'
  return m.geral_ligada ? `Margem ${fmtPct(m.margem_pct)}%` : 'Margem —'
})

const tituloMargem = computed(() => {
  const m = margem.value
  const base = 'Margem de erro da conferência: a diferença aceita entre o preço do anúncio e o da Tabela, '
    + 'para o (!) e o cartão vermelho.'
  if (!m) return `${base}\n${conferenciaEstado.value === 'erro' ? 'Não carregou — recarregue a página.' : 'carregando…'}`
  const proprios = Object.keys(m.produtos).length
  return [
    base,
    m.geral_ligada
      ? `Geral: ${fmtPct(m.margem_pct)}% (produtos sem % próprio).`
      : 'Geral desligada: produto sem % próprio não é conferido.',
    m.por_produto_ligada
      ? `Por produto: ${proprios} produto(s) com % próprio.`
      : `Por produto desligado: todos usam a Geral (${proprios} % próprio(s) guardado(s)).`,
  ].join('\n')
})

// "7,5" ou "7.5" → 7.5; vazio → null; outra coisa ou fora de 0..100 → undefined.
function lerPct(texto: string): number | null | undefined {
  const t = texto.trim().replace(',', '.')
  if (t === '') return null
  const n = Number(t)
  return Number.isFinite(n) && n >= 0 && n <= 100 ? n : undefined
}

function textoErroMargem(e: any): string {
  const status = e?.status ?? e?.response?.status
  if (status === 422) return 'Use um número de 0 a 100.'
  if (status === 403) return 'Só o administrador muda a margem.'
  if (status === 404) return 'Produto não encontrado — recarregue a página.'
  return 'Tente de novo; voltou ao que está salvo.'
}

async function salvarMargem(mudanca: { margem_pct?: number; geral_ligada?: boolean; por_produto_ligada?: boolean }) {
  const antes = margem.value
  if (!antes?.pode_editar || salvandoMargem.value) return
  const dep = antes.department
  // Já na tela (as caixas respondem na hora); volta ao salvo se o servidor recusar.
  margem.value = { ...antes, ...mudanca }
  salvandoMargem.value = true
  seqMargem++
  try {
    const r = await api<MargemConferencia>('/api/pricing/conferencia/margem', {
      method: 'PUT',
      body: { department: dep, ...mudanca },
    })
    if (margem.value?.department === dep) margem.value = margemDaResposta(r, dep)
  } catch (e: any) {
    toast.error('Não salvou a margem', textoErroMargem(e))
    if (margem.value?.department === dep) margem.value = antes
  } finally {
    salvandoMargem.value = false
  }
}

function salvarMargemGeral(ev: Event) {
  const campo = ev.target as HTMLInputElement
  const atual = margem.value
  if (!atual) return
  const valor = lerPct(campo.value)
  if (valor == null) {
    toast.error('Margem inválida', 'Use um número de 0 a 100.')
    campo.value = fmtPct(atual.margem_pct)
    return
  }
  if (valor === atual.margem_pct) return
  void salvarMargem({ margem_pct: valor })
}

async function salvarMargemProduto(prodId: string, ev: Event) {
  const campo = ev.target as HTMLInputElement
  const antes = margem.value
  if (!antes?.pode_editar || salvandoMargem.value) return
  const salvo = antes.produtos[prodId] ?? null
  const voltar = () => {
    campo.value = salvo == null ? '' : fmtPct(salvo)
  }
  const valor = lerPct(campo.value)
  if (valor === undefined) {
    toast.error('Margem inválida', 'Use um número de 0 a 100, ou deixe vazio para usar a Geral.')
    voltar()
    return
  }
  if (valor === salvo) return
  const dep = antes.department
  salvandoMargem.value = true
  seqMargem++
  try {
    const r = await api<MargemConferencia>(
      `/api/pricing/conferencia/margem/produto/${encodeURIComponent(prodId)}`,
      { method: 'PUT', body: { margem_pct: valor } },
    )
    if (margem.value?.department === dep) margem.value = margemDaResposta(r, dep)
  } catch (e: any) {
    toast.error('Não salvou a margem do produto', textoErroMargem(e))
    voltar()
  } finally {
    salvandoMargem.value = false
  }
}

// Lista do "Por produto" (M-2, 17/11/2026: um campo % para cada produto do
// departamento; a busca só filtra). Sem busca vêm TODOS os produtos da grade:
// primeiro os que já têm % próprio, por nome; depois os outros, por nome. Com
// texto, a busca (SKU ou nome) filtra as duas partes; a rolagem do menu dá
// conta da Mala, que tem muitas linhas.
const buscaMargemProduto = ref('')
const produtosDaMargem = computed(() => {
  const prods = gradePronta.value ? grid.value?.products ?? [] : []
  const proprios = margem.value?.produtos ?? {}
  const porNome = (a: PricingProduct, b: PricingProduct) =>
    (a.name || '').localeCompare(b.name || '', 'pt-BR', { sensitivity: 'base' })
  const q = buscaMargemProduto.value.trim().toLowerCase()
  const achados = q
    ? prods.filter((p) => (p.sku || '').toLowerCase().includes(q) || (p.name || '').toLowerCase().includes(q))
    : prods
  return {
    comPropria: achados.filter((p) => proprios[p.id] != null).sort(porNome),
    semPropria: achados.filter((p) => proprios[p.id] == null).sort(porNome),
  }
})

// O menu "Margem ▾" grava os campos no change, que só dispara ao sair do
// campo ou com Enter. Esc ou clique fora fecham o Popover e tiram o campo do
// DOM ainda com o foco — e tirar um campo focado não dispara blur/change
// (Firefox e Safari seguem a especificação). Por isso, ao fechar, grava o
// campo que está com o foco (M-2, 17/11/2026). Se o change também disparar,
// o "valor igual ao salvo" / "já salvando" das funções evita gravar duas vezes.
function gravarCampoMargemComFoco() {
  if (typeof document === 'undefined') return
  const el = document.activeElement as HTMLInputElement | null
  if (!el?.closest?.('[data-menu-margem]')) return
  if (el.dataset.campo === 'margem-geral') salvarMargemGeral({ target: el } as unknown as Event)
  else if (el.dataset.margemProduto) void salvarMargemProduto(el.dataset.margemProduto, { target: el } as unknown as Event)
}

const cellMap = computed(() => {
  const m = new Map<string, GridCell>()
  for (const c of grid.value?.cells ?? []) {
    m.set(`${c.pricing_product_id}::${c.pricing_account_id}`, c)
  }
  return m
})

function cellOf(prodId: string, accId: string): GridCell | undefined {
  return cellMap.value.get(`${prodId}::${accId}`)
}

function cellLabel(c: GridCell | undefined): string {
  // SSH semantics: NA/SV are explicit user flags. Missing/uncomputable cells
  // show "—" so the user can tell apart "sem anúncio" from "sem preço".
  if (!c) return '—'
  if (c.cell_status === 'NA') return 'NA'
  if (c.cell_status === 'SV') return 'SV'
  if (c.source === 'disabled') return '∅'
  if (c.price == null) return '—'
  return Number(c.price).toFixed(0)
}

// SSH: "Ao editar, TODOS os preços da linha recalculam automaticamente no
// frontend (pois dependem do custo)". While the user is mid-edit on a
// cost_kit cell, every non-override cell in that product's row paints with
// the formula evaluated against the typed value.
function liveCellLabel(prod: any, acc: Account): string {
  const c = cellOf(prod.id, acc.id)
  // Explicit user states + override (price fixed) always win.
  if (c) {
    if (c.cell_status === 'NA') return 'NA'
    if (c.cell_status === 'SV') return 'SV'
    if (c.source === 'disabled') return '∅'
    // M-864 (14/12/2026): a linha SUCATA não tem preço, nem com o custo sendo digitado.
    if (c.source === 'sucata') return '—'
    if (c.source === 'override') return c.price != null ? Number(c.price).toFixed(0) : '—'
  }
  if (
    editing.value
    && editing.value.id === prod.id
    && (editing.value.field.startsWith('cost_kit') || editing.value.field === 'preco_catalogo')
  ) {
    const typed = parseDec(editValue.value)
    if (Number.isFinite(typed)) {
      const fakeProd = { ...prod, [editing.value.field]: typed }
      const p = computePrice(acc, fakeProd as any)
      if (p != null) return String(Math.round(p))
    }
  }
  return cellLabel(c)
}

// Cores da célula: saíram no M-3 (17/11/2026). O preço fica sempre em preto
// (sem fundo por status, por cor escolhida, por preço manual, por 'locked'
// nem por margem negativa — esta continua no aviso acima da grade); o que
// precisa de atenção vira o cartão vermelho (cartaoDe). O fundo da coluna
// (colunaBg) saiu na M-237 (02/12/2026): célula branca. O disquete (preço manual), o ⊘ e os botões NA/SV também
// saíram: os estados já gravados continuam valendo no servidor.

// ---------- M-197 (30/11/2026): clicar no número envia o preço da célula
// Saiu o aviãozinho. O número só é clicável quando: quem vê pode enviar
// (podeEnviarPreco, a mesma permissão do servidor); a célula tem preço (onde
// hoje não havia aviãozinho — célula sem preço — continua texto) e o texto é
// um número (não "—", NA, SV nem ∅); e a célula de catálogo não está bloqueada.
// O clique abre uma pergunta na tela (Cancelar | Enviar); só o "Enviar" chama
// o pushCell de sempre (mesma rota, travas, aviso, caixa de resultado e
// Histórico). Cancelar, Esc ou clicar fora fecham sem enviar.
const ROTULOS_SEM_PRECO = new Set(['—', 'NA', 'SV', '∅'])
function numeroEnviavel(prod: GridProduct, acc: Account): boolean {
  if (!podeEnviarPreco.value) return false
  const c = cellOf(prod.id, acc.id)
  if (!c || c.price == null) return false
  if (ROTULOS_SEM_PRECO.has(liveCellLabel(prod, acc))) return false
  return !catalogoBloqueado(prod.id, acc.id)
}

// A pergunta aberta (uma por vez): a célula e o número em que ela se apoia.
type PerguntaEnvio = { prodId: string; accId: string; ancora: HTMLElement }
const perguntaEnvio = ref<PerguntaEnvio | null>(null)

// O grupo de cada coluna (1ª linha do cabeçalho, ex.: "Amazon kit 1").
const grupoPorConta = computed(() => {
  const m = new Map<string, string>()
  for (const g of accountGroups.value) for (const a of g.accounts) m.set(a.id, g.label)
  return m
})

// O texto da pergunta, a partir da célula como está na tela agora:
// "Enviar {preço} para {conta} ({plataforma})?" e "{produto} · {grupo}".
// null = a célula saiu da tela ou deixou de ser enviável (a pergunta fecha).
const perguntaEnvioInfo = computed(() => {
  const p = perguntaEnvio.value
  if (!p) return null
  const prod = filteredGridProducts.value.find((x) => x.id === p.prodId)
  const acc = gridAccounts.value.find((x) => x.id === p.accId)
  if (!prod || !acc || !numeroEnviavel(prod, acc)) return null
  return {
    preco: liveCellLabel(prod, acc),
    conta: nomeColuna(acc),
    plataforma: tipoDe(acc) || platformLabel(acc.platform),
    produto: prod.name,
    grupo: grupoPorConta.value.get(acc.id) ?? '',
  }
})
watch(perguntaEnvioInfo, (info) => {
  if (!info && perguntaEnvio.value) perguntaEnvio.value = null
})

// M-335 (03/12/2026): célula enviada por variação, com alguma projetada ou
// sem_projecao (à venda ou não) na última conferência: a pergunta vira
// "Enviar para {conta} ({plataforma})?", "{produto} · {N} variações…" e a
// lista das variações com o preço de cada uma (variacoesDaPergunta,
// lib/cartaoVermelho.ts). null = a pergunta de antes. O envio é o mesmo.
function variacoesDaCelula(prodId: string, accId: string, precoCelula: string) {
  return variacoesDaPergunta(
    conferenciaPorCelula.value.get(`${prodId}::${accId}`),
    cellOf(prodId, accId),
    precoCelula,
    isAdmin.value,
  )
}
const perguntaVariacoes = computed(() => {
  const p = perguntaEnvio.value
  const info = perguntaEnvioInfo.value
  if (!p || !info) return null
  const v = variacoesDaCelula(p.prodId, p.accId, info.preco)
  if (!v) return null
  const resumo = v.anuncios > 1
    ? `${v.variacoes} variações em ${v.anuncios} anúncios`
    : `${v.variacoes} ${v.variacoes === 1 ? 'variação' : 'variações'} neste anúncio`
  return { ...v, resumo }
})

function perguntaAbertaEm(prodId: string, accId: string): boolean {
  const p = perguntaEnvio.value
  return !!p && p.prodId === prodId && p.accId === accId
}

// Clique no número: abre a pergunta (troca a que estiver aberta). Com um envio
// em andamento, o clique é ignorado.
function abrirPerguntaEnvio(prod: GridProduct, acc: Account, ev: MouseEvent) {
  if (pushing.value || !numeroEnviavel(prod, acc)) return
  perguntaEnvio.value = { prodId: prod.id, accId: acc.id, ancora: ev.currentTarget as HTMLElement }
}

function fecharPerguntaEnvio() {
  perguntaEnvio.value = null
}

function aoMudarPerguntaEnvio(aberta: boolean) {
  if (!aberta) fecharPerguntaEnvio()
}

// Clicar em outro número com a pergunta aberta não é "clicar fora": o clique
// troca a pergunta (abrirPerguntaEnvio), sem fechar e reabrir.
let fechouClicandoFora = false
function aoInteragirForaDaPergunta(ev: Event) {
  const alvo = ev.target as HTMLElement | null
  if (alvo?.closest?.('[data-numero-envia]')) ev.preventDefault()
  else fechouClicandoFora = true
}

// Fechou com Esc, Cancelar ou Enviar: o foco volta ao número (o teclado não
// cai no começo da página; Enter nele reabre a pergunta daquele número).
// As setas da grade NÃO partem do número: andam a partir da célula
// selecionada (o anel da célula), que o clique no número não muda (M-197,
// item 6: o clique no número não seleciona). Fechou clicando fora: o foco
// fica onde a pessoa clicou.
function aoFecharPerguntaFoco(ev: Event) {
  ev.preventDefault()
  const el = ultimaAncoraEnvio
  if (!fechouClicandoFora && el?.isConnected) el.focus({ preventScroll: true })
  fechouClicandoFora = false
}
let ultimaAncoraEnvio: HTMLElement | null = null
watch(perguntaEnvio, (p) => {
  if (p) ultimaAncoraEnvio = p.ancora
})

// "Enviar": fecha a pergunta e chama o MESMO pushCell de antes. Lê a pergunta
// e a apaga antes de enviar, e o pushCell liga o `pushing` antes de esperar o
// servidor: um segundo clique (duplo clique, Enter repetido) não envia de novo.
async function confirmarEnvio() {
  const p = perguntaEnvio.value
  const info = perguntaEnvioInfo.value
  if (!p || pushing.value || !info) return
  perguntaEnvio.value = null
  const c = cellOf(p.prodId, p.accId)
  if (!c) return
  await pushCell(c)
  avisarSePrecoMudou(p, info.preco)
}

// Revisão (30/11/2026): o número da pergunta é o da tela, mas o servidor
// recalcula o preço na hora de enviar (a rota /push e o pushCell não mudam).
// Se a grade ficou velha (custo, comissão ou margem mudaram em outra aba ou
// por outra pessoa) e o preço enviado não é o que a pessoa confirmou, avisa
// logo depois — o envio já foi. Compara sem centavos, como a tela mostra.
function avisarSePrecoMudou(p: { prodId: string; accId: string }, confirmado: string) {
  const r = lastPushResults.value.find((x) => x.pricing_product_id === p.prodId && x.pricing_account_id === p.accId)
  if (!r?.ok || r.price == null) return
  const enviado = Number(r.price).toFixed(0)
  if (enviado === confirmado) return
  toast.warning(
    `Foi enviado ${enviado}, não ${confirmado}`,
    'O servidor calcula o preço na hora do envio, e o custo, a comissão ou a margem mudaram depois que a tabela carregou. Atualize a planilha para ver os números de agora.',
  )
}

async function pushCell(c: GridCell) {
  const bloq = catalogoBloqueado(c.pricing_product_id, c.pricing_account_id)
  if (bloq) {
    toast.warning('Envio bloqueado', textoBloqueio(bloq))
    return
  }
  // M-335: célula enviada por variação — o resultado mostra o texto de cada
  // item de payload.links, até dos não enviados. As outras: como antes.
  const porVariacao = variacoesDaCelula(c.pricing_product_id, c.pricing_account_id, '') != null
  pushing.value = true
  lastPushResults.value = []
  try {
    const r = await api<{ results: PushResult[] }>('/api/pricing/push', {
      method: 'POST',
      headers: { 'Idempotency-Key': `cell:${c.pricing_product_id}:${c.pricing_account_id}:${Date.now()}` },
      body: {
        items: [{ pricing_account_id: c.pricing_account_id, pricing_product_id: c.pricing_product_id }],
      },
    })
    lastPushResults.value = r.results
    const textosDosLinks = porVariacao
      ? r.results.flatMap((x) => (x.payload?.links ?? []).map((l) => (l.texto || l.message || '').trim()).filter(Boolean))
      : []
    const linhas = (padrao: string | string[]) => (textosDosLinks.length ? textosDosLinks : padrao)
    const okItems = r.results.filter((x) => x.ok)
    const failItems = r.results.filter((x) => !x.ok)
    // all_skipped = nenhum anúncio recebeu (encerrado, moderação, anúncio de
    // outro canal no ML): aviso, não erro — igual ao "Enviar todas".
    const bloqItems = failItems.filter((x) => ehCodigoBloqueio(x.code) || x.code === 'all_skipped')
    if (failItems.length === 0) {
      const priceTxt = okItems[0]?.price ? ` — R$ ${Number(okItems[0].price).toFixed(0)}` : ''
      const anuncios = okItems.reduce(
        (n, x) => n + (x.payload?.links?.filter((l) => l.success).length || 1),
        0,
      )
      // 'partial' = parte dos anúncios recebeu, parte não: aviso, não sucesso.
      const parcial = okItems.filter((x) => x.code === 'partial')
      if (parcial.length) {
        toast.warning(`Preço enviado em parte${priceTxt}`, linhas(parcial.map((x) => x.detail || x.code).slice(0, 5)))
      } else {
        toast.success(`Preço enviado${priceTxt}`, linhas(`${anuncios} anúncio(s) ok`))
      }
    } else if (okItems.length === 0 && bloqItems.length === failItems.length) {
      toast.warning('Envio bloqueado', linhas(bloqItems.map((f) => f.detail || f.code).slice(0, 5)))
    } else if (okItems.length === 0) {
      toast.error(
        'Erro no push',
        linhas(failItems.map((f) => f.detail || f.code).slice(0, 5)),
      )
    } else {
      toast.warning(
        `Push parcial: ${okItems.length} ok, ${failItems.length} erro(s)`,
        linhas(failItems.map((f) => f.detail || f.code).slice(0, 5)),
      )
    }
  } catch (e: any) {
    gridErr.value = e?.data?.detail?.code ?? 'push_failed'
    toast.error('Erro no push', gridErr.value || undefined)
  } finally {
    pushing.value = false
  }
}

type BatchJob = {
  id: string
  type: string
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  total: number
  processed: number
  result?: { summary?: { total: number; ok: number; failed: number; cached: number } }
  error?: string | null
}

// SSH-style cell-by-cell push: walk the items sequentially from the browser,
// one POST /api/pricing/push per cell, and update per-cell visual state in
// `pushStates` so the user sees each spinner → ✓/✗ as it happens. Callers
// must build `items` in the visual order they want (e.g. produto×conta in
// gridAccounts order) — pushItemsBatch groups by product only to compute
// the "N/total" label.
// `bloqueadas` = células de catálogo bloqueadas que o chamador já tirou da
// fila; entram na contagem final de puladas.
async function pushItemsBatch(
  items: { pricing_account_id: string; pricing_product_id: string }[],
  keyHint: string,
  bloqueadas = 0,
) {
  if (!items.length) {
    if (bloqueadas > 0) {
      toast.warning(
        'Nada para enviar',
        `${bloqueadas} célula(s) de catálogo bloqueada(s) — passe o mouse na célula para ver o motivo`,
      )
    } else {
      gridErr.value = 'no_eligible_cells'
    }
    return
  }
  pushing.value = true
  lastPushResults.value = []
  pushStates.value = new Map()
  bulkPushProgress.value = ''
  const baseKey = `${keyHint}:${Date.now()}`

  const productIds = [...new Set(items.map((it) => it.pricing_product_id))]
  const results: PushResult[] = []
  let sent = 0
  let errors = 0
  let noLinks = 0
  let skipped = 0
  let recusadas = 0
  const errorDetails: string[] = []
  // Motivo de cada célula em que NENHUM anúncio recebeu (all_skipped).
  const puladosDetalhe: string[] = []

  function setCell(ck: string, st: PushCellState) {
    pushStates.value = new Map(pushStates.value).set(ck, st)
  }

  try {
    for (let pIdx = 0; pIdx < productIds.length; pIdx++) {
      const prodId = productIds[pIdx]
      bulkPushProgress.value = `${pIdx + 1}/${productIds.length}`
      const prodItems = items.filter((it) => it.pricing_product_id === prodId)

      for (const item of prodItems) {
        const ck = pushCellKey(item.pricing_product_id, item.pricing_account_id)
        setCell(ck, 'pushing')

        try {
          const r = await api<{ results: PushResult[] }>('/api/pricing/push', {
            method: 'POST',
            headers: { 'Idempotency-Key': `${baseKey}:${ck}` },
            body: { items: [item] },
          })
          const result = r.results[0]
          if (!result) {
            setCell(ck, 'error')
            errors++
            continue
          }
          results.push(result)
          lastPushResults.value = results.slice()

          if (result.ok) {
            setCell(ck, 'success')
            sent++
          } else if (result.code === 'no_link' || result.code === 'account_not_linked') {
            setCell(ck, 'no_link')
            noLinks++
          } else if (result.code === 'all_skipped') {
            // Nenhum anúncio recebeu (o ML vivo disse pausado, sincronizado,
            // outro canal/tipo, encerrado…): cinza, não ✓ — o preço não foi.
            setCell(ck, 'no_link')
            skipped++
            puladosDetalhe.push(result.detail || 'anúncio pulado')
          } else if (ehCodigoBloqueio(result.code)) {
            // servidor recusou: célula de catálogo bloqueada / anúncio de outro canal
            setCell(ck, 'no_link')
            recusadas++
          } else {
            setCell(ck, 'error')
            errors++
            errorDetails.push(`${result.code}: ${result.detail || ''}`)
          }
        } catch (e: any) {
          setCell(ck, 'error')
          errors++
          errorDetails.push(e?.message || 'request_failed')
        }
      }
    }

    const totalBloq = bloqueadas + recusadas
    const txtBloq = totalBloq > 0 ? `${totalBloq} bloqueada(s) de catálogo pulada(s)` : ''
    const txtPulados = skipped > 0 ? `${skipped} célula(s) não enviada(s) — anúncio pulado:` : ''
    if (errors > 0) {
      toast.error(
        `Envio: ${sent} ok, ${errors} erro(s)${noLinks > 0 ? `, ${noLinks} sem vínculo` : ''}${totalBloq > 0 ? `, ${totalBloq} bloqueada(s)` : ''}${skipped > 0 ? `, ${skipped} pulada(s)` : ''}`,
        [...errorDetails.slice(0, 5), ...puladosDetalhe.slice(0, 5)],
      )
    } else if (sent === 0 && (noLinks > 0 || totalBloq > 0 || skipped > 0)) {
      toast.warning(
        'Nenhum preço enviado',
        [
          noLinks > 0 ? `${noLinks} célula(s) sem vínculo` : '',
          txtBloq,
          txtPulados,
          ...puladosDetalhe.slice(0, 5),
        ].filter(Boolean),
      )
    } else if (skipped > 0) {
      toast.warning(
        `Envio: ${sent} preço(s) enviado(s), ${skipped} não enviado(s)`,
        [txtBloq, txtPulados, ...puladosDetalhe.slice(0, 5)].filter(Boolean),
      )
    } else {
      toast.success(
        'Push concluído!',
        [`${sent} preço(s) enviado(s) com sucesso`, txtBloq].filter(Boolean),
      )
    }

    await loadGrid()
  } catch (e: any) {
    gridErr.value = e?.data?.detail?.code ?? 'push_failed'
    toast.error('Erro no push', gridErr.value || undefined)
  } finally {
    pushing.value = false
    bulkPushProgress.value = ''
    // Let success indicators fade after 5s; keep error/no_link so the user
    // can scan the grid for cells that still need attention.
    setTimeout(() => {
      pushStates.value = new Map(
        [...pushStates.value.entries()].filter(([, v]) => v !== 'success'),
      )
    }, 5000)
  }
}

// "Atualizar anúncio" do Atualizar ▾ (M-14, 18/11/2026; antes "Enviar todas
// as contas" e "Enviar" de uma conta): manda o preço de cada linha da busca
// (na ordem da tela) às colunas escolhidas. Os filtros do Layout (M-195/M-196)
// NÃO valem aqui: os pedidos mandam não mexer no envio em lote, então ele
// continua mandando todas as linhas da busca, mesmo as que o filtro esconde.
// Pergunta antes, como o Enviar de sempre. false = a pessoa desistiu (aí o
// resto do Atualizar não roda).
async function enviarPrecoDasContas(contaIds: string[]): Promise<boolean> {
  if (!grid.value) return false
  const escolhidas = new Set(contaIds)
  const items: { pricing_account_id: string; pricing_product_id: string }[] = []
  // gridAccounts.value carries the visual left-to-right order; iterating
  // products × gridAccounts means the queue walks the table the same way
  // the user reads it, so the per-cell spinners march in a predictable path.
  for (const p of produtosDaBuscaOrdenados.value) {
    for (const a of gridAccounts.value) {
      if (!escolhidas.has(a.id)) continue
      const c = cellOf(p.id, a.id)
      if (c && c.price != null && c.source !== 'locked' && c.source !== 'disabled') {
        items.push({ pricing_account_id: a.id, pricing_product_id: p.id })
      }
    }
  }
  const fila = separarBloqueadas(items)
  const aviso = fila.bloqueadas > 0 ? ` (${fila.bloqueadas} bloqueada(s) de catálogo serão puladas)` : ''
  const contas = escolhidas.size === 1 ? '1 conta' : `${escolhidas.size} contas`
  if (!confirm(`Enviar o preço de ${fila.items.length} célula(s) para ${contas}?${aviso}`)) return false
  await pushItemsBatch(fila.items, 'atualizar', fila.bloqueadas)
  return true
}

// =========================================================== grid: conta de catálogo

// Conta de kit de onde a coluna de catálogo tira comissão, margens, fretes e
// anotações. Procura no /grid (inclui contas fora do filtro de marketplace) e
// depois na lista da aba Contas.
const contasPorId = computed(() => {
  const m = new Map<string, Account>()
  for (const a of accounts.value) m.set(a.id, a)
  for (const a of grid.value?.accounts ?? []) m.set(a.id, a)
  return m
})

function contaBase(acc: Account): Account | null {
  if (!ehCatalogo(acc) || !acc.conta_base_id) return null
  return contasPorId.value.get(acc.conta_base_id) ?? null
}

// Conta cujos números valem para a coluna: a base, na coluna de catálogo.
function contaParametros(acc: Account): Account {
  return contaBase(acc) ?? acc
}

// Margem própria do catálogo (07/10/2026): na coluna de catálogo, a margem do
// tipo é a dela quando preenchida (aba Contas, botão “% margens” do Catálogo ML); senão a da
// conta de kit. Comissão e frete são sempre os da conta de kit.
function margemPropria(acc: Account, t: number): number | null {
  if (!ehCatalogo(acc)) return null
  const v = acc.margens_catalogo?.[String(t)]
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

// "Acessórios 40.0% · Regular 25.0%" — os tipos com margem própria.
function resumoMargemPropria(acc: Account): string {
  const nomes = TYPE_HEADERS.value[acc.department as DeptKey] ?? []
  const partes: string[] = []
  for (let t = 1; t <= MAX_CATEGORIAS_VENDA; t++) {
    const m = margemPropria(acc, t)
    if (m != null) partes.push(`${nomes[t - 1] ?? `tipo ${t}`} ${fmtMargin(m)}`)
  }
  return partes.join(' · ')
}

// Cabeçalho da coluna de catálogo = nome da conta de kit (+ selo "catálogo").
function nomeColuna(acc: Account): string {
  return ehCatalogo(acc) ? contaParametros(acc).name : acc.name
}

function tipoDe(acc: Account): string {
  return acc.listing_type || contaParametros(acc).listing_type || ''
}

// "clássico" / "premium" (ou vazio) — para cabeçalhos que não têm a linha do tipo.
function rotuloTipo(acc: Account): string {
  const t = tipoDe(acc).toLowerCase()
  if (t.includes('classico') || t.includes('clássico')) return 'clássico'
  if (t.includes('premium')) return 'premium'
  return ''
}

// "aguiar clássico" — onde só o nome deixaria o clássico igual ao premium.
function nomeComTipo(acc: Account): string {
  return [nomeColuna(acc), rotuloTipo(acc)].filter(Boolean).join(' ')
}

// Custo base da coluna: Kit N na conta de kit; na coluna de catálogo, o custo
// da linha (kit 1 — M-704, 09/12/2026: o mesmo do ML kit 1 e do Estoque ›
// Produtos, nunca mais o preco_catalogo separado). Sem custo = sem preço.
function custoDaConta(prod: PricingProduct, acc: Account): number | null {
  if (ehCatalogo(acc)) {
    const n = Number(prod.cost_kit1 ?? 0)
    return Number.isFinite(n) && n > 0 ? n : null
  }
  return getKitCost(prod, acc.kit_number)
}

// Frase de reserva caso o /grid não mande o `texto` do bloqueio.
const MOTIVOS_BLOQUEIO: Record<string, string> = {
  sem_anuncio: 'Sem anúncio de catálogo vinculado nesta conta',
  mesmo_anuncio: 'Outra linha da tabela manda preço para o mesmo anúncio de catálogo: marque NA nesta coluna na linha errada',
  sincronizado: 'Anúncio de catálogo preso ao anúncio comum: o preço dele vem da coluna de kit',
  pausado: 'Anúncio de catálogo pausado',
  em_revisao: 'Anúncio de catálogo em revisão no Mercado Livre',
  encerrado: 'Anúncio de catálogo encerrado',
  sem_tipo: 'Conta sem tipo (clássico/premium)',
  sem_preco_catalogo: 'Produto sem preço de catálogo (coluna Catálogo em Vendas)',
  so_catalogo: 'Este produto só tem anúncio de catálogo nesta conta — o preço vai pela coluna Catálogo',
}

// MOTIVO_ANUNCIO (motivo curto por anúncio): lib/cartaoVermelho.ts.

function catalogoBloqueado(prodId: string, accId: string): CatalogoCelula | null {
  const cat = cellOf(prodId, accId)?.catalogo
  return cat && cat.bloqueio ? cat : null
}

function textoBloqueio(cat: CatalogoCelula): string {
  return cat.texto || MOTIVOS_BLOQUEIO[cat.bloqueio ?? ''] || 'Envio bloqueado'
}

// Hover da célula de catálogo (e da de Kit 'só catálogo'): motivo do
// bloqueio + anúncios que ela atinge. Célula de Kit comum não tem `catalogo`.
function tituloCelulaCatalogo(prodId: string, acc: Account): string | undefined {
  const cat = cellOf(prodId, acc.id)?.catalogo
  if (!cat) return undefined
  const linhas: string[] = []
  if (cat.bloqueio) linhas.push(`Envio bloqueado: ${textoBloqueio(cat)}`)
  else if (cat.texto) linhas.push(cat.texto)
  for (const an of cat.anuncios ?? []) {
    const extras = [an.status, an.listing_type].filter(Boolean).join(', ')
    const preso = an.sincronizado_com?.length ? ` · preso a ${an.sincronizado_com.join(', ')}` : ''
    const fora = an.bloqueio ? ` — não envia (${MOTIVO_ANUNCIO[an.bloqueio] ?? an.bloqueio})` : ''
    linhas.push(`Catálogo ${an.external_id}${extras ? ` (${extras})` : ''}${preso}${fora}`)
  }
  return linhas.length ? linhas.join('\n') : undefined
}

// Respostas do /push que querem dizer "célula bloqueada / anúncio de outro
// canal", e não falha: contam como puladas, não como erro.
const CODIGOS_BLOQUEIO = new Set([
  'sem_anuncio', 'mesmo_anuncio', 'sincronizado', 'pausado', 'em_revisao', 'encerrado',
  'sem_tipo', 'sem_preco_catalogo', 'canal_errado', 'tipo_errado', 'bloqueado', 'so_catalogo',
])
function ehCodigoBloqueio(code: string): boolean {
  return CODIGOS_BLOQUEIO.has(code) || code.startsWith('catalogo_') || code.startsWith('bloqueado_')
}

// Separa as células que podem ir das bloqueadas (catálogo), mantendo a ordem.
function separarBloqueadas(
  items: { pricing_account_id: string; pricing_product_id: string }[],
): { items: { pricing_account_id: string; pricing_product_id: string }[]; bloqueadas: number } {
  const livres = items.filter((it) => !catalogoBloqueado(it.pricing_product_id, it.pricing_account_id))
  return { items: livres, bloqueadas: items.length - livres.length }
}

// =========================================================== grid extras (features)

// Feature 1: account groups by platform + kit.
// M-768 (11/12/2026): a ordem das plataformas (colunas na tela e no Excel, filtro Plataforma ▾ e a
// fábrica do Layout ▾) é a do cadastro de Plataforma (ordemNaVendas); antes era fixa
// (amazon → magalu → mercadolivre → shopee → shein → temu → aliexpress → tiktok → carrefour → netshoes).
// Código fora do cadastro vai para o fim, em A–Z pelo nome.

// Same SSH order is reused by the body iteration so each data column lines
// up with its grouped header — see `gridAccounts` below.
//
// Filtros Plataforma ▾ e Contas ▾ (M-8): drop the unchecked accounts.
// The downstream consumers (accountGroups,
// pushItemsBatch's "send all visible" iteration, the cellOf lookups
// in keyboard nav) all read from this computed so they inherit the
// filter automatically.
// Desde 07/10/2026 o clássico e o premium do ML têm o MESMO nome ("aguiar") e
// o tipo fica só na coluna Tipo ML: com o nome igual, clássico vem primeiro.
function ordemTipo(acc: Account): number {
  const t = (acc.listing_type || '').toLowerCase()
  if (t.includes('classico') || t.includes('clássico')) return 0
  if (t.includes('premium')) return 1
  return 2
}

function compararContasKit(a: Account, b: Account): number {
  if (a.kit_number !== b.kit_number) return (a.kit_number || 0) - (b.kit_number || 0)
  const n = (a.name || '').localeCompare(b.name || '', 'pt-BR', { sensitivity: 'base' })
  return n !== 0 ? n : ordemTipo(a) - ordemTipo(b)
}

// Ordem visual sem filtro (também a do Excel). As colunas de catálogo vêm
// DEPOIS de todos os grupos "ML kit N" da plataforma, num grupo só ("ML
// Catálogo"), na mesma ordem das contas de kit de onde saíram.
const gridAccountsOrdenadas = computed<Account[]>(() => {
  return (grid.value?.accounts ?? []).slice().sort((a, b) => {
    const pa = ordemNaVendas(a.platform)
    const pb = ordemNaVendas(b.platform)
    if (pa !== pb) return pa - pb
    if (a.platform !== b.platform) return comparePlatformLabels(a.platform, b.platform)
    const ca = ehCatalogo(a) ? 1 : 0
    const cb = ehCatalogo(b) ? 1 : 0
    if (ca !== cb) return ca - cb
    if (ca) return compararContasKit(contaParametros(a), contaParametros(b))
    return compararContasKit(a, b)
  })
})

// Filtro "Plataforma ▾" (M-8, 18/11/2026; antes um select): uma caixa por
// coluna de plataforma — o ML vem separado em "ML Kit" e "ML Catálogo".
function chavePlataforma(a: Account): string {
  if (ehCatalogo(a)) return a.platform === 'mercadolivre' ? 'ml_catalogo' : `${a.platform}_catalogo`
  if (a.platform === 'mercadolivre') return 'ml_kit'
  return a.platform
}

// M-768 (11/12/2026): o "ML" de "ML Kit" e "ML Catálogo" é o nome do ml no cadastro; as chaves
// (ml_kit, ml_catalogo) não mudam.
function rotuloPlataforma(a: Account): string {
  if (a.platform === 'mercadolivre') return `${platformLabel('mercadolivre')} ${ehCatalogo(a) ? 'Catálogo' : 'Kit'}`
  return ehCatalogo(a) ? `${platformLabel(a.platform)} Catálogo` : platformLabel(a.platform)
}

// Filtro "Contas ▾" (M-8): por nome de loja ("atlas" marca todas as colunas
// da atlas, em qualquer plataforma). Maiúscula/minúscula não separa.
function chaveConta(a: Account): string {
  return (nomeColuna(a) || '').trim().toLocaleLowerCase('pt-BR')
}

// Filtro "Equipes ▾" (M-26, 23/11/2026): a equipe da coluna. O /grid não traz
// as equipes (é lido a toda hora, 03/11/2026): vêm da lista da aba Contas
// (/accounts, lida ao abrir a página), pela id. A coluna de catálogo já vem
// lá com as equipes da conta de kit.
const equipesPorConta = computed(() => {
  const m = new Map<string, EquipeDaConta[]>()
  for (const a of accounts.value) m.set(a.id, a.equipes ?? [])
  return m
})

// Os números das equipes da coluna ('101'...); vazio = conta sem equipe.
function chavesEquipeDaColuna(a: Account): string[] {
  const eq = a.equipes?.length ? a.equipes : (equipesPorConta.value.get(a.id) ?? [])
  return eq.map((e) => String(e.numero))
}

// As equipes de Cadastros › Venda › Equipe (M-930, 15/12/2026): o id é o código da
// equipe (101…), o mesmo de a.equipes[].numero. null = não leu (ainda, ou falhou).
const equipesDoCadastro = ref<{ id: number; numero: number; nome: string }[] | null>(null)
async function carregarEquipesDoCadastro() {
  try {
    equipesDoCadastro.value = await api<{ id: number; numero: number; nome: string }[]>('/api/equipes')
  } catch {
    equipesDoCadastro.value = null
  }
}

// Opções do Equipes ▾, pelo Nome em A–Z (o número pelo valor: Equipe 2 antes de Equipe 10):
// o administrador vê todas as do cadastro, mesmo sem conta da equipe no departamento.
// Não é permissão: quem é de equipe só recebe as contas dela, então a lista
// mostra só as equipes que aparecem nas contas que a pessoa vê (e o administrador também,
// enquanto o cadastro não veio). Sem nenhuma nas contas: as do cadastro.
const gridEquipeOptions = computed<{ value: string; label: string }[]>(() => {
  const doCadastro = (equipesDoCadastro.value ?? []).map((e) => ({ value: String(e.id), label: e.nome }))
  const dasContas = new Map<string, string>()
  for (const a of accounts.value) for (const e of a.equipes ?? []) dasContas.set(String(e.numero), e.nome)
  const opcoes = (isAdmin.value && equipesDoCadastro.value) || !dasContas.size
    ? doCadastro
    : [...dasContas].map(([value, label]) => ({ value, label }))
  return opcoes.sort((a, b) => a.label.localeCompare(b.label, 'pt-BR', { numeric: true, sensitivity: 'base' }))
})

// "Equipes (1)": com filtro parcial, o botão mostra quantas estão marcadas.
const rotuloFiltroEquipes = computed(() => {
  const total = gridEquipeOptions.value.length
  const marcadas = gridEquipeOptions.value.filter((o) => !equipesDesmarcadas.value.has(o.value)).length
  return marcadas < total ? `Equipes (${marcadas})` : 'Equipes'
})

function marcarEquipes(marcar: boolean) {
  equipesDesmarcadas.value = marcar ? new Set() : new Set(gridEquipeOptions.value.map((o) => o.value))
}

// A coluna só aparece com a plataforma, a conta E a equipe marcadas. Equipes
// com tudo marcado não filtra (aparece até conta sem equipe); com alguma
// desmarcada, a coluna precisa ser de uma equipe marcada (conta de duas
// equipes aparece se qualquer uma estiver marcada; sem equipe some).
// M-290 (02/12/2026): e o Kit (Layout › Kit › Filtrar, ADM, Celular): com ele
// ligado, só as contas cujo kit é o N de um "Kit N" marcado (contaNoFiltroKit);
// todas marcadas = sem filtro. Grupos do cabeçalho, Pendências, as setas e o
// Atualizar ▾ (que já seguem gridAccounts) acompanham; o Excel não (leva
// todas as contas, gridAccountsOrdenadas).
const gridAccounts = computed<Account[]>(() => {
  const plats = plataformasDesmarcadas.value
  const contas = contasDesmarcadas.value
  const equipes = equipesDesmarcadas.value
  const kits = kitsMarcadosFiltro.value
  if (!plats.size && !contas.size && !equipes.size && !kits) return gridAccountsOrdenadas.value
  const equipesMarcadas = new Set(
    gridEquipeOptions.value.filter((o) => !equipes.has(o.value)).map((o) => o.value),
  )
  return gridAccountsOrdenadas.value.filter(
    (a) => !plats.has(chavePlataforma(a)) && !contas.has(chaveConta(a))
      && (!equipes.size || chavesEquipeDaColuna(a).some((k) => equipesMarcadas.has(k)))
      && (!kits || contaNoFiltroKit(a, kits)),
  )
})

// Opções do Plataforma ▾: só as colunas que existem no departamento, na
// ordem da tabela (Amazon, Magalu, ML Kit, ML Catálogo, Shopee...). Com ML e
// sem nenhum catálogo ligado, "ML Catálogo" aparece apagado, com o caminho.
const gridPlatformOptions = computed<{ value: string; label: string; disabled?: boolean }[]>(() => {
  const out: { value: string; label: string; disabled?: boolean }[] = []
  const vistas = new Set<string>()
  const contas = gridAccountsOrdenadas.value
  const temCatalogoMl = contas.some((a) => chavePlataforma(a) === 'ml_catalogo')
  for (const a of contas) {
    const chave = chavePlataforma(a)
    if (vistas.has(chave)) continue
    vistas.add(chave)
    out.push({ value: chave, label: rotuloPlataforma(a) })
    if (chave === 'ml_kit' && !temCatalogoMl) {
      out.push({ value: 'ml_catalogo', label: `${platformLabel('mercadolivre')} Catálogo (ligue na aba Contas)`, disabled: true })
    }
  }
  return out
})

// Opções do Contas ▾: nomes de loja sem repetir, em ordem alfabética.
const gridContaOptions = computed<{ value: string; label: string }[]>(() => {
  const porChave = new Map<string, string>()
  for (const a of gridAccountsOrdenadas.value) {
    const chave = chaveConta(a)
    if (!porChave.has(chave)) porChave.set(chave, (nomeColuna(a) || '').trim())
  }
  return Array.from(porChave, ([value, label]) => ({ value, label })).sort((x, y) =>
    x.label.localeCompare(y.label, 'pt-BR', { sensitivity: 'base' }),
  )
})

// Lista do Contas ▾ depois da busca do próprio menu.
const gridContaOptionsBuscadas = computed(() => {
  const q = buscaContas.value.trim().toLocaleLowerCase('pt-BR')
  return q ? gridContaOptions.value.filter((o) => o.value.includes(q)) : gridContaOptions.value
})

// "Contas (2)": com filtro parcial, o botão mostra quantas estão marcadas.
const rotuloContas = computed(() => {
  const total = gridContaOptions.value.length
  const marcadas = gridContaOptions.value.filter((o) => !contasDesmarcadas.value.has(o.value)).length
  return marcadas < total ? `Contas (${marcadas})` : 'Contas'
})

// Uma caixa marcada/desmarcada (no template a ref chega desembrulhada, por
// isso o filtro vai pelo nome).
function alternarFiltro(qual: 'plataforma' | 'conta' | 'equipe', chave: string, marcar: boolean) {
  const alvo = qual === 'plataforma' ? plataformasDesmarcadas : qual === 'equipe' ? equipesDesmarcadas : contasDesmarcadas
  const s = new Set(alvo.value)
  if (marcar) s.delete(chave)
  else s.add(chave)
  alvo.value = s
}

// "Marcar todas" / "Limpar" do Contas ▾ valem para a lista que está à vista
// (com busca, só as encontradas).
function marcarContas(marcar: boolean) {
  const s = new Set(contasDesmarcadas.value)
  for (const o of gridContaOptionsBuscadas.value) {
    if (marcar) s.delete(o.value)
    else s.add(o.value)
  }
  contasDesmarcadas.value = s
}

function marcarPlataformas(marcar: boolean) {
  plataformasDesmarcadas.value = marcar
    ? new Set()
    : new Set(gridPlatformOptions.value.filter((o) => !o.disabled).map((o) => o.value))
}

// O grupo da coluna de conta: a chave e o nome da 1ª linha do cabeçalho ("Shopee kit 1",
// "ML Catálogo"). Quem não é ADM não recebe o kit (M-10): um grupo por plataforma, com o nome do
// filtro Plataforma ▾ ("ML Kit", "Shopee"...). M-528 (06/12/2026): separado do accountGroups para
// o Layout ▾ (uma linha por grupo).
function grupoDaConta(acc: Account): { chave: string; rotulo: string; catalogo: boolean } {
  const catalogo = ehCatalogo(acc)
  const semKit = acc.kit_number == null
  const chave = catalogo
    ? `${acc.platform}-catalogo`
    : semKit ? chavePlataforma(acc) : `${acc.platform}-kit${acc.kit_number}`
  const rotulo = catalogo
    ? `${platformLabel(acc.platform)} Catálogo`
    : semKit ? rotuloPlataforma(acc) : `${platformLabel(acc.platform)} kit ${acc.kit_number}`
  return { chave, rotulo, catalogo }
}
type GrupoDeContas = { chave: string; label: string; platform: string; catalogo: boolean; accounts: Account[] }
// As contas seguidas do mesmo grupo viram um grupo (na ordem em que vêm).
function agruparContas(accs: Account[]): GrupoDeContas[] {
  const groups: GrupoDeContas[] = []
  for (const acc of accs) {
    const { chave, rotulo, catalogo } = grupoDaConta(acc)
    const ultimo = groups[groups.length - 1]
    if (ultimo && ultimo.chave === chave) ultimo.accounts.push(acc)
    else groups.push({ chave, label: rotulo, platform: acc.platform, catalogo, accounts: [acc] })
  }
  return groups
}
// Os grupos das contas dos filtros da barra (Plataforma, Contas, Equipes e o Kit das contas): os
// do Atualizar ▾ "Por conta" e da pergunta do envio. Os da tela (com o Layout) são gruposNaTela.
const accountGroups = computed<GrupoDeContas[]>(() => agruparContas(gridAccounts.value))

// ---------- Grupos de contas no Layout ▾ (M-528, 06/12/2026)
// Uma linha por grupo do departamento (todas as contas, sem os filtros da barra), com a caixinha
// (esconde as colunas do grupo na tela e no Excel), a alça (a ordem dos grupos) e "Filtrar" (as
// linhas pelos preços das colunas do grupo). A ordem de fábrica tem TODOS os grupos que podem
// existir — a peça comum lê a ordem guardada uma vez, ao montar, antes de as contas chegarem —,
// na ordem natural da grade: por plataforma, os kits 1–8, a plataforma inteira (quem não é ADM) e o
// catálogo. Grupo de fora dela fica no fim, sem alça.
// M-768 (11/12/2026): a fábrica vem do cadastro de Plataforma (computed): plataforma nova ganha alça e
// entra logo depois da que vem antes dela no cadastro (lib/ordemColunas.ts, lerOrdem). As 10 de hoje
// (a reserva da M-756, sem o Site) estão sempre nela, mesmo antes de o cadastro chegar, para a ordem
// guardada (precos.gruposOrdem) nunca ser cortada; "Ordem original" volta à ordem do cadastro.
const PLATAFORMAS_DA_FABRICA = computed<string[]>(() => {
  const lista = plataformasDaVendas().map((p) => p.value)
  for (const p of PLATAFORMAS_RESERVA) {
    const v = codigoNaVendas(p.codigo)
    if (v && !FORA_DA_VENDAS.has(v) && !lista.includes(v)) lista.push(v)
  }
  return lista
})
const GRUPOS_FABRICA = computed<{ chave: string }[]>(() => PLATAFORMAS_DA_FABRICA.value
  .flatMap((p) => [
    ...[1, 2, 3, 4, 5, 6, 7, 8].map((k) => ({ chave: `${p}-kit${k}` })),
    { chave: p === 'mercadolivre' ? 'ml_kit' : p },
    { chave: `${p}-catalogo` },
  ]))
const CHAVE_GRUPOS_ORDEM = 'precos.gruposOrdem'
const {
  lista: gruposOrdenados,
  original: ordemOriginalGrupos,
  pegar: pegarGrupo,
  classe: classeDoGrupo,
  estilo: estiloDoGrupo,
  cabecalho: cabecalhoDoGrupo,
} = useOrdemColunas(GRUPOS_FABRICA, { chave: CHAVE_GRUPOS_ORDEM })
const posicaoDoGrupo = computed(() => new Map(gruposOrdenados.value.map((g, i) => [g.chave, i])))
const POSICAO_FORA = 1e9
const gruposDoLayout = computed<{ chave: string; rotulo: string }[]>(() => {
  const vistos = new Map<string, string>()
  for (const a of gridAccountsOrdenadas.value) {
    const g = grupoDaConta(a)
    if (!vistos.has(g.chave)) vistos.set(g.chave, g.rotulo)
  }
  const pos = posicaoDoGrupo.value
  return [...vistos].map(([chave, rotulo]) => ({ chave, rotulo }))
    .sort((a, b) => (pos.get(a.chave) ?? POSICAO_FORA) - (pos.get(b.chave) ?? POSICAO_FORA))
})
// As contas sem os grupos escondidos no Layout, na ordem dos grupos (dentro do grupo, a de sempre).
function contasNaOrdemDoLayout(accs: Account[]): Account[] {
  const ocultas = colunasOcultas.value
  const pos = posicaoDoGrupo.value
  return accs
    .map((a, i) => ({ a, i, chave: grupoDaConta(a).chave }))
    .filter((x) => !ocultas.has(`grupo:${x.chave}`))
    .sort((x, y) => ((pos.get(x.chave) ?? POSICAO_FORA) - (pos.get(y.chave) ?? POSICAO_FORA)) || x.i - y.i)
    .map((x) => x.a)
}
// As colunas de conta da tela: as dos filtros da barra (gridAccounts) com o Layout. O cabeçalho,
// as células e as setas andam por elas; o Atualizar ▾ e as Pendências continuam com gridAccounts.
const contasNaTela = computed<Account[]>(() => contasNaOrdemDoLayout(gridAccounts.value))
const gruposNaTela = computed<GrupoDeContas[]>(() => agruparContas(contasNaTela.value))
// As contas de cada grupo (as dos filtros da barra): o "Filtrar" do grupo olha os preços delas.
const contasPorGrupo = computed(() => {
  const m = new Map<string, Account[]>()
  for (const a of gridAccounts.value) {
    const chave = grupoDaConta(a).chave
    const lista = m.get(chave)
    if (lista) lista.push(a)
    else m.set(chave, [a])
  }
  return m
})

const firstAccountIdInGroup = computed<Set<string>>(() => {
  const s = new Set<string>()
  for (const g of accountGroups.value) {
    if (g.accounts[0]) s.add(g.accounts[0].id)
  }
  return s
})

// Feature 7: grid search
const produtosDaBusca = computed(() => {
  const prods = grid.value?.products ?? []
  const q = gridSearch.value.trim().toLowerCase()
  return q ? prods.filter((p) => p.sku.toLowerCase().includes(q) || p.name.toLowerCase().includes(q)) : prods
})

// ---------- Coluna Condição (M-195, 30/11/2026)
// O texto da célula: as condições da linha, A–Z, separadas por ", "
// ("Novo", "Avulso, Novo"); sem nenhuma, "—". A dica: a de cada código da
// linha ("dg019: Novo; dg020: Avulso"; código sem condição: "—").
function textoCondicao(prod: GridProduct): string {
  const nomes = prod.condicao_nomes ?? []
  return nomes.length ? nomes.join(', ') : '—'
}
function tituloCondicao(prod: GridProduct): string {
  const codigos = prod.condicao_codigos ?? []
  if (!codigos.length) return '—'
  return codigos.map((c) => `${c.codigo}: ${c.nomes.length ? c.nomes.join(', ') : '—'}`).join('; ')
}

// ---------- Coluna Cor (M-547, 06/12/2026)
// O texto da célula: as cores de todos os códigos da linha, A–Z, separadas por ", " ("Cinza,
// Dourado, Preto"); sem nenhuma, "—". A dica: a de cada código, na ordem da coluna Código
// ("dg002: Preto; dg003: Dourado"; código sem cor: "—").
function textoCor(prod: GridProduct): string {
  const cores = prod.cores ?? []
  return cores.length ? cores.join(', ') : '—'
}
function codigosDaCor(prod: GridProduct): string[] {
  const mapa = prod.cores_por_codigo ?? {}
  const chaves = Object.keys(mapa)
  // A ordem de `codigos` (A–Z, o número na ordem); a do objeto só se o /grid não mandar a lista.
  const ordem = (prod.codigos ?? []).filter((c) => c in mapa)
  return [...ordem, ...chaves.filter((c) => !ordem.includes(c))]
}
function tituloCor(prod: GridProduct): string {
  const mapa = prod.cores_por_codigo ?? {}
  const codigos = codigosDaCor(prod)
  if (!codigos.length) return '—'
  return codigos.map((c) => `${c}: ${mapa[c] || '—'}`).join('; ')
}

// ---------- Produto modelo, Categoria de venda e Condição de venda (M-289, 02/12/2026)
// Valor só do /grid (M-288), como a Condição: vários com ", "; vazio (ou o
// /grid sem o campo) "—". A dica é por código, como a da Condição ("dg019:
// M1 Listrada; dg020: —"); na Categoria, o nome inteiro.
function textoModelo(prod: GridProduct): string {
  const nomes = prod.modelo_nomes ?? []
  return nomes.length ? nomes.join(', ') : '—'
}
function tituloModelo(prod: GridProduct): string {
  const codigos = prod.modelo_codigos ?? []
  if (!codigos.length) return '—'
  return codigos.map((c) => `${c.codigo}: ${c.nomes?.length ? c.nomes.join(', ') : '—'}`).join('; ')
}
function textoCategoriaVenda(prod: GridProduct): string {
  return prod.categoria_venda || '—'
}
function textoCondicaoVenda(prod: GridProduct): string {
  const resumos = prod.condicao_venda_resumos ?? []
  return resumos.length ? resumos.join(', ') : '—'
}
// O /grid só manda os códigos com Condição de venda que vale; os outros
// códigos da linha (os de modelo_codigos e condicao_codigos, na mesma ordem)
// entram com "—".
function tituloCondicaoVenda(prod: GridProduct): string {
  const resumos = new Map((prod.condicao_venda_codigos ?? []).map((c) => [c.codigo, c.resumo]))
  const codigos = [...new Set([
    ...(prod.condicao_codigos ?? []).map((c) => c.codigo),
    ...(prod.modelo_codigos ?? []).map((c) => c.codigo),
    ...resumos.keys(),
  ])]
  if (!codigos.length) return '—'
  return codigos.map((c) => `${c}: ${resumos.get(c) || '—'}`).join('; ')
}

// ---------- Código e as colunas do cadastro (M-528, 06/12/2026)
// Valor só do /grid (servidor da M-528). Código: os códigos do sku da linha (o /grid manda em
// A–Z, com o número na ordem: dg052 antes de dg115). Numa linha só, na largura fixa da coluna: os
// códigos inteiros que couberem (até 2) e " +N" ("dg052, dg053 +2"); um código sozinho maior que a
// coluna termina em "…" (o CSS corta só os códigos: o " +N" fica sempre à vista). A dica: todos.
const LARGURA_TEXTO_CODIGO = 144 // a coluna (152px) menos 4px de cada lado
let medidorDeTexto: CanvasRenderingContext2D | null | undefined
const larguraMedida = new Map<string, number>()
// A largura do texto na letra da célula (12px). Sem como medir (servidor, teste): 7px por letra.
function larguraDoTexto(texto: string): number {
  const ja = larguraMedida.get(texto)
  if (ja != null) return ja
  if (medidorDeTexto === undefined) {
    medidorDeTexto = null
    try {
      const ctx = typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d')
      if (ctx) {
        ctx.font = `12px ${getComputedStyle(document.body).fontFamily || 'sans-serif'}`
        medidorDeTexto = ctx
      }
    } catch { /* sem canvas: a conta por letra */ }
  }
  const largura = medidorDeTexto ? medidorDeTexto.measureText(texto).width : texto.length * 7
  larguraMedida.set(texto, largura)
  return largura
}
function codigosDaLinha(prod: GridProduct): string[] {
  return (prod.codigos ?? []).filter((c) => c && c.trim())
}
// Os códigos à vista e o " +N" (vazio quando todos aparecem); sem código, "—".
function partesDoCodigo(codigos: string[], cabe: (texto: string) => boolean): { codigos: string; mais: string } {
  if (!codigos.length) return { codigos: '—', mais: '' }
  if (codigos.length >= 2) {
    const resto = codigos.length - 2
    const mais = resto ? ` +${resto}` : ''
    const dois = `${codigos[0]}, ${codigos[1]}`
    if (cabe(dois + mais)) return { codigos: dois, mais }
  }
  return { codigos: codigos[0]!, mais: codigos.length > 1 ? ` +${codigos.length - 1}` : '' }
}
function celulaCodigo(prod: GridProduct): { codigos: string; mais: string } {
  return partesDoCodigo(codigosDaLinha(prod), (t) => larguraDoTexto(t) <= LARGURA_TEXTO_CODIGO)
}
function tituloCodigo(prod: GridProduct): string {
  const codigos = codigosDaLinha(prod)
  return codigos.length ? codigos.join(', ') : '—'
}

// Dimensões (as medidas REAIS do cadastro), Certificado, Modelo do certificado, Garantia meses,
// Centro de custo e Categoria: cada campo do /grid vem como {valor, divergente, diferentes}. Todos
// os códigos da linha com o mesmo valor → o valor em preto; diferem ou algum não tem → o mais comum
// em cinza e a dica diz quem difere ("dg115: sem medida"). Vazio "—"; garantia 0 é "0".
const CAMPO_DO_CADASTRO: Record<ColunaCadastro, keyof GridProduct> = {
  comprimento: 'comprimento_cm',
  largura: 'largura_cm',
  altura: 'altura_cm',
  peso: 'peso_kg',
  certificado: 'certificado',
  modeloCertificado: 'modelo_certificado',
  garantia: 'garantia',
  centroCusto: 'centro_custo',
  categoria: 'categoria',
}
function ehColunaCadastro(chave: string): chave is ColunaCadastro {
  return Object.prototype.hasOwnProperty.call(CAMPO_DO_CADASTRO, chave)
}
// Dimensões e Categoria saem do cadastro do ERP; quando ele não respondeu (cadastro_erp_lido
// false), a dica diz isso em vez de parecer produto sem medida.
const COLUNAS_DO_ERP = new Set<string>(['comprimento', 'largura', 'altura', 'peso', 'categoria'])
// Número no formato brasileiro, como a dica do servidor (colunas_cadastro.numero_br): até 3 casas,
// sem zero sobrando, e no mínimo `casasMin` (peso 2: 0,50 e 2,53; medida 0: 20 e 28,5).
function numeroBr(v: number, casasMin = 0): string {
  const [inteiro, casas = ''] = v.toFixed(3).split('.')
  const c = casas.replace(/0+$/, '').padEnd(casasMin, '0')
  return c ? `${inteiro},${c}` : inteiro!
}
function campoDoCadastro(prod: GridProduct, col: ColunaCadastro): CampoDoCadastro | null {
  return (prod[CAMPO_DO_CADASTRO[col]] as CampoDoCadastro | null | undefined) ?? null
}
function textoDoCadastro(prod: GridProduct, col: ColunaCadastro): string {
  const v = campoDoCadastro(prod, col)?.valor
  if (v == null || v === '') return '—'
  if (typeof v === 'number') return numeroBr(v, col === 'peso' ? 2 : 0)
  return String(v)
}
function cadastroDivergente(prod: GridProduct, col: ColunaCadastro): boolean {
  return !!campoDoCadastro(prod, col)?.divergente
}
// A dica do título das colunas novas.
function dicaDoCabecalhoCadastro(chave: string): string {
  if (chave === 'codigo') return 'Os códigos da linha. Passe o mouse na célula para ver todos.'
  const cinza = 'Em cinza: os códigos da linha têm valores diferentes; passe o mouse na célula para ver quais.'
  if (COLUNAS_DO_ERP.has(chave) && chave !== 'categoria') return `Medida real do cadastro do produto (não a do anúncio). ${cinza}`
  return `Do cadastro do produto. ${cinza}`
}
function tituloDoCadastro(prod: GridProduct, col: ColunaCadastro): string {
  if (grid.value?.cadastro_erp_lido === false && COLUNAS_DO_ERP.has(col)) {
    return 'O cadastro dos produtos não respondeu agora: atualize a planilha.'
  }
  const c = campoDoCadastro(prod, col)
  if (c?.divergente && c.diferentes?.length) return c.diferentes.join('; ')
  return textoDoCadastro(prod, col)
}

// ---------- Filtros de linhas do Layout ▾ (M-195/M-196, 30/11/2026)
// Cada item com "Filtrar" guarda as opções DESMARCADAS (como Plataforma,
// Contas e Equipes): vazio = tudo marcado = sem filtro; todas desmarcadas =
// nenhuma linha. Opções do mesmo item somam (ou); itens diferentes e a busca
// juntam (e). Vale com a coluna escondida. Só na tela: não ficam lembrados
// (recarregar ou trocar de departamento volta tudo marcado). M-289
// (02/12/2026): Produto modelo e Categoria de venda (caixinhas, como a
// Condição) e Condição de venda (só o número "margem a partir de", ADM).
// M-290 (02/12/2026): 'kit' usa a mesma caixa (desmarcadas, "Marcar todas ·
// Limpar", "Filtro ligado", zerar), mas tira CONTAS, não linhas: fica fora de
// passaFiltrosLayout e entra em gridAccounts (kitsMarcadosFiltro).
// M-528 (06/12/2026): + os filtros por VALOR (FiltroPorValor): uma caixinha por valor que aparece
// na coluna — Código (cada código da linha), as do cadastro, cada kit, o custo, cada grupo de
// contas (os preços das colunas dele) e, embaixo das opções de sempre, os números de Estoque, 7d,
// 30d e Reposição ('valores:estoque'...).
type FiltroLinha = 'condicao' | 'cor' | 'modelo' | 'categoriaVenda' | 'condicaoVenda' | 'kit' | 'estoque' | 'v7' | 'v30' | 'reposicao' | 'pendencias'
  | FiltroPorValor
type FiltroNumero = 'estoque' | 'v7' | 'v30' | 'reposicao'
type FiltroPorValor = 'codigo' | ColunaCadastro | ColunaKit | 'custo' | 'catalogo' | `grupo:${string}` | `valores:${FiltroNumero}`
type OpcaoFiltro = { value: string; label: string }
// "Sem condição" (linha sem nenhuma condição) — fica sempre por último.
const SEM_CONDICAO = '__sem_condicao__'
// M-547: "Sem cor" (linha com pelo menos um código sem cor) — também sempre por último.
const SEM_COR = '__sem_cor__'
// M-289: "(em branco)" (linha sem Produto modelo ou sem Categoria de venda) —
// também sempre por último.
const EM_BRANCO = '__em_branco__'
const OPCAO_EM_BRANCO: OpcaoFiltro = { value: EM_BRANCO, label: '(em branco)' }
const filtrosLinhas = ref<Partial<Record<FiltroLinha, Set<string>>>>({})
// O número do "Maior que" de cada item (texto do campo; vazio = 0).
const filtrosMaiorQue = ref<Partial<Record<FiltroNumero, string>>>({})
// O item do Layout com as opções abertas (um por vez); null = nenhum.
const filtroLayoutAberto = ref<FiltroLinha | null>(null)

// M-196: as opções de cada item. Estoque e Reposição: Negativo, Positivo,
// Zerado e, por último, "Maior que" (com o número); 7d e 30d não têm
// negativo ("—" conta como zero). Pendências: Com e Sem.
const OPCAO_MAIOR_QUE = 'maior'
const OPCOES_ESTOQUE: OpcaoFiltro[] = [
  { value: 'negativo', label: 'Negativo' },
  { value: 'positivo', label: 'Positivo' },
  { value: 'zerado', label: 'Zerado' },
  { value: OPCAO_MAIOR_QUE, label: 'Maior que' },
]
const OPCOES_VENDAS: OpcaoFiltro[] = OPCOES_ESTOQUE.filter((o) => o.value !== 'negativo')
const OPCOES_PENDENCIAS: OpcaoFiltro[] = [
  { value: 'com', label: 'Com pendência' },
  { value: 'sem', label: 'Sem pendência' },
]

// Opções da Condição: as do tipo Condição de Cadastros › Produtos (Avulso,
// Novo, Salvado e as criadas na tela) e alguma que só apareça nas linhas, A–Z;
// por último "Sem condição".
const opcoesFiltroCondicao = computed<OpcaoFiltro[]>(() => {
  const nomes = new Set<string>(grid.value?.condicoes_cadastradas ?? [])
  for (const p of grid.value?.products ?? []) for (const n of p.condicao_nomes ?? []) nomes.add(n)
  const az = [...nomes].sort((a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' }))
  return [...az.map((n) => ({ value: n, label: n })), { value: SEM_CONDICAO, label: 'Sem condição' }]
})

// M-547 (06/12/2026): opções da Cor — só as cores que aparecem nas linhas da aba aberta, A–Z sem
// olhar acento nem maiúscula; por último "Sem cor", só se alguma linha tiver um código sem cor.
const opcoesFiltroCor = computed<OpcaoFiltro[]>(() => {
  const linhas = grid.value?.products ?? []
  const nomes = new Set<string>()
  for (const p of linhas) for (const n of p.cores ?? []) if (n && n.trim()) nomes.add(n)
  const az = [...nomes].sort((a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' }))
  const opcoes = az.map((n) => ({ value: n, label: n }))
  return linhas.some((p) => linhaTemCodigoSemCor(p)) ? [...opcoes, { value: SEM_COR, label: 'Sem cor' }] : opcoes
})

// M-289: sem repetir e sem vazio, A–Z sem olhar maiúscula nem acento, com o
// número na ordem ("Kit 2" antes de "Kit 10", "M2" antes de "M10").
function ordenarNomes(nomes: Iterable<string | null | undefined>): string[] {
  const unicos = new Set<string>()
  for (const n of nomes) if (n && n.trim()) unicos.add(n)
  return [...unicos].sort((a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base', numeric: true }))
}
// Opções do Produto modelo: os de Cadastros › Produtos modelo do centro do
// departamento (modelos_cadastrados) e os que só apareçam nas linhas; por
// último, sempre, "(em branco)".
const opcoesFiltroModelo = computed<OpcaoFiltro[]>(() => {
  const linhas = grid.value?.products ?? []
  const nomes = ordenarNomes([...(grid.value?.modelos_cadastrados ?? []), ...linhas.flatMap((p) => p.modelo_nomes ?? [])])
  return [...nomes.map((n) => ({ value: n, label: n })), OPCAO_EM_BRANCO]
})
// Opções da Categoria de venda: as ativas do departamento
// (categorias_venda_cadastradas) e as das linhas (uma inativa ainda usada
// entra); "(em branco)" por último só se alguma linha não tiver categoria.
const opcoesFiltroCategoriaVenda = computed<OpcaoFiltro[]>(() => {
  const linhas = grid.value?.products ?? []
  const nomes = ordenarNomes([...(grid.value?.categorias_venda_cadastradas ?? []), ...linhas.map((p) => p.categoria_venda)])
  const opcoes = nomes.map((n) => ({ value: n, label: n }))
  return linhas.some((p) => !p.categoria_venda?.trim()) ? [...opcoes, OPCAO_EM_BRANCO] : opcoes
})

// "Buscar modelo…" (M-289): aparece com mais de 8 nomes e só ESCONDE nomes da
// lista (ignora maiúscula e acento; "(em branco)" fica à vista); as caixinhas
// e o "Marcar todas · Limpar" valem também para os escondidos. Não fica
// lembrada: zera com os filtros.
const LIMITE_BUSCA_MODELO = 8
const buscaFiltroModelo = ref('')
const temBuscaFiltroModelo = computed(() =>
  opcoesFiltroModelo.value.filter((o) => o.value !== EM_BRANCO).length > LIMITE_BUSCA_MODELO,
)
function semAcento(s: string): string {
  return s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('pt-BR')
}
// As opções à vista na caixa do filtro (as do Produto modelo depois da busca).
// M-528: as listas por valor com mais de 8 valores ganham "Buscar…" em cima, do mesmo jeito.
function opcoesNaCaixa(f: FiltroLinha): OpcaoFiltro[] {
  const opcoes = opcoesDoFiltro(f)
  const busca = f === 'modelo' && temBuscaFiltroModelo.value
    ? buscaFiltroModelo.value
    : temBuscaFiltroValor(f) ? buscaFiltroValor.value : ''
  const q = semAcento(busca.trim())
  return q ? opcoes.filter((o) => o.value === EM_BRANCO || semAcento(o.label).includes(q)) : opcoes
}

// Condição de venda (M-289, só ADM): só "margem a partir de [ ] %" — passa a
// linha com condicao_venda_piso (o maior piso das peças que valem, em %) não
// vazio e maior ou igual ao número. O campo aceita "5", "5,5", "5.5" e "5%";
// vazio ou outro texto = sem filtro. Filtra 250 ms depois da última tecla.
const ESPERA_PISO_CONDICAO_VENDA = 250
// O texto do campo (na hora) e o que vale para o filtro (250 ms depois).
const textoPisoCondicaoVenda = ref('')
const pisoCondicaoVendaAplicado = ref('')
let timerPisoCondicaoVenda: ReturnType<typeof setTimeout> | null = null
function definirPisoCondicaoVenda(texto: string) {
  textoPisoCondicaoVenda.value = texto
  if (timerPisoCondicaoVenda) clearTimeout(timerPisoCondicaoVenda)
  timerPisoCondicaoVenda = setTimeout(() => {
    timerPisoCondicaoVenda = null
    pisoCondicaoVendaAplicado.value = texto
  }, ESPERA_PISO_CONDICAO_VENDA)
}
function numeroPisoCondicaoVenda(texto: string): number | null {
  const t = texto.trim().replace(/\s*%$/, '').trim().replace(',', '.')
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : null
}
// O número que vale (null = sem filtro). Quem não é ADM nunca filtra por ele.
const pisoCondicaoVendaFiltro = computed(() =>
  isAdmin.value ? numeroPisoCondicaoVenda(pisoCondicaoVendaAplicado.value) : null,
)

function opcoesDoFiltro(f: FiltroLinha): OpcaoFiltro[] {
  switch (f) {
    case 'condicao': return opcoesFiltroCondicao.value
    case 'cor': return opcoesFiltroCor.value
    case 'modelo': return opcoesFiltroModelo.value
    case 'categoriaVenda': return opcoesFiltroCategoriaVenda.value
    // Sem caixinhas: só o número (pisoCondicaoVendaFiltro).
    case 'condicaoVenda': return []
    // M-290: os kits de Cadastros › Produtos composição ([] = o filtro não existe).
    case 'kit': return opcoesFiltroKit.value
    case 'estoque':
    case 'reposicao': return OPCOES_ESTOQUE
    case 'v7':
    case 'v30': return OPCOES_VENDAS
    case 'pendencias': return OPCOES_PENDENCIAS
    // M-528: os valores da coluna.
    default: return opcoesPorValor(f)
  }
}

function desmarcadasDoFiltro(f: FiltroLinha): Set<string> {
  return filtrosLinhas.value[f] ?? new Set()
}

function opcaoFiltroMarcada(f: FiltroLinha, valor: string): boolean {
  return !desmarcadasDoFiltro(f).has(valor)
}

function marcarOpcaoFiltro(f: FiltroLinha, valor: string, marcar: boolean) {
  const s = new Set(desmarcadasDoFiltro(f))
  if (marcar) s.delete(valor)
  else s.add(valor)
  filtrosLinhas.value = { ...filtrosLinhas.value, [f]: s }
}

// "Marcar todas · Limpar" de dentro da caixa do filtro.
function marcarTodasDoFiltro(f: FiltroLinha, marcar: boolean) {
  filtrosLinhas.value = {
    ...filtrosLinhas.value,
    [f]: marcar ? new Set() : new Set(opcoesDoFiltro(f).map((o) => o.value)),
  }
}

// Ligado = alguma opção que existe está desmarcada ("Filtro ligado"); na
// Condição de venda (M-289), um número que vale no campo.
function filtroLinhaLigado(f: FiltroLinha): boolean {
  if (f === 'condicaoVenda') return pisoCondicaoVendaFiltro.value != null
  const s = desmarcadasDoFiltro(f)
  return s.size > 0 && opcoesDoFiltro(f).some((o) => s.has(o.value))
}

// M-290 (02/12/2026): + 'kit' (o filtro das contas), para o "Filtro ligado" e o
// botão Layout cheio; ele não entra em passaFiltrosLayout.
const FILTROS_LINHA: FiltroLinha[] = ['condicao', 'cor', 'modelo', 'categoriaVenda', 'condicaoVenda', 'kit', 'estoque', 'v7', 'v30', 'reposicao', 'pendencias']
// Algum filtro de linha ligado: o botão Layout fica cheio na cor do tema (M-237); M-528: os por
// valor também.
const filtroLayoutLigado = computed(() => FILTROS_LINHA.some((f) => filtroLinhaLigado(f)) || filtrosPorValorLigados.value.length > 0)

// ---------- Filtro por kit (M-290, 02/12/2026)
// Layout › Kit › Filtrar: só o administrador (a checagem do "Reposição [N]
// dias" e da "Margem" da barra, isAdmin), só no Celular e só com
// kits_cadastrados (Cadastros › Produtos composição do centro, no /grid,
// M-288) não vazio. Senão (ou /grid sem o campo) o filtro não existe: sem
// opções ele nunca liga, e o Kit fica como antes (só a caixinha). Uma caixinha
// por nome, A–Z com o número na ordem ("Kit 2" antes de "Kit 10"); guarda as
// desmarcadas, como os outros (kit novo entra marcado); não fica lembrado.
const opcoesFiltroKit = computed<OpcaoFiltro[]>(() => {
  if (!isAdmin.value || department.value !== 'celular') return []
  return ordenarNomes(grid.value?.kits_cadastrados ?? []).map((n) => ({ value: n, label: n }))
})
const filtroKitExiste = computed(() => opcoesFiltroKit.value.length > 0)
// O N de "Kit N": o nome inteiro é "Kit", espaço e 1 a 8 (maiúscula e espaço
// nas pontas tanto faz). Outro nome, ou N acima de 8, fica na lista e não casa
// com conta nenhuma (null).
function numeroDoKit(nome: string): number | null {
  const m = /^kit ([1-8])$/i.exec(nome.trim())
  return m ? Number(m[1]) : null
}
// null = sem filtro (o filtro não existe ou está com tudo marcado); senão, os
// N dos "Kit N" marcados (vazio = nenhuma conta e nenhum custo de kit).
const kitsMarcadosFiltro = computed<Set<number> | null>(() => {
  if (!filtroLinhaLigado('kit')) return null
  const off = desmarcadasDoFiltro('kit')
  const marcados = new Set<number>()
  for (const o of opcoesFiltroKit.value) {
    if (off.has(o.value)) continue
    const n = numeroDoKit(o.value)
    if (n != null) marcados.add(n)
  }
  return marcados
})
// O kit da coluna: o kit_number da conta; na de catálogo, o da conta base
// (conta_base_id, por contaParametros; sem base, o dela). Sem kit = null.
function kitDaColuna(acc: Account): number | null {
  const k = contaParametros(acc).kit_number
  if (k == null) return null
  const n = Number(k)
  return Number.isInteger(n) && n > 0 ? n : null
}
// Com o filtro ligado: a conta passa se o kit dela é de um "Kit N" marcado.
// Conta sem kit, ou com kit fora da lista, só aparece com todas marcadas.
function contaNoFiltroKit(acc: Account, kits: Set<number>): boolean {
  const k = kitDaColuna(acc)
  return k != null && kits.has(k)
}

function alternarFiltroLayoutAberto(f: FiltroLinha) {
  filtroLayoutAberto.value = filtroLayoutAberto.value === f ? null : f
  // M-528: a busca da lista por valor é da caixa aberta.
  buscaFiltroValor.value = ''
}

// M-290 (02/12/2026): zera também o filtro por kit (as desmarcadas dele ficam
// em filtrosLinhas): trocar de departamento volta todas as contas.
function zerarFiltrosLinhas() {
  filtrosLinhas.value = {}
  filtrosMaiorQue.value = {}
  filtroLayoutAberto.value = null
  // M-289: a busca do Produto modelo e o número da Condição de venda também (M-528: e a das listas por valor).
  buscaFiltroModelo.value = ''
  buscaFiltroValor.value = ''
  if (timerPisoCondicaoVenda) clearTimeout(timerPisoCondicaoVenda)
  timerPisoCondicaoVenda = null
  textoPisoCondicaoVenda.value = ''
  pisoCondicaoVendaAplicado.value = ''
}

// O campo do "Maior que" (64px): o que foi digitado; vale como número.
function textoMaiorQue(f: FiltroLinha): string {
  return filtrosMaiorQue.value[f as FiltroNumero] ?? ''
}
function definirMaiorQue(f: FiltroLinha, texto: string) {
  filtrosMaiorQue.value = { ...filtrosMaiorQue.value, [f]: texto }
}
// "10" ou "10,5" → número; vazio (ou o que não é número) = 0.
function numeroMaiorQue(f: FiltroNumero): number {
  const t = (filtrosMaiorQue.value[f] ?? '').trim().replace(',', '.')
  const n = t ? Number(t) : 0
  return Number.isFinite(n) ? n : 0
}

// O valor da linha em cada coluna de número (o mesmo da tela). null = sem
// número: mapa que não carregou ou Reposição "—" (conjunto, sem prazo).
// 7d e 30d: "—" na tela é zero (textoVendas), e conta como zero.
function valorDaLinha(f: FiltroNumero, prodId: string): number | null {
  switch (f) {
    case 'estoque': return estoqueEstado.value === 'ok' ? (stockMap.value[prodId] ?? 0) : null
    case 'v7': return vendas7Estado.value === 'ok' ? (salesMap7d.value[prodId] ?? 0) : null
    case 'v30': return vendasEstado.value === 'ok' ? (salesMap30d.value[prodId] ?? 0) : null
    case 'reposicao': return reposicaoDe(prodId)
  }
}

// Passa se alguma opção marcada vale para o número ("Maior que 10" não inclui
// o 10). Sem número (ex.: Reposição "—") não passa com o filtro ligado.
function passaFiltroNumero(f: FiltroNumero, v: number | null): boolean {
  if (!filtroLinhaLigado(f)) return true
  if (v == null) return false
  const off = desmarcadasDoFiltro(f)
  return opcoesDoFiltro(f).some((o) => {
    if (off.has(o.value)) return false
    switch (o.value) {
      case 'negativo': return v < 0
      case 'positivo': return v > 0
      case 'zerado': return v === 0
      default: return v > numeroMaiorQue(f)
    }
  })
}

// Pendências (M-196): a linha tem pelo menos um cartão vermelho, de qualquer
// motivo (inclusive "Conta sem integração"), nas contas da tela (gridAccounts,
// depois de Plataforma, Contas e Equipes). A regra do cartão não muda.
function temPendencia(prodId: string): boolean {
  const mapa = cartoes.value
  if (!mapa.size) return false
  return gridAccounts.value.some((a) => mapa.has(`${prodId}::${a.id}`))
}

// Em que opções da Condição a linha cai: cada condição dela; sem nenhuma,
// "Sem condição" (como o Produtos 2: product-list.js, p2FilterKeysOf).
function chavesCondicaoDaLinha(prod: GridProduct): string[] {
  const nomes = prod.condicao_nomes ?? []
  return nomes.length ? nomes : [SEM_CONDICAO]
}
// M-547: algum código da linha sem cor (ou a linha sem nenhum código com cor).
function linhaTemCodigoSemCor(prod: GridProduct): boolean {
  const mapa = prod.cores_por_codigo ?? {}
  const valores = Object.values(mapa)
  return !(prod.cores ?? []).length || !valores.length || valores.some((v) => !v || !v.trim())
}
// M-547: em que opções da Cor a linha cai: cada cor dela e, se algum código não tem cor, também
// "Sem cor" (passa se QUALQUER uma estiver marcada).
function chavesCorDaLinha(prod: GridProduct): string[] {
  const cores = (prod.cores ?? []).filter((n) => n && n.trim())
  return linhaTemCodigoSemCor(prod) ? [...cores, SEM_COR] : cores
}
// M-289: em que opções do Produto modelo e da Categoria de venda a linha cai:
// cada nome dela; sem nenhum (ou /grid sem o campo), "(em branco)".
function chavesModeloDaLinha(prod: GridProduct): string[] {
  const nomes = (prod.modelo_nomes ?? []).filter((n) => n && n.trim())
  return nomes.length ? nomes : [EM_BRANCO]
}
function chavesCategoriaVendaDaLinha(prod: GridProduct): string[] {
  const nome = prod.categoria_venda
  return nome && nome.trim() ? [nome] : [EM_BRANCO]
}
// Passa com alguma das chaves marcada (as opções do mesmo item somam: "ou").
function passaFiltroDeNomes(f: FiltroLinha, chaves: string[]): boolean {
  if (!filtroLinhaLigado(f)) return true
  const off = desmarcadasDoFiltro(f)
  return chaves.some((k) => !off.has(k))
}
// Condição de venda: o piso da linha (número JSON do /grid) maior ou igual ao
// do campo; linha sem piso (ou sem o campo) não passa com o filtro ligado.
function passaFiltroCondicaoVenda(prod: GridProduct): boolean {
  const minimo = pisoCondicaoVendaFiltro.value
  if (minimo == null) return true
  const v = prod.condicao_venda_piso
  if (v == null || v === '') return false
  const piso = Number(v)
  return Number.isFinite(piso) && piso >= minimo
}

// Revisão (30/11/2026): filtro ligado num número que ainda não chegou ("…")
// ou que não carregou (vendas que falharam também mostram "—", mas não são
// zero): nenhuma linha passa — não se sabe o número —, e a tabela vazia diz
// por quê, depois do "Nenhuma linha com estes filtros.". A Reposição "—" de
// conjunto ou sem prazo não é erro: sai com o filtro, como o pedido manda.
const NOMES_FILTRO_NUMERO: Record<FiltroNumero, string> = { v7: '7d', v30: '30d', estoque: 'Estoque', reposicao: 'Reposição' }
function estadoDoNumero(f: FiltroNumero): EstadoMapa {
  switch (f) {
    case 'estoque': return estoqueEstado.value
    case 'v7': return vendas7Estado.value
    case 'v30': return vendasEstado.value
    case 'reposicao': {
      const tipos = produtosDaBusca.value.map((p) => reposicoes.value.get(p.id)?.tipo)
      if (tipos.includes('erro')) return 'erro'
      return tipos.some((t) => !t || t === 'carregando') ? 'carregando' : 'ok'
    }
  }
}
const avisoFiltroSemNumero = computed(() => {
  // Em A–Z: 7d, 30d, Estoque, Reposição.
  const ligados = (Object.keys(NOMES_FILTRO_NUMERO) as FiltroNumero[]).filter((f) => filtroLinhaLigado(f))
  const nomes = (estado: EstadoMapa) => ligados.filter((f) => estadoDoNumero(f) === estado).map((f) => NOMES_FILTRO_NUMERO[f])
  const juntar = (l: string[]) => (l.length > 1 ? `${l.slice(0, -1).join(', ')} e ${l[l.length - 1]}` : l[0])
  const erro = nomes('erro')
  if (erro.length) return `${juntar(erro)} não ${erro.length > 1 ? 'carregaram' : 'carregou'} — recarregue a tabela.`
  const carregando = nomes('carregando')
  if (carregando.length) return `${juntar(carregando)} ainda carregando…`
  return ''
})

// ---------- Filtrar por valor (M-528, 06/12/2026)
// Cada coluna nova, cada kit, o custo e cada grupo de contas filtram pela lista dos valores que
// aparecem nela (todas as linhas do departamento, como as outras listas): números em ordem
// numérica, textos em A–Z (o número dentro do texto na ordem: dg052 antes de dg115) e "(em branco)"
// por último. Mesma regra dos outros: guarda as desmarcadas; os valores de uma coluna somam ("ou"),
// colunas diferentes juntam ("e"); vale com a coluna escondida. Estoque, 7d, 30d e Reposição
// também têm a lista ('valores:estoque'...), embaixo das opções de sempre, com o seu "Marcar
// todas · Limpar": as duas partes juntam ("e").
function ehFiltroPorValor(f: string): f is FiltroPorValor {
  return f === 'codigo' || f === 'custo' || f === 'catalogo' || ehColunaCadastro(f) || ehColunaKit(f) || f.startsWith('grupo:')
    || f.startsWith('valores:')
}
// O que a caixa do "Filtrar" mostra: Estoque, 7d, 30d e Reposição com a lista dos números embaixo.
function filtrosDaCaixa(f: FiltroLinha): FiltroLinha[] {
  return f === 'estoque' || f === 'v7' || f === 'v30' || f === 'reposicao' ? [f, `valores:${f}`] : [f]
}
// Em que valores a linha cai (o texto da célula; vazio = "(em branco)").
function chavesPorValor(f: FiltroPorValor, prod: GridProduct): string[] {
  if (f === 'codigo') {
    const codigos = codigosDaLinha(prod)
    return codigos.length ? codigos : [EM_BRANCO]
  }
  if (f === 'custo') return [Number(prod.cost_kit1 || 0).toFixed(0)]
  // M-529: o Catálogo como a célula mostra; sem preço de catálogo = "(em branco)".
  if (f === 'catalogo') {
    const t = textoCatalogo(prod)
    return t === '—' ? [EM_BRANCO] : [t]
  }
  if (ehColunaKit(f)) {
    const v = (prod as Record<string, unknown>)[`cost_${f}`]
    return v != null && v !== '' ? [Number(v).toFixed(0)] : [EM_BRANCO]
  }
  if (f.startsWith('grupo:')) {
    const valores = new Set<string>()
    for (const acc of contasPorGrupo.value.get(f.slice('grupo:'.length)) ?? []) {
      const t = liveCellLabel(prod, acc)
      valores.add(t === '—' ? EM_BRANCO : t)
    }
    return valores.size ? [...valores] : [EM_BRANCO]
  }
  if (f.startsWith('valores:')) {
    const v = valorDaLinha(f.slice('valores:'.length) as FiltroNumero, prod.id)
    return v == null ? [EM_BRANCO] : [String(v)]
  }
  const t = textoDoCadastro(prod, f as ColunaCadastro)
  return t === '—' ? [EM_BRANCO] : [t]
}
// Números (formato brasileiro ou não, com sinal) primeiro, em ordem numérica; depois os textos A–Z.
function numeroDoValor(v: string): number | null {
  const t = v.trim().replace('−', '-').replace(',', '.')
  return /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : null
}
function ordenarValores(valores: Iterable<string>): string[] {
  const unicos = [...new Set(valores)].filter((v) => v !== EM_BRANCO)
  const numeros = unicos.filter((v) => numeroDoValor(v) != null).sort((a, b) => numeroDoValor(a)! - numeroDoValor(b)!)
  return [...numeros, ...ordenarNomes(unicos.filter((v) => numeroDoValor(v) == null))]
}
// As opções de cada coluna, calculadas só quando a caixa abre ou o filtro está ligado (uma por
// coluna, guardada; recalcula sozinha quando a grade muda).
const opcoesPorValorCalculadas = new Map<string, { value: OpcaoFiltro[] }>()
function opcoesPorValor(f: FiltroPorValor): OpcaoFiltro[] {
  let opcoes = opcoesPorValorCalculadas.get(f)
  if (!opcoes) {
    opcoes = computed(() => {
      const todas = (grid.value?.products ?? []).flatMap((p) => chavesPorValor(f, p))
      const lista = ordenarValores(todas).map((v) => ({ value: v, label: v }))
      return todas.includes(EM_BRANCO) ? [...lista, OPCAO_EM_BRANCO] : lista
    })
    opcoesPorValorCalculadas.set(f, opcoes)
  }
  return opcoes.value
}
// Os filtros por valor com alguma opção que existe desmarcada (as desmarcadas ficam em filtrosLinhas).
const filtrosPorValorLigados = computed(() =>
  (Object.keys(filtrosLinhas.value) as FiltroLinha[]).filter((f): f is FiltroPorValor => ehFiltroPorValor(f) && filtroLinhaLigado(f)))
// "Buscar…" nas listas por valor com mais de 8 valores (só esconde da lista, como a do Produto modelo).
const buscaFiltroValor = ref('')
function temBuscaFiltroValor(f: FiltroLinha): boolean {
  return ehFiltroPorValor(f) && opcoesDoFiltro(f).filter((o) => o.value !== EM_BRANCO).length > LIMITE_BUSCA_MODELO
}

// A linha passa em todos os filtros ligados do Layout (itens diferentes
// juntam: "e"; as opções de um item somam: "ou").
function passaFiltrosLayout(prod: GridProduct): boolean {
  if (filtroLinhaLigado('condicao')) {
    const off = desmarcadasDoFiltro('condicao')
    if (!chavesCondicaoDaLinha(prod).some((k) => !off.has(k))) return false
  }
  // M-547: a Cor (alguma cor da linha marcada, ou "Sem cor" com algum código sem cor).
  if (!passaFiltroDeNomes('cor', chavesCorDaLinha(prod))) return false
  // M-289: Produto modelo, Categoria de venda e Condição de venda (só ADM).
  if (!passaFiltroDeNomes('modelo', chavesModeloDaLinha(prod))) return false
  if (!passaFiltroDeNomes('categoriaVenda', chavesCategoriaVendaDaLinha(prod))) return false
  if (!passaFiltroCondicaoVenda(prod)) return false
  for (const f of ['estoque', 'v7', 'v30', 'reposicao'] as FiltroNumero[]) {
    if (!passaFiltroNumero(f, filtroLinhaLigado(f) ? valorDaLinha(f, prod.id) : null)) return false
  }
  if (filtroLinhaLigado('pendencias')) {
    const off = desmarcadasDoFiltro('pendencias')
    if (off.has(temPendencia(prod.id) ? 'com' : 'sem')) return false
  }
  // M-528: os filtros por valor ligados.
  for (const f of filtrosPorValorLigados.value) {
    if (!passaFiltroDeNomes(f, chavesPorValor(f, prod))) return false
  }
  return true
}

// A busca na ordem da tela (nome A–Z), sem os filtros do Layout: é o que o
// "Atualizar anúncio" envia (o envio em lote não mudou com a M-196/M-197).
const produtosDaBuscaOrdenados = computed(() =>
  produtosDaBusca.value.slice().sort((a, b) =>
    (a.name || '').localeCompare(b.name || '', 'pt-BR', { sensitivity: 'base' }),
  ),
)

// O filtro "só linhas com (!)" saiu com a faixa da conferência (M-2). Os
// filtros do Layout (M-195/M-196) entram aqui, com a busca: a tela, o Excel e
// as setas seguem estas linhas (o "Atualizar anúncio" não: ele usa
// produtosDaBuscaOrdenados).
const filteredGridProducts = computed(() => produtosDaBuscaOrdenados.value.filter(passaFiltrosLayout))

// A seleção (anel azul, setas) é por posição: se a lista visível muda (busca,
// recarga, filtros Plataforma/Contas), a posição apontaria para outro
// produto ou outra coluna — então a seleção sai.
watch(
  () => `${filteredGridProducts.value.map((p) => p.id).join(',')}|${contasNaTela.value.map((a) => a.id).join(',')}`,
  () => {
    selectedCell.value = null
  },
)

// Feature 9: negative margin helpers + counter
function getKitCost(prod: PricingProduct, kitNumber: number | null): number {
  const key = `cost_kit${Math.max(1, Math.min(8, kitNumber || 1))}` as keyof PricingProduct
  const v = prod[key] ?? prod.cost_kit1
  return Number(v ?? 0)
}

// O tipo do produto (a posição da categoria de venda, 1..10 desde a M-93) escolhe
// o par margin{t}/shipping{t}; o servidor (services/pricing/calc.py) prende no
// mesmo teto. Posição sem margem na conta = sem preço calculado ("—").
function getMarginShipping(acc: Account, productType: number): { margin: number; shipping: number } | null {
  const t = Math.max(1, Math.min(MAX_CATEGORIAS_VENDA, productType || 1))
  const rawMargin = (acc as any)[`margin${t}`]
  if (rawMargin == null || rawMargin === '') return null
  const margin = Number(rawMargin)
  const shipping = Number((acc as any)[`shipping${t}`] ?? 0)
  if (!Number.isFinite(margin) || !Number.isFinite(shipping)) return null
  return { margin, shipping }
}

// Margem e frete da coluna no tipo do produto: na de catálogo, a margem
// própria do tipo (se houver) com o frete da conta de kit.
function margemFreteDaColuna(acc: Account, productType: number): { margin: number; shipping: number } | null {
  const params = contaParametros(acc)
  const t = Math.max(1, Math.min(MAX_CATEGORIAS_VENDA, productType || 1))
  const propria = margemPropria(acc, t)
  if (propria == null) return getMarginShipping(params, productType)
  const shipping = Number((params as any)[`shipping${t}`] ?? 0)
  return Number.isFinite(shipping) ? { margin: propria, shipping } : null
}

// Mirrors backend calc.py: (cost * (1 + margin) + shipping) / (1 - commission)
// Returns null if any required input is missing (margin/commission/cost).
// Coluna de catálogo: custo = custo da linha (kit 1, M-704); comissão/frete da
// base; margem própria do tipo quando preenchida, senão a da base.
function computePrice(acc: Account, prod: PricingProduct): number | null {
  if (ehCatalogo(acc) && !contaBase(acc)) return null
  const cost = custoDaConta(prod, acc)
  if (cost == null || !Number.isFinite(cost) || cost <= 0) return null
  const pa = contaParametros(acc)
  if (pa.commission == null || pa.commission === '') return null
  const ms = margemFreteDaColuna(acc, (prod as any).product_type ?? 2)
  if (!ms) return null
  const commission = Number(pa.commission)
  if (!Number.isFinite(commission)) return null
  const denom = 1 - commission
  if (denom <= 0) return null
  // SSH rounds the computed price to integer reais (Math.round). Cents
  // only show up on manual overrides.
  const price = (cost * (1 + ms.margin) + ms.shipping) / denom
  return Math.round(price)
}

// Re-compute every non-overridden cell for `prodId` against the current
// account roster. Skips cells the user explicitly set (manual/locked/NA/SV/
// disabled status, or a real price_override producing source='override').
// Used after inline kit edits to reflect the new cost without a full grid
// reload. has_override alone is NOT a skip signal — overrides with
// cell_status='auto' and no price_override are just leftover rows from the
// SSH import and should still recompute.
function recomputeCellsForProduct(prodId: string) {
  // Sem comissão, margens, fretes e kit (quem não é ADM, M-10) não dá para
  // recalcular aqui: o preço novo vem do servidor (loadGrid depois de gravar).
  if (!grid.value || !isAdmin.value) return
  const prod = grid.value.products.find((x) => x.id === prodId)
  if (!prod) return
  for (const acc of grid.value.accounts) {
    const c = cellOf(prodId, acc.id)
    if (!c) continue
    if (c.cell_status === 'manual' || c.cell_status === 'locked'
        || c.cell_status === 'NA' || c.cell_status === 'SV'
        || c.source === 'disabled' || c.source === 'override' || c.source === 'sucata') continue // M-864
    const newPrice = computePrice(acc, prod)
    c.price = newPrice == null ? null : (newPrice.toFixed(2) as any)
    c.source = newPrice == null ? 'missing_inputs' : 'computed'
  }
}

const negativeMarginCount = computed(() => {
  if (!grid.value) return 0
  let count = 0
  for (const prod of grid.value.products) {
    for (const acc of grid.value.accounts) {
      const c = cellOf(prod.id, acc.id)
      if (!c || c.price == null || c.source === 'disabled' || c.source === 'locked') continue
      if (c.cell_status === 'NA' || c.cell_status === 'SV') continue
      const price = Number(c.price)
      const cost = custoDaConta(prod, acc)
      const ms = getMarginShipping(contaParametros(acc), prod.product_type)
      const shipping = ms ? Number(ms.shipping) : 0
      if (cost != null && price < cost + shipping) count++
    }
  }
  return count
})

// Feature 13 (cor por plataforma nas colunas da grade): saiu na M-237
// (02/12/2026). Cabeçalho e células seguem a .tabela-padrao (cor do tema e
// branco); platformBg, platformHeaderBg, colunaBg, colunaHeaderBg e
// grupoHeaderBg só serviam a elas.

// As 6 anotações da conta (desconto, afiliado, ads, cupom, oferta, obs) saíram
// do cabeçalho da grade no M-3 (17/11/2026): ficam só na aba Contas. O
// Desfazer/Refazer (M-2) só servia ao preço manual e saiu junto com ele.

// Feature 5: Excel/CSV export
// O texto de uma coluna do Layout na linha, para o Excel (o mesmo da tela; o Código com todos).
function textoExcelDaColuna(chave: ColunaLayout, p: GridProduct): string {
  if (chave === 'codigo') return codigosDaLinha(p).join(', ')
  if (ehColunaCadastro(chave)) {
    const t = textoDoCadastro(p, chave)
    return t === '—' ? '' : t
  }
  if (ehColunaKit(chave)) return String(Number((p as Record<string, unknown>)[`cost_${chave}`] || 0).toFixed(0))
  switch (chave) {
    case 'condicao': return textoCondicao(p)
    // M-547: o mesmo texto da célula ("—" sem nenhuma cor).
    case 'cor': return textoCor(p)
    case 'modelo': return textoModelo(p)
    case 'categoriaVenda': return textoCategoriaVenda(p)
    case 'condicaoVenda': return textoCondicaoVenda(p)
    // Mapa que não carregou sai em branco (não como zero).
    case 'estoque': return estoqueEstado.value === 'ok' ? String(stockMap.value[p.id] ?? 0) : ''
    case 'v7': return vendas7Estado.value === 'ok' ? String(salesMap7d.value[p.id] ?? 0) : ''
    case 'v30': return vendasEstado.value === 'ok' ? String(salesMap30d.value[p.id] ?? 0) : ''
    case 'reposicao': return reposicaoDe(p.id) != null ? String(reposicaoDe(p.id)) : ''
    case 'custo': return String(Number(p.cost_kit1 || 0).toFixed(0))
    // M-529: o Catálogo agora é coluna do Layout (antes ia sempre, depois das fixas); vazio em branco.
    case 'catalogo': {
      const t = textoCatalogo(p)
      return t === '—' ? '' : t
    }
  }
  return ''
}
function handleExportExcel() {
  if (!grid.value) return
  // As linhas são as da tela (busca e filtros do Layout, M-196). M-528 (06/12/2026): as colunas
  // seguem o Layout — as marcadas, na ordem da tela (antes iam sempre todas, na ordem de
  // fábrica): SKU e Descrição, as do Layout (o Código com todos os códigos; vazio em branco; M-529:
  // o Catálogo também, no lugar dele no Layout — antes ia sempre, depois das fixas) e as contas.
  // As contas: todas as do departamento (sem os filtros da barra nem o Kit das contas, como
  // sempre), menos os grupos escondidos no Layout, na ordem dos grupos. Cada valor vai entre
  // aspas: a vírgula de "Avulso, Novo" não quebra o CSV.
  const accs = contasNaOrdemDoLayout(gridAccountsOrdenadas.value)
  const prods = filteredGridProducts.value
  const colunas = colunasDoLayout.value.filter((c) => colunaLayoutVisivel(c.chave))
  const headers = ['SKU', 'Descrição']
  for (const c of colunas) headers.push(ehColunaKit(c.chave) ? `Kit${numeroDaColunaKit(c.chave)}` : c.rotulo)
  for (const acc of accs) {
    const nome = [nomeColuna(acc), rotuloTipo(acc)].filter(Boolean).join(' ')
    headers.push(ehCatalogo(acc) ? `${nome} catálogo` : nome)
  }
  const rows = prods.map(p => {
    const row: string[] = [p.sku, p.name]
    for (const c of colunas) row.push(textoExcelDaColuna(c.chave, p))
    for (const acc of accs) {
      const c = cellOf(p.id, acc.id)
      if (c?.cell_status === 'NA') row.push('NA')
      else if (c?.cell_status === 'SV') row.push('SV')
      else row.push(c?.price != null ? String(Number(c.price).toFixed(0)) : '')
    }
    return row
  })
  const csv = [headers, ...rows].map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  // O BOM (para o Excel abrir em UTF-8) vai pelo escape '\ufeff', nunca o
  // caractere invisível no código (o robô de Mudanças recusa, M-195).
  const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `vendas-${department.value}-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// Excel da aba Contas (M-51, 25/11/2026): as contas que estão na tela (busca e
// filtros, na ordem da tabela) com as colunas à vista (Layout), na ordem de
// fábrica: Plataforma | Conta | Catálogo ML | Salvado | Equipe | Kit | Comissão |
// marg/frete | Afiliado | Desconto | Ads | Custo total | Margem mínima | Obs. Quem
// não é ADM não recebe Kit, Comissão, margens, fretes nem a Margem mínima (M-85;
// nem vêm do /accounts). A conta do ML
// com Clássico e Premium é uma linha só, como na tela (M-53), com a Comissão
// "14% · 19%"; Catálogo ML "Ativo"/"Inativo" (M-54). Afiliado, Desconto, Ads (o
// % Geral), Custo total e Margem mínima vão como número; vazio fica em branco,
// não "—".
function linhasExcelContas(): CelulaPlanilha[][] {
  const semTraco = (s: string) => (s === '—' ? '' : s)
  const numero = (v: unknown): number | '' => {
    if (v == null || v === '') return ''
    const n = Number(v)
    return Number.isFinite(n) ? n : ''
  }
  // Um par "<categoria> marg | <categoria> frete" por categoria ativa, na ordem
  // da aba (até 10, M-93).
  const tipos = (TYPE_HEADERS.value[department.value] ?? []).slice(0, MAX_CATEGORIAS_VENDA)
  const notas = camposAnotacao.value.filter((f) => f.key !== 'observation' || mostraColunaConta('obs'))
  const cab: CelulaPlanilha[] = ['Plataforma', 'Conta']
  if (mostraColunaConta('catalogo')) cab.push('Catálogo ML')
  if (mostraColunaConta('salvado')) cab.push('Salvado')
  if (mostraColunaConta('equipe')) cab.push('Equipe')
  if (isAdmin.value) {
    if (mostraColunaConta('kit')) cab.push('Kit')
    if (mostraColunaConta('comissao')) cab.push('Comissão')
    for (const t of tipos) cab.push(`${t} marg`, `${t} frete`)
  }
  for (const f of notas) cab.push(f.tipo === 'pct' || f.key === 'ads' ? `${f.label} (%)` : f.label)
  const linhas: CelulaPlanilha[][] = [cab]
  for (const acc of accountsGrouped.value.flatMap((g) => g.rows)) {
    const plataforma = [platformLabel(acc.platform), tipoDaContaSolta(acc)].filter(Boolean).join(' ')
    const l: CelulaPlanilha[] = [plataforma, acc.name]
    // M-585: "Sim" (marcada) e "Não" (desmarcada ou conta que não é do ML).
    if (mostraColunaConta('catalogo')) l.push(podeTerCatalogo(acc) && catalogoAtivo(acc) ? 'Sim' : 'Não')
    // M-586: a caixinha Salvado.
    if (mostraColunaConta('salvado')) l.push(acc.exige_anuncio_salvado ? 'Sim' : 'Não')
    if (mostraColunaConta('equipe')) l.push(semTraco(rotuloEquipes(acc)))
    if (isAdmin.value) {
      if (mostraColunaConta('kit')) l.push(acc.kit_number ?? '')
      if (mostraColunaConta('comissao')) {
        const par = parDe(acc)
        l.push(par ? textoComissaoPar(par) : semTraco(fmtCommission(acc.commission)))
      }
      for (let t = 1; t <= tipos.length; t++) {
        l.push(
          semTraco(fmtMargin((acc as any)[`margin${t}`])),
          semTraco(fmtShipping((acc as any)[`shipping${t}`])),
        )
      }
    }
    for (const f of notas) {
      if (f.key === 'ads') l.push(ads.value ? numero(pctGeralAds(adsDa(acc.id))) : '')
      else if (f.tipo === 'pct') l.push(numero((acc as any)[f.key]))
      else l.push(String((acc as any)[f.key] ?? ''))
    }
    linhas.push(l)
  }
  return linhas
}

function exportarExcelContas() {
  if (!accountsFiltered.value.length) return
  const bytes = gerarXlsx(linhasExcelContas(), 'Contas')
  const blob = new Blob([bytes as BlobPart], { type: TIPO_XLSX })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `contas-${department.value}-${isoToday()}.xlsx`
  a.click()
  URL.revokeObjectURL(url)
}

// Feature 8: o painel do Atualizar ▾ (M-14, 18/11/2026).
// Toda vez que abre: só "Atualizar planilha" marcado e Contas em Geral.
function abrirPainelAtualizar(aberto: boolean) {
  painelAtualizarAberto.value = aberto
  if (!aberto) return
  atualizarPlanilha.value = true
  atualizarConferir.value = false
  atualizarAnuncio.value = false
  atualizarModoContas.value = 'geral'
  atualizarContasMarcadas.value = new Set()
  buscaAtualizarContas.value = ''
}

// Revisão M-14: uma conferência começou com o painel aberto (de outra pessoa,
// pela consulta de 30 s): a caixa Conferir fica apagada, então sai marcada —
// senão travava o Atualizar também para a planilha e o anúncio.
watch(conferenciaRodando, (rodando) => {
  if (rodando) atualizarConferir.value = false
  else void rodarConferenciaGuardada()
})

// Geral e Por conta não andam juntas: marcar uma desmarca a outra.
function escolherModoContas(modo: 'geral' | 'conta', marcar: boolean) {
  if (marcar) atualizarModoContas.value = modo
  else if (atualizarModoContas.value === modo) atualizarModoContas.value = null
}

// Marcar uma conta na lista já passa para "Por conta".
function alternarContaAtualizar(accId: string, marcar: boolean) {
  const s = new Set(atualizarContasMarcadas.value)
  if (marcar) s.add(accId)
  else s.delete(accId)
  atualizarContasMarcadas.value = s
  if (marcar) atualizarModoContas.value = 'conta'
}

// A lista "Por conta": as colunas visíveis, agrupadas como no cabeçalho
// (Shopee kit 1, Shopee kit 2...), com a busca pelo nome ou pelo grupo.
const gruposAtualizarContas = computed(() => {
  const q = buscaAtualizarContas.value.trim().toLocaleLowerCase('pt-BR')
  if (!q) return accountGroups.value
  return accountGroups.value
    .map((g) => ({
      ...g,
      accounts: g.accounts.filter((a) =>
        `${nomeColuna(a)} ${g.label}`.toLocaleLowerCase('pt-BR').includes(q)),
    }))
    .filter((g) => g.accounts.length > 0)
})

// As marcadas que continuam na tela (na ordem da tabela).
const contasMarcadasAtualizar = computed(() =>
  gridAccounts.value.filter((a) => atualizarContasMarcadas.value.has(a.id)).map((a) => a.id),
)

// As colunas que Conferir e Atualizar anúncio usam.
const contasDoAtualizar = computed<string[]>(() => {
  if (atualizarModoContas.value === 'geral') return gridAccounts.value.map((a) => a.id)
  if (atualizarModoContas.value === 'conta') return contasMarcadasAtualizar.value
  return []
})

// Por que o "Atualizar" do rodapé está apagado ('' = pode).
const motivoAtualizarBloqueado = computed(() => {
  const anuncio = atualizarAnuncio.value && podeEnviarPreco.value
  const conferir = atualizarConferir.value && podeConferir.value
  if (!atualizarPlanilha.value && !anuncio && !conferir) return 'Marque o que atualizar.'
  if ((anuncio || conferir) && !contasDoAtualizar.value.length) return 'Escolha as contas.'
  if (anuncio && !grid.value?.cells.length) return 'A planilha ainda não carregou: atualize só a planilha antes.'
  if (conferir && (conferenciaIniciando.value || conferenciaRodando.value)) return 'Já há uma conferência rodando.'
  return ''
})

// O texto do botão: "Atualizar" parado; a etapa e o andamento enquanto roda.
const rotuloAtualizar = computed(() => {
  if (atualizandoEtapa.value === 'anuncio' || (pushing.value && !atualizando.value)) {
    return bulkPushProgress.value ? `Enviando ${bulkPushProgress.value}…` : 'Enviando…'
  }
  if (atualizandoEtapa.value === 'conferir') return 'Iniciando conferência…'
  if (atualizandoEtapa.value === 'planilha') return 'Atualizando planilha…'
  const job = conferencia.value?.job
  if (conferenciaRodando.value && job) return `Conferindo ${job.processed}/${job.total || '…'}…`
  return 'Atualizar'
})

// Executa o que está marcado, nesta ordem: Atualizar anúncio, Conferir (lê o
// preço novo) e Atualizar planilha. Planilha recarrega a tabela inteira; as
// contas valem para Conferir e Atualizar anúncio. Geral sem filtro nenhum vai
// sem `contas`: o servidor confere todas as colunas que a pessoa vê (o
// departamento inteiro para o administrador, como o botão de antes).
// Revisão M-14: trocou de departamento durante o envio (que leva minutos) →
// a conferência e a planilha, que eram do outro, não rodam.
async function executarAtualizar() {
  if (atualizando.value || pushing.value || motivoAtualizarBloqueado.value) return
  const dep = department.value
  const anuncio = atualizarAnuncio.value && podeEnviarPreco.value
  const conferir = atualizarConferir.value && podeConferir.value
  const planilha = atualizarPlanilha.value
  const contas = contasDoAtualizar.value.slice()
  const semFiltro = !plataformasDesmarcadas.value.size && !contasDesmarcadas.value.size && !equipesDesmarcadas.value.size
  const contasDaConferencia = atualizarModoContas.value === 'geral' && semFiltro ? undefined : contas
  painelAtualizarAberto.value = false
  atualizando.value = true
  try {
    if (anuncio) {
      atualizandoEtapa.value = 'anuncio'
      if (!(await enviarPrecoDasContas(contas))) return
    }
    if (department.value !== dep) {
      if (conferir) toast.warning('A conferência não foi feita', 'O departamento mudou durante o envio — confira de novo.')
      return
    }
    if (conferir) {
      atualizandoEtapa.value = 'conferir'
      await conferirAnuncios(contasDaConferencia, dep)
    }
    if (planilha) {
      atualizandoEtapa.value = 'planilha'
      await loadGrid()
    }
  } finally {
    atualizando.value = false
    atualizandoEtapa.value = ''
  }
}

// Feature 11: keyboard navigation in grid
// Setas movem a seleção e Esc limpa. Ctrl/Cmd+Z/Y (desfazer o preço manual)
// e o Enter que abria o preço manual saíram no M-2/M-3 (17/11/2026). Tecla
// digitada num campo da grade (custo do kit) é do campo: não mexe a seleção.
function handleGridKeyDown(e: KeyboardEvent) {
  if (!selectedCell.value) return
  const alvo = e.target as HTMLElement | null
  if (alvo && (alvo.tagName === 'INPUT' || alvo.tagName === 'TEXTAREA' || alvo.tagName === 'SELECT')) return
  const { row, col } = selectedCell.value
  const maxRow = filteredGridProducts.value.length - 1
  // M-528: as colunas de conta da tela (com o Layout).
  const maxCol = contasNaTela.value.length - 1
  switch (e.key) {
    case 'ArrowUp': e.preventDefault(); if (row > 0) selectedCell.value = { row: row - 1, col }; break
    case 'ArrowDown': e.preventDefault(); if (row < maxRow) selectedCell.value = { row: row + 1, col }; break
    case 'ArrowLeft': e.preventDefault(); if (col > 0) selectedCell.value = { row, col: col - 1 }; break
    case 'ArrowRight': e.preventDefault(); if (col < maxCol) selectedCell.value = { row, col: col + 1 }; break
    case 'Escape': e.preventDefault(); selectedCell.value = null; break
  }
}

// =========================================================== display helpers

function fmtCommission(v: string | number | null) {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return `${(n * 100).toFixed(0)}%`
}

function fmtMargin(v: string | number | null) {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return `${(n * 100).toFixed(1)}%`
}

function fmtShipping(v: string | number | null) {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return n.toFixed(0)
}

function fmtMoney(v: string | number | null) {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return n.toFixed(2)
}

// =========================================================== boot

// Quem só tem Faturamento não carrega nada da Tabela de Preços (a API
// recusaria). No Faturamento, só os departamentos e as contas, que os botões
// "Celular (N contas)" mostram; as integrações são das sub-abas.
// As sub-abas Tarefas e Resumo também só
// precisam dos departamentos. A Conferência (sub-aba) também: são os centros de
// custo do Layout dela (M-427); o resto ela lê sozinha.
// M-529 (06/12/2026): com a sub-aba Produtos fora, a lista /api/pricing/products não é mais lida
// (a grade lê as linhas no /grid); a marca das linhas pelo cadastro é lida com a grade
// (carregarExtrasDaTabela).
if (podePrecos.value) {
  await loadSegments()
  await loadAccounts()
  // Sem await: a página não espera pelos nomes do filtro Equipes ▾ (M-930).
  void carregarEquipesDoCadastro()
  if (!abaDeCima.value && tab.value !== 'conferencia') {
    await loadIntegrations()
  }
} else if (tab.value === 'conferencia') {
  // Quem só vê a Conferência.
  await loadSegments()
}

// Preferências deste navegador (02/11/2026): as caixas Kit e Estoque do menu
// Layout (M-2, 17/11/2026; a margem da conferência saiu daqui e foi para o
// servidor). Lidas só depois de montar (no servidor não há localStorage).
function lerPreferencia(chave: string): string | null {
  try {
    return localStorage.getItem(chave)
  } catch {
    return null
  }
}
function gravarPreferencia(chave: string, valor: string) {
  try {
    localStorage.setItem(chave, valor)
  } catch {
    /* navegador sem armazenamento: vale só nesta visita */
  }
}

onMounted(() => {
  // M-528: as escondidas sem chave própria; quem ainda não tem a lista e tinha a caixa "Kit"
  // desmarcada começa com os 8 kits escondidos.
  const ocultasGuardadas = lerPreferencia(CHAVE_COLUNAS_OCULTAS)
  colunasOcultas.value = ocultasGuardadas != null
    ? new Set(ocultasGuardadas.split(',').map((c) => c.trim()).filter(Boolean))
    : new Set(lerPreferencia(CHAVE_OCULTAR_KITS) === '1' ? [1, 2, 3, 4, 5, 6, 7, 8].map((k) => `kit${k}`) : [])
  ocultarCondicao.value = lerPreferencia(CHAVE_OCULTAR_CONDICAO) === '1'
  ocultarModelo.value = lerPreferencia(CHAVE_OCULTAR_MODELO) === '1'
  ocultarCategoriaVenda.value = lerPreferencia(CHAVE_OCULTAR_CATEGORIA_VENDA) === '1'
  ocultarCondicaoVenda.value = lerPreferencia(CHAVE_OCULTAR_CONDICAO_VENDA) === '1'
  // M-196: cada coluna na sua chave; sem ela ainda, vale a caixa "Estoque" antiga.
  const estoqueAntigo = lerPreferencia(CHAVE_OCULTAR_ESTOQUE_ANTIGA) === '1'
  const lerColuna = (chave: string) => {
    const v = lerPreferencia(chave)
    return v == null ? estoqueAntigo : v === '1'
  }
  ocultarEstoque.value = lerColuna(CHAVE_OCULTAR_COLUNA_ESTOQUE)
  ocultar7d.value = lerColuna(CHAVE_OCULTAR_COLUNA_7D)
  ocultar30d.value = lerColuna(CHAVE_OCULTAR_COLUNA_30D)
  ocultarReposicao.value = lerColuna(CHAVE_OCULTAR_COLUNA_REPOSICAO)
  watch(colunasOcultas, (v) => gravarPreferencia(CHAVE_COLUNAS_OCULTAS, [...v].join(',')))
  watch(ocultarCondicao, (v) => gravarPreferencia(CHAVE_OCULTAR_CONDICAO, v ? '1' : '0'))
  watch(ocultarModelo, (v) => gravarPreferencia(CHAVE_OCULTAR_MODELO, v ? '1' : '0'))
  watch(ocultarCategoriaVenda, (v) => gravarPreferencia(CHAVE_OCULTAR_CATEGORIA_VENDA, v ? '1' : '0'))
  watch(ocultarCondicaoVenda, (v) => gravarPreferencia(CHAVE_OCULTAR_CONDICAO_VENDA, v ? '1' : '0'))
  watch(ocultarEstoque, (v) => gravarPreferencia(CHAVE_OCULTAR_COLUNA_ESTOQUE, v ? '1' : '0'))
  watch(ocultar7d, (v) => gravarPreferencia(CHAVE_OCULTAR_COLUNA_7D, v ? '1' : '0'))
  watch(ocultar30d, (v) => gravarPreferencia(CHAVE_OCULTAR_COLUNA_30D, v ? '1' : '0'))
  watch(ocultarReposicao, (v) => gravarPreferencia(CHAVE_OCULTAR_COLUNA_REPOSICAO, v ? '1' : '0'))
  // Layout ▾ da aba Contas (M-51): as colunas escondidas, "kit,obs".
  colunasOcultasContas.value = lerColunasOcultasContas(lerPreferencia(CHAVE_COLUNAS_OCULTAS_CONTAS))
  watch(colunasOcultasContas, (v) => gravarPreferencia(CHAVE_COLUNAS_OCULTAS_CONTAS, v.join(',')))
})

// Prazo e conferência (com a margem): uma vez por visita à aba e por troca de
// departamento (o loadGrid roda depois de cada edição e não precisa reler
// isto). A conferência é de todos desde o M-3: o cartão vermelho e o (!).
function carregarExtrasDaTabela() {
  void carregarPrazos()
  conferencia.value = null
  conferenciaEstado.value = 'carregando'
  releitura.value = 'ok'
  tentativasReleitura = 0
  // M-15: os erros e os resultados das células conferidas sozinhas eram do
  // departamento de antes.
  errosDaCelula.value = {}
  celulasRecentes.clear()
  void carregarConferencia()
  // M-529: a marca das linhas pelo cadastro (kits só leitura) e as pendências do último acerto,
  // que aparecem acima da grade (antes eram lidas com a lista da sub-aba Produtos).
  void loadLinhasDoCadastro()
}

watch(
  tab,
  async (t) => {
    // M-984 (correção da revisão, 16/12/2026): sem departamento ('' — os centros da pessoa não abrem
    // nenhum da barra), nem a grade (com os mapas) nem os Ads: sem ?department= eles leriam todos.
    if (!department.value) return
    if (t === 'tabela') {
      carregarExtrasDaTabela()
      await loadGrid()
    } else if (timerConferencia) {
      // M-7: fora da aba Tabela a consulta de 30 s para (volta ao voltar).
      clearTimeout(timerConferencia)
      timerConferencia = null
    }
    // Ads da aba Contas (M-12): uma leitura por visita à aba e por departamento.
    if (t === 'contas') void carregarAds()
  },
  { immediate: true },
)

watch(department, async () => {
  // Switching department invalidates the Plataforma/Contas filters — the
  // new dept may not have the same columns, and stale filters silently
  // hide columns until the operator notices. Volta tudo marcado.
  plataformasDesmarcadas.value = new Set()
  contasDesmarcadas.value = new Set()
  equipesDesmarcadas.value = new Set()
  buscaContas.value = ''
  buscaMargemProduto.value = ''
  // Os filtros de linhas do Layout (M-195/M-196) também voltam tudo marcado
  // (e o filtro por kit, M-290).
  zerarFiltrosLinhas()
  // M-197: a pergunta de envio aberta era do outro departamento.
  fecharPerguntaEnvio()
  // Até os mapas, o prazo, a conferência e a margem do departamento novo
  // chegarem, nada do anterior é usado (a Reposição mostra "…", não números
  // trocados; nenhum (!) com a margem de outro departamento).
  estoqueEstado.value = 'carregando'
  vendas7Estado.value = 'carregando'
  vendasEstado.value = 'carregando'
  prazos.value = null
  margem.value = null
  buscaAdsProduto.value = ''
  zerarFiltrosAds()
  // Resposta de mapa do departamento anterior ainda no ar é descartada.
  seqEstoque++
  seqVendas++
  if (tab.value === 'contas') void carregarAds()
  if (tab.value === 'tabela') {
    carregarExtrasDaTabela()
    await loadGrid()
  }
})
</script>

<template>
  <div class="space-y-4">
    <!-- M-25 (23/11/2026): sem a linha de descrição; fica só o título e os
         botões de categoria sobem, com a mesma distância de antes. -->
    <PageHeader title="Vendas" />

    <!-- ============================================ Department pills -->
    <!-- M-237 (02/12/2026): abas no padrão do tema (.abas-padrao / .aba-padrao /
         .aba-ativa, do globals.css): 34px, 14px/400, borda cinza, branca; a
         escolhida na cor do tema. Saíram as classes próprias (e o hover).
         M-395 (03/12/2026): só o nome — sem símbolo e sem o número de contas. -->
    <div class="abas-padrao">
      <!-- M-717 (10/12/2026, Prévia 132): o botão de cima se chama "Gerente"; as sub-abas
           continuam Tarefas | Resumo, e o data-botao-tarefas, as rotas e as permissões ficam.
           M-797 (11/12/2026): o Gerente é a 1ª aba e é nele que /pricing abre (pages/pricing/index.vue). -->
      <button
        v-if="verTarefas || verResumo"
        type="button"
        class="aba-padrao"
        :class="naAreaTarefas ? 'aba-ativa' : ''"
        data-botao-tarefas
        @click="setTab(verTarefas ? 'tarefas' : 'resumo')"
      >
        Gerente
      </button>
      <!-- M-797: depois do Gerente, os departamentos e o Faturamento juntos em A–Z (abasDeCimaAZ).
           04/12/2026: quem só tem a Conferência (`marketing`) também escolhe o departamento dela.
           Faturamento (13/11/2026): saiu do menu e virou este botão; sem número, como era o item do
           menu; sem símbolo desde a M-395. -->
      <template v-for="a in abasDeCimaAZ" :key="a.chave">
        <button
          v-if="a.faturamento"
          type="button"
          class="aba-padrao"
          :class="naAreaFaturamento ? 'aba-ativa' : ''"
          data-botao-faturamento
          @click="tab !== 'faturamento' && setTab('faturamento')"
        >
          Faturamento
        </button>
        <button
          v-else
          type="button"
          class="aba-padrao"
          :class="!abaDeCima && department === a.departamento ? 'aba-ativa' : ''"
          @click="department = a.departamento"
        >
          {{ a.rotulo }}
        </button>
      </template>
    </div>

    <!-- M-984 (correção da revisão, 16/12/2026): sem departamento e sem o Faturamento (tab null), nenhuma
         sub-aba (abasVisiveis vazia) nem seção embaixo; no lugar delas, esta frase. -->
    <p v-if="tab === null" class="text-sm text-muted-foreground" data-vendas-sem-centro>
      Nenhum centro de custo seu tem tabela na Vendas.
    </p>

    <!-- ============================================ Sub-tabs -->
    <!-- São dos departamentos: somem enquanto o Faturamento, as Tarefas ou o
         Resumo estão escolhidos. -->
    <!-- M-237 (02/12/2026): no mesmo padrão das abas de cima, sem o fundo em
         volta. M-395 (03/12/2026): só o nome — sem símbolo e sem contagem. -->
    <div v-if="!abaDeCima" class="abas-padrao">
      <button
        v-for="t in abasVisiveis"
        :key="t.key"
        type="button"
        class="aba-padrao"
        :class="tab === t.key ? 'aba-ativa' : ''"
        @click="setTab(t.key)"
      >
        {{ t.label }}
      </button>
    </div>
    <div v-else-if="naAreaTarefas" class="abas-padrao" data-subabas-tarefas>
      <button
        v-if="verTarefas"
        type="button"
        class="aba-padrao"
        :class="tab === 'tarefas' ? 'aba-ativa' : ''"
        data-subaba-tarefas
        @click="setTab('tarefas')"
      >
        Tarefas
      </button>
      <button
        v-if="verResumo"
        type="button"
        class="aba-padrao"
        :class="tab === 'resumo' ? 'aba-ativa' : ''"
        data-botao-resumo
        @click="setTab('resumo')"
      >
        Resumo
      </button>
      <!-- M-823: os chamados da Vendas (origem Margem e Vendas), só o administrador. -->
      <button
        v-if="verChamados"
        type="button"
        class="aba-padrao"
        :class="tab === 'chamados' ? 'aba-ativa' : ''"
        data-subaba-chamados
        @click="setTab('chamados')"
      >
        Chamados
      </button>
    </div>
    <!-- M-956: as subabas do Faturamento, em A–Z. Sem a Comissão (quem não é administrador) a tela fica
         como era, sem esta fileira. -->
    <div v-else-if="verComissao" class="abas-padrao" data-subabas-faturamento>
      <button
        type="button"
        class="aba-padrao"
        :class="tab === 'comissao' ? 'aba-ativa' : ''"
        data-subaba-comissao
        @click="setTab('comissao')"
      >
        Comissão
      </button>
      <button
        type="button"
        class="aba-padrao"
        :class="tab === 'faturamento' ? 'aba-ativa' : ''"
        data-subaba-faturamento
        @click="setTab('faturamento')"
      >
        Faturamento
      </button>
    </div>

    <!-- ============================================ CONTAS -->
    <section v-if="tab === 'contas'" class="space-y-3">
      <!-- Barra (M-51, 25/11/2026; saíram o título da categoria e a frase de
           baixo): no estilo da barra da Tabela de Preços, tudo com
           28px (h-7). Buscar | Plataforma ▾ | Contas ▾ | Equipes ▾ | Layout ▾ |
           Excel (M-104: Layout logo antes do Excel) … e à direita N conta(s), Vincular Integrações e + Adicionar Conta.
           M-572 (07/12/2026, regra 18, a peça da M-550): … Excel | Vincular Integrações | + Incluir
           (branco, no lugar do + Adicionar Conta; a mesma linha nova) e, à direita, Selecionar todos |
           lixeira | "37 contas · 0 selecionadas" × (o contador da peça no lugar do "N conta(s)"). -->
      <div class="flex flex-wrap items-center gap-2" data-barra-contas>
        <div class="relative flex-1 min-w-[200px] max-w-sm">
          <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <input
            v-model="contasSearch"
            placeholder="Buscar conta..."
            class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          />
        </div>
        <!-- Plataforma ▾ e Equipes ▾ (M-9): caixas de marcar, no visual dos
             menus da Tabela de Preços ("Marcar todas · Limpar" no topo, lista
             com rolagem). Recarregar a página marca tudo de novo. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': contasPlataformasDesmarcadas.length }"
              title="Filtrar contas pela plataforma"
              data-filtro-plataforma
            >
              Plataforma
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-plataforma
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="contasPlataformasDesmarcadas = []">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="contasPlataformasDesmarcadas = [...platformsPresentInDept]">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="p in platformsPresentInDept"
                  :key="p"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!contasPlataformasDesmarcadas.includes(p)"
                    @change="contasPlataformasDesmarcadas = alternarNaLista(contasPlataformasDesmarcadas, p)"
                  />
                  {{ platformLabel(p) }}
                </label>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Contas ▾ (M-51): pelo nome da conta, igual ao Contas ▾ da Tabela de
             Preços. Tudo marcado = sem filtro; filtro parcial: "Contas (2)". -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': contasNomesDesmarcados.length }"
              title="Filtrar pelo nome da conta"
              data-filtro-contas
            >
              {{ rotuloNomesContas }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-contas
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="relative px-1 pb-1">
                <Search class="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  v-model="buscaNomesContas"
                  placeholder="Buscar conta…"
                  class="h-7 w-full border rounded pl-7 pr-2 text-sm bg-background"
                  data-campo="contas-nomes-busca"
                />
              </div>
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="marcarNomesContas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="marcarNomesContas(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="o in opcoesNomesContasBuscadas"
                  :key="o.valor"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!contasNomesDesmarcados.includes(o.valor)"
                    @change="contasNomesDesmarcados = alternarNaLista(contasNomesDesmarcados, o.valor)"
                  />
                  <span class="truncate">{{ o.rotulo }}</span>
                </label>
                <p v-if="!opcoesNomesContasBuscadas.length" class="px-1 py-1 text-[11px] text-muted-foreground">
                  {{ buscaNomesContas.trim() ? 'Nenhuma conta encontrada.' : 'Nenhuma conta neste departamento.' }}
                </p>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <PopoverRoot v-if="mostrarFiltroEquipe">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': equipesPresentesNoDept.some((o) => contasEquipesDesmarcadas.includes(o.valor)) }"
              title="Filtrar contas pela equipe"
              data-filtro-equipe
            >
              Equipes
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-equipe
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="contasEquipesDesmarcadas = []">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="contasEquipesDesmarcadas = equipesPresentesNoDept.map((o) => o.valor)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="o in equipesPresentesNoDept"
                  :key="o.valor"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!contasEquipesDesmarcadas.includes(o.valor)"
                    @change="contasEquipesDesmarcadas = alternarNaLista(contasEquipesDesmarcadas, o.valor)"
                  />
                  {{ o.rotulo }}
                </label>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Layout ▾ (M-51): mostra/esconde colunas da tabela de contas, como o
             Layout da Tabela de Preços. Lembrado neste navegador. M-104
             (27/11/2026): passou para logo antes do Excel, como na Tabela. M-477
             (04/12/2026): itens na ordem da tabela; arrastar a linha muda a ordem
             das colunas e "Ordem original" volta como era. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout-contas" title="Escolher as colunas que a tabela de contas mostra">
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout-contas
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <!-- Só a caixa e o nome (M-61): a explicação fica na Ajuda ("?"). -->
              <div class="flex h-6 items-center px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-contas-ordem-original" @click="ordemOriginalContas()">Ordem original</button>
              </div>
              <div
                v-for="c in opcoesLayoutContas"
                :key="c.chave"
                :class="classeDaColunaConta(c.chave)"
                :style="estiloDaColunaConta(c.chave)"
                :data-ordem-item="c.chave"
              >
                <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" @pointerdown="pegarColunaConta(c.chave, $event)">
                  <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true" />
                  <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      class="size-4 accent-primary"
                      :checked="mostraColunaConta(c.chave)"
                      :data-campo="`layout-contas-${c.chave}`"
                      @change="colunasOcultasContas = alternarNaLista(colunasOcultasContas, c.chave)"
                    />
                    <span>{{ c.rotulo }}</span>
                  </label>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button class="btn btn-sm h-7 py-0" :disabled="!accountsFiltered.length" data-acao="excel-contas" @click="exportarExcelContas">
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <button v-if="canEditContas" class="btn btn-sm h-7 py-0" @click="autoMatchAccounts">
          <Link2 class="h-4 w-4 mr-1" /> Vincular Integrações
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!canEditContas || showAddAcc"
          :title="canEditContas ? undefined : SEM_PERMISSAO_INCLUIR_CONTAS"
          data-acao="incluir-conta"
          @click="openAddAcc"
        >
          <Plus class="h-4 w-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecaoContas">
          <!-- A janela "Excluir selecionadas": plataforma e conta de cada marcada, com os avisos de hoje. -->
          <template #janela="{ itens }">
            <ul class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-contas-excluir>
              <li v-for="a in itens" :key="a.id">{{ linhaDaJanelaExcluir(a) }}</li>
            </ul>
          </template>
        </SelecaoLoteBarra>
      </div>

      <div v-if="accountsErr" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
        <AlertCircle class="h-4 w-4" /> {{ accountsErr }}
      </div>
      <!-- M-572: o fim da lixeira das marcadas: "2 excluídas" e as recusadas com o motivo. -->
      <SelecaoLoteResultado :selecao="selecaoContas" />

      <!-- M-217 (01/12/2026): no visual da sub-aba Tabela de Preços (M-198):
           moldura fina com raio de 4px (rounded), cabeçalho branco, nenhuma
           linha vertical (nem nas fixas Plataforma e Conta) e cada linha só
           com o traço de cima (border-t na linha); sem as linhas de grupo
           ("AMAZON · 5 CONTA(S)") — a coluna Plataforma já diz a plataforma. -->
      <!-- M-237 (02/12/2026): .tabela-padrao (globals.css): cabeçalho e linha com o
           mouse na cor do tema (as 2 fixas também), células brancas com letra preta
           de 12px/400; saíram o hover próprio, o realce das fixas e a letra cinza. -->
      <div class="border rounded overflow-auto max-h-[calc(100vh-320px)]">
        <table class="tabela-padrao w-full text-sm border-collapse">
          <thead class="sticky top-0 bg-background z-10">
            <!-- Cabeçalho no formato da Tabela de Preços (M-9): 11px, peso 600,
                 linha de 14px, centralizado; Plataforma, Conta e Obs à esquerda,
                 como o conteúdo. M-52 (25/11/2026): Plataforma e depois Conta,
                 na ordem da tela de Lojas. A coluna Tipo ML saiu na M-53: a
                 conta do ML é uma linha só (Clássico e Premium). -->
            <!-- M-93: com muitas categorias a tabela rola para o lado dentro do
                 quadro e Plataforma e Conta ficam FIXAS à esquerda (cabeçalho e
                 linhas): sticky com fundo opaco. A Plataforma tem 100px fixos e
                 a Conta encosta nela (left-[100px]). M-217: sem linhas verticais
                 (saíram as bordas das células e os before:/after: das fixas); o
                 cabeçalho fica sem borda, como na Tabela de Preços.
                 M-572 (07/12/2026): a 1ª coluna é a da caixinha de seleção (32px, sem
                 título, fixa também); a Plataforma encosta nela (left-[32px]) e a
                 Conta na Plataforma (left-[132px]). Saiu a última, a da lixeira. -->
            <tr>
              <th class="sticky left-0 z-[1] bg-background text-center px-2 py-2 text-[11px] font-semibold leading-[14px] w-[32px] min-w-[32px] max-w-[32px]" aria-label="Seleção" data-coluna-fixa="selecao" data-coluna="selecao"></th>
              <th class="sticky left-[32px] z-[1] bg-background text-left px-2 py-2 text-[11px] font-semibold leading-[14px] w-[100px] min-w-[100px] max-w-[100px]" data-coluna-fixa="plataforma">Plataforma</th>
              <th class="sticky left-[132px] z-[1] bg-background text-left px-2 py-2 text-[11px] font-semibold leading-[14px] min-w-[120px]" data-coluna-fixa="conta">Conta</th>
              <!-- Catálogo ML, Equipe, Kit, Comissão e Obs: escondidos pelo
                   Layout ▾ (M-51). Desconto e Custo total ficam sempre. M-477
                   (04/12/2026): as colunas na ordem da pessoa (colunasContasNaTela),
                   cada uma com o seu th; as 2 linhas do corpo seguem a mesma lista. -->
              <template v-for="col in colunasContasNaTela" :key="col.chave">
              <th
                v-if="col.chave === 'catalogo'"
                class="text-center px-2 py-2 text-[11px] font-semibold leading-[14px] w-24"
                title="Catálogo ML da conta (Clássico e Premium juntos). Marcada = colunas próprias no grupo ML Catálogo da tela Vendas. Desmarcar pede confirmação, porque apaga os preços fixados à mão e as margens próprias do catálogo. Só existe em conta do ML."
                v-bind="cabecalhoDaColunaConta(col.chave)"
              >Catálogo ML</th>
              <!-- M-586 (07/12/2026): Salvado, logo depois do Catálogo ML, do mesmo tamanho. -->
              <th
                v-else-if="col.chave === 'salvado'"
                class="text-center px-2 py-2 text-[11px] font-semibold leading-[14px] w-24"
                title="Condição Salvado: marcada = os produtos de Condição Salvado precisam ter anúncio nesta conta; sem anúncio, viram pendência (cartão vermelho), mesmo sem preço. Desmarcada = produto Salvado não precisa de anúncio aqui: não acende &quot;sem anúncio&quot; nem &quot;sem integração&quot;; se tiver anúncio, os outros avisos continuam. Produto Novo continua como hoje. Não mexe na margem salvado."
                data-coluna="salvado"
                v-bind="cabecalhoDaColunaConta(col.chave)"
              >Salvado</th>
              <th
                v-else-if="col.chave === 'equipe'"
                class="text-center px-2 py-2 text-[11px] font-semibold leading-[14px] min-w-[70px]"
                title="Equipe que vê esta conta (o Nome de Cadastros › Venda › Equipe), pela conta de Cadastros › Contas ligada a ela — a que separa o que cada vendedor enxerga."
                v-bind="cabecalhoDaColunaConta(col.chave)"
              >Equipe</th>
              <!-- Kit, Comissão e os pares marg/frete: só ADM (M-10, 18/11/2026). -->
              <th v-else-if="col.chave === 'kit'" class="text-center px-2 py-2 text-[11px] font-semibold leading-[14px] w-12" data-coluna-so-admin="kit" v-bind="cabecalhoDaColunaConta(col.chave)">Kit</th>
              <th v-else-if="col.chave === 'comissao'" class="text-center px-2 py-2 text-[11px] font-semibold leading-[14px] w-20" title="Comissão da conta. No ML: Clássico · Premium — clique para mudar." data-coluna-so-admin="comissao" v-bind="cabecalhoDaColunaConta(col.chave)">Comissão</th>
              <!-- Uma dupla marg | frete por categoria ATIVA, na ordem (até 10, M-93). -->
              <template v-else-if="col.chave === 'margem-frete'">
              <th
                v-for="(label, i) in tiposAba"
                :key="i"
                colSpan="2"
                class="text-center px-1 py-2 text-[11px] font-semibold leading-[14px]"
                data-coluna-so-admin="margem-frete"
                v-bind="cabecalhoDaColunaConta(col.chave)"
              >
                <div>{{ label }}</div>
                <div class="flex justify-center gap-3">
                  <span>marg</span><span>frete</span>
                </div>
              </th>
              </template>
              <!-- Afiliado / Desconto / Ads / Custo total / Margem mínima (M-55/M-56/
                   M-85): colunas de ~62px, centralizadas, com a caixinha de 34×24px; só
                   Obs à esquerda. Margem mínima só para o ADM (camposAnotacao), com o
                   título em duas linhas ("Margem" / "mínima"). -->
              <template v-else>
              <th
                v-for="f in col.campos"
                :key="`h-${f.key}`"
                class="px-2 py-2 text-[11px] font-semibold leading-[14px]"
                :class="f.key === 'observation' ? 'text-left min-w-[120px]' : 'text-center w-[62px] min-w-[62px]'"
                :title="f.titulo"
                :data-coluna-anotacao="f.key"
                v-bind="cabecalhoDaColunaConta(col.chave)"
              ><template v-if="f.cabecalho"><span v-for="parte in f.cabecalho" :key="parte" class="block">{{ parte }}</span></template><template v-else>{{ f.label }}</template></th>
              </template>
              </template>
            </tr>
          </thead>
          <tbody>
            <tr v-if="accountsLoading && !accounts.length" class="border-t">
              <td :colspan="colunasContas" class="text-center py-6 text-muted-foreground">
                <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
              </td>
            </tr>
            <tr v-else-if="!accountsFiltered.length && !showAddAcc" class="border-t">
              <td :colspan="colunasContas" class="text-center py-6 text-muted-foreground">
                {{ accountsCurrent.length ? 'Nenhuma conta corresponde aos filtros.' : 'Nenhuma conta neste departamento.' }}
              </td>
            </tr>

            <!-- add row: Plataforma e depois Conta (M-52). ML nasce com Clássico
                 e Premium, sem escolher tipo (M-53). -->
            <tr v-if="showAddAcc" class="border-t bg-blue-50/40 dark:bg-blue-900/10">
              <!-- M-93: as duas fixas têm fundo opaco com a mesma cor da linha por cima.
                   M-217: sem linhas verticais; só o traço de cima da linha.
                   M-572: a caixinha fica vazia (a conta ainda não existe); o ✓ e o × saíram
                   da coluna da lixeira (que saiu) e ficam ao lado do nome da conta. -->
              <td class="sticky left-0 z-[1] bg-background [background-image:linear-gradient(rgb(239_246_255/0.4),rgb(239_246_255/0.4))] dark:[background-image:linear-gradient(rgb(30_58_138/0.1),rgb(30_58_138/0.1))] px-2 py-1 w-[32px] min-w-[32px] max-w-[32px]" data-coluna-fixa="selecao" data-coluna="selecao"></td>
              <td class="sticky left-[32px] z-[1] bg-background [background-image:linear-gradient(rgb(239_246_255/0.4),rgb(239_246_255/0.4))] dark:[background-image:linear-gradient(rgb(30_58_138/0.1),rgb(30_58_138/0.1))] px-1 py-1 w-[100px] min-w-[100px] max-w-[100px]" data-coluna-fixa="plataforma">
                <select v-model="newAcc.platform" class="w-full text-xs border rounded px-1 py-1 bg-background">
                  <option v-for="p in PLATFORMS" :key="p.value" :value="p.value">{{ p.label }}</option>
                </select>
              </td>
              <td class="sticky left-[132px] z-[1] bg-background [background-image:linear-gradient(rgb(239_246_255/0.4),rgb(239_246_255/0.4))] dark:[background-image:linear-gradient(rgb(30_58_138/0.1),rgb(30_58_138/0.1))] px-1 py-1" data-coluna-fixa="conta">
                <div class="flex items-center gap-0.5">
                  <input
                    id="new-acc-name"
                    v-model="newAcc.name"
                    type="text"
                    placeholder="Conta"
                    class="min-w-0 flex-1 text-xs border rounded px-1.5 py-1 bg-background"
                    @keydown.enter="submitNewAcc"
                    @keydown.escape="showAddAcc = false"
                  />
                  <button class="shrink-0 p-1 text-emerald-600 hover:bg-emerald-50 rounded" title="Criar a conta" data-acao="criar-conta" :disabled="addingAcc" @click="submitNewAcc">
                    <Loader2 v-if="addingAcc" class="h-3 w-3 animate-spin" />
                    <Check v-else class="h-3 w-3" />
                  </button>
                  <button class="shrink-0 p-1 text-destructive hover:bg-destructive/10 rounded" title="Desistir" data-acao="desistir-conta" @click="showAddAcc = false">
                    <X class="h-3 w-3" />
                  </button>
                </div>
              </td>
              <template v-for="col in colunasContasNaTela" :key="col.chave">
              <td v-if="col.chave === 'kit'" class="px-1 py-1">
                <input
                  v-model.number="newAcc.kit_number"
                  type="text" inputmode="numeric"
                  class="w-full text-xs border rounded px-1 py-1 bg-background text-center"
                  data-campo="novo-kit"
                />
              </td>
              <!-- ML: a comissão de cada tipo é a usual da categoria (Clássico · Premium). -->
              <template v-else-if="col.chave === 'comissao'">
              <td
                v-if="newAcc.platform === 'mercadolivre'"
                class="px-1 py-1 text-center text-xs text-muted-foreground whitespace-nowrap"
                title="Comissão com que a conta nasce (Clássico · Premium), a usual da categoria. Depois, clique na Comissão da conta para mudar."
                data-campo="nova-comissao-ml"
              >{{ comissaoPadraoMl(department) }}</td>
              <td v-else class="px-1 py-1">
                <input
                  v-model="newAcc.commission"
                  type="text" inputmode="decimal"
                  placeholder="11"
                  class="w-full text-xs border rounded px-1 py-1 bg-background text-center"
                  data-campo="nova-comissao"
                  @keydown.enter="submitNewAcc"
                />
              </td>
              </template>
              <template v-else-if="col.chave === 'margem-frete'">
              <td v-for="i in nTiposAba * 2" :key="i" class="text-center text-xs text-muted-foreground">—</td>
              </template>
              <!-- As outras (Catálogo ML, Salvado, Equipe e as anotações): definidas depois, na linha criada. -->
              <td v-else class="text-center text-xs text-muted-foreground">—</td>
              </template>
            </tr>

            <!-- data rows grouped by platform: a ordem vem de accountsGrouped
                 (plataformas na ordem fixa, contas A–Z). M-217: sem a linha de
                 subtítulo do grupo ("AMAZON · 5 CONTA(S)"); cada linha só com o
                 traço de cima (border-t), de ponta a ponta. -->
            <template v-for="group in accountsGrouped" :key="group.platform">
              <template v-for="acc in group.rows" :key="acc.id">
              <tr class="group/linha border-t">
              <!-- M-572: a caixinha de seleção (1ª coluna, fixa; só marca: não edita nem abre
                   nada). Na ML, uma por conta (a linha do Clássico, que vale pelo par). -->
              <td class="sticky left-0 z-[1] bg-background px-2 py-1 text-center w-[32px] min-w-[32px] max-w-[32px]" data-coluna-fixa="selecao" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selecaoContas" :item="acc" />
              </td>
              <!-- plataforma (M-52: primeira coluna, à esquerda). Conta ML com
                   Clássico e Premium não troca de plataforma por aqui; conta ML
                   sem par (só um tipo) mostra o tipo ao lado de "ML". -->
              <!-- M-93: fixa à esquerda (sticky, 100px); fundo opaco — o verde de
                   "gravado" é o opaco equivalente e o realce da linha vem por cima. -->
              <td
                class="px-2 py-1.5 text-xs text-left whitespace-nowrap sticky left-[32px] z-[1] w-[100px] min-w-[100px] max-w-[100px]"
                :class="[
                  isFlashed(acc.id, 'platform') ? 'bg-emerald-50 dark:bg-emerald-950' : 'bg-background',
                  {
                    'cursor-pointer': !parDe(acc),
                    'ring-2 ring-blue-500 ring-inset': isEditing(acc.id, 'platform'),
                    'ring-1 ring-destructive ring-inset': erroPlataforma?.id === acc.id && !isEditing(acc.id, 'platform'),
                  },
                ]"
                :title="parDe(acc) ? 'Conta do ML com Clássico e Premium (as duas colunas na tela Vendas)' : undefined"
                data-coluna-fixa="plataforma"
                data-coluna-plataforma
                @click="!isEditing(acc.id, 'platform') && !parDe(acc) && startEditAccount(acc, 'platform')"
              >
                <select
                  v-if="isEditing(acc.id, 'platform')"
                  :ref="setEditInputRef"
                  v-model="editValue"
                  class="w-full text-xs bg-transparent outline-none"
                  @blur="commitEditAccount"
                  @change="commitEditAccount"
                  @keydown.escape.prevent="cancelEdit"
                >
                  <option v-for="p in plataformasDaTroca(acc)" :key="p.value" :value="p.value">{{ p.label }}</option>
                </select>
                <template v-else>
                  <span>{{ platformLabel(acc.platform) }}</span>
                  <span v-if="tipoDaContaSolta(acc)" class="ml-1" data-tipo-conta-solta>{{ tipoDaContaSolta(acc) }}</span>
                </template>
                <p
                  v-if="erroPlataforma?.id === acc.id"
                  class="mt-0.5 whitespace-normal text-[11px] leading-snug text-destructive"
                  role="alert"
                  data-erro-plataforma
                >{{ erroPlataforma?.mensagem }}</p>
              </td>
              <!-- conta (o nome, como está cadastrado; M-52: segunda coluna).
                   M-93: fixa à esquerda, encostada na Plataforma (left-[100px]; M-572: left-[132px],
                   depois da caixinha). A
                   janela de Slots sai daqui de dentro: com ela aberta a célula sobe
                   (z-[9], abaixo do cabeçalho) para a janela não ficar por baixo
                   das colunas fixas das linhas de baixo. -->
              <td
                class="px-2 py-1.5 text-xs text-left sticky left-[132px]"
                :class="[
                  slotPopoverAccountId === acc.id ? 'z-[9]' : 'z-[1]',
                  isFlashed(acc.id, 'name') ? 'bg-emerald-50 dark:bg-emerald-950' : 'bg-background',
                  { 'ring-2 ring-blue-500 ring-inset': isEditing(acc.id, 'name') },
                ]"
                data-coluna-fixa="conta"
              >
                <input
                  v-if="isEditing(acc.id, 'name')"
                  :ref="setEditInputRef"
                  v-model="editValue"
                  type="text"
                  class="w-full text-xs bg-transparent outline-none"
                  @blur="commitEditAccount"
                  @keydown.enter.prevent="commitEditAccount"
                  @keydown.escape.prevent="cancelEdit"
                />
                <div v-else class="flex items-center gap-1 group/acc">
                  <span
                    class="cursor-pointer flex-1 truncate"
                    @click="startEditAccount(acc, 'name')"
                  >{{ acc.name }}<Check v-if="isFlashed(acc.id, 'name')" class="inline h-3 w-3 ml-1 text-emerald-600" /></span>
                  <button
                    v-if="canEditContas"
                    class="opacity-0 group-hover/acc:opacity-100 text-muted-foreground hover:text-foreground p-0.5 rounded"
                    title="Vincular segmento aos slots de margem/frete"
                    @click.stop="openSlotPopover(acc)"
                  >
                    <Tags class="h-3 w-3" />
                  </button>
                </div>
                <!-- slot↔segment editor popover (per-account) -->
                <div
                  v-if="slotPopoverAccountId === acc.id"
                  class="absolute left-0 top-full mt-1 z-30 w-72 rounded-md border bg-background shadow-lg p-3 text-left"
                  @click.stop
                >
                  <div class="text-xs font-semibold mb-2">
                    Slots desta conta · {{ DEPARTMENTS.find(d => d.value === acc.department)?.label }}
                  </div>
                  <div class="space-y-1.5 max-h-80 overflow-y-auto">
                    <!-- Os 5 de sempre, ou até 10 quando a aba tem mais categorias (M-93). -->
                    <div v-for="i in slotPopoverValues.length" :key="i">
                      <div class="flex items-center gap-2">
                        <span class="text-[10px] text-muted-foreground w-12 shrink-0">
                          slot{{ i }}<br/>
                          <span class="opacity-70">m{{ i }}/f{{ i }}</span>
                        </span>
                        <select
                          v-model="slotPopoverValues[i - 1]"
                          class="flex-1 text-xs border rounded px-1.5 py-1 bg-background"
                        >
                          <option :value="null">— sem vínculo —</option>
                          <option
                            v-for="seg in segmentChildrenFor(acc)"
                            :key="seg.id"
                            :value="seg.id"
                          >{{ seg.name }}</option>
                        </select>
                      </div>
                      <!-- Conta ML com par: Clássico e Premium com slots diferentes aqui. -->
                      <p
                        v-if="slotPopoverDiferentes[i - 1]"
                        class="pl-14 pt-0.5 text-[10px] leading-snug text-amber-700 dark:text-amber-400"
                        data-aviso-slot-diferente
                      >Clássico e Premium estão diferentes neste campo; se você mudar, o novo valor vale para os dois.</p>
                    </div>
                  </div>
                  <p v-if="slotPopoverError" class="text-[10px] text-red-600 mt-1.5">{{ slotPopoverError }}</p>
                  <div class="flex justify-end gap-1 pt-2 mt-2 border-t">
                    <button class="text-xs px-2 py-1 rounded hover:bg-muted" @click="closeSlotPopover">Cancelar</button>
                    <button
                      class="text-xs px-2 py-1 rounded bg-primary text-primary-foreground hover:opacity-90 disabled:opacity-50"
                      :disabled="slotPopoverSaving"
                      @click="saveSlotPopover(acc.id)"
                    >
                      {{ slotPopoverSaving ? 'salvando…' : 'salvar' }}
                    </button>
                  </div>
                </div>
              </td>
              <template v-for="col in colunasContasNaTela" :key="col.chave">
              <!-- Catálogo ML (M-54; M-585, 07/12/2026): uma caixinha igual à da
                   seleção da linha, no centro. Marcada = catálogo ligado. Marcar liga
                   na hora; desmarcar pede confirmação (apaga os preços fixados à mão e
                   as margens próprias). Conta que não é do ML: desmarcada e travada.
                   O ADM vê "Margens" ao passar o mouse na conta marcada (à direita, em
                   posição absoluta: a caixinha não sai do centro). -->
              <td
                v-if="col.chave === 'catalogo'"
                class="relative px-1 py-1 text-center text-xs group/catalogo"
                :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, 'catalogo') }"
                data-coluna-catalogo
              >
                <input
                  type="checkbox"
                  class="size-4 align-middle accent-primary"
                  :class="caixaCatalogoTravada(acc) ? 'cursor-not-allowed' : 'cursor-pointer'"
                  :checked="catalogoMarcadoNaTela(acc)"
                  :disabled="caixaCatalogoTravada(acc)"
                  :title="dicaCaixaCatalogo(acc)"
                  :aria-label="`Catálogo ML de ${acc.name}`"
                  data-caixa-catalogo
                  data-campo="catalogo"
                  @change="alternarCaixaCatalogo(acc, $event)"
                />
                <button
                  v-if="podeAbrirMargensCatalogo(acc)"
                  type="button"
                  class="absolute right-1 top-1/2 -translate-y-1/2 text-[11px] font-medium text-foreground opacity-0 group-hover/catalogo:opacity-100 focus:opacity-100 hover:underline"
                  title="Margens próprias do catálogo desta conta"
                  data-acao="margens-catalogo"
                  @click.stop="abrirMargensCatalogo(acc)"
                >Margens</button>
              </td>
              <!-- Salvado (M-586, 07/12/2026): a caixinha igual à da seleção, no
                   centro. Grava na hora (no ML, Clássico e Premium juntos), sem
                   janela; trava durante a gravação; sem a permissão de editar
                   Contas, travada. -->
              <td
                v-else-if="col.chave === 'salvado'"
                class="px-1 py-1 text-center text-xs"
                :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, 'exige_anuncio_salvado') }"
                data-coluna-salvado
              >
                <input
                  type="checkbox"
                  class="size-4 align-middle accent-primary"
                  :class="caixaSalvadoTravada(acc) ? 'cursor-not-allowed' : 'cursor-pointer'"
                  :checked="salvadoMarcadoNaTela(acc)"
                  :disabled="caixaSalvadoTravada(acc)"
                  :title="dicaCaixaSalvado(acc)"
                  :aria-label="`Salvado de ${acc.name}`"
                  data-caixa-salvado
                  data-campo="exige_anuncio_salvado"
                  @change="alternarCaixaSalvado(acc, $event)"
                />
              </td>
              <!-- equipe: só leitura (vem da equipe de vendas da loja) -->
              <td
                v-else-if="col.chave === 'equipe'"
                class="px-2 py-1.5 text-xs text-center whitespace-nowrap"
                data-coluna-equipe
              >{{ rotuloEquipes(acc) }}</td>
              <!-- kit, comissão e pares marg/frete: só ADM (M-10) -->
              <!-- kit -->
              <td
                v-else-if="col.chave === 'kit'"
                class="px-2 py-1.5 text-xs cursor-pointer text-center"
                :class="{ 'ring-2 ring-blue-500 ring-inset bg-background': isEditing(acc.id, 'kit_number') }"
                @click="!isEditing(acc.id, 'kit_number') && startEditAccount(acc, 'kit_number')"
              >
                <input
                  v-if="isEditing(acc.id, 'kit_number')"
                  :ref="setEditInputRef"
                  v-model="editValue"
                  type="text" inputmode="numeric"
                  class="w-full text-xs bg-transparent outline-none text-center"
                  @blur="commitEditAccount"
                  @keydown.enter.prevent="commitEditAccount"
                  @keydown.escape.prevent="cancelEdit"
                />
                <span v-else>{{ acc.kit_number }}</span>
              </td>
              <!-- comissão. Conta ML com par (M-53): "14% · 19%" (Clássico · Premium);
                   clicar abre a janelinha "ML forpaper" e só grava no Salvar. -->
              <td
                v-else-if="col.chave === 'comissao' && parDe(acc)"
                class="px-1 py-1 text-xs text-center whitespace-nowrap"
                :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, 'commission') }"
                data-comissao-ml
              >
                <PopoverRoot :open="comissaoMlId === acc.id" @update:open="alternarJanelaComissao(acc, $event)">
                  <PopoverTrigger as-child>
                    <button
                      type="button"
                      class="rounded px-1 py-0.5 text-xs hover:bg-muted"
                      data-acao="comissao-ml"
                      title="Comissão do Clássico · do Premium — clique para mudar"
                    >{{ textoComissaoPar(parDe(acc)!) }}</button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="start"
                      :side-offset="4"
                      :collision-padding="8"
                      data-janela-comissao-ml
                      class="z-[70] w-52 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
                    >
                      <div class="px-1 pb-2 text-xs font-bold">{{ tituloConta(acc) }}</div>
                      <div
                        v-for="t in TIPOS_COMISSAO_ML"
                        :key="t.chave"
                        class="flex items-center justify-between gap-2 px-1 py-0.5"
                      >
                        <label :for="`comissao-ml-${t.chave}`">{{ t.rotulo }}</label>
                        <span class="inline-flex items-center gap-1">
                          <input
                            :id="`comissao-ml-${t.chave}`"
                            v-model="comissaoMlValores[t.chave]"
                            type="text"
                            inputmode="decimal"
                            class="h-6 w-14 rounded border bg-background px-1 text-right text-xs"
                            :disabled="comissaoMlSalvando"
                            :data-campo="`comissao-ml-${t.chave}`"
                            @keydown.enter.prevent="salvarComissaoMl()"
                          />
                          <span class="text-muted-foreground">%</span>
                        </span>
                      </div>
                      <p v-if="comissaoMlErro" class="px-1 pt-1 text-[11px] leading-snug text-destructive" role="alert">
                        {{ comissaoMlErro }}
                      </p>
                      <div class="mt-2 flex justify-end gap-2 border-t px-1 pt-2">
                        <button
                          type="button"
                          class="btn btn-sm h-7 py-0"
                          :disabled="comissaoMlSalvando"
                          @click="fecharComissaoMl()"
                        >Cancelar</button>
                        <button
                          type="button"
                          class="btn btn-sm btn-primary h-7 py-0"
                          :disabled="comissaoMlSalvando"
                          data-acao="salvar-comissao-ml"
                          @click="salvarComissaoMl()"
                        >{{ comissaoMlSalvando ? 'Salvando…' : 'Salvar' }}</button>
                      </div>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
              </td>
              <!-- as outras (e conta ML sem par): clique e digite, como antes -->
              <td
                v-else-if="col.chave === 'comissao'"
                class="px-2 py-1.5 text-xs cursor-pointer text-center"
                :class="{
                  'ring-2 ring-blue-500 ring-inset bg-background': isEditing(acc.id, 'commission'),
                  'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, 'commission'),
                }"
                @click="!isEditing(acc.id, 'commission') && startEditAccount(acc, 'commission')"
              >
                <input
                  v-if="isEditing(acc.id, 'commission')"
                  :ref="setEditInputRef"
                  v-model="editValue"
                  type="text" inputmode="decimal"
                  class="w-full text-xs bg-transparent outline-none text-center"
                  @blur="commitEditAccount"
                  @keydown.enter.prevent="commitEditAccount"
                  @keydown.escape.prevent="cancelEdit"
                />
                <span v-else>{{ fmtCommission(acc.commission) }}</span>
              </td>
              <!-- pares marg/frete: um por tipo ativo da aba -->
              <template v-else-if="col.chave === 'margem-frete'">
              <template v-for="t in nTiposAba" :key="t">
                <td
                  class="px-2 py-1.5 text-xs cursor-pointer text-center"
                  :class="{
                    'ring-2 ring-blue-500 ring-inset bg-background': isEditing(acc.id, `margin${t}`),
                    'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, `margin${t}`),
                  }"
                  @click="!isEditing(acc.id, `margin${t}`) && startEditAccount(acc, `margin${t}`)"
                >
                  <input
                    v-if="isEditing(acc.id, `margin${t}`)"
                    :ref="setEditInputRef"
                    v-model="editValue"
                    type="text" inputmode="decimal"
                    class="w-full text-xs bg-transparent outline-none text-center"
                    @blur="commitEditAccount"
                    @keydown.enter.prevent="commitEditAccount"
                    @keydown.escape.prevent="cancelEdit"
                  />
                  <span v-else>{{ fmtMargin((acc as any)[`margin${t}`]) }}</span>
                </td>
                <td
                  class="px-2 py-1.5 text-xs cursor-pointer text-center"
                  :class="{
                    'ring-2 ring-blue-500 ring-inset bg-background': isEditing(acc.id, `shipping${t}`),
                    'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, `shipping${t}`),
                  }"
                  @click="!isEditing(acc.id, `shipping${t}`) && startEditAccount(acc, `shipping${t}`)"
                >
                  <input
                    v-if="isEditing(acc.id, `shipping${t}`)"
                    :ref="setEditInputRef"
                    v-model="editValue"
                    type="text" inputmode="numeric"
                    class="w-full text-xs bg-transparent outline-none text-center"
                    @blur="commitEditAccount"
                    @keydown.enter.prevent="commitEditAccount"
                    @keydown.escape.prevent="cancelEdit"
                  />
                  <span v-else>{{ fmtShipping((acc as any)[`shipping${t}`]) }}</span>
                </td>
              </template>
              </template>
              <template v-else>
              <!-- afiliado / desconto / ads / custo total / margem mínima / obs (M-55/M-56/M-85) -->
              <template v-for="f in col.campos" :key="`c-${f.key}`">
                <!-- Campos próprios (%): caixinha de 34×24px, 12px, número no meio e
                     "%" ao lado, sempre à mostra; gravam ao sair ou com Enter. Custo
                     total e Margem mínima: só o ADM muda (o Custo total os outros veem
                     travado; a Margem mínima eles nem veem). Com a Margem mínima
                     preenchida (M-86) o Custo total é calculado e fica travado para
                     todos, em cinza. Recusa do Custo total (M-56): borda vermelha e o
                     aviso do servidor junto do campo. Custo total calculado abaixo de
                     Desconto + o maior entre Afiliado e Ads (M-86/M-94): borda vermelha e o aviso até
                     alguém corrigir. -->
                <td
                  v-if="f.tipo"
                  class="relative px-1 py-1 text-center w-[62px] min-w-[62px]"
                  :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, f.key) }"
                >
                  <div class="flex items-center justify-center gap-0.5">
                    <input
                      :value="textoAnotacao(acc, f)"
                      type="text"
                      inputmode="decimal"
                      maxlength="6"
                      :readonly="anotacaoTravada(acc, f)"
                      class="h-6 w-[34px] min-w-0 rounded border bg-transparent px-0.5 text-center text-xs"
                      :class="[
                        anotacaoTravada(acc, f) ? 'cursor-default' : 'focus:bg-background',
                        estourouCustoTotal(acc, f.key) || avisoNoCampo(acc, f)
                          ? 'border-destructive ring-1 ring-destructive'
                          : anotacaoTravada(acc, f) ? 'border-transparent' : 'border-transparent focus:border-input',
                      ]"
                      :title="tituloAnotacao(acc, f)"
                      :data-campo="`conta-${f.key}`"
                      @blur="gravarAnotacao(acc, f, $event)"
                      @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
                      @keydown.escape.prevent="desfazerAnotacao(acc, f, $event)"
                    />
                    <span class="text-xs">%</span>
                  </div>
                  <div
                    v-if="estourouCustoTotal(acc, f.key)"
                    class="absolute left-0 top-full z-20 mt-0.5 flex w-60 items-start gap-1 rounded border border-destructive/50 bg-background px-2 py-1 text-left text-[11px] leading-snug text-destructive shadow-md"
                    role="alert"
                    data-aviso-custo-total
                  >
                    <span class="flex-1">{{ estourouCustoTotal(acc, f.key) }}</span>
                    <button
                      type="button"
                      class="shrink-0 text-muted-foreground hover:text-foreground"
                      title="Fechar o aviso"
                      @click="erroCustoTotal = null"
                    ><X class="h-3 w-3" /></button>
                  </div>
                  <div
                    v-else-if="avisoAberto(acc, f)"
                    class="absolute left-0 top-full z-20 mt-0.5 flex w-60 items-start gap-1 rounded border border-destructive/50 bg-background px-2 py-1 text-left text-[11px] leading-snug text-destructive shadow-md"
                    role="alert"
                    data-aviso-custo-total-abaixo
                  >
                    <span class="flex-1">{{ avisoAberto(acc, f) }}</span>
                    <button
                      type="button"
                      class="shrink-0 text-muted-foreground hover:text-foreground"
                      title="Fechar o aviso (a borda vermelha fica até corrigir)"
                      @click="fecharAvisoCustoTotal(acc)"
                    ><X class="h-3 w-3" /></button>
                  </div>
                </td>
                <!-- Ads (M-12/M-55): a caixinha com o % Geral (vazia sem %) abre o
                     painel da conta; não se digita na tabela. Quem não edita Contas
                     abre e só vê. O botão é "flex" com a largura da célula (M-60),
                     igual ao invólucro dos outros campos: assim a caixinha vazia não
                     sobe nem deixa a linha mais alta. M-99: conta em Produto
                     mostra "(!)" vermelho e negrito na caixinha (pelo modoAds,
                     o mesmo da janela); só o texto muda de cor.
                     M-237 (02/12/2026): como os outros % da Contas, texto simples (sem
                     caixinha nem fundo branco, a linha com o mouse fica inteira); a borda
                     aparece com o mouse em cima do botão e a caixinha só com a janela
                     aberta. Tamanho igual (a borda fica, transparente). -->
                <td
                  v-else-if="f.key === 'ads'"
                  class="px-1 py-1 text-center w-[62px] min-w-[62px]"
                  :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, 'ads') }"
                >
                  <PopoverRoot @update:open="abrirOuFecharAds">
                    <PopoverTrigger as-child>
                      <button
                        type="button"
                        class="group/ads flex w-full items-center justify-center gap-0.5"
                        data-acao="ads"
                        :data-ads-botao="acc.id"
                        :title="adsErro ? 'O Ads não carregou — recarregue a página.' : tituloBotaoAds(adsDa(acc.id))"
                      >
                        <span
                          class="inline-flex h-6 w-[34px] items-center justify-center rounded border border-transparent bg-transparent text-xs group-hover/ads:border-input group-data-[state=open]/ads:border-input group-data-[state=open]/ads:bg-background"
                          :class="{ 'font-bold text-red-600 dark:text-red-400': ads && modoAds(adsDa(acc.id)) === 'produto' }"
                          data-ads-caixa
                        >{{ ads && modoAds(adsDa(acc.id)) === 'produto' ? '(!)' : ads && pctGeralAds(adsDa(acc.id)) != null ? fmtPct(pctGeralAds(adsDa(acc.id))!) : '' }}</span>
                        <span class="text-xs">%</span>
                      </button>
                    </PopoverTrigger>
                    <PopoverPortal>
                      <PopoverContent
                        side="bottom"
                        align="start"
                        :side-offset="4"
                        :collision-padding="8"
                        data-menu-ads
                        :data-ads-painel="acc.id"
                        class="z-[70] w-[40rem] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
                        @pointerdown="fecharMenuCategoriaAdsFora"
                      >
                        <!-- M-57: título = plataforma + conta (12px, negrito). M-78:
                             logo abaixo, a linha das caixas Geral | Produto (um ou
                             outro) com um traço fino embaixo; com Geral, o cabeçalho e
                             a linha "Todos os produtos"; com Produto, a busca, o
                             cabeçalho e a lista. Cabeçalho, Geral e lista reservam a
                             mesma faixa da barra de rolagem (scrollbar-gutter), para as
                             colunas baterem. M-79: janela de 40rem e a coluna
                             "Categoria de venda" depois do nome, na mesma grade. -->
                        <div class="px-1 pb-1 text-xs font-bold" data-ads-titulo>{{ tituloConta(acc) }}</div>
                        <div v-if="!ads" class="px-1 py-1 text-muted-foreground">
                          {{ adsErro ? 'O Ads não carregou — recarregue a página.' : 'carregando o Ads…' }}
                        </div>
                        <!-- `c` = o Ads desta conta (alias para o template; nada até carregar). -->
                        <template v-for="c in ads ? [adsDa(acc.id)] : []" :key="acc.id">
                          <!-- M-78: Geral e Produto lado a lado. M-79/M-80: com Produto
                               marcado, nesta mesma linha, depois de um traço fino, o
                               filtro "Categoria de venda ▾" e a caixinha "Ads". -->
                          <div
                            class="flex flex-wrap items-center gap-x-4 gap-y-1 border-b px-1 pb-1.5"
                            data-ads-modo
                          >
                            <label class="flex cursor-pointer items-center gap-1.5">
                              <input
                                type="checkbox"
                                class="size-3.5"
                                :class="{ 'ring-1 ring-destructive': erroAdsEm(acc.id, 'geral:ads_geral_ligada', true) }"
                                data-campo="ads-geral-ligada"
                                :checked="modoAds(c) === 'geral'"
                                :disabled="!podeEditarAds"
                                @change="trocarModoAds(acc.id, 'geral')"
                              />
                              Geral
                            </label>
                            <label class="flex cursor-pointer items-center gap-1.5">
                              <input
                                type="checkbox"
                                class="size-3.5"
                                :class="{ 'ring-1 ring-destructive': erroAdsEm(acc.id, 'geral:ads_por_produto_ligada', true) }"
                                data-campo="ads-por-produto-ligada"
                                :checked="modoAds(c) === 'produto'"
                                :disabled="!podeEditarAds"
                                @change="trocarModoAds(acc.id, 'produto')"
                              />
                              Produto
                            </label>
                            <!-- M-79 + M-80: filtros só da tela (não gravam; quem só vê
                                 também usa). O menu de categorias é só caixinha + nome e
                                 abre dentro da própria janela, para não fechar a janela
                                 de Ads. -->
                            <template v-if="modoAds(c) === 'produto'">
                              <span class="h-4 w-px bg-border" aria-hidden="true"></span>
                              <div class="relative" data-filtro-ads-categoria>
                                <button
                                  type="button"
                                  class="inline-flex h-6 items-center gap-1 rounded border bg-background px-2 text-xs hover:bg-muted"
                                  :class="{ 'border-blue-400 font-medium': filtroCategoriaAds.length }"
                                  data-campo="ads-filtro-categoria"
                                  title="Mostrar só os produtos das categorias de venda marcadas"
                                  :aria-expanded="menuCategoriaAdsAberto"
                                  @click="menuCategoriaAdsAberto = !menuCategoriaAdsAberto"
                                >
                                  {{ filtroCategoriaAds.length ? `Categoria de venda · ${filtroCategoriaAds.length}` : 'Categoria de venda' }}
                                  <ChevronDown class="h-3 w-3" />
                                </button>
                                <div
                                  v-if="menuCategoriaAdsAberto"
                                  class="absolute left-0 top-full z-10 mt-1 max-h-64 w-48 overflow-y-auto rounded-md border bg-background p-1 shadow-lg"
                                  data-menu-ads-categoria
                                >
                                  <label
                                    v-for="cat in ads?.categorias ?? []"
                                    :key="cat.id"
                                    class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 hover:bg-muted/50"
                                  >
                                    <input
                                      type="checkbox"
                                      class="size-3.5"
                                      :checked="filtroCategoriaAds.includes(cat.id)"
                                      :data-campo="`ads-filtro-categoria-${cat.id}`"
                                      @change="alternarCategoriaAds(cat.id)"
                                    />
                                    <span class="truncate">{{ cat.name }}</span>
                                  </label>
                                </div>
                              </div>
                              <label
                                class="flex cursor-pointer items-center gap-1.5"
                                title="Mostrar só os produtos com Ads nesta conta (% próprio ou gasto por dia)"
                              >
                                <input
                                  type="checkbox"
                                  class="size-3.5"
                                  data-campo="ads-filtro-so-com-ads"
                                  :checked="soComAds"
                                  @change="alternarFiltroAds"
                                />
                                Ads
                              </label>
                            </template>
                          </div>
                          <p
                            v-if="erroAdsDoModo(acc.id)"
                            class="px-1 pt-1 text-[11px] leading-snug text-destructive"
                            role="alert"
                            data-aviso-custo-total
                          >{{ erroAdsDoModo(acc.id) }}</p>
                          <div
                            v-if="modoAds(c) === 'geral'"
                            class="overflow-hidden px-1 pt-1 [scrollbar-gutter:stable]"
                          >
                            <!-- M-79: a mesma grade do Produto; a Geral não tem
                                 categoria de venda (coluna vazia). -->
                            <div
                              class="grid grid-cols-[minmax(0,1fr)_6rem_5rem_4rem_6rem] items-end gap-x-2 pb-0.5 text-[11px] font-semibold leading-[14px] text-muted-foreground"
                              data-ads-cabecalho
                            >
                              <span></span>
                              <span></span>
                              <span class="text-right">Pode gastar (%)</span>
                              <span class="text-right">ROAS mínimo</span>
                              <span class="text-right">Gasto por dia (R$)</span>
                            </div>
                            <div
                              class="grid grid-cols-[minmax(0,1fr)_6rem_5rem_4rem_6rem] items-center gap-x-2 py-0.5"
                              data-ads-geral
                            >
                              <span class="truncate">Todos os produtos</span>
                              <span></span>
                              <span class="inline-flex items-center justify-end gap-0.5">
                                <input
                                  type="text"
                                  inputmode="decimal"
                                  class="h-6 w-12 border rounded px-1 text-right text-xs bg-background disabled:opacity-60"
                                  :class="{ 'border-destructive ring-1 ring-destructive': erroAdsEm(acc.id, 'geral:pode_gastar_pct') }"
                                  data-campo="ads-pct"
                                  :data-ads-conta="acc.id"
                                  data-ads-campo="pode_gastar_pct"
                                  :value="c.pode_gastar_pct == null ? '' : fmtPct(c.pode_gastar_pct)"
                                  :disabled="!podeEditarAds"
                                  @change="gravarCampoAds"
                                />
                                %
                              </span>
                              <span class="text-right text-muted-foreground" data-ads-roas-minimo>
                                {{ fmtRoas(roasMinimo(c.pode_gastar_pct)) }}
                              </span>
                              <input
                                type="text"
                                inputmode="decimal"
                                class="h-6 w-full border rounded px-1 text-right text-xs bg-background disabled:opacity-60"
                                :class="{ 'border-destructive ring-1 ring-destructive': erroAdsEm(acc.id, 'geral:gasto_dia') }"
                                data-campo="ads-gasto-dia"
                                :data-ads-conta="acc.id"
                                data-ads-campo="gasto_dia"
                                :value="fmtGasto(c.gasto_dia)"
                                :disabled="!podeEditarAds"
                                @change="gravarCampoAds"
                              />
                            </div>
                            <p
                              v-if="erroAdsDaLinhaGeral(acc.id)"
                              class="pb-1 text-[11px] leading-snug text-destructive"
                              role="alert"
                              data-aviso-custo-total
                            >{{ erroAdsDaLinhaGeral(acc.id) }}</p>
                          </div>
                          <template v-else-if="modoAds(c) === 'produto'">
                          <div class="px-1 pb-1 pt-1">
                            <div class="relative">
                              <Search class="absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-muted-foreground" />
                              <input
                                v-model="buscaAdsProduto"
                                placeholder="Buscar produto por SKU ou nome…"
                                class="h-6 w-full border rounded pl-6 pr-2 text-xs bg-background"
                                data-campo="ads-busca-produto"
                              />
                            </div>
                          </div>
                          <div class="max-h-64 overflow-x-auto overflow-y-auto px-1 pb-1 [scrollbar-gutter:stable]" data-lista-ads-produto>
                            <!-- M-79: "Categoria de venda" logo depois do Produto. -->
                            <div
                              class="sticky top-0 z-10 grid w-max min-w-full items-end gap-x-2 bg-background pb-0.5 text-[11px] font-bold leading-[14px] text-muted-foreground"
                              :style="estiloListaAds"
                              data-ads-cabecalho-produto
                            >
                              <span>Produto</span>
                              <span>Categoria de venda</span>
                              <span class="text-right">Pode gastar (%)</span>
                              <span class="text-right">ROAS mínimo</span>
                              <span class="text-right">Gasto por dia (R$)</span>
                            </div>
                            <template v-for="p in produtosDoAds(c)" :key="p.id">
                              <div
                                class="grid w-max min-w-full items-center gap-x-2 py-0.5 text-xs"
                                :style="estiloListaAds"
                                :data-ads-produto-linha="p.id"
                              >
                                <span class="whitespace-nowrap text-left" :title="`${p.sku} — ${p.name}`">{{ p.name }}</span>
                                <span
                                  class="truncate text-muted-foreground"
                                  :title="p.categoria?.name ?? ''"
                                  data-ads-categoria
                                >{{ p.categoria?.name ?? '' }}</span>
                                <span class="inline-flex items-center justify-end gap-0.5">
                                  <input
                                    type="text"
                                    inputmode="decimal"
                                    class="h-6 w-12 border rounded px-1 text-right text-xs bg-background disabled:opacity-60"
                                    :class="{ 'border-destructive ring-1 ring-destructive': erroAdsEm(acc.id, `produto:${p.id}:pode_gastar_pct`) }"
                                    placeholder="—"
                                    :value="c.produtos[p.id]?.pode_gastar_pct == null ? '' : fmtPct(c.produtos[p.id].pode_gastar_pct!)"
                                    :data-ads-conta="acc.id"
                                    data-ads-campo="pode_gastar_pct"
                                    :data-ads-produto="p.id"
                                    :disabled="!podeEditarAds"
                                    @change="gravarCampoAds"
                                  />
                                  %
                                </span>
                                <span class="text-right text-muted-foreground" data-ads-roas-produto>
                                  {{ fmtRoas(roasMinimo(pctDoProdutoAds(c, p.id))) }}
                                </span>
                                <input
                                  type="text"
                                  inputmode="decimal"
                                  class="h-6 w-full border rounded px-1 text-right text-xs bg-background disabled:opacity-60"
                                  :class="{ 'border-destructive ring-1 ring-destructive': erroAdsEm(acc.id, `produto:${p.id}:gasto_dia`) }"
                                  :value="fmtGasto(c.produtos[p.id]?.gasto_dia)"
                                  :data-ads-conta="acc.id"
                                  data-ads-campo="gasto_dia"
                                  :data-ads-produto="p.id"
                                  :disabled="!podeEditarAds"
                                  @change="gravarCampoAds"
                                />
                              </div>
                              <p
                                v-if="erroAdsEm(acc.id, `produto:${p.id}:`, true)"
                                class="pb-1 text-[11px] leading-snug text-destructive"
                                role="alert"
                                data-aviso-custo-total
                              >{{ erroAdsEm(acc.id, `produto:${p.id}:`, true) }}</p>
                            </template>
                            <p v-if="!produtosDoAds(c).length" class="py-1 text-muted-foreground">
                              {{ textoListaAdsVazia(c) }}
                            </p>
                          </div>
                          </template>
                          <!-- M-62: sem a frase do rodapé (nem a linha dela); a lista vai até o fim. -->
                        </template>
                      </PopoverContent>
                    </PopoverPortal>
                  </PopoverRoot>
                </td>
                <td
                  v-else
                  class="px-2 py-1.5 text-xs cursor-pointer text-left max-w-[260px]"
                  :class="{
                    'ring-2 ring-blue-500 ring-inset bg-background': isEditing(acc.id, f.key),
                    'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(acc.id, f.key),
                  }"
                  @click="!isEditing(acc.id, f.key) && startEditAccount(acc, f.key)"
                >
                  <input
                    v-if="isEditing(acc.id, f.key)"
                    :ref="setEditInputRef"
                    v-model="editValue"
                    type="text"
                    class="w-full text-xs bg-transparent outline-none"
                    @blur="commitEditAccount"
                    @keydown.enter.prevent="commitEditAccount"
                    @keydown.escape.prevent="cancelEdit"
                  />
                  <span v-else>
                    {{ (acc as any)[f.key] || '—' }}
                  </span>
                </td>
              </template>
              </template>
              </template>
              </tr>
              </template>
            </template>
          </tbody>
        </table>
      </div>
      <!-- M-585 (07/12/2026): a confirmação de desligar o Catálogo ML (no lugar do
           confirm() do navegador) e a janela das margens próprias do catálogo (só
           ADM). Fechar no canto superior direito; título 16px/600; texto 12px;
           botões de 28px com raio 8px. Cancelar, Fechar, Esc e clique fora não
           mudam nada. -->
      <Teleport to="body">
        <div
          v-if="contaCatalogoDesligar"
          class="fixed inset-0 z-[75] flex items-center justify-center bg-black/40 p-4"
          @click.self="cancelarDesligarCatalogo"
        >
          <div
            class="relative w-full max-w-[440px] rounded-[8px] border-[0.75px] border-border bg-background p-4 shadow-xl"
            role="dialog"
            aria-modal="true"
            aria-labelledby="catalogo-desligar-titulo"
            data-janela-desligar-catalogo
          >
            <button
              type="button"
              class="absolute right-2 top-2 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
              aria-label="Fechar"
              title="Fechar"
              data-acao="desligar-catalogo-fechar"
              @click="cancelarDesligarCatalogo"
            ><X class="size-4" /></button>
            <h2 id="catalogo-desligar-titulo" class="pr-6 text-[16px] font-semibold leading-snug text-foreground">
              Desligar o Catálogo ML da conta {{ contaCatalogoDesligar.name }} ({{ rotuloDeptDaConta(contaCatalogoDesligar) }})?
            </h2>
            <p class="mt-2 text-[12px] leading-relaxed text-foreground" data-desligar-catalogo-texto>
              As colunas da {{ contaCatalogoDesligar.name }} (Clássico e Premium) saem do grupo ML Catálogo da tela Vendas, e somem os cartões delas. Serão apagados os preços fixados à mão nessas colunas e as margens próprias do catálogo (hoje: {{ margensPropriasHojeTexto(contaCatalogoDesligar) }}). Ligar de novo começa sem eles. A coluna Kit da conta volta a mandar preço também para o anúncio de catálogo.
            </p>
            <div class="mt-4 flex justify-end gap-2">
              <button
                type="button"
                class="h-7 rounded-[8px] border-[0.75px] border-border bg-background px-2.5 text-xs font-medium text-foreground hover:bg-muted"
                data-acao="desligar-catalogo-cancelar"
                @click="cancelarDesligarCatalogo"
              >Cancelar</button>
              <button
                type="button"
                class="h-7 rounded-[8px] border-[0.75px] border-primary bg-primary px-2.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
                data-acao="desligar-catalogo-confirmar"
                @click="confirmarDesligarCatalogo"
              >Desligar</button>
            </div>
          </div>
        </div>
        <div
          v-if="contaMargensCatalogo"
          class="fixed inset-0 z-[75] flex items-center justify-center bg-black/40 p-4"
          @click.self="fecharMargensCatalogo"
        >
          <div
            class="relative w-full max-w-[320px] rounded-[8px] border-[0.75px] border-border bg-background p-4 text-xs shadow-xl"
            role="dialog"
            aria-modal="true"
            aria-labelledby="catalogo-margens-titulo"
            data-janela-margens-catalogo
          >
            <button
              type="button"
              class="absolute right-2 top-2 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
              aria-label="Fechar"
              title="Fechar"
              :disabled="catalogoJanelaSalvando"
              data-acao="margens-catalogo-fechar"
              @click="fecharMargensCatalogo"
            ><X class="size-4" /></button>
            <h2 id="catalogo-margens-titulo" class="pr-6 text-[16px] font-semibold leading-snug text-foreground">
              Margens do catálogo · {{ contaMargensCatalogo.name }}
            </h2>
            <div class="mt-3 max-h-80 space-y-1.5 overflow-y-auto text-[12px]" data-margens-catalogo>
              <label class="flex cursor-pointer items-center gap-2">
                <input
                  v-model="catalogoJanelaUsarDaConta"
                  type="checkbox"
                  class="size-3.5"
                  :disabled="catalogoJanelaSalvando"
                  data-campo="catalogo-usar-margens-da-conta"
                />
                Usar as margens da conta
              </label>
              <!-- Uma margem por categoria ativa da aba (até 10, M-93). -->
              <div
                v-for="(nome, i) in tiposAba"
                :key="i"
                class="flex items-center justify-between gap-2"
              >
                <label :for="`margem-cat-${contaMargensCatalogo.id}-${i}`">{{ nome }}</label>
                <span class="inline-flex items-center gap-1">
                  <!-- Marcada: travado, com a margem da conta em cinza. -->
                  <input
                    v-if="catalogoJanelaUsarDaConta"
                    :id="`margem-cat-${contaMargensCatalogo.id}-${i}`"
                    :value="margemDaContaTexto(contaMargensCatalogo, i + 1)"
                    type="text"
                    disabled
                    class="h-6 w-14 rounded border bg-muted px-1 text-right text-xs text-muted-foreground"
                  />
                  <input
                    v-else
                    :id="`margem-cat-${contaMargensCatalogo.id}-${i}`"
                    v-model="catalogoJanelaValores[i]"
                    type="text"
                    inputmode="decimal"
                    class="h-6 w-14 rounded border bg-background px-1 text-right text-xs"
                    :placeholder="margemDaContaTexto(contaMargensCatalogo, i + 1)"
                    :disabled="catalogoJanelaSalvando"
                    @keydown.enter.prevent="salvarMargensCatalogo()"
                  />
                  <span class="text-muted-foreground">%</span>
                </span>
              </div>
            </div>
            <p v-if="catalogoJanelaErro" class="pt-2 text-[11px] leading-snug text-destructive" role="alert">
              {{ catalogoJanelaErro }}
            </p>
            <div class="mt-4 flex justify-end gap-2">
              <button
                type="button"
                class="h-7 rounded-[8px] border-[0.75px] border-border bg-background px-2.5 text-xs font-medium text-foreground hover:bg-muted"
                :disabled="catalogoJanelaSalvando"
                data-acao="margens-catalogo-cancelar"
                @click="fecharMargensCatalogo"
              >Cancelar</button>
              <button
                type="button"
                class="h-7 rounded-[8px] border-[0.75px] border-primary bg-primary px-2.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
                :disabled="catalogoJanelaSalvando"
                data-acao="salvar-catalogo"
                @click="salvarMargensCatalogo()"
              >{{ catalogoJanelaSalvando ? 'Salvando…' : 'Salvar' }}</button>
            </div>
          </div>
        </div>
      </Teleport>
    </section>

    <!-- ============================================ TABELA DE PREÇOS (grid) -->
    <section v-else-if="tab === 'tabela'" class="space-y-3">
      <!-- Barra (M-2, 17/11/2026; M-8, 18/11/2026: Plataforma ▾ e Contas ▾
           com caixas; M-14, 18/11/2026): Buscar | Plataforma ▾ | Contas ▾ |
           Equipes ▾ (M-26) | Layout ▾ (M-104) | Excel | Atualizar ▾ | Reposição [N] dias | Margem N% ▾.
           Todos com 28px (h-7) e o mesmo espaço. Recarregar, Enviar e
           Conferir anúncios viraram as opções do Atualizar ▾. Saíram antes
           Desfazer, Refazer, Custo Bling, Enviar relatório e a paleta Cor. -->
      <div class="flex flex-wrap items-center gap-2">
        <div class="relative flex-1 min-w-[200px] max-w-sm">
          <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <input
            v-model="gridSearch"
            placeholder="Buscar por SKU ou nome..."
            class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          />
        </div>
        <!-- Plataforma ▾ (M-8, 18/11/2026; antes um select): uma caixa por
             coluna de plataforma do departamento. Desmarcada = as colunas
             dela somem. Recarregar a página volta tudo marcado. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-filtro="plataforma" title="Escolher as plataformas que a grade mostra">
              Plataforma
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-plataforma
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="plataforma-marcar-todas" @click="marcarPlataformas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="plataforma-limpar" @click="marcarPlataformas(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="o in gridPlatformOptions"
                  :key="o.value"
                  class="flex items-center gap-2 rounded px-1 py-1 text-sm"
                  :class="o.disabled ? 'cursor-not-allowed text-muted-foreground' : 'cursor-pointer hover:bg-muted/50'"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!o.disabled && !plataformasDesmarcadas.has(o.value)"
                    :disabled="o.disabled"
                    :data-plataforma="o.value"
                    @change="alternarFiltro('plataforma', o.value, ($event.target as HTMLInputElement).checked)"
                  />
                  {{ o.label }}
                </label>
                <p v-if="!gridPlatformOptions.length" class="px-1 py-1 text-[11px] text-muted-foreground">
                  Nenhuma conta neste departamento.
                </p>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Contas ▾ (M-8): por nome de loja, sem repetir ("atlas" mostra
             todas as colunas da atlas). Combina com a Plataforma: a coluna só
             aparece com as duas marcadas. Filtro parcial: "Contas (2)". -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-filtro="contas" title="Escolher as contas que a grade mostra">
              {{ rotuloContas }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-contas
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="relative px-1 pb-1">
                <Search class="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  v-model="buscaContas"
                  placeholder="Buscar conta…"
                  class="h-7 w-full border rounded pl-7 pr-2 text-sm bg-background"
                  data-campo="contas-busca"
                />
              </div>
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="contas-marcar-todas" @click="marcarContas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="contas-limpar" @click="marcarContas(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="o in gridContaOptionsBuscadas"
                  :key="o.value"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!contasDesmarcadas.has(o.value)"
                    :data-conta="o.value"
                    @change="alternarFiltro('conta', o.value, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="truncate">{{ o.label }}</span>
                </label>
                <p v-if="!gridContaOptionsBuscadas.length" class="px-1 py-1 text-[11px] text-muted-foreground">
                  {{ buscaContas.trim() ? 'Nenhuma conta encontrada.' : 'Nenhuma conta neste departamento.' }}
                </p>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Equipes ▾ (M-26, 23/11/2026): 1, 2 e 3, no visual do Plataforma e
             do Contas. Soma com os dois: a coluna só aparece passando nos três.
             Filtro parcial: "Equipes (1)". Sem a lista da aba Contas (quem não
             tem permissão de ver Contas, ex. churchill) não há a equipe de cada
             coluna: o botão não aparece, senão desmarcar esvaziaria a grade. -->
        <PopoverRoot v-if="!accountsErr">
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-filtro="equipes" title="Escolher as equipes cujas contas a grade mostra">
              {{ rotuloFiltroEquipes }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-equipes
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="equipes-marcar-todas" @click="marcarEquipes(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="equipes-limpar" @click="marcarEquipes(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="o in gridEquipeOptions"
                  :key="o.value"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!equipesDesmarcadas.has(o.value)"
                    :data-equipe="o.value"
                    @change="alternarFiltro('equipe', o.value, ($event.target as HTMLInputElement).checked)"
                  />
                  {{ o.label }}
                </label>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Layout ▾ (era "Mostrar kits"): para todos que veem a Tabela. Kit só
             no Celular (Mala e Eletro não têm kits). As colunas ficam
             lembradas neste navegador. M-104 (27/11/2026): passou para logo
             antes do Excel. M-195/M-196 (30/11/2026): itens em A–Z, opções
             12px em linhas de 24px, caixinha azul de 16px; "Filtrar" à direita
             de quem filtra as linhas (abre logo abaixo, um por vez); com
             filtro ligado o botão fica cheio na cor do tema (M-237, 02/12/2026:
             fundo e borda; antes só a borda azul). M-289 (02/12/2026): Produto
             modelo, Categoria de venda e Condição de venda (ADM) com caixinha e
             "Filtrar"; o menu rola quando não cabe na tela. M-290 (02/12/2026):
             o Kit ganha "Filtrar" (só ADM, Celular, com kits cadastrados em
             Produtos composição): as mesmas caixinhas, mas tira contas. M-476
             (04/12/2026): itens na ordem da tabela (Pendências no fim); arrastar
             a linha muda a ordem das colunas e "Ordem original" volta como era. -->
        <PopoverRoot @update:open="aoAbrirFecharLayout">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="filtroLayoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="layout"
              :data-filtro-ligado="filtroLayoutLigado ? '1' : undefined"
              :title="filtroLayoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
            >
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg max-h-[var(--reka-popover-content-available-height)] overflow-y-auto"
            >
              <!-- Só a caixa, o nome e o "Filtrar" (M-61): a explicação fica na Ajuda ("?").
                   M-196: no alto, "Marcar todas · Limpar" só das colunas (M-528: e dos grupos de
                   contas); "Ordem original" volta as duas listas. -->
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunasLayout(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunasLayout(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="voltarOrdemOriginal()">Ordem original</button>
              </div>
              <!-- M-528 (06/12/2026): duas listas de arrasto — as colunas fixas (uma linha por
                   coluna, cada kit também) e, sob "Contas", os grupos de contas; cada uma só
                   reordena as dela. Kit das contas e Pendências, que não são coluna, ficam no fim,
                   sem alça nem arrasto. -->
              <div v-for="secao in secoesLayout" :key="secao.chave" :data-layout-secao="secao.chave">
                <div
                  v-if="secao.titulo && secao.itens.some((i) => i.grupoContas)"
                  class="mt-1 flex h-6 items-center px-1 text-xs font-semibold text-muted-foreground"
                >
                  {{ secao.titulo }}
                </div>
                <!-- M-476: cada coluna num bloco (a linha e a caixa aberta do Filtrar dela andam
                     juntas). -->
                <div
                  v-for="item in secao.itens"
                  :key="item.chave"
                  :class="classeDoItemLayout(item)"
                  :style="estiloDoItemLayout(item)"
                  :data-ordem-item="item.ordem ?? undefined"
                >
                  <div class="flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="item.chave" :class="item.ordem ? 'ordem-linha' : undefined" @pointerdown="pegarItemLayout(item, $event)">
                    <span v-if="item.ordem" class="ordem-alca" :title="dicaDaAlca" aria-hidden="true" />
                    <label v-if="item.coluna" class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="colunaLayoutVisivel(item.chave)"
                        :data-campo="`layout-${item.chave}`"
                        @change="mostrarColunaLayout(item.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ item.rotulo }}</span>
                    </label>
                    <!-- Kit das contas e Pendências: sem coluna, só "Filtrar" (o nome alinhado com os outros). -->
                    <span v-else class="flex min-w-0 flex-1 items-center gap-2">
                      <span class="size-4 shrink-0" aria-hidden="true" />
                      <span class="truncate">{{ item.rotulo }}</span>
                    </span>
                    <button
                      v-if="item.filtro"
                      type="button"
                      class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtrosDaCaixa(item.filtro).some((f) => filtroLinhaLigado(f)) ? 'font-bold' : 'font-medium'"
                      :data-filtrar="item.filtro"
                      :aria-expanded="filtroLayoutAberto === item.filtro"
                      @click="alternarFiltroLayoutAberto(item.filtro)"
                    >
                      {{ filtrosDaCaixa(item.filtro).some((f) => filtroLinhaLigado(f)) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div
                    v-if="item.filtro && filtroLayoutAberto === item.filtro"
                    class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1 dark:bg-muted/40"
                    :data-caixa-filtro="item.filtro"
                  >
                    <!-- M-289 (02/12/2026): Condição de venda (ADM) só tem o número:
                         "margem a partir de [ ] %", com o desenho do campo do
                         "Maior que"; filtra 250 ms depois da última tecla. -->
                    <div v-if="item.filtro === 'condicaoVenda'" class="flex h-6 items-center gap-1 text-xs">
                      <span>margem a partir de</span>
                      <input
                        type="text"
                        inputmode="decimal"
                        class="h-5 w-16 rounded border bg-background px-1 text-right text-xs"
                        :value="textoPisoCondicaoVenda"
                        data-campo="filtro-condicaoVenda-piso"
                        aria-label="Condição de venda: margem a partir de (%)"
                        @input="definirPisoCondicaoVenda(($event.target as HTMLInputElement).value)"
                      />
                      <span>%</span>
                    </div>
                    <!-- M-528: Estoque, 7d, 30d e Reposição têm duas partes na caixa: as opções de
                         sempre e, embaixo, "Valores" (a lista dos números), cada uma com os seus
                         dois links do alto. -->
                    <template v-else>
                      <template v-for="sub in filtrosDaCaixa(item.filtro)" :key="sub">
                        <div
                          v-if="sub !== item.filtro"
                          class="mt-1 flex h-6 items-center text-xs font-semibold text-muted-foreground"
                          :data-subfiltro="sub"
                        >
                          Valores
                        </div>
                        <!-- M-289: Produto modelo com mais de 8 nomes ganha "Buscar
                             modelo…" em cima (só esconde nomes da lista); M-528: as listas por
                             valor com mais de 8 valores, "Buscar…". -->
                        <input
                          v-if="sub === 'modelo' && temBuscaFiltroModelo"
                          v-model="buscaFiltroModelo"
                          type="text"
                          placeholder="Buscar modelo…"
                          class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                          data-campo="filtro-modelo-busca"
                          aria-label="Buscar modelo"
                        />
                        <input
                          v-else-if="temBuscaFiltroValor(sub)"
                          v-model="buscaFiltroValor"
                          type="text"
                          placeholder="Buscar…"
                          class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                          :data-campo="`filtro-${sub}-busca`"
                          aria-label="Buscar valor"
                        />
                        <div class="flex h-6 items-center gap-2 text-xs">
                          <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${sub}-marcar-todas`" @click="marcarTodasDoFiltro(sub, true)">Marcar todas</button>
                          <span class="text-muted-foreground">·</span>
                          <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${sub}-limpar`" @click="marcarTodasDoFiltro(sub, false)">Limpar</button>
                        </div>
                        <!-- M-289: a lista do Produto modelo tem até 120px, com rolagem (M-528: as por valor
                             também; M-547: a da Cor, que na Mala passa de 20 cores). -->
                        <div :class="sub === 'modelo' || sub === 'cor' || ehFiltroPorValor(sub) ? 'max-h-[120px] overflow-y-auto' : ''" :data-lista-filtro="sub">
                          <div
                            v-for="o in opcoesNaCaixa(sub)"
                            :key="o.value"
                            class="flex h-6 items-center gap-2 text-xs"
                          >
                            <label class="flex min-w-0 cursor-pointer items-center gap-2">
                              <input
                                type="checkbox"
                                class="size-4 shrink-0 accent-primary"
                                :checked="opcaoFiltroMarcada(sub, o.value)"
                                :data-opcao-filtro="`${sub}:${o.value}`"
                                @change="marcarOpcaoFiltro(sub, o.value, ($event.target as HTMLInputElement).checked)"
                              />
                              <span class="truncate">{{ o.label }}</span>
                            </label>
                            <!-- M-196: "Maior que" com o número (64px); vazio = 0; não inclui o próprio número. -->
                            <input
                              v-if="o.value === OPCAO_MAIOR_QUE"
                              type="number"
                              inputmode="decimal"
                              placeholder="0"
                              class="h-5 w-16 rounded border bg-background px-1 text-right text-xs"
                              :value="textoMaiorQue(sub)"
                              :data-campo="`filtro-${sub}-maior-que`"
                              :aria-label="`${item.rotulo}: maior que`"
                              @input="definirMaiorQue(sub, ($event.target as HTMLInputElement).value)"
                            />
                          </div>
                        </div>
                      </template>
                    </template>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button class="btn btn-sm h-7 py-0" :disabled="!grid?.products.length" @click="handleExportExcel">
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <!-- Atualizar ▾ (M-14, 18/11/2026; era o Enviar ▾, e ganhou o que
             faziam Recarregar e Conferir anúncios). Toda vez que abre:
             só "Atualizar planilha" marcado e Contas em Geral — ninguém envia
             preço sem querer. Opção sem permissão não aparece. -->
        <PopoverRoot :open="painelAtualizarAberto" @update:open="abrirPainelAtualizar">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0 bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground"
              data-acao="atualizar"
              :disabled="atualizando || pushing"
              :title="rotuloAtualizar === 'Atualizar' ? 'Atualizar a planilha, conferir os anúncios ou enviar o preço aos anúncios' : rotuloAtualizar"
            >
              <Loader2 v-if="atualizando || pushing || conferenciaRodando" class="h-4 w-4 mr-1 animate-spin" />
              <RefreshCw v-else class="h-4 w-4 mr-1" />
              {{ rotuloAtualizar }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-atualizar
              class="z-[70] w-[300px] max-w-[calc(100vw-16px)] rounded-md border bg-background py-1 shadow-lg"
            >
              <div class="flex h-[26px] items-center px-3 text-[11px] font-semibold text-muted-foreground">
                O que atualizar
              </div>
              <label
                class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50"
                title="Recarrega a tabela inteira"
              >
                <input v-model="atualizarPlanilha" type="checkbox" class="size-4 shrink-0 accent-primary" data-campo="atualizar-planilha" />
                Atualizar planilha
              </label>
              <label
                v-if="podeConferir"
                class="flex h-[26px] items-center gap-2 px-3 text-sm"
                :class="conferenciaIniciando || conferenciaRodando ? 'cursor-not-allowed text-muted-foreground' : 'cursor-pointer hover:bg-muted/50'"
              >
                <input
                  v-model="atualizarConferir"
                  type="checkbox"
                  class="size-4 shrink-0 accent-primary"
                  data-campo="atualizar-conferir"
                  :disabled="conferenciaIniciando || conferenciaRodando"
                />
                Conferir
                <span
                  class="ml-auto inline-flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground"
                  data-ultima-conferencia
                  :title="tituloConferir"
                >
                  {{ textoUltimaConferencia }}
                  <AlertCircle v-if="conferirComAviso" class="h-3.5 w-3.5 text-amber-600" data-aviso-conferencia />
                </span>
              </label>
              <label
                v-if="podeEnviarPreco"
                class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50"
                title="Envia o preço da Tabela aos anúncios das contas escolhidas"
              >
                <input v-model="atualizarAnuncio" type="checkbox" class="size-4 shrink-0 accent-primary" data-campo="atualizar-anuncio" />
                Atualizar anúncio
              </label>
              <div class="mt-1 flex h-[26px] items-center border-t px-3 text-[11px] font-semibold text-muted-foreground">
                Contas
              </div>
              <label
                class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50"
                title="As colunas que estão aparecendo pelos filtros Plataforma, Contas e Equipes"
              >
                <input
                  type="checkbox"
                  class="size-4 shrink-0 accent-primary"
                  data-campo="atualizar-geral"
                  :checked="atualizarModoContas === 'geral'"
                  @change="escolherModoContas('geral', ($event.target as HTMLInputElement).checked)"
                />
                Geral
                <span class="ml-auto shrink-0 text-[11px] text-muted-foreground">todas as visíveis</span>
              </label>
              <label class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50">
                <input
                  type="checkbox"
                  class="size-4 shrink-0 accent-primary"
                  data-campo="atualizar-por-conta"
                  :checked="atualizarModoContas === 'conta'"
                  @change="escolherModoContas('conta', ($event.target as HTMLInputElement).checked)"
                />
                Por conta
                <span class="ml-auto shrink-0 text-[11px] text-muted-foreground">{{ contasMarcadasAtualizar.length }} marcadas</span>
              </label>
              <template v-if="atualizarModoContas === 'conta'">
                <div class="relative px-3 py-1">
                  <Search class="absolute left-5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                  <input
                    v-model="buscaAtualizarContas"
                    placeholder="Buscar conta…"
                    class="h-7 w-full border rounded pl-7 pr-2 text-sm bg-background"
                    data-campo="atualizar-contas-busca"
                  />
                </div>
                <div class="max-h-60 overflow-y-auto" data-lista-atualizar-contas>
                  <template v-for="group in gruposAtualizarContas" :key="group.label">
                    <div class="flex h-[26px] items-center bg-muted/30 px-3 text-xs font-semibold text-muted-foreground">
                      {{ group.label }}
                    </div>
                    <label
                      v-for="acc in group.accounts"
                      :key="acc.id"
                      class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50"
                    >
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="atualizarContasMarcadas.has(acc.id)"
                        :data-conta-atualizar="acc.id"
                        @change="alternarContaAtualizar(acc.id, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ nomeColuna(acc) }}</span>
                      <span class="ml-auto shrink-0 text-[10px] text-muted-foreground">
                        {{ ehCatalogo(acc) ? `${tipoDe(acc) || 'sem tipo'} · catálogo` : (acc.listing_type || acc.platform) }}
                      </span>
                    </label>
                  </template>
                  <p v-if="!gruposAtualizarContas.length" class="px-3 py-1 text-[11px] text-muted-foreground">
                    {{ buscaAtualizarContas.trim() ? 'Nenhuma conta encontrada.' : 'Nenhuma conta na tela.' }}
                  </p>
                </div>
              </template>
              <div class="mt-1 border-t px-3 pb-1 pt-2">
                <!-- Revisão M-14: o motivo à vista (o botão apagado não mostra o balão). -->
                <p
                  v-if="motivoAtualizarBloqueado && !atualizando && !pushing"
                  class="pb-1 text-[11px] text-muted-foreground"
                  data-motivo-atualizar
                >
                  {{ motivoAtualizarBloqueado }}
                </p>
                <button
                  type="button"
                  class="btn btn-sm h-7 w-full py-0 bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground"
                  data-acao="atualizar-executar"
                  :disabled="atualizando || pushing || !!motivoAtualizarBloqueado"
                  :title="motivoAtualizarBloqueado || 'Faz o que está marcado: primeiro o anúncio, depois a conferência, por último a planilha'"
                  @click="executarAtualizar"
                >
                  <RefreshCw class="h-4 w-4 mr-1" /> Atualizar
                </button>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Reposição única (M-2): o MESMO prazo da Importação, por
             departamento — mudar aqui muda lá. Reposição = Estoque − vendas
             30d × Reposição ÷ 30. A explicação da conta está no balão.
             M-7 (18/11/2026): o campo é só do administrador; a coluna
             Reposição da grade continua para todos (Layout → Reposição). -->
        <label
          v-if="isAdmin"
          class="inline-flex items-center gap-1 text-sm"
          data-prazo-reposicao
          :title="tituloPrazos"
        >
          <span class="text-muted-foreground">Reposição</span>
          <input
            v-if="prazos"
            v-model.number="prazos.tempo_reposicao"
            type="number" min="0" max="999" step="1"
            class="h-7 w-16 border rounded px-2 text-right text-sm bg-background disabled:cursor-not-allowed disabled:opacity-60"
            data-campo="tempo-reposicao"
            :disabled="!prazos.pode_editar || salvandoPrazos"
            @change="salvarPrazos('tempo_reposicao')"
          />
          <input
            v-else
            type="text"
            :value="prazosErro ? '—' : '…'"
            class="h-7 w-16 border rounded px-2 text-right text-sm bg-background disabled:cursor-not-allowed disabled:opacity-60"
            data-campo="tempo-reposicao"
            disabled
          />
          <span class="text-muted-foreground">dias</span>
        </label>
        <!-- Margem N% ▾ (M-2): só administrador, a mesma trava de hoje. A
             margem fica no servidor (vale para todos); a do produto ganha da
             Geral. O (!) e o cartão vermelho usam a margem da linha. -->
        <PopoverRoot v-if="isAdmin" @update:open="(aberto: boolean) => { if (!aberto) gravarCampoMargemComFoco() }">
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-acao="margem" :title="tituloMargem">
              {{ rotuloMargem }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-margem
              class="z-[70] w-80 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div v-if="!margem" class="px-1 py-1 text-sm text-muted-foreground">
                {{ conferenciaEstado === 'erro' ? 'A margem não carregou — recarregue a página.' : 'carregando a margem…' }}
              </div>
              <template v-else>
                <div class="flex items-center gap-2 rounded px-1 py-1 text-sm">
                  <label class="flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      class="size-4 accent-primary"
                      data-campo="margem-geral-ligada"
                      :checked="margem.geral_ligada"
                      :disabled="!margem.pode_editar || salvandoMargem"
                      @change="salvarMargem({ geral_ligada: !margem.geral_ligada })"
                    />
                    Geral
                  </label>
                  <input
                    type="text"
                    inputmode="decimal"
                    class="h-7 w-16 border rounded px-2 text-right text-sm bg-background disabled:opacity-60"
                    data-campo="margem-geral"
                    :value="fmtPct(margem.margem_pct)"
                    :disabled="!margem.pode_editar || salvandoMargem"
                    @change="salvarMargemGeral"
                  />
                  %
                </div>
                <p class="px-1 pb-1 text-[11px] text-muted-foreground">
                  Vale para todos os produtos sem % próprio. Desmarcada: esses produtos não são conferidos.
                </p>
                <label class="flex cursor-pointer items-center gap-2 rounded border-t px-1 pb-1 pt-2 text-sm">
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    data-campo="margem-por-produto-ligada"
                    :checked="margem.por_produto_ligada"
                    :disabled="!margem.pode_editar || salvandoMargem"
                    @change="salvarMargem({ por_produto_ligada: !margem.por_produto_ligada })"
                  />
                  Por produto
                </label>
                <p class="px-1 pb-1 text-[11px] text-muted-foreground">
                  O produto com % próprio (ex.: com desconto) usa o dele; os outros usam a Geral. Vazio = usa a Geral.
                  Desmarcada: todos usam a Geral.
                </p>
                <div class="relative px-1 pb-1">
                  <Search class="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                  <input
                    v-model="buscaMargemProduto"
                    placeholder="Buscar produto por SKU ou nome…"
                    class="h-7 w-full border rounded pl-7 pr-2 text-sm bg-background"
                    data-campo="margem-busca-produto"
                  />
                </div>
                <div
                  class="max-h-64 overflow-x-auto overflow-y-auto px-1"
                  :class="{ 'opacity-60': !margem.por_produto_ligada }"
                  data-lista-margem-produto
                >
                  <div
                    v-for="p in [...produtosDaMargem.comPropria, ...produtosDaMargem.semPropria]"
                    :key="p.id"
                    class="grid w-max min-w-full items-center gap-2 py-0.5 text-xs"
                    :style="{ gridTemplateColumns: `${larguraDescricao}px 76px` }"
                  >
                    <span class="whitespace-nowrap text-left" :title="`${p.sku} — ${p.name}`">{{ p.name }}</span>
                    <span class="inline-flex shrink-0 items-center gap-1">
                      <input
                        type="text"
                        inputmode="decimal"
                        class="h-6 w-14 border rounded px-1 text-right text-xs bg-background disabled:opacity-60"
                        :placeholder="margem.geral_ligada ? fmtPct(margem.margem_pct) : '—'"
                        :value="margem.produtos[p.id] != null ? fmtPct(margem.produtos[p.id]) : ''"
                        :disabled="!margem.pode_editar || salvandoMargem"
                        :data-margem-produto="p.id"
                        @change="salvarMargemProduto(p.id, $event)"
                      />
                      %
                    </span>
                  </div>
                  <p
                    v-if="!produtosDaMargem.comPropria.length && !produtosDaMargem.semPropria.length"
                    class="py-1 text-[11px] text-muted-foreground"
                  >
                    {{ buscaMargemProduto.trim() ? 'Nenhum produto encontrado.' : 'Nenhum produto neste departamento.' }}
                  </p>
                </div>
                <div class="mt-1 border-t px-1 pt-1 text-[11px] text-muted-foreground">
                  Grava ao sair do campo, com Enter ou ao fechar; vale para todos.
                </div>
              </template>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
      </div>

      <!-- M-529 (06/12/2026): as pendências do acerto das linhas pelo cadastro (M-526), que ficavam
           no aviso amarelo da sub-aba Produtos: acima da grade, só quando há pendência (a mesma
           leitura, GET /api/pricing/linhas-do-cadastro, e o mesmo texto). São de todos os
           departamentos: a última volta do acerto olha o cadastro inteiro. -->
      <div
        v-if="pendenciasDoCadastro.length"
        class="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-900/30 dark:text-amber-200"
        data-pendencias-do-cadastro
      >
        <p>
          <strong>{{ linhasDoCadastro?.mensagem || LINHAS_DO_CADASTRO }}</strong>
          O SKU, a Descrição, a Categoria de venda e os kits só mudam lá (a linha se acerta sozinha em alguns minutos).
        </p>
        <details class="mt-1">
          <summary class="cursor-pointer font-medium">
            {{ pendenciasDoCadastro.length }} pendência(s) do último acerto — o que ficou como está
          </summary>
          <ul class="mt-1 list-disc pl-5">
            <li v-for="(t, i) in pendenciasDoCadastro" :key="i">{{ t }}</li>
          </ul>
        </details>
      </div>

      <div
        v-if="isAdmin && negativeMarginCount > 0"
        data-aviso-margem-negativa
        class="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800 flex items-center gap-2"
      >
        <AlertCircle class="h-4 w-4" />
        <strong>{{ negativeMarginCount }}</strong>
        combinação(ões) com margem negativa (preço &lt; custo + frete)
      </div>

      <div v-if="gridErr" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
        <AlertCircle class="h-4 w-4" /> {{ gridErr }}
      </div>

      <div v-if="lastPushResults.length" class="rounded border bg-muted/30 px-3 py-2 text-sm">
        <div class="font-medium mb-1">Resultado do push:</div>
        <ul class="space-y-0.5 max-h-40 overflow-y-auto">
          <li
            v-for="(r, idx) in lastPushResults"
            :key="idx"
            class="flex items-center gap-2"
            :class="r.ok ? 'text-emerald-700' : 'text-red-700'"
          >
            <span class="font-mono text-xs">{{ r.code }}</span>
            <span v-if="r.cached" class="text-xs px-1 rounded bg-amber-100 text-amber-900">cached</span>
            <span v-if="r.price">{{ Number(r.price).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' }) }}</span>
            <span v-if="r.detail" class="text-xs text-muted-foreground">{{ r.detail }}</span>
          </li>
        </ul>
      </div>

      <div
        ref="gradeScroll"
        class="overflow-auto rounded border max-h-[70vh] focus:outline-none"
        tabindex="0"
        @keydown="handleGridKeyDown"
      >
        <!-- M-237 (02/12/2026): .tabela-padrao (globals.css): as 3 linhas do cabeçalho
             e as colunas fixas na cor do tema (letra preta 11px/700, quebra só entre
             palavras; palavra maior que a coluna: "…" e a dica de hoje); células
             brancas, preto 12px/400; linha com o mouse inteira na cor do cabeçalho.
             Saíram o fundo de plataforma/ML Catálogo, o verde e o negrito de
             Estoque…Reposição, a letra cinza dos kits e o hover próprio. -->
        <table class="tabela-padrao text-xs border-collapse">
          <thead class="bg-background sticky top-0 z-20">
            <!-- Cabeçalho (M-8, 18/11/2026): todos os textos com 11px, peso 600,
                 altura de linha 14px, centralizados, e 24px (h-6) por linha.
                 Só "Descrição" (antes Produto, M-289 02/12/2026) fica à esquerda.
                 O colspan de cada grupo é o número
                 de colunas visíveis dele (filtros Plataforma e Contas). -->
            <!-- Row 1: Platform groups -->
            <tr>
              <th
                class="sticky left-0 bg-background h-6 px-2 py-0 z-30"
                :colspan="fixasSoltas ? 1 : colunasFixas.length"
              />
              <th v-if="restoFixasSoltas" class="bg-background h-6 px-2 py-0" :colspan="restoFixasSoltas" />
              <!-- M-198 (30/11/2026): sem o traço grosso entre os grupos (nenhuma
                   linha vertical). O nome do grupo não alarga as colunas de 76px:
                   corta com "…" (largura 0 + mínimo de 100% da célula) e o
                   texto inteiro fica na dica. -->
              <th
                v-for="group in gruposNaTela"
                :key="`g-${group.chave}-${group.accounts[0]?.id}`"
                :colspan="group.accounts.length"
                v-bind="cabecalhoDoGrupo(group.chave)"
                class="h-6 px-2 py-0 align-middle text-center text-[11px] font-bold leading-[14px]"
                :title="group.catalogo ? `${group.label}: preço = coluna Catálogo do produto + frete e comissão da conta de kit; margem da conta de kit, ou a própria do catálogo quando preenchida (aba Contas, botão “% margens” do Catálogo ML). Envia só para o anúncio de catálogo; célula bloqueada não envia (o número não fica clicável; o motivo está no balão da célula).` : group.label"
                data-cab-grupo
              >
                <div class="w-0 min-w-full overflow-hidden text-ellipsis">{{ group.label }}</div>
              </th>
            </tr>
            <!-- Row 2: só o nome da conta, centralizado (M-3, 17/11/2026: saíram
                 as 6 anotações, o selo "catálogo" e o "margem própria" — os
                 dados continuam na aba Contas; M-8: saiu o aviãozinho — o envio
                 por conta fica na lista do botão Enviar). O espaço da esquerda
                 fica vazio: "Descrição" (antes Produto, M-289 02/12/2026) está no
                 cabeçalho da linha 3. M-528 (06/12/2026): sobre as fixas, em pedaços — o
                 nome do grupo (Dimensões, Certificado) por cima das colunas dele que estão
                 juntas (11px negrito, centralizado; corta com "…"), o resto vazio. -->
            <tr>
              <th
                v-for="seg in segmentosCabecalho"
                :key="`seg-${seg.chave}`"
                class="bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px]"
                :class="seg.fixa ? 'sticky z-30' : ''"
                :colspan="seg.colspan"
                :style="seg.estilo"
                :title="seg.rotulo || undefined"
                :data-cab-grupo-colunas="seg.rotulo || undefined"
              >
                <div v-if="seg.rotulo" class="w-0 min-w-full overflow-hidden text-ellipsis">{{ seg.rotulo }}</div>
              </th>
              <!-- M-198: colunas de conta com 76px fixos (mínimo = máximo), sem
                   linha vertical; o nome corta com "…" e a dica tem o inteiro. -->
              <th
                v-for="acc in contasNaTela"
                :key="`n-${acc.id}`"
                class="h-6 w-[76px] min-w-[76px] max-w-[76px] px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px]"
                :title="nomeColuna(acc)"
                data-cab-conta
              >
                <div class="w-[68px] overflow-hidden text-ellipsis">{{ nomeColuna(acc) }}</div>
              </th>
            </tr>
            <!-- Row 3: Listing type + cost column headers -->
            <tr>
              <!-- M-289 (02/12/2026): o título "Produto" virou "Descrição", como a
                   tabela Estoque (o nome, a dica e a busca não mudaram). -->
              <th class="sticky left-0 bg-background h-6 px-2 py-0 align-middle text-left text-[11px] font-bold leading-[14px] z-30" :style="estiloFixa('produto')">Descrição</th>
              <!-- M-476 (04/12/2026): as colunas do Layout ▾ na ordem da pessoa
                   (colunasNaGrade), cada uma com o seu th; as células seguem a
                   mesma lista. Fora dela, a Descrição (M-528: o custo entrou nela). -->
              <template v-for="col in colunasNaGrade" :key="col.chave">
                <!-- Condição (M-195, 30/11/2026): logo depois da Descrição (antes
                     Produto, M-289 02/12/2026), 72px
                     fixos, fundo branco opaco, sem linha vertical, centralizada;
                     some com "Condição" desmarcada no Layout. -->
                <th
                  v-if="col.chave === 'condicao'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa('condicao')"
                  title="Condição do produto, a mesma da tela Estoque. Linha com mais de um código mostra todas; passe o mouse na célula para ver a de cada código."
                  data-coluna="condicao"
                  v-bind="cabecalhoDaColuna(col.chave)"
                >Condição</th>
                <!-- M-547 (06/12/2026): Cor, logo depois da Condição, 240px fixos, com as classes
                     dela. -->
                <th
                  v-else-if="col.chave === 'cor'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa('cor')"
                  title="Cor do produto, a mesma do Produtos 2. Linha com mais de um código mostra todas, em ordem alfabética; passe o mouse na célula para ver a de cada código."
                  data-coluna="cor"
                  v-bind="cabecalhoDaColuna(col.chave)"
                >Cor</th>
                <!-- M-289 (02/12/2026): Produto modelo (112px), Categoria de venda
                     (100px) e Condição de venda (88px, só ADM) logo depois da
                     Condição, com as classes e a largura travada dela, sem linha
                     vertical. Cabeçalho sem dica, até 2 linhas de 12px (quebra só
                     entre palavras): o line-height de 12px vai no div de dentro,
                     porque o da .tabela-padrao (14px, no th) vence a classe do th. -->
                <th
                  v-else-if="col.chave === 'modelo'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa('modelo')"
                  data-coluna="modelo"
                  v-bind="cabecalhoDaColuna(col.chave)"
                ><div class="line-clamp-2 leading-[12px]">Produto modelo</div></th>
                <th
                  v-else-if="col.chave === 'categoriaVenda'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa('categoriaVenda')"
                  data-coluna="categoriaVenda"
                  v-bind="cabecalhoDaColuna(col.chave)"
                ><div class="line-clamp-2 leading-[12px]">Categoria de venda</div></th>
                <th
                  v-else-if="col.chave === 'condicaoVenda'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa('condicaoVenda')"
                  data-coluna="condicaoVenda"
                  v-bind="cabecalhoDaColuna(col.chave)"
                ><div class="line-clamp-2 leading-[12px]">Condição de venda</div></th>
                <!-- Estoque, 7d, 30d e Reposição: cada uma some com a sua caixa
                     desmarcada no Layout (M-196; o left das colunas presas vem de
                     colunasFixas). -->
                <th
                  v-else-if="col.chave === 'estoque'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] text-foreground z-30"
                  :style="estiloFixa('estoque')"
                  title="Disponível no Estoque (o mesmo de Estoque › Produtos). Cada código da linha soma ele e as tags dele (.cd, .ci, .pi, .ra, .sa, .sp…); tamanho, voltagem e kit depois do ponto ficam separados. Kit: o Disponível do kit. Passe o mouse no número para ver as parcelas."
                  v-bind="cabecalhoDaColuna(col.chave)"
                >Estoque</th>
                <th v-else-if="col.chave === 'v7'" class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] text-foreground z-30" :style="estiloFixa('v7')" :title="tituloVendas('ok', 7)" v-bind="cabecalhoDaColuna(col.chave)">7d</th>
                <th v-else-if="col.chave === 'v30'" class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] text-foreground z-30" :style="estiloFixa('v30')" :title="tituloVendas('ok', 30)" v-bind="cabecalhoDaColuna(col.chave)">30d</th>
                <th
                  v-else-if="col.chave === 'reposicao'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] text-foreground z-30"
                  :style="estiloFixa('reposicao')"
                  :title="`${formulaReposicao}. Negativo = falta: é quanto comprar. Positivo = sobra. Linha com várias cores ou voltagens: conta item a item e soma só as faltas. Linha de conjunto/kit: — (a compra é pelos avulsos). Não desconta o que já está em lote aberto em Compras.`"
                  data-coluna="reposicao"
                  v-bind="cabecalhoDaColuna(col.chave)"
                >Reposição</th>
                <!-- M-528 (06/12/2026): Código e as colunas do cadastro (Dimensões,
                     Certificado, Centro de custo, Categoria), com as classes e a largura
                     travada da Condição; título até 2 linhas de 12px, como o Produto modelo. -->
                <th
                  v-else-if="col.chave === 'codigo' || ehColunaCadastro(col.chave)"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa(col.chave)"
                  :title="dicaDoCabecalhoCadastro(col.chave)"
                  :data-coluna="col.chave"
                  v-bind="cabecalhoDaColuna(col.chave)"
                ><div class="line-clamp-2 leading-[12px]">{{ col.rotulo }}</div></th>
                <!-- Celular mostra os 8 kits (pedido do Eduardo 2026-08-24; antes parava no
                     kit 4). M-528: cada kit é uma coluna do Layout (caixa e lugar próprios);
                     M-290 (02/12/2026): com o Kit das contas ligado, só os marcados. -->
                <th
                  v-else-if="ehColunaKit(col.chave)"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa(col.chave)"
                  :title="kitTitulo(numeroDaColunaKit(col.chave))"
                  v-bind="cabecalhoDaColuna(col.chave)"
                >
                  kit {{ numeroDaColunaKit(col.chave) }}
                </th>
                <!-- Mala e Eletro: o custo (M-528: uma coluna do Layout, no fim das fixas por padrão). -->
                <th v-else-if="col.chave === 'custo'" class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30" :style="estiloFixa('custo')" v-bind="cabecalhoDaColuna(col.chave)">custo</th>
                <!-- M-529 (06/12/2026): Catálogo (o preço base do anúncio de catálogo do ML, um por linha),
                     digitado aqui desde que a sub-aba Produtos saiu; logo depois do kit 8 (Celular) ou do
                     custo (Mala e Eletro). -->
                <th
                  v-else-if="col.chave === 'catalogo'"
                  class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30"
                  :style="estiloFixa('catalogo')"
                  :title="TITULO_CATALOGO"
                  data-coluna="catalogo"
                  v-bind="cabecalhoDaColuna(col.chave)"
                >Catálogo</th>
              </template>
              <th
                v-for="acc in contasNaTela"
                :key="`lt-${acc.id}`"
                class="h-6 w-[76px] min-w-[76px] max-w-[76px] px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px]"
                :title="tipoDe(acc) || platformLabel(acc.platform)"
                data-cab-tipo
              >
                <div class="w-[68px] overflow-hidden text-ellipsis">{{ tipoDe(acc) || platformLabel(acc.platform) }}</div>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="gridLoading && !grid">
              <td colSpan="999" class="p-6 text-center text-muted-foreground">
                <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
              </td>
            </tr>
            <tr v-else-if="!filteredGridProducts.length">
              <td colSpan="999" class="p-6 text-center text-muted-foreground">
                {{ !grid?.products.length
                  ? 'Nenhum produto. As linhas nascem do cadastro do produto (Estoque › Produtos 2).'
                  : produtosDaBusca.length && filtroLayoutLigado
                    ? 'Nenhuma linha com estes filtros.' + (avisoFiltroSemNumero ? ' ' + avisoFiltroSemNumero : '')
                    : 'Nenhum produto corresponde à busca.' }}
              </td>
            </tr>
            <!-- Linhas (M-8, 18/11/2026): todas com 34px; o "(!) anúncio X"
                 fica no pé da célula, sem aumentar a linha. -->
            <tr
              v-for="(prod, rowIdx) in filteredGridProducts"
              :key="prod.id"
              class="h-[34px] border-t"
              data-linha-grade
            >
              <!-- Fixa: o nome, com a dica "SKU — nome". M-291 (02/12/2026): saiu o
                   olho "Comparar com preço real" (e a classe group da linha, que só
                   servia a ele); o nome começa à esquerda, alinhado com o título da
                   coluna, numa linha só, e corta com "…" em 200px (antes 180px). -->
              <td class="sticky left-0 bg-background px-2 py-1 text-xs whitespace-nowrap z-10" :style="estiloFixa('produto')">
                <div class="text-xs whitespace-nowrap" :title="`${prod.sku} — ${prod.name}`">{{ prod.name }}</div>
              </td>
              <!-- M-476: na mesma ordem do cabeçalho (colunasNaGrade). -->
              <template v-for="col in colunasNaGrade" :key="col.chave">
                <!-- Condição (M-195): o texto da linha (A–Z, ", "; sem nenhuma "—")
                     numa linha só, cortado com "…"; a dica mostra a de cada código. -->
                <td
                  v-if="col.chave === 'condicao'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('condicao')"
                  :title="tituloCondicao(prod)"
                  data-coluna="condicao"
                >
                  <div class="w-16 truncate">{{ textoCondicao(prod) }}</div>
                </td>
                <!-- M-547 (06/12/2026): Cor — as cores da linha (A–Z, ", "; sem nenhuma "—") numa
                     linha só, cortadas com "…" em 232px; a dica mostra a de cada código. -->
                <td
                  v-else-if="col.chave === 'cor'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('cor')"
                  :title="tituloCor(prod)"
                  data-coluna="cor"
                >
                  <div class="w-[232px] truncate">{{ textoCor(prod) }}</div>
                </td>
                <!-- M-289 (02/12/2026): Produto modelo, Categoria de venda e Condição
                     de venda (só ADM), como a Condição: valor do /grid (vários com
                     ", "; vazio "—") numa linha só, cortado com "…" na largura da
                     coluna menos 8px; a dica por código (na Categoria, o nome inteiro). -->
                <td
                  v-else-if="col.chave === 'modelo'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('modelo')"
                  :title="tituloModelo(prod)"
                  data-coluna="modelo"
                >
                  <div class="w-[104px] truncate">{{ textoModelo(prod) }}</div>
                </td>
                <td
                  v-else-if="col.chave === 'categoriaVenda'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('categoriaVenda')"
                  :title="textoCategoriaVenda(prod)"
                  data-coluna="categoriaVenda"
                >
                  <div class="w-[92px] truncate">{{ textoCategoriaVenda(prod) }}</div>
                </td>
                <td
                  v-else-if="col.chave === 'condicaoVenda'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('condicaoVenda')"
                  :title="tituloCondicaoVenda(prod)"
                  data-coluna="condicaoVenda"
                >
                  <div class="w-[80px] truncate">{{ textoCondicaoVenda(prod) }}</div>
                </td>
                <!-- Estoque, 7d, 30d e Reposição: cada uma some com a sua caixa no Layout (M-196).
                     M-198 (30/11/2026): letra preta em tudo (0, negativo, "—" e "…"
                     também). M-237 (02/12/2026): saíram o verde e o negrito; fundo
                     branco opaco (bg-background: a coluna é fixa). -->
                <!-- Sticky: Estoque (M-548: Disponível do Estoque, código + tags; balão com as parcelas;
                     sem número = "—") -->
                <td
                  v-else-if="col.chave === 'estoque'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('estoque')"
                  :title="tituloEstoque(prod.id)"
                >
                  {{ estoqueEstado === 'carregando' ? '…' : estoqueEstado === 'erro' ? '—' : stockMap[prod.id] ?? '—' }}
                </td>
                <!-- Sticky: 7d sales -->
                <td
                  v-else-if="col.chave === 'v7'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('v7')"
                  :title="tituloVendas(vendas7Estado, 7)"
                >
                  {{ textoVendas(vendas7Estado, salesMap7d[prod.id]) }}
                </td>
                <!-- Sticky: 30d sales -->
                <td
                  v-else-if="col.chave === 'v30'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('v30')"
                  :title="tituloVendas(vendasEstado, 30)"
                >
                  {{ textoVendas(vendasEstado, salesMap30d[prod.id]) }}
                </td>
                <!-- Sticky: Reposição = estoque − vendas 30d × prazo ÷ 30 (negativo = comprar) -->
                <td
                  v-else-if="col.chave === 'reposicao'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('reposicao')"
                  :title="tituloReposicao(prod.id)"
                  data-coluna="reposicao"
                >
                  {{ textoReposicao(prod.id) }}
                </td>
                <!-- M-528 (06/12/2026): Código — largura fixa e uma linha só (a célula nunca
                     cresce): os códigos inteiros que couberem (até 2) e " +N"; um código maior
                     que a coluna termina em "…" (só os códigos cortam: o " +N" fica à vista). A
                     dica mostra todos. -->
                <td
                  v-else-if="col.chave === 'codigo'"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa('codigo')"
                  :title="tituloCodigo(prod)"
                  data-coluna="codigo"
                >
                  <div class="flex w-[144px] justify-center whitespace-nowrap">
                    <span class="min-w-0 truncate">{{ celulaCodigo(prod).codigos }}</span>
                    <span v-if="celulaCodigo(prod).mais" class="shrink-0 whitespace-pre">{{ celulaCodigo(prod).mais }}</span>
                  </div>
                </td>
                <!-- M-528: Dimensões (as reais do cadastro), Certificado, Modelo do certificado,
                     Garantia meses, Centro de custo e Categoria: o valor numa linha só, cortado
                     com "…" na largura da coluna menos 8px; os códigos da linha discordam → o
                     mais comum em cinza e a dica diz quem difere ("dg115: sem medida"). -->
                <td
                  v-else-if="ehColunaCadastro(col.chave)"
                  class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"
                  :style="estiloFixa(col.chave)"
                  :title="tituloDoCadastro(prod, col.chave)"
                  :data-coluna="col.chave"
                >
                  <div
                    class="truncate"
                    :class="cadastroDivergente(prod, col.chave) ? 'text-muted-foreground' : ''"
                    :style="{ width: `${col.largura - 8}px` }"
                    :data-divergente="cadastroDivergente(prod, col.chave) ? '1' : undefined"
                  >{{ textoDoCadastro(prod, col.chave) }}</div>
                </td>
                <!-- Sticky cost: um kit por coluna (Celular; M-528: cada um com a sua caixa no
                     Layout; M-290: com o Kit das contas ligado, só os dos kits marcados).
                     M-526 item 9: com as linhas pelo cadastro, kits e custo só leitura, com a dica
                     (o kit 1 = o Custo do produto, o kit N = o custo do Composto "Kit N"). -->
                <td
                  v-else-if="ehColunaKit(col.chave)"
                  class="sticky bg-background px-1 py-1 text-center text-xs z-10 cursor-pointer"
                  :class="[
                    isEditing(prod.id, `cost_${col.chave}`) ? 'ring-2 ring-blue-500 ring-inset' : '',
                    isFlashed(prod.id, `cost_${col.chave}`) ? 'bg-emerald-50 dark:bg-emerald-900/20' : '',
                    soLeituraDoCadastro(`cost_${col.chave}`) ? '!cursor-default' : '',
                  ]"
                  :style="estiloFixa(col.chave)"
                  :title="soLeituraDoCadastro(`cost_${col.chave}`) ? DICA_DO_CADASTRO : undefined"
                  data-grade-kit
                  @click="canEditProdutos && !soLeituraDoCadastro(`cost_${col.chave}`) && !isEditing(prod.id, `cost_${col.chave}`) && startEditProduct(prod as any, `cost_${col.chave}`)"
                >
                  <input
                    v-if="isEditing(prod.id, `cost_${col.chave}`)"
                    :ref="setEditInputRef"
                    v-model="editValue" type="text" inputmode="decimal"
                    class="w-full text-xs bg-transparent outline-none text-center"
                    @blur="commitEditProduct" @keydown.enter.prevent="commitEditProduct" @keydown.escape.prevent="cancelEdit"
                  />
                  <span v-else>{{ (prod as any)[`cost_${col.chave}`] != null ? Number((prod as any)[`cost_${col.chave}`]).toFixed(0) : '—' }}</span>
                </td>
                <!-- Sticky cost: custo (Mala e Eletro; M-528: uma coluna do Layout, no fim das fixas por padrão) -->
                <td
                  v-else-if="col.chave === 'custo'"
                  class="sticky bg-background text-blue-700 font-bold px-1 py-1 text-center text-xs z-10 cursor-pointer"
                  :class="[
                    isEditing(prod.id, 'cost_kit1') ? 'ring-2 ring-blue-500 ring-inset' : '',
                    isFlashed(prod.id, 'cost_kit1') ? 'bg-emerald-50 dark:bg-emerald-900/20' : '',
                    soLeituraDoCadastro('cost_kit1') ? '!cursor-default' : '',
                  ]"
                  :style="estiloFixa('custo')"
                  :title="soLeituraDoCadastro('cost_kit1') ? DICA_DO_CADASTRO : undefined"
                  data-grade-custo
                  @click="canEditProdutos && !soLeituraDoCadastro('cost_kit1') && !isEditing(prod.id, 'cost_kit1') && startEditProduct(prod as any, 'cost_kit1')"
                >
                  <input
                    v-if="isEditing(prod.id, 'cost_kit1')"
                    :ref="setEditInputRef"
                    v-model="editValue" type="text" inputmode="decimal"
                    class="w-full text-xs bg-transparent outline-none text-center"
                    @blur="commitEditProduct" @keydown.enter.prevent="commitEditProduct" @keydown.escape.prevent="cancelEdit"
                  />
                  <span v-else>{{ Number(prod.cost_kit1 || 0).toFixed(0) }}</span>
                </td>
                <!-- M-529: Catálogo, editado como as células de kit (mesma permissão, clique, Enter
                     ou sair grava, Esc desiste). Não vem do cadastro: fica livre depois da carga da
                     M-526. Vazio = "—" (sem preço de catálogo: a conta ML Catálogo não calcula nem envia). -->
                <td
                  v-else-if="col.chave === 'catalogo'"
                  class="sticky bg-background px-1 py-1 text-center text-xs z-10"
                  :class="[
                    canEditProdutos ? 'cursor-pointer' : '',
                    isEditing(prod.id, 'preco_catalogo') ? 'ring-2 ring-blue-500 ring-inset' : '',
                    isFlashed(prod.id, 'preco_catalogo') ? 'bg-emerald-50 dark:bg-emerald-900/20' : '',
                  ]"
                  :style="estiloFixa('catalogo')"
                  data-grade-catalogo
                  @click="canEditProdutos && !isEditing(prod.id, 'preco_catalogo') && startEditProduct(prod as any, 'preco_catalogo')"
                >
                  <input
                    v-if="isEditing(prod.id, 'preco_catalogo')"
                    :ref="setEditInputRef"
                    v-model="editValue" type="text" inputmode="decimal"
                    class="w-full text-xs bg-transparent outline-none text-center"
                    @blur="commitEditProduct" @keydown.enter.prevent="commitEditProduct" @keydown.escape.prevent="cancelEdit"
                  />
                  <span v-else>{{ textoCatalogo(prod) }}</span>
                </td>
              </template>
              <!-- Account cells (M-3, 17/11/2026): preço sempre em preto + cartão
                   vermelho. Saíram o "?", o disquete (preço manual), o ⊘, o NA, o
                   SV, o cadeado e as cores; fica a linha "(!) anúncio X" embaixo
                   do preço quando o anúncio está fora da margem.
                   M-198 (30/11/2026): 76px fixos (mínimo = máximo), sem linha
                   vertical; o número no centro e o cartão preso à direita.
                   M-197 (30/11/2026): saiu o aviãozinho; clicar no número envia
                   (com a pergunta antes). O resto da célula seleciona, como antes. -->
              <td
                v-for="(acc, accIdx) in contasNaTela"
                :key="acc.id"
                class="w-[76px] min-w-[76px] max-w-[76px] px-1 py-1 relative text-foreground"
                :class="[
                  selectedCell?.row === rowIdx && selectedCell?.col === accIdx ? 'ring-2 ring-blue-500 ring-inset' : '',
                ]"
                :title="tituloCelulaCatalogo(prod.id, acc)"
                @click="selectedCell = { row: rowIdx, col: accIdx }"
              >
                <!-- Per-cell push status (SSH-style overlay) -->
                <div
                  v-if="pushStates.get(pushCellKey(prod.id, acc.id))"
                  class="absolute inset-0 flex items-center justify-center z-10 pointer-events-none"
                  :class="{
                    'bg-blue-100/80': pushStates.get(pushCellKey(prod.id, acc.id)) === 'pushing',
                    'bg-emerald-100/80': pushStates.get(pushCellKey(prod.id, acc.id)) === 'success',
                    'bg-red-100/80': pushStates.get(pushCellKey(prod.id, acc.id)) === 'error',
                    'bg-gray-200/80': pushStates.get(pushCellKey(prod.id, acc.id)) === 'no_link',
                  }"
                >
                  <Loader2 v-if="pushStates.get(pushCellKey(prod.id, acc.id)) === 'pushing'" class="h-3 w-3 animate-spin text-blue-600" />
                  <Check v-else-if="pushStates.get(pushCellKey(prod.id, acc.id)) === 'success'" class="h-3 w-3 text-emerald-600" />
                  <X v-else-if="pushStates.get(pushCellKey(prod.id, acc.id)) === 'error'" class="h-3 w-3 text-red-600" />
                  <Minus v-else class="h-3 w-3 text-gray-500" />
                </div>
                <div class="flex w-[68px] flex-col gap-0.5">
                  <!-- M-198: o número (também "—", NA, SV e ∅) no centro da
                       célula; o cartão preso à direita, na altura do número,
                       fora do fluxo — não empurra o número. -->
                  <div class="relative flex h-4 items-center justify-center" data-linha-preco>
                    <!-- M-197: o número clicável (quem pode enviar, célula com
                         preço, catálogo não bloqueado): mão, sublinhado ao
                         passar o mouse; com a pergunta aberta, anel azul de 2px.
                         O clique não seleciona a célula (.stop). -->
                    <button
                      v-if="numeroEnviavel(prod, acc)"
                      type="button"
                      class="tabular-nums cursor-pointer rounded-sm px-0.5 hover:underline"
                      :class="perguntaAbertaEm(prod.id, acc.id) ? 'ring-2 ring-primary' : ''"
                      title="Clique para enviar este preço ao marketplace"
                      data-numero-envia
                      @click.stop="abrirPerguntaEnvio(prod, acc, $event)"
                    >{{ liveCellLabel(prod, acc) }}</button>
                    <span v-else class="tabular-nums">{{ liveCellLabel(prod, acc) }}</span>
                    <!-- O cartão num espaço fixo (sempre reservado), preso à direita. -->
                    <div class="absolute inset-y-0 right-0 flex items-center gap-0.5" data-canto-direito>
                      <!-- M-15: clicar no cartão confere só esta célula; enquanto
                           lê, o indicador girando fica no lugar do cartão (o
                           espaço é fixo: o preço não se mexe). -->
                      <span class="inline-flex h-4 w-2.5 items-center justify-center">
                        <Loader2
                          v-if="conferindoCelula(prod.id, acc.id)"
                          class="block h-[10px] w-[10px] animate-spin text-red-600"
                          aria-label="Conferindo esta célula…"
                          data-cartao-conferindo
                        />
                        <button
                          v-else-if="cartaoDe(prod.id, acc.id) && celulaConferivel(prod.id, acc)"
                          type="button"
                          class="block h-[10px] w-[7px] rotate-12 rounded-[1px] bg-red-600 shadow-sm cursor-pointer hover:bg-red-700"
                          :title="tituloDoCartao(cartaoDe(prod.id, acc.id)!, true, erroDaCelula(prod.id, acc.id))"
                          :aria-label="tituloDoCartao(cartaoDe(prod.id, acc.id)!, true, erroDaCelula(prod.id, acc.id))"
                          data-cartao
                          data-cartao-clicavel
                          @click.stop="conferirCelula(prod.id, acc)"
                        />
                        <span
                          v-else-if="cartaoDe(prod.id, acc.id)"
                          class="block h-[10px] w-[7px] rotate-12 rounded-[1px] bg-red-600 shadow-sm cursor-help"
                          role="img"
                          :title="tituloDoCartao(cartaoDe(prod.id, acc.id)!, false, erroDaCelula(prod.id, acc.id))"
                          :aria-label="tituloDoCartao(cartaoDe(prod.id, acc.id)!, false, erroDaCelula(prod.id, acc.id))"
                          data-cartao
                        />
                        <span v-else class="invisible block h-[10px] w-[7px]" aria-hidden="true" />
                      </span>
                    </div>
                  </div>
                  <!-- Conferência (para todos desde o M-3): anúncio fora da margem
                       da linha (a do produto ou a Geral) → (!) e o preço dele.
                       M-8: preso no pé da célula (absolute), abaixo do preço sem
                       encostar nele e sem aumentar a linha de 34px.
                       M-335 (03/12/2026): "(!) 1190" (saiu a palavra "anúncio");
                       na célula enviada por variação, nenhuma fora e alguma
                       projetada à venda → "(1) 1175" em verde, no mesmo lugar. -->
                  <div
                    v-if="divergenciaDe(prod.id, acc.id)?.fora.length"
                    class="absolute inset-x-1 bottom-px truncate cursor-help text-[9px] font-bold leading-[9px] text-red-600 dark:text-red-400"
                    :title="tituloDivergencia(divergenciaDe(prod.id, acc.id)!)"
                    data-divergencia="1"
                  >
                    (!) {{ Math.round(divergenciaDe(prod.id, acc.id)!.fora[0].preco!) }}<template v-if="divergenciaDe(prod.id, acc.id)!.fora.length > 1"> +{{ divergenciaDe(prod.id, acc.id)!.fora.length - 1 }}</template>
                  </div>
                  <div
                    v-else-if="divergenciaDe(prod.id, acc.id)?.verde"
                    class="absolute inset-x-1 bottom-px truncate cursor-help text-[9px] font-bold leading-[9px] text-green-700"
                    :title="tituloVerde(divergenciaDe(prod.id, acc.id)!)"
                    data-projetado-ok="1"
                  >
                    ({{ divergenciaDe(prod.id, acc.id)!.verde!.precos }}) {{ divergenciaDe(prod.id, acc.id)!.verde!.valor }}<template v-if="divergenciaDe(prod.id, acc.id)!.verde!.outros > 0"> +{{ divergenciaDe(prod.id, acc.id)!.verde!.outros }}</template>
                  </div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <!-- M-197 (30/11/2026): a pergunta antes de enviar o preço de UMA
           célula — uma caixa da tela (não o confirm() do navegador), 6px
           abaixo do número e centralizada nele, por cima da tabela (fora da
           rolagem dela, sem ficar cortada). 260px, borda 0,75px, raio 8px,
           sombra, recuo 10px 12px. Cancelar, Esc ou clique fora fecham sem
           enviar; clicar em outro número troca a pergunta. -->
      <PopoverRoot :open="!!perguntaEnvioInfo" @update:open="aoMudarPerguntaEnvio">
        <PopoverPortal>
          <PopoverContent
            v-if="perguntaEnvio && perguntaEnvioInfo"
            :reference="perguntaEnvio.ancora"
            side="bottom"
            align="center"
            :side-offset="6"
            :collision-padding="8"
            hide-when-detached
            aria-label="Confirmar o envio do preço"
            data-pergunta-envio
            class="z-[70] max-w-[calc(100vw-16px)] rounded-[8px] border-[0.75px] border-border bg-background px-3 py-2.5 shadow-lg"
            :class="perguntaVariacoes ? 'w-[300px]' : 'w-[260px]'"
            @interact-outside="aoInteragirForaDaPergunta"
            @close-auto-focus="aoFecharPerguntaFoco"
          >
            <!-- M-335 (03/12/2026): célula enviada por variação — sem o preço no
                 título, quantas variações embaixo e a lista (300px; uma linha
                 por variação, 12px, traço fino, rolagem acima de 240px; só o
                 nome corta com "…"; o preço em negrito à direita). -->
            <template v-if="perguntaVariacoes">
              <p class="text-xs font-semibold text-foreground" data-pergunta-envio-titulo>
                Enviar para {{ perguntaEnvioInfo.conta }} ({{ perguntaEnvioInfo.plataforma }})?
              </p>
              <p class="mt-0.5 text-[11px] text-muted-foreground" data-pergunta-envio-linha>
                {{ perguntaEnvioInfo.produto }} · {{ perguntaVariacoes.resumo }}
              </p>
              <ul class="mt-2 max-h-[240px] overflow-y-auto border-t-[0.75px] border-border text-[12px]" data-pergunta-envio-variacoes>
                <li
                  v-for="(l, i) in perguntaVariacoes.linhas"
                  :key="i"
                  class="flex items-center gap-2 border-b-[0.75px] border-border py-1"
                  :title="l.dica"
                  data-pergunta-envio-variacao
                >
                  <span class="min-w-0 flex-1 truncate">{{ l.nome }}</span>
                  <span class="shrink-0 font-bold tabular-nums">{{ l.preco }}</span>
                </li>
              </ul>
            </template>
            <template v-else>
            <p class="text-xs font-semibold text-foreground" data-pergunta-envio-titulo>
              Enviar {{ perguntaEnvioInfo.preco }} para {{ perguntaEnvioInfo.conta }} ({{ perguntaEnvioInfo.plataforma }})?
            </p>
            <p class="mt-0.5 text-[11px] text-muted-foreground" data-pergunta-envio-linha>
              {{ perguntaEnvioInfo.produto }} · {{ perguntaEnvioInfo.grupo }}
            </p>
            </template>
            <div class="mt-2 flex justify-end gap-2">
              <button
                type="button"
                class="h-7 rounded-[8px] border-[0.75px] border-border bg-background px-2.5 text-xs font-medium text-foreground hover:bg-muted"
                data-acao="envio-cancelar"
                @click="fecharPerguntaEnvio"
              >
                Cancelar
              </button>
              <button
                type="button"
                class="h-7 rounded-[8px] border-[0.75px] border-primary bg-primary px-2.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
                data-acao="envio-confirmar"
                :disabled="pushing"
                @click="confirmarEnvio"
              >
                Enviar
              </button>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
    </section>

    <!-- ============================================ CONFERÊNCIA -->
    <!-- 04/12/2026: o relatório que era Marketing › Conferência; abre com os
         números do departamento aberto (os outros, no Layout dela). -->
    <section v-else-if="tab === 'conferencia'">
      <PrecosConferencia :departamento="department" :centros="departamentosDasTarefas" />
    </section>

    <!-- ============================================ TAREFAS e RESUMO -->
    <!-- As duas sub-abas têm filtro próprio para os departamentos. -->
    <section v-else-if="tab === 'tarefas'">
      <PrecosTarefas :departamentos="departamentosDasTarefas" />
    </section>
    <section v-else-if="tab === 'resumo'">
      <PrecosResumo :departamentos="departamentosDasTarefas" />
    </section>
    <!-- M-823: a tabela da tela Chamados só com as origens da Vendas; o "+ Abrir chamado" escolhe entre elas. -->
    <section v-else-if="tab === 'chamados'" data-gerente-chamados>
      <ChamadosPainel :origens="origensDoGerente('vendas')" modo="gerente" :origens-abrir="origensParaAbrir('vendas')" />
    </section>

    <!-- ============================================ FATURAMENTO -->
    <!-- A tela de Faturamento de antes (/faturamento), com os mesmos filtros
         e a mesma tabela (13/11/2026). -->
    <FaturamentoPainel v-else-if="tab === 'faturamento'" embutido />

    <!-- ============================================ COMISSÃO -->
    <!-- M-956 (Prévia 168): a comissão de cada equipe no mês; só administrador. -->
    <ComissaoPainel v-else-if="tab === 'comissao'" />
  </div>
</template>
