<script setup lang="ts">
// Cadastros › Produtos (M-29, Harry 24/11/2026): a lista oficial de categorias e
// tags de envio — tabela Tipo | Nome. Os filtros Tags e Categoria do Produtos 2
// (M-30) leem esta lista (GET /api/produto-cadastros/listas).
// Quem vê: permissão `cadastro_produtos` (view; a migration 0508 deu a quem já via
// alguma aba de Cadastros). Criar, editar e excluir: só
// administrador (o servidor confere; aqui os botões nem aparecem para os outros).
// Regras do servidor (routers/produto_cadastros.py): nome repetido no tipo é
// recusado; Categoria que ainda tem produto (base do ERP) não sai nem muda de
// nome; Tag de envio em uso pede confirmação com a contagem.
// M-75 (Harry 25/11/2026): tipo "Categoria de venda" = os grupos de margem/frete da aba Contas.
// NÃO é cadastro novo: são os segmentos filhos de Cadastros › Segmentos (o mesmo dado), com a
// raiz como centro de custo. Vão pelas rotas /categorias-venda; a nova entra no fim do
// centro de custo (até 5; até 10 desde a M-93, 26/11/2026 — a recusa da 11ª vem do servidor,
// «… já tem 10 categorias de venda.»), só a última sai (a do meio desde a M-91) e
// "Apple"/"Queima de estoque" não trocam de nome
// (o servidor confere e manda a frase). O menu "Centro de custo" do Novo cadastro vem de um
// lugar só: `centros_custo` da lista (services/categorias_venda.centros_do_menu no servidor).
// M-76: esse menu é a lista de Cadastros › Centro de custo. Centro novo aparece, mas ainda não
// recebe categoria de venda: ao escolher, a janela avisa e o Salvar fica travado (o servidor
// recusa com a mesma frase). Desde a M-89 o menu "Centro de custo" virou o menu "Tabela" (só os
// centros com tabela na aba Contas), e o centro novo nem aparece.
// M-84 (Harry 26/11/2026): a coluna "Centro de custo" saiu da tabela (fica Tipo | Nome | Ações);
// o centro continua nos dados, no Novo cadastro, no lápis e nos avisos.
// M-89 (Harry 26/11/2026): coluna "Tabela" antes de Tipo (Tabela | Tipo | Nome | Ações), vinda
// do servidor: Categoria e Tag de envio → "Produtos 2"; Categoria de venda → "Contas Celular",
// "Contas Eletro" ou "Contas Mala" (as do Catálogo não aparecem mais aqui); tipo novo
// "Tipo de conta" (tabela "Lojas": Celular, Eletro, Mala) só para ver — sem lápis nem lixeira.
// No Novo cadastro a pessoa escolhe primeiro a Tabela; o Tipo depende dela e, nas tabelas de
// Contas, a tabela é o centro de custo da Categoria de venda. No lápis a Tabela só aparece.
// M-90 (Harry 26/11/2026): a lixeira da Categoria de venda confere o uso só na tabela dela
// (Tabela de Preços e contas). Em uso, a janela não bloqueia: pede "Transferir para" (as outras
// categorias de venda ativas do mesmo centro, escolha única) e o botão "Transferir e excluir"
// manda o destino (DELETE ?destino_id=); o servidor transfere e exclui de uma vez. Sem uso,
// confirmação simples com os avisos do servidor (nome reservado, produtos da tela Produtos que
// ficam sem segmento). Categoria e Tag de envio seguem como antes.
// M-91 (Harry 26/11/2026): a lixeira da Categoria de venda aceita a do meio (não só a última).
// O GET /uso manda `sobem` (as que andam uma posição) e `contas_centro`; a janela lista o que
// acontece (transferência, colunas que andam levando margem/frete, margem/frete apagados, "Não dá
// para desfazer.") e o DELETE é o mesmo da M-90 — o servidor faz tudo num commit só.
// M-105 (Harry 27/11/2026): barra Excel | Atualizar | Novo tipo | Novo cadastro, no tamanho da
// barra da Tabela de Preços (btn btn-sm h-7 py-0; "recarregar" virou "Atualizar"). O Excel baixa
// a tabela inteira (Tabela | Tipo | Nome, sem Ações), no mesmo .csv do Excel da Tabela de Preços.
// M-106 (Harry 27/11/2026): botão "Layout ▾" no começo da barra (Layout | Excel | Atualizar | …),
// no desenho do Layout da Tabela de Preços, que só filtra linhas: Tabela | Tipo | Nome, cada um com
// caixinhas (múltipla escolha). A linha aparece quando os três valores dela estão marcados. Começa
// tudo marcado; vale só para a tela (não grava; o Atualizar mantém o que está marcado). O Excel
// continua baixando TODAS as linhas, com ou sem filtro (M-105).
// M-107 (Harry 27/11/2026): tipo novo "Cor" (Tabela "Produtos 2"), criado pela migration 0521 com a
// lista VAZIA; as cores entram pelo "+ Novo cadastro" e são as opções do campo Cor do cadastro do
// Produtos 2. Nada muda nesta tela: o tipo chega do servidor como os outros e segue as regras da
// Categoria lá (só administrador mexe; nome repetido recusado; cor em uso não sai — o GET /uso
// bloqueia e a janela só avisa, sem Excluir). Diferente da Categoria, renomear a cor em uso pode:
// o produto guarda o id da cor e passa a mostrar o nome novo.
// M-122 (Harry 28/11/2026): tipo novo "Condição" (Tabela "Produtos 2"), criado pela migration 0522
// JÁ com Avulso (saiu na M-462), Novo e Salvado; são as caixinhas do campo Condição do cadastro do Produtos 2 (o
// produto pode ter mais de uma). Nada muda nesta tela: as mesmas regras da Cor (condição em uso não
// sai — o GET /uso bloqueia; renomear pode).
// M-148 (Harry 28/11/2026): Cadastros virou grupo e esta tela virou CINCO sub-abas dele, uma por
// tipo — Produtos categoria (chave `categoria`), Produtos condições (`condicao`), Produtos cor
// (`cor`), Tag de envio (`tag_envio`) e Categoria de venda (`categoria_venda`) —, cada uma em
// /cadastros/<sub-aba> (definePageMeta.path; /cadastro-produtos leva a Produtos categoria, pelo
// nuxt.config.ts). Os dados são os mesmos (GET /api/produto-cadastros, que manda tudo; a tela
// separa) e a permissão também (`cadastro_produtos`). Em cada sub-aba: título = nome da sub-aba,
// tabela "Nome | Ações" em A–Z (Categoria de venda: "Centro de custo | Nome | Ações", com o nome do
// centro — "Celular", não "Contas Celular" —, em A–Z por centro e nome), sem a coluna Tabela;
// barra Layout | Excel | Atualizar | + Novo cadastro, que já abre no tipo da sub-aba. Saíram o
// "+ Novo tipo" (com o renomear tipo) e as linhas "Lojas | Tipo de conta" (o servidor segue
// mandando; a tela não mostra). Um tipo feito à mão no "+ Novo tipo" (sem chave) fica guardado no
// banco com os nomes dele, só não tem sub-aba. A–Z só na tela: os ids e a posição das categorias
// de venda (que escolhe margin{N} e shipping{N} na aba Contas) não mudam; a lixeira, o lápis e as
// rotas /categorias-venda são os de antes.
// M-203 (Harry 01/12/2026): cada Categoria (sub-aba Produtos categoria) pertence a um centro de
// custo, como a Categoria de venda. A tabela vira "Centro de custo | Nome | Ações" (também no
// Layout e no Excel), em A–Z por centro e nome; sem centro, "—". No Novo cadastro do tipo
// Categoria, o menu "Centro de custo" entre Tipo e Nome ("— escolha —" e TODOS os centros de
// Cadastros › Centro de custo em A–Z, sem o filtro do centrosDoMenu); vai no POST de sempre com
// `centro_custo_id`. No lápis da Categoria, o Tipo e o centro aparecem travados: só o nome muda.
// M-208 (Harry 01/12/2026): duas sub-abas novas, "Produtos composição" (tipo Composição, chave
// `composicao`; depois de Produtos categoria) e "Produtos modelo" (tipo Modelo, chave `modelo`;
// depois de Produtos cor), em A–Z. Os dois tipos têm centro de custo obrigatório (o nome é único
// no centro, o servidor confere) e a Composição tem a Estrutura ("+a001"). Tabelas "Centro de custo
// | Nome | Estrutura | Ações" e "Centro de custo | Nome | Ações" (Layout e Excel com as mesmas
// colunas), por centro e nome em A–Z com o número na ordem (Kit 1 … Kit 8; M1 … M6, ME1, ME2,
// P1 … P8); a Estrutura em letra de máquina 12px ("—" vazia). O menu Tipo do Novo cadastro ganha
// Composição e Modelo (A–Z); neles a janela pede Centro de custo (o menu da Categoria: todos os
// centros, A–Z), Nome ("ex.: Kit 1" / "ex.: M1 Listrada") e, só na Composição, Estrutura ("ex.:
// +a001"), e manda `centro_custo_id` (e `estrutura`) no POST de sempre. No lápis, Tipo e centro
// travados; o nome e a estrutura mudam (PATCH de sempre com `estrutura`). Em uso num produto, a
// lixeira só avisa (o GET /uso bloqueia, como a Cor).
// M-209 (Harry 01/12/2026): a tabela das sete sub-abas no visual da sub-aba Tabela de Preços da
// Tabela de Preços — sem linha vertical entre as colunas, cabeçalho branco de 24px, linhas de 34px
// só com o traço de cima, tudo no centro menos a 1ª coluna (Centro de custo; sem ele, o Nome), à
// esquerda. Só visual: dados, colunas, ordem, largura, lápis e lixeira como antes.
// M-323 (Harry 03/12/2026): na Categoria de venda, coluna "Obedece a margem mínima" entre Nome e
// Ações (caixinha; "—" sem valor). Só o administrador altera: o clique grava na hora (PATCH
// /categorias-venda/{id} só com `obedece_margem_minima`); enquanto grava a coluna fica travada; erro
// volta a caixinha e mostra a mensagem na faixa vermelha. No Novo cadastro a caixinha vem marcada e
// travada (o POST não muda); no lápis ela muda e o Salvar manda só o que mudou. O Excel ganha a
// coluna (Sim/Não/—). Sem o campo em nenhuma linha (servidor antigo), tela, janelas e Excel como antes.
// M-361 (03/12/2026): na Tag de envio, "Cidade" (de onde a tag sai) na tabela, no Excel, no Novo
// cadastro e no lápis. Só com `tag_com_cidade` na lista (a tabela já no banco); sem ele, tudo como
// antes.
// M-869 (14/12/2026): na Tag de envio, "Fornecedor" depois da Cidade (o fornecedor do armazém, para
// a conta a pagar da Estoque › Conferência) na tabela, no Excel, no Novo cadastro e no lápis. O
// campo é uma lista só com os fornecedores de Cadastros › Financeiro › Fornecedor (A–Z, com a opção
// vazia; sem nome digitado). Só com `tag_com_fornecedor` na lista; sem ele, tudo como antes.
// M-1103 (Financeiro passo 3, 18/12/2026): a coluna, o Excel e o campo dizem "Parceiro" (Fornecedor e
// Cliente viraram o Parceiro); a lista (o servidor, M-1099) traz os parceiros ATIVOS em A–Z e o da
// linha, mesmo inativo, segue no campo. Nomes internos (fornecedor_id) não mudam.
// M-1106 (Financeiro passo 3, 18/12/2026): na Tag de envio, "Empresa pagadora" (a empresa que paga o envio do
// armazém, M-1105) depois do Parceiro, na tabela e no Excel; na janela, embaixo do Parceiro, como na Equipe: as
// empresas de GET /api/companies (A–Z, pelo apelido) e o "—"; o PATCH só a leva se mudar. Mesma tabela do
// Parceiro: aparece com `tag_com_fornecedor`.
// M-413 (Harry 03/12/2026): o topo é o de Cadastros (components/CadastrosTopo.vue): título
// "Cadastros", as duas fileiras e a barra Layout | Excel | Atualizar | + Novo cadastro, da esquerda
// (Atualizar e Novo cadastro cheios na cor do tema; o menu do Layout abre alinhado à esquerda do
// botão). Saiu o título com o nome da sub-aba. A tabela é a de antes; só a moldura muda.
// M-551 (Harry 06/12/2026, pedido do dono): nas seis sub-abas Produtos categoria, composição,
// condições, cor, modelo e Tag de envio, incluir e excluir como Estoque › Produtos, com a peça
// comum da M-550 (composables/useSelecaoLote.ts, components/SelecaoLote*.vue): sem a coluna Ações;
// a caixinha na 1ª coluna; na barra Layout | Excel | Atualizar | + Incluir (branco; abre a janela
// do + Novo cadastro, que sai destas sub-abas) e, à direita, Selecionar todos | lixeira | "8
// categorias · 0 selecionadas" (o × limpa); clicar na linha (não na caixinha) abre a janela do
// lápis. Só o administrador inclui e exclui, como hoje: para os outros, + Incluir, lixeira e
// caixinhas desligados com a dica "Só administrador", e a linha não abre. A janela "Excluir
// selecionadas" traz o uso de cada um, do servidor ("em uso em 3 produtos"; o Excluir só liga
// quando ele chega), na frase da sub-aba. A rota de lote é POST /api/produto-cadastros/excluir-
// varios (com o tipo da sub-aba): confere em cada id o que a lixeira de um item confere — cor,
// condição, categoria, composição e modelo em uso são recusados; Novo e Salvado nunca saem; a tag
// em uso sai com o Excluir valendo como a confirmação de hoje, só com a MESMA contagem que a janela
// mostrou. Os recusados ficam marcados, com o motivo no aviso do fim. Sub-aba, filtro do Layout e
// Atualizar limpam a seleção. (A Categoria de venda ficou de fora da M-551; veio na M-579, abaixo.)
// M-579 (Harry 06/12/2026, regra 18): na Categoria de venda, incluir e excluir como no Estoque, com a
// peça comum da M-550 (composables/useSelecaoLote.ts; como usar: components/SelecaoLote.LEIAME.md).
// Saiu a coluna Ações (lápis e lixeira); na 1ª coluna, a caixinha de seleção; clicar na linha (fora
// da caixinha e da "Obedece a margem mínima", que grava como antes) abre a janela do lápis. Barra:
// Layout | Excel | Atualizar | + Incluir (branco; a janela do "+ Novo cadastro", que saiu desta
// sub-aba) e, à direita, Selecionar todos | lixeira | "18 categorias · 0 selecionadas". Incluir e
// excluir só administrador (os outros veem + Incluir, Selecionar todos, caixinhas e lixeira
// desligados com a dica "Só administrador"). Seleção padrão: sub-aba, Layout e Atualizar limpam.
// A lixeira abre "Excluir selecionadas" com o detalhe de cada uma vindo do servidor ("Celular ›
// regular — 25 produtos"; o Excluir liga quando ele chega) e o conteúdo da tela
// (components/CategoriaVendaExcluirJanela.vue): a confirmação de hoje das sem uso, o quadro de hoje
// das em uso com o TOTAL que muda e "Isso não volta sozinho.", e o menu "Transferir os produtos
// para" ("Não transferir" já escolhida; as outras ativas do centro das em uso, fora as marcadas).
// Vai tudo num pedido só (POST /categorias-venda/excluir-varios, com `destino_id`): sem uso sai;
// em uso só com o destino; "Não transferir": recusada ("em uso: N produtos") e segue marcada. O
// resultado diz quantas saíram, as recusadas com o motivo e quantos produtos foram e para onde.
// M-551 + M-579 juntas: as SETE sub-abas incluem e excluem pela peça da M-550, cada uma com a sua
// instância — as seis de produtos em `selecoes` (a da sub-aba aberta em `selecao`; rota comum POST
// /excluir-varios com o tipo) e a Categoria de venda em `selecaoVenda` (rota própria, com o destino
// e a janela dela). A caixinha da linha e o Atualizar usam a da sub-aba aberta (`selecaoDaAba`);
// clicar na linha abre o lápis em todas (administrador). Nenhuma sub-aba tem mais a coluna Ações nem
// o "+ Novo cadastro" (o "+ Incluir" abre a mesma janela).
import { isoToday } from '~/lib/date'
import { detalheTextoLote, numeroLote, rotaDeLote, useSelecaoLote, type DetalhesLote, type GeneroLote } from '~/composables/useSelecaoLote'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

