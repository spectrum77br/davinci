<script setup lang="ts">
// Produtos 2 e Pedidos 2 (23/11/2026, Marco): a própria tela do DaVinci ERP dentro do DaVinci.
// Cada tela carrega na primeira visita e fica carregada (só some da vista) enquanto a pessoa anda
// pelo DaVinci: voltar a ela é instantâneo, sem recarregar o ERP a cada clique no menu. Só monta
// para quem entra no ERP; o portão do /erp (Caddy) vale do mesmo jeito.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const TELAS: Record<string, { src: string; titulo: string }> = {
  '/erp-produtos': { src: '/erp?embed=1#products', titulo: 'Produtos do DaVinci ERP' },
  '/erp-pedidos': { src: '/erp?embed=1#orders/store', titulo: 'Pedidos do DaVinci ERP' },
}

const route = useRoute()
const auth = useAuthStore()
const host = typeof useRequestURL === 'function' ? useRequestURL().hostname : ''
const portalEstoque = /^(www\.)?gestaoestoque\.com$/i.test(host)
// 10/12/2026: dentro de outra moldura (o /erp caiu no próprio site, sem a rota do Caddy) nada monta: uma moldura
// nunca abre o site dentro dele mesmo, sem fim.
const dentroDeMoldura = typeof window !== 'undefined' && !!window.self && window.self !== window.top
// M-258: quem tem só a aba Movimentação (erp_movimentacao) monta só o Estoque; o completo (erp), os dois.
const completo = computed(() => !portalEstoque && auth.user?.erp === true)
// 11/12/2026 (Marco: "ativa pedidos pra eles ver o reembolso"): a subaba Reembolsos da Pedidos é de quem abre o
// Pedidos inteiro e das equipes de venda no Pedidos de consulta (o Pedidos dos grupos com a permissão `reembolso`);
// a mesma régua do ERP (nivel.js erpPessoaDe) e do DaVinci (routers/pedido_reembolsos.py).
const comReembolsos = computed(() => completo.value || (!portalEstoque && auth.user?.erp_pedidos === true &&
  auth.user?.permissions?.erp_pedidos?.view === true && auth.user?.permissions?.reembolso?.view === true))
// 05/12/2026: ou a aba Produtos só para consultar (erp_produtos), que também abre as fotos, só para ver.
// 11/12/2026 (Eduardo: "não aparece a conferência de estoque para eles"): o Estoque de quem tem o nível dele (as abas
// Movimentação e Conferência, e/ou a Produtos de consulta) monta também no gestaoestoque.com, para quem tem o
// Controle de Estoque "ver" (o portal é só dele) — como o quadro do Pedidos, abaixo. O completo continua fora do portal.
const estoqueAqui = computed(() => !portalEstoque ||
  (!dentroDeMoldura && auth.user?.erp !== true && auth.user?.permissions?.controle_estoque?.view === true))
const soProdutos = computed(() => estoqueAqui.value && !completo.value && auth.user?.erp_produtos === true)
const soMovimentacao = computed(() => estoqueAqui.value && !completo.value && (auth.user?.erp_movimentacao === true || auth.user?.erp_anuncios === true || soProdutos.value))
// 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"): o Pedidos de consulta monta também
// para o pessoal de estoque (Controle de Estoque "ver" + tag; o servidor manda erp_pedidos para eles) e, para eles,
// também no gestaoestoque.com (o completo continua fora do portal; o Estoque deles, desde 11/12/2026, acima). Quem não tem o
// Controle de Estoque (o Pedidos só pela permissão erp_pedidos) continua sem ele no portal, como antes.
// M-959 (16/12/2026): e para quem tem só a subaba Devolução da Pedidos (erp_devolucao), fora do portal. M-1015
// (17/12/2026): ou só a subaba Manutenção (erp_manutencao), também fora do portal.
const soPedidos = computed(() => !completo.value && !dentroDeMoldura && ((auth.user?.erp_pedidos === true &&
  (!portalEstoque || auth.user?.permissions?.controle_estoque?.view === true)) ||
  (!portalEstoque && (auth.user?.erp_devolucao === true || auth.user?.erp_manutencao === true))))