definePageMeta({
  path: '/cadastros/:aba(produtos-categoria|produtos-composicao|produtos-condicoes|produtos-cor|produtos-modelo|tag-envio|categoria-venda)',
  middleware: ['permission'],
  permission: { resource: 'cadastro_produtos', action: 'view' },
})

type Tipo = { id: string; nome: string; chave: string | null; tabela?: string | null }
type Cadastro = {
  id: string
  tipo_id: string
  tipo_nome: string
  tipo_chave: string | null
  nome: string
  centro_custo?: string | null
  centro_custo_id?: string | null
  // M-208: só na Composição ("+a001"; null vazia).
  estrutura?: string | null
  ativa?: boolean
  tabela?: string | null
  // M-323: só na Categoria de venda (true obedece à margem mínima; sem o campo, "—").
  obedece_margem_minima?: boolean | null
  // M-361: só na Tag de envio ("Saltinho"; null sem cidade).
  cidade?: string | null
  // M-869: só na Tag de envio (o fornecedor do armazém; null sem fornecedor).
  fornecedor_id?: string | null
  fornecedor_nome?: string | null
  // M-1106: só na Tag de envio (a Empresa pagadora: id e apelido; null sem empresa).
  company_id?: string | null
  empresa_nome?: string | null
}
type Fornecedor = { id: string; nome: string }
type Empresa = { id: string; nome: string } // o nome é o apelido
type Centro = { id: string; nome: string; aceita_categoria?: boolean; tabela?: string | null }
type Uso = {
  regra: string | null
  produtos: number | null
  bloqueia: boolean
  mensagem: string | null
}
const CHAVE_VENDA = 'categoria_venda'
const CHAVE_CATEGORIA = 'categoria' // M-203: a Categoria também tem centro de custo
const CHAVE_COMPOSICAO = 'composicao' // M-208
const CHAVE_MODELO = 'modelo' // M-208
const CHAVE_TAG_ENVIO = 'tag_envio' // M-361: a Tag de envio tem a Cidade
// Os tipos com centro de custo obrigatório (no Novo cadastro; no lápis só aparece): Categoria
// (M-203), Composição e Modelo (M-208).
const CHAVES_COM_CENTRO: string[] = [CHAVE_CATEGORIA, CHAVE_COMPOSICAO, CHAVE_MODELO]
// M-208: as sub-abas em A–Z com o número na ordem (Kit 2 antes de Kit 10).
const CHAVES_NUMERO_NA_ORDEM: string[] = [CHAVE_COMPOSICAO, CHAVE_MODELO]
const ehVenda = (c: { tipo_chave?: string | null; chave?: string | null } | null | undefined) =>
  !!c && (c.tipo_chave === CHAVE_VENDA || c.chave === CHAVE_VENDA)

// M-148: as sub-abas (cinco; sete desde a M-208) — o caminho (/cadastros/<sub-aba>) → a chave do
// tipo das linhas. O nome (título) vem de lib/navGroups.
const SUBABAS = {
  'produtos-categoria': 'categoria',
  'produtos-composicao': CHAVE_COMPOSICAO,
  'produtos-condicoes': 'condicao',
  'produtos-cor': 'cor',
  'produtos-modelo': CHAVE_MODELO,
  'tag-envio': 'tag_envio',
  'categoria-venda': CHAVE_VENDA,
} as const
type SubAba = keyof typeof SUBABAS
// Os tipos da lista do Produtos 2 (as sub-abas de produtos; Composição e Modelo desde a M-208): o
// menu Tipo do Novo cadastro e do lápis. Categoria de venda é outro dado (rotas /categorias-venda)
// e não troca com eles.
const CHAVES_PRODUTOS: string[] = ['categoria', CHAVE_COMPOSICAO, 'condicao', 'cor', CHAVE_MODELO, 'tag_envio']
const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR')
// M-208: A–Z com o número na ordem (Kit 1 … Kit 10; M1 … M6, ME1, ME2, P1 … P8), como o servidor.
const azNumero = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { numeric: true })

const { api } = useApi()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const route = useRoute()
const subAba = computed<SubAba>(() => {
  const a = String(route.params.aba ?? '')
  return (a in SUBABAS ? a : 'produtos-categoria') as SubAba
})
const chaveDaAba = computed<string>(() => SUBABAS[subAba.value])
const abaEhVenda = computed(() => chaveDaAba.value === CHAVE_VENDA)
// M-203: as sub-abas com a coluna Centro de custo — Categoria de venda e Produtos categoria (e,
// desde a M-208, Produtos composição e Produtos modelo).
const abaComCentro = computed(() => abaEhVenda.value || CHAVES_COM_CENTRO.includes(chaveDaAba.value))
// M-208: a coluna Estrutura, só na Produtos composição.
const abaComEstrutura = computed(() => chaveDaAba.value === CHAVE_COMPOSICAO)
// A ordem da sub-aba: A–Z; na Produtos composição e na Produtos modelo, com o número na ordem.
const ordemDaAba = computed(() => (CHAVES_NUMERO_NA_ORDEM.includes(chaveDaAba.value) ? azNumero : az))

const tipos = ref<Tipo[]>([])
const cadastros = ref<Cadastro[]>([])
const centros = ref<Centro[]>([])
// M-361: o servidor já guarda a Cidade da Tag de envio? (`tag_com_cidade` na lista)
const tagComCidade = ref(false)
// M-869: o servidor já guarda o Fornecedor da Tag de envio? (`tag_com_fornecedor` na lista) E a
// lista do campo (GET /api/produto-cadastros/fornecedores; lida ao abrir a janela da Tag de envio).
const tagComFornecedor = ref(false)
const fornecedores = ref<Fornecedor[]>([])
// M-1106: a lista do campo Empresa pagadora (GET /api/companies; lida ao abrir a janela da Tag de envio).
const empresas = ref<Empresa[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

// A mensagem que o servidor manda (detail.mensagem) é frase de gente; o resto vira o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && d.mensagem) return d.mensagem
  if (typeof d === 'string') return d
  return d?.code || e?.message || 'erro'
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const r = await api<{
      tipos: Tipo[]
      cadastros: Cadastro[]
      centros_custo?: Centro[]
      tag_com_cidade?: boolean
      tag_com_fornecedor?: boolean
    }>('/api/produto-cadastros')
    tipos.value = r.tipos
    cadastros.value = r.cadastros
    centros.value = r.centros_custo ?? []
    tagComCidade.value = r.tag_com_cidade === true
    tagComFornecedor.value = r.tag_com_fornecedor === true
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    loading.value = false
  }
}

await load()

// M-148: as linhas da sub-aba (as do tipo dela), em A–Z — na Categoria de venda (e, desde a
// M-203, na Produtos categoria; desde a M-208, na Produtos composição e na Produtos modelo, com o
// número na ordem), por centro de custo e, dentro dele, por nome. Só a ordem da tela: nada muda
// no servidor.
const linhasDaAba = computed<Cadastro[]>(() => {
  const r = cadastros.value.filter((c) => c.tipo_chave === chaveDaAba.value)
  const ordem = ordemDaAba.value
  return abaComCentro.value
    ? r.sort((a, b) => ordem(a.centro_custo || '', b.centro_custo || '') || ordem(a.nome, b.nome))
    : r.sort((a, b) => ordem(a.nome, b.nome))
})
// M-323: o servidor já manda a marca "Obedece a margem mínima"? (alguma Categoria de venda com true
// ou false). Antes disso, tela, janelas e Excel ficam como antes.
const margemNoServidor = computed(() =>
  cadastros.value.some((c) => ehVenda(c) && typeof c.obedece_margem_minima === 'boolean'),
)
// M-323: a coluna "Obedece a margem mínima", só na Categoria de venda.
const abaComMargem = computed(() => abaEhVenda.value && margemNoServidor.value)
// M-361: a coluna "Cidade", só na Tag de envio (e só com o servidor que já guarda a cidade).
const abaComCidade = computed(() => chaveDaAba.value === CHAVE_TAG_ENVIO && tagComCidade.value)
// M-869: a coluna "Fornecedor", depois da Cidade, só na Tag de envio.
const abaComFornecedor = computed(() => chaveDaAba.value === CHAVE_TAG_ENVIO && tagComFornecedor.value)
// M-1106: a coluna "Empresa pagadora", depois do Parceiro (a mesma tabela do servidor).
const abaComEmpresa = abaComFornecedor
// M-551: as seis sub-abas que incluem e excluem como Estoque › Produtos (todas menos a Categoria de
// venda) e o que cada uma passa à peça de seleção: o contador ("8 categorias · 0 selecionadas";
// "16 modelos · 0 selecionados") e a palavra da frase da janela ("Cor em uso por algum produto…").
type NomesLote = { singular: string; plural: string; genero: GeneroLote; regra: string }
const NOMES_LOTE: Record<string, NomesLote> = {
  [CHAVE_CATEGORIA]: { singular: 'categoria', plural: 'categorias', genero: 'a', regra: 'Categoria' },
  [CHAVE_COMPOSICAO]: { singular: 'composição', plural: 'composições', genero: 'a', regra: 'Composição' },
  condicao: { singular: 'condição', plural: 'condições', genero: 'a', regra: 'Condição' },
  cor: { singular: 'cor', plural: 'cores', genero: 'a', regra: 'Cor' },
  [CHAVE_MODELO]: { singular: 'modelo', plural: 'modelos', genero: 'o', regra: 'Modelo' },
  [CHAVE_TAG_ENVIO]: { singular: 'tag', plural: 'tags', genero: 'a', regra: 'Tag' },
}
const abaComLote = computed(() => chaveDaAba.value in NOMES_LOTE)
// M-551 + M-579: as sub-abas com a peça de seleção — as seis de produtos (M-551) e a Categoria de
// venda (M-579), cada uma com a sua (`selecoes` e `selecaoVenda`): a caixinha na frente, sem Ações,
// "+ Incluir" e clicar na linha edita.
const abaComSelecao = computed(() => abaComLote.value || abaEhVenda.value)
// Centro de custo | Nome | Ações na Categoria de venda, na Produtos categoria e na Produtos
// modelo; Centro de custo | Nome | Estrutura | Ações na Produtos composição (M-208); Nome | Ações
// nas outras. M-323: Centro de custo | Nome | Obedece a margem mínima | Ações na Categoria de venda.
// M-361: Nome | Cidade | Ações na Tag de envio. M-551: nas seis sub-abas de produtos, a caixinha
// de seleção na frente e sem Ações. M-579: na Categoria de venda também. Juntas: a caixinha na
// frente nas sete sub-abas e nenhuma com Ações.
const colunas = computed(
  () =>
    (abaComSelecao.value ? 1 : 0) +
    (abaComCentro.value ? 1 : 0) +
    1 +
    (abaComCidade.value ? 1 : 0) +
    (abaComFornecedor.value ? 1 : 0) +
    (abaComEmpresa.value ? 1 : 0) +
    (abaComEstrutura.value ? 1 : 0) +
    (abaComMargem.value ? 1 : 0),
)

// ---------------------------------------------------------------- M-323: caixinha da margem mínima
// O texto da caixinha no Excel: "Sim", "Não" ou "—" (sem valor).
function textoMargem(c: Cadastro): string {
  if (c.obedece_margem_minima === true) return 'Sim'
  if (c.obedece_margem_minima === false) return 'Não'
  return '—'
}
// A Categoria de venda cuja caixinha está gravando (a coluna toda espera).
const margemSalvando = ref<string | null>(null)
// Só o administrador altera (como o lápis); enquanto uma grava, todas ficam travadas.
const margemTravada = computed(() => !isAdmin.value || margemSalvando.value !== null)

// Grava ao clicar (molde: caixinha "Tabela de Preços" de Cadastros › Centro de custo), sem
// confirmação nem mensagem de sucesso. Deu certo: a linha fica com o valor devolvido. Erro: a
// caixinha volta ao que era e a mensagem do servidor vai para a faixa vermelha (até a próxima
// gravação ou o Atualizar).
async function alternarMargem(c: Cadastro, ev: Event) {
  const input = ev.target as HTMLInputElement
  const marcar = input.checked
  if (margemTravada.value) {
    input.checked = c.obedece_margem_minima === true
    return
  }
  margemSalvando.value = c.id
  error.value = null
  try {
    const out = await api<Partial<Cadastro>>(`/api/produto-cadastros/categorias-venda/${c.id}`, {
      method: 'PATCH',
      body: { obedece_margem_minima: marcar },
    })
    const linha = cadastros.value.find((x) => x.id === c.id)
    if (linha) {
      linha.obedece_margem_minima = typeof out?.obedece_margem_minima === 'boolean' ? out.obedece_margem_minima : marcar
    }
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    const linha = cadastros.value.find((x) => x.id === c.id) ?? c
    input.checked = linha.obedece_margem_minima === true
    margemSalvando.value = null
  }
}