// 09/12/2026 (Marco): saíram as abas Estoque e Operação de dentro de Pedidos; o endereço não esconde mais a tela.
const atual = computed(() => {
  if (route.path === '/erp-pedidos' && soPedidos.value) return route.path
  return TELAS[route.path] && (completo.value || (soMovimentacao.value && route.path === '/erp-produtos')) ? route.path : ''
})
const abertas = ref<string[]>([])
watch(
  atual,
  (caminho) => {
    if (caminho && !abertas.value.includes(caminho)) abertas.value.push(caminho)
  },
  { immediate: true },
)

// "V 310306" clicado num lançamento de estoque (Produtos 2): abre o pedido em Pedidos 2. Se a tela
// de pedidos já está carregada, ela recebe o número; senão nasce com ele no endereço.
const PEDIDOS = '/erp-pedidos'
const quadros: Record<string, HTMLIFrameElement | null> = {}
const pedidoInicial = ref('')
// M-304: o produto com que o quadro do Estoque nasce (o "Abrir produto" antes de o Estoque abrir).
const produtoInicial = ref('')
// M-718: a sub-aba do Estoque › Gerente com que o quadro do Estoque nasce (o sino antes de o Estoque abrir).
const gerenteInicial = ref('')
// M-724: a do Pedidos › Gerente com que o quadro da Pedidos nasce (o sino antes de a Pedidos abrir).
const gerentePedidosInicial = ref('')
// M-752: a subaba com que o quadro da Pedidos nasce (/erp-pedidos?subaba=reembolsos antes de a Pedidos abrir).
const subabaPedidosInicial = ref('')
// M-1114: a aba do Estoque com que o quadro nasce (/erp-produtos?aba=anuncios antes de o Estoque abrir).
const abaEstoqueInicial = ref('')
function origem(caminho: string) {
  if (caminho === PEDIDOS && pedidoInicial.value) return `/erp?embed=1#orders/store/${pedidoInicial.value}`
  if (caminho === PEDIDOS && gerentePedidosInicial.value)
    return `/erp?embed=1&gerente=${gerentePedidosInicial.value}#orders/store`
  if (caminho === PEDIDOS && subabaPedidosInicial.value)
    return `/erp?embed=1&subaba=${subabaPedidosInicial.value}#orders/store`
  if (caminho === PRODUTOS && produtoInicial.value)
    return `/erp?embed=1#products/${encodeURIComponent(produtoInicial.value)}`
  if (caminho === PRODUTOS && gerenteInicial.value) return `/erp?embed=1&gerente=${gerenteInicial.value}#products`
  if (caminho === PRODUTOS && abaEstoqueInicial.value) return `/erp?embed=1&aba=${abaEstoqueInicial.value}#products`
  return TELAS[caminho].src
}
// M-792: a próxima entrada na Pedidos é a do "V número" (o watch de `atual`, abaixo, não manda o erp-entrou-pedidos).
let entradaPeloPedido = false
function aoMensagem(evento: MessageEvent) {
  if (!completo.value) return // M-258: só a Movimentação não abre pedido
  if (evento.origin !== window.location.origin || evento.data?.tipo !== 'erp-abrir-pedido') return
  const numero = String(evento.data.numero || '')
  if (!/^\d{1,20}$/.test(numero)) return
  const pedidos = abertas.value.includes(PEDIDOS) ? quadros[PEDIDOS] : null
  if (pedidos?.contentWindow) {
    pedidos.contentWindow.postMessage({ tipo: 'erp-abrir-pedido', numero }, window.location.origin)
    // M-792: esta entrada na Pedidos é a do pedido, não a do menu: o aviso abaixo levaria o quadro de volta à subaba
    // de entrada, por cima do pedido que ele acabou de abrir.
    if (atual.value !== PEDIDOS) entradaPeloPedido = true
  } else pedidoInicial.value = numero
  navigateTo(PEDIDOS)
}
onMounted(() => window.addEventListener('message', aoMensagem))
onBeforeUnmount(() => window.removeEventListener('message', aoMensagem))
// M-693 (10/12/2026) + M-792 (11/12/2026): a tela Pedidos tem as subabas Gerente | Logística | Manutenção | Pedidos |
// Reembolsos e "o menu Pedidos abre sempre na subaba de entrada" (o Gerente, ou a 1ª que a pessoa vê). O quadro fica
// carregado enquanto a pessoa anda pelo DaVinci; quando ela entra de novo em Pedidos (pelo menu), a moldura avisa o
// quadro, que volta para a subaba de entrada (pedidos2.js). Na primeira visita o quadro ainda não existe: ele já nasce
// nela. A entrada pelo "V número" (aoMensagem acima) não avisa: o quadro já recebeu o pedido e abre a subaba Pedidos.
watch(atual, (caminho, antes) => {
  // A troca do "V número" não chegou à Pedidos (outra tela no meio): a próxima entrada volta a avisar.
  if (caminho !== PEDIDOS) {
    entradaPeloPedido = false
    return
  }
  if (antes === PEDIDOS) return
  if (entradaPeloPedido) {
    entradaPeloPedido = false
    return
  }
  quadros[PEDIDOS]?.contentWindow?.postMessage({ tipo: 'erp-entrou-pedidos' }, window.location.origin)
})