// ---------------------------------------------------------------- Excel (M-105)
// Todas as linhas da sub-aba, na ordem da tela; em cada célula o mesmo texto da tela (a marca
// "inativa" vem depois do nome, como aparece). A coluna Ações não vai. M-208: as colunas da tela
// (a Estrutura na Produtos composição, "—" vazia).
function linhasExcel(): string[][] {
  const nome = (c: Cadastro) => (c.ativa === false ? `${c.nome} inativa` : c.nome)
  const centro = abaComCentro.value
  const estrutura = abaComEstrutura.value
  // M-323: "Obedece a margem mínima" depois do Nome, na Categoria de venda ("Sim", "Não" ou "—").
  const margem = abaComMargem.value
  // M-361: "Cidade" depois do Nome, na Tag de envio ("—" vazia).
  const cidade = abaComCidade.value
  // M-869: "Fornecedor" depois da Cidade, na Tag de envio ("—" vazio).
  const fornecedor = abaComFornecedor.value
  // M-1106: "Empresa pagadora" depois do Parceiro ("—" vazia).
  const empresa = abaComEmpresa.value
  const cabecalho = [
    ...(centro ? ['Centro de custo'] : []),
    'Nome',
    ...(cidade ? ['Cidade'] : []),
    ...(fornecedor ? ['Parceiro'] : []),
    ...(empresa ? ['Empresa pagadora'] : []),
    ...(margem ? ['Obedece a margem mínima'] : []),
    ...(estrutura ? ['Estrutura'] : []),
  ]
  return [
    cabecalho,
    ...linhasDaAba.value.map((c) => [
      ...(centro ? [c.centro_custo || '—'] : []),
      nome(c),
      ...(cidade ? [c.cidade || '—'] : []),
      ...(fornecedor ? [c.fornecedor_nome || '—'] : []),
      ...(empresa ? [c.empresa_nome || '—'] : []),
      ...(margem ? [textoMargem(c)] : []),
      ...(estrutura ? [c.estrutura || '—'] : []),
    ]),
  ]
}

// O mesmo arquivo do Excel da Tabela de Preços (pages/pricing/[tab].vue, handleExportExcel):
// .csv com vírgula, tudo entre aspas e o BOM para o Excel abrir os acentos certos.
function baixarExcel() {
  if (!linhasDaAba.value.length) return
  const csv = linhasExcel().map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-${subAba.value}-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ---------------------------------------------------------------- Layout ▾ (M-106): filtros de linha
// M-148: um filtro por coluna da sub-aba — Nome; na Categoria de venda (e na Produtos categoria,
// M-203; na Produtos modelo, M-208), Centro de custo e Nome; na Produtos composição (M-208),
// Centro de custo, Nome e Estrutura.
type CampoFiltro = 'centro' | 'nome' | 'estrutura'
type Filtro = { campo: CampoFiltro; titulo: string; largura: string }
const FILTRO_CENTRO: Filtro = { campo: 'centro', titulo: 'Centro de custo', largura: 'sm:w-[170px]' }
const FILTRO_NOME: Filtro = { campo: 'nome', titulo: 'Nome', largura: 'sm:w-[200px]' }
const FILTRO_ESTRUTURA: Filtro = { campo: 'estrutura', titulo: 'Estrutura', largura: 'sm:w-[170px]' }
const FILTROS_LAYOUT = computed<Filtro[]>(() => [
  ...(abaComCentro.value ? [FILTRO_CENTRO] : []),
  FILTRO_NOME,
  ...(abaComEstrutura.value ? [FILTRO_ESTRUTURA] : []),
])
// O valor da linha em cada filtro (o mesmo texto que aparece na célula).
function valorDoFiltro(c: Cadastro, campo: CampoFiltro): string {
  if (campo === 'centro') return c.centro_custo || '—'
  if (campo === 'estrutura') return c.estrutura || '—'
  return c.nome
}
// Guarda as DESMARCADAS: vazio = tudo marcado (o começo). Assim um valor novo, de linha
// cadastrada depois, já entra marcado.
const filtrosDesmarcados = ref<Record<CampoFiltro, string[]>>({ centro: [], nome: [], estrutura: [] })
// As opções de cada filtro: os valores da sub-aba inteira, sem repetir, na ordem da sub-aba (A–Z;
// com o número na ordem na Produtos composição e na Produtos modelo) (não dependem do que está
// marcado nos outros filtros).
const opcoesFiltro = computed<Record<CampoFiltro, string[]>>(() => {
  const r = { centro: [], nome: [], estrutura: [] } as Record<CampoFiltro, string[]>
  for (const f of FILTROS_LAYOUT.value) {
    r[f.campo] = [...new Set(linhasDaAba.value.map((c) => valorDoFiltro(c, f.campo)))].sort(ordemDaAba.value)
  }
  return r
})

function marcado(campo: CampoFiltro, valor: string): boolean {
  return !filtrosDesmarcados.value[campo].includes(valor)
}

function alternarFiltro(campo: CampoFiltro, valor: string, marcar: boolean) {
  const lista = filtrosDesmarcados.value[campo].filter((v) => v !== valor)
  if (!marcar) lista.push(valor)
  filtrosDesmarcados.value = { ...filtrosDesmarcados.value, [campo]: lista }
}

// "Marcar todas" / "Limpar" de um filtro só.
function marcarFiltro(campo: CampoFiltro, marcar: boolean) {
  filtrosDesmarcados.value = { ...filtrosDesmarcados.value, [campo]: marcar ? [] : [...opcoesFiltro.value[campo]] }
}

// Algum filtro ligado (alguma caixinha desmarcada): o botão Layout fica com a borda azul.
const filtroLigado = computed(() =>
  FILTROS_LAYOUT.value.some((f) => opcoesFiltro.value[f.campo].some((v) => !marcado(f.campo, v))),
)

// As linhas da tela: as da sub-aba com os valores de todos os filtros marcados ao mesmo tempo.
const cadastrosVisiveis = computed(() =>
  linhasDaAba.value.filter((c) => FILTROS_LAYOUT.value.every((f) => marcado(f.campo, valorDoFiltro(c, f.campo)))),
)

// ---------------------------------------------------------------- M-579: seleção e lixeira (Categoria de venda)
// O destino dos produtos das em uso, escolhido na janela ('' = "Não transferir"); zera a cada janela.
const destinoLote = ref('')
const rotaVenda = rotaDeLote<Cadastro>({
  api,
  url: '/api/produto-cadastros/categorias-venda/excluir-varios',
  idDe: (c) => c.id,
  corpo: () => ({ destino_id: destinoLote.value || null }),
})
const selecaoVenda = useSelecaoLote<Cadastro>({
  // As linhas da tela (sub-aba e Layout de agora); nas outras sub-abas, nenhuma.
  itens: () => (abaEhVenda.value ? cadastrosVisiveis.value : []),
  idDe: (c) => c.id,
  nomeDe: (c) => `${c.centro_custo || '—'} › ${c.nome}`,
  singular: 'categoria',
  plural: 'categorias',
  genero: 'a', // "18 categorias · 0 selecionadas", "2 excluídas"
  limparAo: [subAba, filtrosDesmarcados],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaVenda.detalhe, // "25 produtos" / "sem uso" de cada uma; o Excluir liga quando chega
    lote: rotaVenda.lote,
    aoAbrir: () => {
      destinoLote.value = ''
    },
  },
  aoTerminar: () => load(), // a releitura não limpa as recusadas
})
// Clicar na linha (linhaAbre/abrirLinha) e o Atualizar (atualizar): junto com os da M-551, mais
// abaixo, para as sete sub-abas.

// ---------------------------------------------------------------- + Novo cadastro / lápis
// M-148: o "+ Novo cadastro" já abre no tipo da sub-aba. Nas de produtos, o menu Tipo tem os
// quatro tipos da lista do Produtos 2 (o da sub-aba marcado); na Categoria de venda, no lugar
// do Tipo vem o menu Centro de custo (os centros com tabela na aba Contas, pelo nome, em A–Z) e,
// no lápis, o centro só aparece. Saiu o menu "Tabela" (M-89): cada sub-aba já é uma tabela.
const cadAberto = ref(false)
const cadEditando = ref<Cadastro | null>(null)
const cadTipo = ref('')
const cadCentro = ref('') // Categoria de venda nova: o id do centro de custo escolhido
const cadNome = ref('')
const cadEstrutura = ref('') // M-208: a Estrutura da Composição ("+a001")
const cadCidade = ref('') // M-361: a Cidade da Tag de envio ("Saltinho")
const cadFornecedor = ref('') // M-869: o id do Fornecedor da Tag de envio ('' = sem fornecedor)
const cadEmpresa = ref('') // M-1106: o id da Empresa pagadora da Tag de envio ('' = sem empresa)
// M-323: a caixinha "Obedece a margem mínima" do lápis da Categoria de venda e o valor da linha ao
// abrir a janela (o Salvar manda só o que mudou).
const cadMargem = ref(true)
const cadMargemInicial = ref(true)
const cadErro = ref<string | null>(null)
const cadAviso = ref<string | null>(null) // tag em uso: confirmar a troca
const cadSalvando = ref(false)

// O menu Tipo (sub-abas de produtos): os tipos da lista do Produtos 2, em A–Z (a ordem do
// servidor; M-208: Categoria | Composição | Condição | Cor | Modelo | Tag de envio).
const tiposDoMenu = computed(() =>
  tipos.value.filter((t) => !!t.chave && CHAVES_PRODUTOS.includes(t.chave)).sort((a, b) => az(a.nome, b.nome)),
)
// O menu Centro de custo (Categoria de venda nova): os centros que recebem categoria de venda.
// Centro novo, sem raiz, não tem tabela na aba Contas e não entra (o servidor também recusa).
const centrosDoMenu = computed(() =>
  centros.value.filter((c) => c.aceita_categoria !== false).sort((a, b) => az(a.nome, b.nome)),
)
// A janela é de Categoria de venda? (o lápis segue a linha; o Novo cadastro, a sub-aba)
const cadEhVenda = computed(() => (cadEditando.value ? ehVenda(cadEditando.value) : abaEhVenda.value))
// M-323: a janela mostra a caixinha "Obedece a margem mínima"? (Categoria de venda, com o campo já
// vindo do servidor; no Novo cadastro ela fica marcada e travada).
const cadComMargem = computed(() => cadEhVenda.value && margemNoServidor.value)
// O tipo da janela (fora a Categoria de venda): o lápis segue a linha; o Novo cadastro, o Tipo
// escolhido.
const chaveDaJanela = computed<string | null>(() =>
  cadEhVenda.value
    ? null
    : (cadEditando.value ? cadEditando.value.tipo_chave : tipos.value.find((t) => t.id === cadTipo.value)?.chave) ?? null,
)
// M-203: a janela é de Categoria?
const cadEhCategoria = computed(() => chaveDaJanela.value === CHAVE_CATEGORIA)
// M-208: a janela é de um tipo com centro de custo (Categoria, Composição ou Modelo)? Pede o
// centro no Novo cadastro; no lápis, Tipo e centro travados.
const cadTemCentro = computed(() => !!chaveDaJanela.value && CHAVES_COM_CENTRO.includes(chaveDaJanela.value))
// M-208: a janela é de Composição? (o campo Estrutura)
const cadEhComposicao = computed(() => chaveDaJanela.value === CHAVE_COMPOSICAO)
// M-361: o Tipo escolhido na janela (também no lápis, que pode trocá-lo) é Tag de envio, com o
// servidor que já guarda a cidade? (o campo Cidade)
const cadComCidade = computed(
  () => tagComCidade.value && tipos.value.find((t) => t.id === cadTipo.value)?.chave === CHAVE_TAG_ENVIO,
)
// M-361: a Cidade digitada sem os espaços das pontas; vazia → null (sem cidade).
const cidadeDigitada = () => cadCidade.value.trim() || null
// M-869: o Tipo escolhido na janela é Tag de envio, com o servidor que já guarda o fornecedor? (o
// campo Fornecedor) E o escolhido ('' → null, sem fornecedor).
const cadComFornecedor = computed(
  () => tagComFornecedor.value && tipos.value.find((t) => t.id === cadTipo.value)?.chave === CHAVE_TAG_ENVIO,
)
const fornecedorEscolhido = () => cadFornecedor.value || null
// A lista do campo: lida a cada abertura da janela (o cadastro Financeiro pode ter mudado). O
// fornecedor da linha que saiu da lista continua aparecendo, para não sumir da janela.
const fornecedoresDoCampo = computed(() => {
  const lista = [...fornecedores.value]
  const c = cadEditando.value
  if (c?.fornecedor_id && !lista.some((f) => f.id === c.fornecedor_id)) {
    lista.push({ id: c.fornecedor_id, nome: c.fornecedor_nome || '—' })
  }
  return lista.sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }))
})
// Chamada ao abrir a janela e quando o Tipo muda nela (o lápis pode trocar o Tipo para Tag de
// envio com a janela já aberta).
async function lerFornecedores() {
  if (!cadComFornecedor.value) return
  try {
    fornecedores.value = await api<Fornecedor[]>('/api/produto-cadastros/fornecedores')
  } catch (e: any) {
    cadErro.value = `Não foi possível ler os parceiros: ${msgErro(e)}`
  }
}
// M-1106: a Empresa pagadora escolhida ('' → null) e a lista do campo (a da linha sempre aparece).
const empresaEscolhida = () => cadEmpresa.value || null
const empresasDoCampo = computed(() => {
  const lista = [...empresas.value]
  const c = cadEditando.value
  if (c?.company_id && !lista.some((e) => e.id === c.company_id)) lista.push({ id: c.company_id, nome: c.empresa_nome || '—' })
  return lista.sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }))
})
async function lerEmpresas() {
  if (!cadComFornecedor.value) return
  try {
    const r = await api<{ id: string; apelido?: string | null }[]>('/api/companies')
    empresas.value = (Array.isArray(r) ? r : []).map((c) => ({ id: String(c.id), nome: String(c.apelido ?? '') }))
  } catch (e: any) {
    cadErro.value = `Não foi possível ler as empresas: ${msgErro(e)}`
  }
}
// O Tipo mudou na janela: as duas listas da Tag de envio.
function lerListasDaTag() {
  void lerFornecedores()
  void lerEmpresas()
}
// M-203: o Tipo da janela. No lápis de um cadastro sem centro, sem "Categoria" (nem, desde a
// M-208, "Composição" e "Modelo"): esses tipos têm centro de custo e o lápis não escolhe centro
// (o servidor recusa com "Escolha o centro de custo."), como a Categoria de venda, que também não
// está nesse menu.
const tiposDaJanela = computed(() =>
  cadEditando.value && !cadTemCentro.value
    ? tiposDoMenu.value.filter((t) => !CHAVES_COM_CENTRO.includes(t.chave ?? ''))
    : tiposDoMenu.value,
)
// M-203: o menu Centro de custo da Categoria nova (M-208: também da Composição e do Modelo) —
// TODOS os centros de Cadastros › Centro de custo, em A–Z (sem o filtro "Tabela de Preços" do
// centrosDoMenu: Insumos não tem tabela).
const centrosDaCategoria = computed(() => [...centros.value].sort((a, b) => az(a.nome, b.nome)))
// O exemplo no campo Nome (M-208: "ex.: Kit 1" na Composição, "ex.: M1 Listrada" no Modelo).
const exemploNome = computed(() => {
  if (cadEhVenda.value) return 'ex.: Acessórios'
  if (chaveDaJanela.value === CHAVE_COMPOSICAO) return 'ex.: Kit 1'
  if (chaveDaJanela.value === CHAVE_MODELO) return 'ex.: M1 Listrada'
  return 'ex.: .sp ou Celular'
})

function abrirCadastro(c: Cadastro | null = null) {
  cadAberto.value = true
  cadEditando.value = c
  // Novo cadastro: o tipo da sub-aba; lápis: o da linha. Categoria de venda não usa o Tipo.
  cadTipo.value = c?.tipo_id ?? tiposDoMenu.value.find((t) => t.chave === chaveDaAba.value)?.id ?? ''
  cadCentro.value = ''
  cadNome.value = c?.nome ?? ''
  cadEstrutura.value = c?.estrutura ?? ''
  cadCidade.value = c?.cidade ?? ''
  cadFornecedor.value = c?.fornecedor_id ?? ''
  cadEmpresa.value = c?.company_id ?? ''
  // M-323: Novo cadastro sempre marcada; lápis, o valor da linha.
  cadMargem.value = c ? c.obedece_margem_minima === true : true
  cadMargemInicial.value = cadMargem.value
  cadErro.value = null
  cadAviso.value = null
  // M-869: a lista do campo Fornecedor, só na janela da Tag de envio. M-1106: e a das empresas.
  lerListasDaTag()
}

function fecharCadastro() {
  cadAberto.value = false
  cadEditando.value = null
}

async function salvarCadastro(confirmar = false) {
  if (cadEhVenda.value) {
    if (!cadEditando.value && !cadCentro.value) {
      cadErro.value = 'Escolha o centro de custo.'
      return
    }
    if (!cadNome.value.trim()) {
      cadErro.value = 'Digite o nome.'
      return
    }
  } else if (cadTemCentro.value && !cadEditando.value && !cadCentro.value) {
    // M-203: a Categoria nova precisa do centro de custo (no lápis ele não muda). M-208: a
    // Composição e o Modelo também.
    cadErro.value = 'Escolha o centro de custo.'
    return
  } else if (!cadTipo.value || !cadNome.value.trim()) {
    cadErro.value = 'Escolha o tipo e digite o nome.'
    return
  }
  cadSalvando.value = true
  cadErro.value = null
  try {
    if (cadEhVenda.value) {
      // M-75: o segmento filho (mesmo dado da aba Segmentos); o lápis só troca o nome.
      // M-323: com a caixinha, um PATCH só com o que mudou desde a abertura (nome, a marca ou os
      // dois); nada mudou, o nome, como antes.
      if (cadEditando.value) {
        const body: Record<string, unknown> = {}
        const margemMudou = cadComMargem.value && cadMargem.value !== cadMargemInicial.value
        if (cadNome.value !== cadEditando.value.nome || !margemMudou) body.nome = cadNome.value
        if (margemMudou) body.obedece_margem_minima = cadMargem.value
        await api(`/api/produto-cadastros/categorias-venda/${cadEditando.value.id}`, {
          method: 'PATCH',
          body,
        })
      } else {
        await api('/api/produto-cadastros/categorias-venda', {
          method: 'POST',
          body: { centro_custo_id: cadCentro.value, nome: cadNome.value },
        })
      }
    } else if (cadEditando.value) {
      // M-208: o lápis da Composição manda também a estrutura (vazia apaga).
      const body: Record<string, unknown> = { tipo_id: cadTipo.value, nome: cadNome.value, confirmar }
      if (cadEhComposicao.value) body.estrutura = cadEstrutura.value
      // M-361: a Cidade da Tag de envio só quando mudou (vazia vai null e apaga).
      if (cadComCidade.value && cidadeDigitada() !== (cadEditando.value.cidade ?? null)) body.cidade = cidadeDigitada()
      // M-869: o Fornecedor da Tag de envio só quando mudou (vazio vai null e tira).
      if (cadComFornecedor.value && fornecedorEscolhido() !== (cadEditando.value.fornecedor_id ?? null)) {
        body.fornecedor_id = fornecedorEscolhido()
      }
      // M-1106: a Empresa pagadora também só quando mudou (vazia vai null e tira).
      if (cadComFornecedor.value && empresaEscolhida() !== (cadEditando.value.company_id ?? null)) {
        body.company_id = empresaEscolhida()
      }
      await api(`/api/produto-cadastros/${cadEditando.value.id}`, { method: 'PATCH', body })
    } else {
      // M-203: a Categoria vai com o centro de custo escolhido. M-208: a Composição e o Modelo
      // também; a Composição, com a estrutura.
      const body: Record<string, unknown> = { tipo_id: cadTipo.value, nome: cadNome.value }
      if (cadTemCentro.value) body.centro_custo_id = cadCentro.value
      if (cadEhComposicao.value) body.estrutura = cadEstrutura.value
      // M-361: a Tag de envio só leva a Cidade preenchida (sem ela, o POST de sempre).
      if (cadComCidade.value && cidadeDigitada()) body.cidade = cidadeDigitada()
      // M-869: e o Fornecedor escolhido.
      if (cadComFornecedor.value && fornecedorEscolhido()) body.fornecedor_id = fornecedorEscolhido()
      // M-1106: e a Empresa pagadora escolhida.
      if (cadComFornecedor.value && empresaEscolhida()) body.company_id = empresaEscolhida()
      await api('/api/produto-cadastros', { method: 'POST', body })
    }
    fecharCadastro()
    await load()
  } catch (e: any) {
    const d = e?.data?.detail
    if (d?.code === 'tag_em_uso' && !confirmar) {
      cadAviso.value = `${d.mensagem || 'Há produtos com esta tag.'} Trocar mesmo assim?`
    } else {
      cadErro.value = msgErro(e)
    }
  } finally {
    cadSalvando.value = false
  }
}