// Fotos e Embalagem do cadastro do produto (M-72, 26/11/2026): abrem aqui, na moldura, a MESMA
// janela da Tabela de Preços › Produtos (MidiasProdutoDrawer). O quadro do Produtos 2 manda só o id
// da linha da Tabela de Preços e a aba. A moldura aceita a mensagem só do próprio site E do próprio
// quadro do Produtos 2 (evento.source), confere o id e a aba, lê a linha com o login da pessoa (a
// API confere as permissões de sempre: ver para abrir, editar para enviar) e devolve ao quadro o
// que a janela mudou, para o selo trocar na hora. Nenhum dado do quadro é usado para gravar.
const PRODUTOS = '/erp-produtos'
const ID_DA_LINHA = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
type AbaMidias = 'fotos' | 'embalagens'
type LinhaMidias = {
  id: string
  sku: string
  name: string
  department: string
  fotos_url: string | null
  fotos_path: string | null
  embalagens_url: string | null
  embalagens_path: string | null
  fotos_count: number | null
  videos_count: number | null
  embalagens_count: number | null
  midias_contadas_em: string | null
  irmaos: { id: string; sku: string; name: string }[]
  pode_editar: boolean
}
// M-126 (28/11/2026): os quadros "Fotos medidas" e "Fotos salvado" do cadastro são do PRODUTO (pelo
// código sem a tag), não da linha: o quadro do Produtos 2 manda o código do produto e o quadro
// (medidas | salvado). A moldura confere os dois, lê o quadro em /api/produto-midias/{sku}/{quadro}
// com o login da pessoa e abre a MESMA janela, com o nome do quadro no título, só Fotos e Vídeos e as
// rotas do quadro (sem trocar/desligar pasta). O que a janela muda volta ao quadro
// (erp-midias-produto). Fotos e Embalagem continuam pela linha, como acima.
type QuadroFotos = 'medidas' | 'salvado'
type QuadroMidias = {
  sku: string
  quadro: QuadroFotos
  titulo: string
  sku_base: string
  fotos_path: string | null
  fotos_url: string | null
  fotos_count: number | null
  videos_count: number | null
  midias_contadas_em: string | null
  pasta_destino: string
  pode_editar: boolean
}
type QuadroAberto = { titulo: string; base: string; pastaDestino: string; sku_base: string; quadro: QuadroFotos }
const SKU_DO_PRODUTO = /^[^\s/?#]{1,120}$/
// O id que a janela usa para o quadro (o `aplicar` recebe ele de volta, mesmo depois de fechar).
const ID_DO_QUADRO = 'produto-midias/'
const { api } = useApi()
const toast = useToasts()
const midias = ref<{ linha: LinhaMidias; aba: AbaMidias; quadro?: QuadroAberto } | null>(null)
function avisarProdutos(mensagem: Record<string, unknown>) {
  const quadro = abertas.value.includes(PRODUTOS) ? quadros[PRODUTOS] : null
  quadro?.contentWindow?.postMessage(mensagem, window.location.origin)
}

// M-304 (02/12/2026): "Abrir produto" leva ao cadastro do produto no Estoque. Chega de dois jeitos, os dois
// conferidos por SKU_DO_PRODUTO (aceita ".", "-" e "+"; nada de espaço, barra, "?" ou "#"):
//  - o endereço /erp-produtos?sku=dg1021.pi (o Painel de Faturamento): abre uma vez a cada chegada;
//  - a mensagem {tipo: 'erp-abrir-produto', sku} do quadro do Pedidos 2 (Situações), só do próprio site E do
//    próprio quadro do Pedidos (evento.source); a moldura troca para o Estoque.
// Com o Estoque já carregado, o quadro dele recebe a mensagem; senão, nasce no endereço #products/CÓDIGO. Quem
// abre o cadastro é o ERP (product-details.js, openProductBySku); nada é gravado daqui.
function abrirProduto(sku: string) {
  if (!completo.value) return false // M-258: só a Movimentação não abre o cadastro (item 8 da M-304)
  if (!SKU_DO_PRODUTO.test(sku)) return false
  const quadro = abertas.value.includes(PRODUTOS) ? quadros[PRODUTOS] : null
  if (quadro?.contentWindow) quadro.contentWindow.postMessage({ tipo: 'erp-abrir-produto', sku }, window.location.origin)
  else produtoInicial.value = sku
  return true
}
function aoMensagemProduto(evento: MessageEvent) {
  if (evento.origin !== window.location.origin || evento.data?.tipo !== 'erp-abrir-produto') return
  const pedidos = abertas.value.includes(PEDIDOS) ? quadros[PEDIDOS] : null
  if (!pedidos?.contentWindow || evento.source !== pedidos.contentWindow) return
  if (abrirProduto(String(evento.data.sku || ''))) navigateTo(PRODUTOS)
}
onMounted(() => window.addEventListener('message', aoMensagemProduto))
onBeforeUnmount(() => window.removeEventListener('message', aoMensagemProduto))
function skuDoEndereco(): string {
  if (route.path !== PRODUTOS) return ''
  const sku = route.query?.sku
  return String((Array.isArray(sku) ? sku[0] : sku) ?? '')
}
watch(
  skuDoEndereco,
  (sku) => {
    if (sku) abrirProduto(sku)
  },
  { immediate: true },
)
// M-718 (10/12/2026): o sino do Resumo do Estoque (apps/api/app/services/gerentes.py, LINKS_DO_RESUMO) leva a
// /erp-produtos?gerente=resumo. Com o Estoque já carregado, o quadro dele recebe {tipo: 'erp-abrir-gerente', aba};
// senão, nasce com o ?gerente= no endereço. Quem confere a permissão e abre a aba é o ERP (gerente.js). Depois, o
// ?gerente= sai do endereço do DaVinci, para o mesmo link abrir de novo no próximo clique.
// M-724 (10/12/2026): o mesmo para o Resumo da Pedidos (/erp-pedidos?gerente=resumo): a mensagem leva
// `area: 'pedidos'` e o quadro da Pedidos abre a subaba Gerente. Este watch vem depois do da M-693 (o
// 'erp-entrou-pedidos', que volta à subaba de entrada): a ordem das mensagens é a dos watches.
function abaDoGerente(): string {
  if (route.path !== PRODUTOS && route.path !== PEDIDOS) return ''
  const g = route.query?.gerente
  const aba = String((Array.isArray(g) ? g[0] : g) ?? '')
  // M-823: + a sub-aba Chamados.
  return aba === 'resumo' || aba === 'tarefas' || aba === 'chamados' ? `${route.path}|${aba}` : ''
}
watch(
  abaDoGerente,
  (pedido) => {
    if (!pedido) return
    const [caminho, aba] = pedido.split('|')
    const quadro = abertas.value.includes(caminho) ? quadros[caminho] : null
    const mensagem = caminho === PEDIDOS ? { tipo: 'erp-abrir-gerente', aba, area: 'pedidos' } : { tipo: 'erp-abrir-gerente', aba }
    if (quadro?.contentWindow) quadro.contentWindow.postMessage(mensagem, window.location.origin)
    else if (caminho === PEDIDOS) gerentePedidosInicial.value = aba
    else gerenteInicial.value = aba
    const { gerente: _gerente, ...resto } = route.query
    navigateTo({ path: caminho, query: resto, hash: route.hash }, { replace: true })
  },
  { immediate: true },
)
// M-1114 (18/12/2026): /erp-produtos?aba=anuncios abre o Estoque na aba Anúncios — o link antigo da sub-aba Logística ›
// Flex › Anúncios Flex (que saiu) leva para lá, onde mora o botão Flex. Com o Estoque já carregado, o quadro recebe
// {tipo: 'erp-abrir-anuncios'}; senão, nasce com o ?aba=anuncios no endereço. Quem confere se a pessoa vê a aba é o
// ERP (listings-tab.js). Depois, o ?aba= sai do endereço do DaVinci, para o mesmo link abrir de novo.
function abaDoEstoque(): string {
  if (route.path !== PRODUTOS) return ''
  const a = route.query?.aba
  return String((Array.isArray(a) ? a[0] : a) ?? '') === 'anuncios' ? 'anuncios' : ''
}
watch(
  abaDoEstoque,
  (aba) => {
    if (!aba) return
    const quadro = abertas.value.includes(PRODUTOS) ? quadros[PRODUTOS] : null
    if (quadro?.contentWindow) quadro.contentWindow.postMessage({ tipo: 'erp-abrir-anuncios' }, window.location.origin)
    else abaEstoqueInicial.value = aba
    const { aba: _aba, ...resto } = route.query
    navigateTo({ path: PRODUTOS, query: resto, hash: route.hash }, { replace: true })
  },
  { immediate: true },
)
// M-752 (11/12/2026, Prévia 142, Parte G): /erp-pedidos?subaba=reembolsos abre a Pedidos já na subaba Reembolsos
// (o aviso da tela Reembolso antiga e, quando ela sair do menu, o endereço /reembolso). Só para quem tem a subaba
// (`comReembolsos`; o ERP confere de novo: pedidos2.js pvAbrirSubaba). Como o sino do Gerente: com o quadro
// carregado, a mensagem {tipo: 'erp-abrir-subaba'}; senão, o quadro nasce com o ?subaba=. Depois, o ?subaba= sai do
// endereço do DaVinci. Este watch vem depois do da M-693 ('erp-entrou-pedidos', que volta à subaba de entrada).
function subabaPedida(): string {
  if (route.path !== PEDIDOS) return ''
  const s = route.query?.subaba
  return String((Array.isArray(s) ? s[0] : s) ?? '') === 'reembolsos' ? 'reembolsos' : ''
}
watch(
  subabaPedida,
  (subaba) => {
    if (!subaba) return
    if (comReembolsos.value) {
      const quadro = abertas.value.includes(PEDIDOS) ? quadros[PEDIDOS] : null
      if (quadro?.contentWindow) quadro.contentWindow.postMessage({ tipo: 'erp-abrir-subaba', subaba }, window.location.origin)
      else subabaPedidosInicial.value = subaba
    }
    const { subaba: _subaba, ...resto } = route.query
    navigateTo({ path: PEDIDOS, query: resto, hash: route.hash }, { replace: true })
  },
  { immediate: true },
)
// M-1035 (17/12/2026): /erp-pedidos?pedido=N abre o pedido N (só dígitos) na Pedidos, como o "V número" (aoMensagem,
// acima): o sino do Robô do Melhor Envio (services/vigia_robo_melhorenvio.py) leva ao pedido, onde o painel "Envio do
// pedido" tem o "Suspender entrega". Só para o completo (o mesmo de aoMensagem); depois, o ?pedido= sai do endereço.
function pedidoDoEndereco(): string {
  if (route.path !== PEDIDOS) return ''
  const n = route.query?.pedido
  return String((Array.isArray(n) ? n[0] : n) ?? '')
}
watch(
  pedidoDoEndereco,
  (numero) => {
    if (!numero) return
    if (completo.value && /^\d{1,20}$/.test(numero)) {
      const quadro = abertas.value.includes(PEDIDOS) ? quadros[PEDIDOS] : null
      if (quadro?.contentWindow) quadro.contentWindow.postMessage({ tipo: 'erp-abrir-pedido', numero }, window.location.origin)
      else pedidoInicial.value = numero
    }
    const { pedido: _pedido, ...resto } = route.query
    navigateTo({ path: PEDIDOS, query: resto, hash: route.hash }, { replace: true })
  },
  { immediate: true },
)
function avisoDeFalha(e: any) {
  toast.error('Fotos do produto', [
    e?.data?.detail?.message || 'Não foi possível abrir as fotos deste produto agora. Tente de novo.',
  ])
}
async function abrirMidias(id: string, aba: AbaMidias) {
  try {
    const linha = await api<LinhaMidias>(`/api/pricing/mega/products/${id}`)
    if (!completo.value) linha.pode_editar = false // na consulta, só ver
    if (atual.value === PRODUTOS) midias.value = { linha, aba }
  } catch (e: any) {
    avisoDeFalha(e)
  }
}
async function abrirQuadro(sku: string, quadro: QuadroFotos) {
  const base = `/api/produto-midias/${encodeURIComponent(sku)}/${quadro}`
  try {
    const q = await api<QuadroMidias>(base)
    if (atual.value !== PRODUTOS) return
    midias.value = {
      linha: {
        id: `${ID_DO_QUADRO}${q.sku_base}/${quadro}`,
        sku: q.sku_base,
        name: q.titulo,
        department: '',
        fotos_url: q.fotos_url,
        fotos_path: q.fotos_path,
        embalagens_url: null,
        embalagens_path: null,
        fotos_count: q.fotos_count,
        videos_count: q.videos_count,
        embalagens_count: null,
        midias_contadas_em: q.midias_contadas_em,
        irmaos: [],
        pode_editar: q.pode_editar,
      },
      aba: 'fotos',
      quadro: { titulo: q.titulo, base, pastaDestino: q.pasta_destino, sku_base: q.sku_base, quadro },
    }
  } catch (e: any) {
    avisoDeFalha(e)
  }
}
function aoMensagemMidias(evento: MessageEvent) {
  if (!completo.value && !soProdutos.value) return // M-258: só a Movimentação não mexe em fotos
  if (evento.origin !== window.location.origin || evento.data?.tipo !== 'erp-abrir-midias') return
  const quadro = abertas.value.includes(PRODUTOS) ? quadros[PRODUTOS] : null
  if (!quadro?.contentWindow || evento.source !== quadro.contentWindow) return
  if ('quadro' in evento.data) {
    if (!completo.value) return
    const sku = String(evento.data.sku || '')
    const qual = evento.data.quadro
    if (!SKU_DO_PRODUTO.test(sku) || (qual !== 'medidas' && qual !== 'salvado')) return
    abrirQuadro(sku, qual)
    return
  }
  const id = String(evento.data.pricing_id || '')
  const aba = evento.data.aba
  if (!ID_DA_LINHA.test(id) || (aba !== 'fotos' && aba !== 'embalagens')) return
  abrirMidias(id, aba)
}
// O que a janela muda (envio, recontagem, trocar ou desligar a pasta) volta para o quadro.
function aplicarMidias(id: string, campos: Record<string, unknown>) {
  const presentes = JSON.parse(JSON.stringify(campos ?? {}))
  if (midias.value?.linha.id === id) Object.assign(midias.value.linha, presentes)
  avisarProdutos({ tipo: 'erp-midias', pricing_id: id, campos: presentes })
}
// O mesmo para os quadros do produto (M-126): o id diz de qual produto e quadro era o envio.
function aplicarQuadro(id: string, campos: Record<string, unknown>) {
  const presentes = JSON.parse(JSON.stringify(campos ?? {}))
  if (midias.value?.linha.id === id) Object.assign(midias.value.linha, presentes)
  const resto = id.startsWith(ID_DO_QUADRO) ? id.slice(ID_DO_QUADRO.length) : ''
  const corte = resto.lastIndexOf('/')
  const quadro = resto.slice(corte + 1)
  if (corte <= 0 || (quadro !== 'medidas' && quadro !== 'salvado')) return
  avisarProdutos({ tipo: 'erp-midias-produto', sku_base: resto.slice(0, corte), quadro, campos: presentes })
}
function aoEnviarMidias(ativo: boolean) {
  const m = midias.value
  if (!m) return
  if (m.quadro)
    avisarProdutos({ tipo: 'erp-midias-produto-enviando', sku_base: m.quadro.sku_base, quadro: m.quadro.quadro, ativo })
  else avisarProdutos({ tipo: 'erp-midias-enviando', pricing_id: m.linha.id, ativo })
}
function fecharMidias() {
  aoEnviarMidias(false)
  midias.value = null
}
// M-529 (06/12/2026): a janela achou a conta MEGA desconectada ("not logged") e manda conectar pelo selo
// do menu Configuração do Produtos 2. O quadro leu o selo ao abrir a tela; avisado, ele mostra
// "MEGA desconectado — Conectar" (a sub-aba Produtos da tela Vendas relia o selo neste mesmo aviso).
function aoMegaDesconectado() {
  avisarProdutos({ tipo: 'erp-mega-desconectado' })
}
watch(atual, (caminho) => {
  if (caminho !== PRODUTOS && midias.value) fecharMidias()
})
onMounted(() => window.addEventListener('message', aoMensagemMidias))
onBeforeUnmount(() => window.removeEventListener('message', aoMensagemMidias))

// Ajuda do Produtos 2 (M-145, 28/11/2026): a moldura lê as marcas que o ERP põe no próprio <body>
// (data-product-editor e data-products-tab, chrome.js) dentro do quadro do Produtos 2 (mesmo
// endereço) e acompanha as mudanças; a página erp-produtos escolhe a ajuda pela tela
// (useTelaErpProdutos). Só lê: nada vai para o quadro. Sem conseguir ler, vale a lista.
const telaProdutos = useTelaErpProdutos()
let observador: MutationObserver | null = null
let corpoObservado: HTMLElement | null = null
function pararDeAcompanhar() {
  observador?.disconnect()
  observador = null
  corpoObservado = null
}
function acompanharProdutos() {
  const quadro = abertas.value.includes(PRODUTOS) ? quadros[PRODUTOS] : null
  let corpo: HTMLElement | null = null
  try {
    corpo = quadro?.contentDocument?.body ?? null
  } catch {
    corpo = null
  }
  if (corpo !== corpoObservado) {
    pararDeAcompanhar()
    if (corpo) {
      const alvo = corpo
      observador = new MutationObserver(() => {
        telaProdutos.value = telaDasMarcas(alvo)
      })
      observador.observe(alvo, { attributes: true, attributeFilter: ['data-product-editor', 'data-products-tab'] })
      corpoObservado = alvo
    }
  }
  telaProdutos.value = telaDasMarcas(corpo)
}
// Cada carga do quadro (a primeira e um recarregar do ERP) traz um <body> novo.
function aoCarregarQuadro(caminho: string) {
  if (caminho === PRODUTOS) acompanharProdutos()
}
onBeforeUnmount(pararDeAcompanhar)
</script>

<template>
  <template v-if="completo || soMovimentacao || soPedidos">
    <iframe
      v-for="caminho in abertas"
      v-show="atual === caminho"
      :key="caminho"
      :ref="(quadro) => (quadros[caminho] = quadro as HTMLIFrameElement | null)"
      :src="origem(caminho)"
      :title="TELAS[caminho].titulo"
      class="erp-tela"
      @load="aoCarregarQuadro(caminho)"
    />
    <MidiasProdutoDrawer
      v-if="midias"
      :produto="midias.linha"
      :aba-inicial="midias.aba"
      :pode-editar="midias.linha.pode_editar"
      :irmaos="midias.linha.irmaos"
      :quadro="midias.quadro"
      :aplicar="midias.quadro ? aplicarQuadro : aplicarMidias"
      @enviando="aoEnviarMidias"
      @fechar="fecharMidias"
      @mega-desconectado="aoMegaDesconectado"
    />
  </template>
</template>

<style scoped>
.erp-tela {
  display: block;
  width: 100%;
  height: calc(100vh - 7rem);
  min-height: 600px;
  border: 0;
  border-radius: 0.5rem;
  /* M-238 (02/12/2026): branco, como o fundo da tela de dentro (bling-layout.css, com o tema). */
  background: #fff;
}
</style>