// ---------------------------------------------------------------- M-551: incluir/excluir vários
// Uma peça de seleção por sub-aba de produtos (cada uma com o contador e o gênero dela); só a da
// sub-aba aberta recebe linhas. As linhas são as VISÍVEIS (filtro do Layout de agora): nunca vai
// ao servidor linha escondida. Trocar de sub-aba ou mexer no filtro limpa a seleção; o Atualizar
// também (a releitura depois do Excluir ou do Salvar, não).
// O nome na janela e nos recusados: o da linha; com o mesmo nome em outro centro de custo na
// sub-aba (Kit 1 de Celular e Kit 1 de Mala), "Kit 1 · Celular".
const nomesRepetidos = computed(() => {
  const vistos = new Set<string>()
  const repetidos = new Set<string>()
  for (const c of linhasDaAba.value) {
    const k = c.nome.trim().toLowerCase()
    if (vistos.has(k)) repetidos.add(k)
    vistos.add(k)
  }
  return repetidos
})
function nomeLote(c: Cadastro): string {
  return c.centro_custo && nomesRepetidos.value.has(c.nome.trim().toLowerCase()) ? `${c.nome} · ${c.centro_custo}` : c.nome
}
// A frase da janela (item 5 do pedido): "2 cores serão excluídas: Azul (sem uso), Azul Escuro (em
// uso em 3 produtos). Cor em uso por algum produto é recusada e continua na lista." O uso de cada
// um (do servidor) vai entre parênteses quando chega; antes, só os nomes.
function fraseLote(chave: string, itens: Cadastro[], detalhes: DetalhesLote | null): string {
  const n = NOMES_LOTE[chave]
  const um = itens.length === 1
  const nomes = itens
    .map((c) => {
      const uso = detalheTextoLote(detalhes?.[c.id])
      return uso ? `${nomeLote(c)} (${uso})` : nomeLote(c)
    })
    .join(', ')
  const quantos = `${numeroLote(itens.length)} ${um ? n.singular : n.plural}`
  const inicio = `${quantos} ${um ? 'será' : 'serão'} excluíd${n.genero}${um ? '' : 's'}: ${nomes}.`
  if (chave === CHAVE_TAG_ENVIO) return `${inicio} Atenção: tags controlam estoque e envio.`
  const regra = `${n.regra} em uso por algum produto é recusad${n.genero} e continua na lista.`
  return chave === 'condicao' ? `${inicio} ${regra} Novo e Salvado nunca saem.` : `${inicio} ${regra}`
}
// A confirmação de hoje da tag em uso, embaixo da frase: "3 produtos terminam com “.ci”. Excluir
// mesmo assim?" (o aviso de cada tag em uso, vindo com o uso; o servidor só aceita a tag cuja
// contagem é a mesma que a janela mostrou).
function confirmacaoTag(itens: Cadastro[], detalhes: DetalhesLote | null): string {
  if (chaveDaAba.value !== CHAVE_TAG_ENVIO || !detalhes) return ''
  const avisos: string[] = []
  for (const c of itens) {
    const d = detalhes[c.id]
    if (d && typeof d === 'object' && d.falhou !== true && typeof d.aviso === 'string' && d.aviso.trim()) avisos.push(d.aviso.trim())
  }
  return avisos.length ? `${avisos.join(' ')} Excluir mesmo assim?` : ''
}
function criarSelecao(chave: string) {
  const n = NOMES_LOTE[chave]
  const rota = rotaDeLote<Cadastro>({
    api,
    url: '/api/produto-cadastros/excluir-varios',
    idDe: (c) => c.id,
    // O tipo da sub-aba: o servidor recusa o id de outro tipo.
    corpo: () => ({ tipo_id: tipos.value.find((t) => t.chave === chave)?.id ?? null }),
  })
  return useSelecaoLote<Cadastro>({
    itens: () => (chaveDaAba.value === chave ? cadastrosVisiveis.value : []),
    idDe: (c) => c.id,
    nomeDe: nomeLote,
    singular: n.singular,
    plural: n.plural,
    genero: n.genero,
    limparAo: [subAba, filtrosDesmarcados],
    excluir: {
      pode: isAdmin,
      dica: 'Só administrador',
      detalhe: rota.detalhe,
      lote: rota.lote,
      frase: (itens, detalhes) => fraseLote(chave, itens, detalhes),
      lista: false, // a frase já diz os nomes (com o uso de cada um)
    },
    aoTerminar: () => load(),
  })
}
const selecoes: Record<string, ReturnType<typeof criarSelecao>> = Object.fromEntries(
  Object.keys(NOMES_LOTE).map((chave) => [chave, criarSelecao(chave)]),
)
// A peça da sub-aba aberta entre as seis de produtos (nenhuma na Categoria de venda, que tem a
// dela: selecaoVenda, M-579).
const selecao = computed(() => selecoes[chaveDaAba.value] ?? null)
// M-551 + M-579: a peça da sub-aba aberta entre as sete (a caixinha da linha e o Atualizar).
const selecaoDaAba = computed(() => selecao.value ?? (abaEhVenda.value ? selecaoVenda : null))
// Clicar na linha (não na caixinha) abre a janela do lápis: nas sete sub-abas (M-551 nas seis de
// produtos; M-579 na Categoria de venda, fora também a caixinha da margem mínima) e só para o
// administrador (como o lápis de antes).
const linhaAbre = computed(() => abaComSelecao.value && isAdmin.value)
function abrirLinha(c: Cadastro) {
  if (linhaAbre.value) abrirCadastro(c)
}
// O Atualizar limpa a seleção da sub-aba aberta antes de reler.
async function atualizar() {
  selecaoDaAba.value?.limpar()
  await load()
}

// ---------------------------------------------------------------- lixeira (sempre com confirmação)
// M-551: só a da Categoria de venda (as outras sub-abas excluem pela seleção). M-579: a Categoria
// de venda também saiu daqui (vai pela seleção e pelo lote dela). Juntas (M-551 + M-579), nenhuma
// sub-aba abre mais esta janela pela tabela (não há Ações em nenhuma); as funções ficam como estavam.
const excluindo = ref<Cadastro | null>(null)
const excluirUso = ref<Uso | null>(null)
const excluirErro = ref<string | null>(null)
const excluirCarregando = ref(false)

function rotaDe(c: Cadastro): string {
  return `/api/produto-cadastros/${c.id}`
}

async function pedirExclusao(c: Cadastro) {
  excluindo.value = c
  excluirUso.value = null
  excluirErro.value = null
  excluirCarregando.value = true
  try {
    excluirUso.value = await api<Uso>(`${rotaDe(c)}/uso`)
  } catch (e: any) {
    excluirErro.value = msgErro(e)
  } finally {
    excluirCarregando.value = false
  }
}

function fecharExclusao() {
  excluindo.value = null
  excluirUso.value = null
}

async function confirmarExclusao() {
  if (!excluindo.value) return
  excluirCarregando.value = true
  excluirErro.value = null
  try {
    // A pessoa já viu a contagem (tag em uso) nesta janela: vai com confirmar.
    await api(`${rotaDe(excluindo.value)}?confirmar=true`, { method: 'DELETE' })
    fecharExclusao()
    await load()
  } catch (e: any) {
    excluirErro.value = msgErro(e)
  } finally {
    excluirCarregando.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-413 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): o título
         "Cadastros", a 1ª fileira, a 2ª (o grupo Cadastros) e a barra. Saiu o título com o nome da
         sub-aba (a fileira já diz qual é). -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- M-105: Excel | Atualizar | Novo cadastro, no tamanho da barra da Tabela de Preços
           (btn btn-sm h-7 py-0). M-148: saiu o "+ Novo tipo". M-413: a barra da esquerda, 8px
           entre os botões; Atualizar e Novo cadastro cheios na cor do tema. -->
      <template #barra>
        <!-- M-106: o Layout ▾ fica no começo da barra. O menu dele só filtra linhas (uma lista
             de caixinhas por coluna da sub-aba). M-413: abre alinhado à esquerda do botão (sem
             âncora: o próprio botão), sem sair da tela (collision-padding). -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground': filtroLigado }"
              data-acao="layout"
            >
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <button
            class="btn btn-sm h-7 py-0"
            :disabled="!linhasDaAba.length"
            title="Baixar todas as informações desta tabela"
            data-acao="excel"
            @click="baixarExcel"
          >
            <Download class="h-4 w-4 mr-1" /> Excel
          </button>
          <button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
            <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
          </button>
          <!-- M-551: nas seis sub-abas de produtos, "+ Incluir" branco (a janela do Novo cadastro,
               no tipo da sub-aba); para quem não é administrador, desligado com a dica. M-579: na
               Categoria de venda também (como Pedidos transições), no lugar do "+ Novo cadastro" (a
               mesma janela). Juntas, o "+ Novo cadastro" saiu das sete sub-abas. -->
          <button
            v-if="abaComSelecao"
            type="button"
            class="btn btn-sm h-7 py-0"
            :disabled="!isAdmin"
            :title="isAdmin ? undefined : 'Só administrador'"
            data-acao="incluir"
            @click="abrirCadastro()"
          >
            <Plus class="size-4 mr-1" /> Incluir
          </button>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <!-- Sem largura para os filtros, eles ficam um embaixo do outro. -->
              <div class="flex flex-col gap-3 sm:flex-row">
                <div
                  v-for="f in FILTROS_LAYOUT"
                  :key="f.campo"
                  class="min-w-0"
                  :class="f.largura"
                  :data-filtro="f.campo"
                >
                  <div class="px-1 pb-1 text-[11px] font-semibold">{{ f.titulo }}</div>
                  <div class="flex items-center gap-2 px-1 pb-1 text-[11px]">
                    <button
                      type="button"
                      class="text-primary hover:underline"
                      :data-acao="`${f.campo}-marcar-todas`"
                      @click="marcarFiltro(f.campo, true)"
                    >Marcar todas</button>
                    <span class="text-muted-foreground">·</span>
                    <button
                      type="button"
                      class="text-primary hover:underline"
                      :data-acao="`${f.campo}-limpar`"
                      @click="marcarFiltro(f.campo, false)"
                    >Limpar</button>
                  </div>
                  <div class="max-h-60 overflow-y-auto border-t pt-1">
                    <label
                      v-for="v in opcoesFiltro[f.campo]"
                      :key="v"
                      class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs font-normal hover:bg-muted/50"
                    >
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="marcado(f.campo, v)"
                        :data-valor="v"
                        @change="alternarFiltro(f.campo, v, !marcado(f.campo, v))"
                      />
                      <span class="truncate">{{ v }}</span>
                    </label>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- M-551: à direita (a peça da M-550): Selecionar todos | lixeira | "29 cores · 0
             selecionadas" ×. O grupo termina na borda direita da tabela (max-w-3xl = 48rem): em
             tela larga, a margem da direita é o que sobra além dos 48rem; abaixo disso, zero. -->
        <SelecaoLoteBarra v-if="selecao" :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela="{ itens, detalhes }">
            <p
              v-if="confirmacaoTag(itens, detalhes)"
              class="text-xs text-amber-800 dark:text-amber-300"
              data-aviso="contagem"
            >{{ confirmacaoTag(itens, detalhes) }}</p>
          </template>
        </SelecaoLoteBarra>
        <!-- M-579: à direita (a peça da M-550): Selecionar todos | lixeira | "18 categorias · 0
             selecionadas" ×, terminando na borda direita da tabela (48rem). A janela "Excluir
             selecionadas" ganha o conteúdo da tela: os avisos de hoje e o destino dos produtos. -->
        <SelecaoLoteBarra v-if="abaEhVenda" :selecao="selecaoVenda" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela="{ itens, detalhes }">
            <CategoriaVendaExcluirJanela v-model="destinoLote" :itens="itens" :detalhes="detalhes" />
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <!-- M-551: o fim do Excluir — "2 excluídas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado v-if="selecao" :selecao="selecao" class="max-w-3xl" />
    <!-- M-579: o fim da lixeira (a peça): "2 excluídas", as recusadas com o motivo e quantos
         produtos foram e para onde. -->
    <SelecaoLoteResultado v-if="abaEhVenda" :selecao="selecaoVenda" class="max-w-3xl" />

    <!-- M-209 (Harry 01/12/2026): o visual da sub-aba Tabela de Preços da Tabela de Preços
         (pages/pricing/[tab].vue), sem linha vertical entre as colunas: moldura de 1px cinza-clara
         com raio de 4px (rounded border); cabeçalho branco, sem borda, 24px, 11px/600, linha de
         14px, no centro (h-6 px-1 py-0 align-middle text-center text-[11px] font-semibold
         leading-[14px] whitespace-nowrap bg-background); linhas de 34px só com o traço de cima
         (h-[34px] border-t); células 12px/400 no centro, recuo de 4px (px-1 py-1 text-center
         text-xs). A 1ª coluna que aparece fica à esquerda, com recuo de 8px (px-2), no cabeçalho e
         no corpo: o Centro de custo; sem ele, o Nome. A largura (max-w-3xl), o lápis e a lixeira
         não mudam. M-148: Nome | Ações; na Categoria de venda (e na Produtos categoria, M-203; na
         Produtos modelo, M-208), Centro de custo | Nome | Ações; na Produtos composição (M-208),
         Centro de custo | Nome | Estrutura | Ações.
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema (o cabeçalho deixa de ser branco), células brancas
         12px/400 pretas na letra do sistema (Estrutura também, sem mono), tudo no centro e só a
         1ª coluna à esquerda, só o traço horizontal; uma moldura só, a de fora (0,75px, raio
         4px). Saíram o fundo, a letra, o alinhamento, o traço de cima e o hover próprios, que
         venciam os comuns. Alturas (24px e 34px) e recuos de antes.
         M-413 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 340px; 290 até a M-692, que trouxe a 3ª fileira) e nunca menos de 240px; abaixo
         disso a página rola (aqui só a rolagem de lado, se faltar largura). -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl">
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- M-551: a caixinha de seleção na frente (cabeçalho vazio); a 1ª coluna de dados
                 (Centro de custo; sem ele, o Nome) segue à esquerda. M-579: na Categoria de venda
                 também (juntas, nas sete sub-abas). -->
            <th v-if="abaComSelecao" class="h-6 px-2 py-0 align-middle whitespace-nowrap w-8" aria-label="Seleção"></th>
            <th
              v-if="abaComCentro"
              class="h-6 px-2 py-0 align-middle whitespace-nowrap w-48"
              :class="{ 'text-left': abaComSelecao }"
            >Centro de custo</th>
            <th
              class="h-6 py-0 align-middle whitespace-nowrap"
              :class="abaComCentro ? 'px-1' : 'px-2 text-left'"
            >Nome</th>
            <!-- M-361: só na Tag de envio, no centro (11px/700 da .tabela-padrao). -->
            <th v-if="abaComCidade" class="h-6 px-1 py-0 align-middle whitespace-nowrap">Cidade</th>
            <!-- M-869: só na Tag de envio, depois da Cidade. -->
            <th v-if="abaComFornecedor" class="h-6 px-1 py-0 align-middle whitespace-nowrap">Parceiro</th>
            <!-- M-1106: só na Tag de envio, depois do Parceiro. -->
            <th v-if="abaComEmpresa" class="h-6 px-1 py-0 align-middle whitespace-nowrap">Empresa pagadora</th>
            <!-- M-323: só na Categoria de venda, 190px, no centro, numa linha só. -->
            <th v-if="abaComMargem" class="h-6 px-1 py-0 align-middle whitespace-nowrap w-[190px]">Obedece a margem mínima</th>
            <th v-if="abaComEstrutura" class="h-6 px-1 py-0 align-middle whitespace-nowrap">Estrutura</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !linhasDaAba.length">
            <td :colspan="colunas" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!linhasDaAba.length">
            <td :colspan="colunas" class="text-center py-6 text-xs text-muted-foreground">Nenhum cadastro.</td>
          </tr>
          <!-- M-106: nenhuma linha passou nos filtros do Layout. -->
          <tr v-else-if="!cadastrosVisiveis.length" data-aviso="sem-linhas-filtro">
            <td :colspan="colunas" class="text-center py-6 text-xs text-muted-foreground">Nenhum cadastro com esses filtros.</td>
          </tr>
          <!-- M-551 + M-579: nas sete sub-abas, clicar na linha (não na caixinha de seleção nem na da
               margem mínima) abre a janela do lápis, só para o administrador; pelo teclado, Tab até a
               linha e Enter. -->
          <tr
            v-for="c in cadastrosVisiveis"
            :key="c.id"
            class="h-[34px]"
            :class="{ 'cursor-pointer': linhaAbre }"
            :tabindex="linhaAbre ? 0 : undefined"
            :data-cadastro="c.nome"
            @click="abrirLinha(c)"
            @keydown.enter.self="abrirLinha(c)"
          >
            <td v-if="selecaoDaAba" class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecaoDaAba" :item="c" />
            </td>
            <td v-if="abaComCentro" class="px-2 py-1" :class="{ 'text-left': abaComSelecao }" data-coluna="centro">{{ c.centro_custo || '—' }}</td>
            <td
              class="py-1"
              :class="[abaComCentro ? 'px-1' : 'px-2 text-left', { 'text-muted-foreground': c.ativa === false }]"
              data-coluna="nome"
            >
              {{ c.nome }}
              <span
                v-if="c.ativa === false"
                class="ml-1 rounded border border-border px-1 text-[10px] font-normal text-muted-foreground"
                data-marca="inativa"
              >inativa</span>
            </td>
            <!-- M-361: a Cidade da Tag de envio 12px/400 no centro ("—" vazia). -->
            <td v-if="abaComCidade" class="px-1 py-1" data-coluna="cidade">{{ c.cidade || '—' }}</td>
            <!-- M-869: o Fornecedor da Tag de envio ("—" vazio). -->
            <td v-if="abaComFornecedor" class="px-1 py-1" data-coluna="fornecedor">{{ c.fornecedor_nome || '—' }}</td>
            <!-- M-1106: a Empresa pagadora da Tag de envio ("—" vazia). -->
            <td v-if="abaComEmpresa" class="px-1 py-1" data-coluna="empresa">{{ c.empresa_nome || '—' }}</td>
            <!-- M-323: caixinha de 16px na cor do tema (inativa também); "—" sem valor. Só o
                 administrador altera e, enquanto uma grava, a coluna toda fica travada. -->
            <td v-if="abaComMargem" class="px-1 py-1" data-coluna="margem-minima" @click.stop>
              <input
                v-if="typeof c.obedece_margem_minima === 'boolean'"
                type="checkbox"
                class="size-4 align-middle accent-primary"
                :checked="c.obedece_margem_minima"
                :disabled="margemTravada"
                :aria-label="`Obedece a margem mínima: ${c.nome}`"
                data-acao="margem-minima"
                @change="alternarMargem(c, $event)"
              />
              <template v-else>—</template>
            </td>
            <!-- M-208: a Estrutura da Composição 12px ("—" vazia); M-241: na letra do sistema. -->
            <td v-if="abaComEstrutura" class="px-1 py-1" data-coluna="estrutura">{{ c.estrutura || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Novo cadastro e lápis. Sub-abas de produtos: Tipo (os da lista do Produtos 2, já no da
         sub-aba) e Nome. Categoria de venda: Centro de custo (no lápis, só aparece) e Nome.
         M-203: no tipo Categoria, Tipo | Centro de custo | Nome; no lápis, Tipo e centro travados.
         M-208: Composição e Modelo como a Categoria; a Composição com a Estrutura depois do Nome. -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? 'Editar cadastro' : 'Novo cadastro' }}</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <template v-if="cadEhVenda">
          <label v-if="cadEditando" class="block text-xs text-muted-foreground">
            Centro de custo
            <input
              :value="cadEditando.centro_custo || '—'"
              type="text"
              disabled
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-60"
              data-campo="cadastro-centro-fixo"
            />
          </label>
          <label v-else class="block text-xs text-muted-foreground">
            Centro de custo
            <select
              v-model="cadCentro"
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
              data-campo="cadastro-centro"
            >
              <option value="" disabled>— escolha —</option>
              <option v-for="r in centrosDoMenu" :key="r.id" :value="r.id">{{ r.nome }}</option>
            </select>
          </label>
        </template>
        <label v-else class="block text-xs text-muted-foreground">
          Tipo
          <select
            v-model="cadTipo"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-60"
            :disabled="!!cadEditando && cadTemCentro"
            data-campo="cadastro-tipo"
            @change="lerListasDaTag"
          >
            <option v-for="t in tiposDaJanela" :key="t.id" :value="t.id">{{ t.nome }}</option>
          </select>
        </label>
        <!-- M-203: o Centro de custo da Categoria, como o da Categoria de venda (no lápis, só aparece).
             M-208: o mesmo na Composição e no Modelo. -->
        <template v-if="cadTemCentro">
          <label v-if="cadEditando" class="block text-xs text-muted-foreground">
            Centro de custo
            <input
              :value="cadEditando.centro_custo || '—'"
              type="text"
              disabled
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-60"
              data-campo="cadastro-categoria-centro-fixo"
            />
          </label>
          <label v-else class="block text-xs text-muted-foreground">
            Centro de custo
            <select
              v-model="cadCentro"
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
              data-campo="cadastro-categoria-centro"
            >
              <option value="" disabled>— escolha —</option>
              <option v-for="r in centrosDaCategoria" :key="r.id" :value="r.id">{{ r.nome }}</option>
            </select>
          </label>
        </template>
        <label class="block text-xs text-muted-foreground">
          Nome
          <input
            v-model="cadNome"
            type="text"
            maxlength="60"
            :placeholder="exemploNome"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro(false)"
          />
        </label>
        <!-- M-361: só na Tag de envio, embaixo do Nome, com a mesma letra e altura; opcional. -->
        <label v-if="cadComCidade" class="block text-xs text-muted-foreground">
          Cidade
          <input
            v-model="cadCidade"
            type="text"
            maxlength="60"
            placeholder="ex.: São Bernardo do Campo"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-cidade"
            @keydown.enter="salvarCadastro(false)"
          />
        </label>
        <!-- M-869: só na Tag de envio, embaixo da Cidade: uma lista com os parceiros ativos de
             Cadastros › Financeiro › Parceiro (A–Z, M-1103) e a opção vazia; não se digita nome. -->
        <label v-if="cadComFornecedor" class="block text-xs text-muted-foreground">
          Parceiro
          <select
            v-model="cadFornecedor"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-fornecedor"
          >
            <option value="">— sem parceiro —</option>
            <option v-for="f in fornecedoresDoCampo" :key="f.id" :value="f.id">{{ f.nome }}</option>
          </select>
        </label>
        <!-- M-1106: embaixo do Parceiro, como na Equipe: as empresas de Cadastros › Empresas (A–Z, pelo
             apelido) e o "—". Opcional. -->
        <label v-if="cadComFornecedor" class="block text-xs text-muted-foreground">
          Empresa pagadora
          <select
            v-model="cadEmpresa"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-empresa"
          >
            <option value="">—</option>
            <option v-for="e in empresasDoCampo" :key="e.id" :value="e.id">{{ e.nome }}</option>
          </select>
        </label>
        <!-- M-323: "Obedece a margem mínima" da Categoria de venda. Novo cadastro: marcada e travada
             (o POST não muda). Lápis: destravada, com o valor da linha. -->
        <div v-if="cadComMargem" data-campo="cadastro-margem">
          <label class="flex items-center gap-2 text-xs text-muted-foreground">
            <input
              v-if="cadEditando"
              v-model="cadMargem"
              type="checkbox"
              class="size-4 accent-primary"
              data-campo="cadastro-margem-caixinha"
            />
            <input
              v-else
              type="checkbox"
              class="size-4 accent-primary"
              checked
              disabled
              data-campo="cadastro-margem-caixinha"
            />
            {{ cadEditando ? 'Obedece a margem mínima' : 'Obedece a margem mínima *' }}
          </label>
          <p class="mt-1 text-[11px] text-muted-foreground" data-aviso="margem-minima">
            {{
              cadEditando
                ? 'Desmarcada: a categoria pode vender abaixo da margem mínima e não entra no Custo total das contas. Marcada: o pedido usa a Margem mínima da conta. Desmarcada: o item é liberado no pedido com margem a partir de 0%; abaixo de 0% fica Pendente na tela Margem.'
                : 'Toda categoria nova obedece. Depois de criada, desmarque na tabela se ela puder vender abaixo da margem mínima. Marcada: o pedido usa a Margem mínima da conta. Desmarcada: o item é liberado no pedido com margem a partir de 0%; abaixo de 0% fica Pendente na tela Margem.'
            }}
          </p>
        </div>
        <!-- M-208: só na Composição (texto livre; no lápis também muda). -->
        <label v-if="cadEhComposicao" class="block text-xs text-muted-foreground">
          Estrutura
          <input
            v-model="cadEstrutura"
            type="text"
            maxlength="120"
            placeholder="ex.: +a001"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-estrutura"
            @keydown.enter="salvarCadastro(false)"
          />
        </label>
        <div v-if="cadAviso" class="rounded border border-amber-300 bg-amber-50 dark:bg-amber-900/15 px-3 py-2 text-xs text-amber-800 dark:text-amber-300 space-y-2">
          <p>{{ cadAviso }}</p>
          <div class="flex justify-end gap-2">
            <Button size="sm" variant="ghost" @click="cadAviso = null">Não</Button>
            <Button size="sm" :disabled="cadSalvando" data-acao="confirmar-troca" @click="salvarCadastro(true)">Sim, trocar</Button>
          </div>
        </div>
        <div v-else class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" @click="fecharCadastro">Cancelar</Button>
          <Button size="sm" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro(false)">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>

    <!-- Lixeira: sempre pergunta antes. Categoria com produto: só avisa (não exclui).
         M-579: a Categoria de venda saiu daqui (a janela da peça, acima). M-551 + M-579: sem Ações
         em nenhuma sub-aba, a tabela não abre mais esta janela. -->
    <div
      v-if="excluindo"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="excluir"
      @click.self="fecharExclusao"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <h3 class="font-semibold text-sm">Excluir “{{ excluindo.nome }}” ({{ excluindo.tipo_nome }})?</h3>
        <p v-if="excluirCarregando && !excluirUso" class="text-xs text-muted-foreground">
          <Loader2 class="inline h-3.5 w-3.5 animate-spin" /> conferindo quantos produtos usam…
        </p>
        <div v-if="excluirErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ excluirErro }}
        </div>
        <div
          v-if="excluirUso?.bloqueia"
          class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive"
          data-aviso="bloqueada"
        >
          {{ excluirUso.mensagem }}
        </div>
        <p v-else-if="excluirUso?.mensagem" class="text-xs text-amber-800 dark:text-amber-300" data-aviso="contagem">
          {{ excluirUso.mensagem }} Excluir mesmo assim?
        </p>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" @click="fecharExclusao">{{ excluirUso?.bloqueia ? 'Fechar' : 'Cancelar' }}</Button>
          <Button
            v-if="excluirUso && !excluirUso.bloqueia"
            size="sm"
            variant="destructive"
            :disabled="excluirCarregando"
            data-acao="confirmar-exclusao"
            @click="confirmarExclusao"
          >
            Excluir
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
