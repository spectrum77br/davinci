<script lang="ts">
import type { PerfilAdsPower } from '~/components/AtendimentoAdsPower.vue'
import type { AnunciosPainel } from '~/components/AtendimentoVerAnuncio.vue'
import type { TrocaAberta } from '~/components/AtendimentoTroca.vue'
import type { OfertaEnvio, TrocaEnvio } from '~/components/AtendimentoTrocaSugestoes.vue'
import type { CupomDoPedido } from '~/lib/fichaPedido'

// Hora do último "atualizar" por conversa, fora do componente: o painel é
// remontado a cada troca de conversa, e a trava de 60 s (a mesma do backend)
// não pode zerar só porque a pessoa foi e voltou.
const ultimaAtualizacao = new Map<string, number>()
const TRAVA_MS = 60_000

// Retrato de OUTRO pedido (04/11/2026, devolução da Shopee no chat): o pedido da
// conversa muda (a devolução prende o foco e, ao encerrar, solta) antes de o
// retrato ser refeito. Nesse intervalo o painel trata como sem retrato: nunca o
// nº de um pedido com os itens de outro. Só Shopee: no ML o retrato é do pack e
// o nº pode diferir sem ser outra compra.
export function retratoDoPedido<T extends { pedido?: string | null }>(
  retrato: T | null | undefined,
  conversa: { plataforma?: string | null; pedido_marketplace?: string | null },
): T | null {
  if (!retrato) return null
  if (conversa.plataforma !== 'shopee') return retrato
  const pedido = conversa.pedido_marketplace
  return pedido && retrato.pedido && retrato.pedido !== pedido ? null : retrato
}

// ─── painel do pedido (01/10/2026, item 3 do Comunicador) ───────────────────
// GET /api/atendimento/conversas/{id}/painel (routers/atendimento_painel.py):
// estoque por item, margem (a da aba Margem), Observações do Bling (ao vivo,
// 5 min de memória), links e o perfil do AdsPower. Quem busca é a conversa
// (AtendimentoConversa) — o cabeçalho usa o AdsPower daqui. Cada bloco pode
// vir vazio com o porquê: a tela desenha o que vier.
export type LotePainel = {
  lote: string
  sku: string
  saldo: number | null
  atualizado_em: string | null
  de_venda: boolean
  rotulo: string | null
  proprio: boolean
  ativo: boolean
}
export type ComponentePainel = {
  sku: string | null
  nome: string | null
  existe: boolean
  quantidade_por_kit: number
  necessario: number | null
  saldo: number | null
  atualizado_em: string | null
  cobre: boolean | null
}
export type ItemEstoque = {
  sku: string | null
  descricao: string | null
  nome: string | null
  existe: boolean | null
  ativo: boolean
  quantidade: number | null
  saldo: number | null
  atualizado_em: string | null
  cobre: boolean | null
  lote: string | null
  lotes: LotePainel[]
  saldo_outros_lotes: number
  kit: boolean
  componentes: ComponentePainel[]
  falhou: boolean
}
// Por que o pedido está em "Aguardando Cancelamento" (83955) — item 4, fase
// 4a (02/10/2026). É o `AgCancelamentoOut` (schemas/atendimento_painel.py):
// o classificador (services/atendimento/ag_cancelamento.py) com o que o
// painel já leu; só leitura. Vem só com o pedido em 83955 (null no resto).
// Quem desenha é o AtendimentoAgCancelamento: o cartão aqui e a faixa da
// conversa. `codigo`: sem_estoque, restricao_envio, margem_trava,
// margem_reprovada, pedido_cliente, cancelado_plataforma, pos_nf_manual,
// manual — ou desconhecido (a classificação falhou: o lado seguro), ou
// em_analise (o motivo da Margem para quem não vê a Margem: o backend tira
// os SKUs, o conflito e o porquê).
export type AgCancelamento = {
  codigo: string
  titulo: string
  // O texto INTERNO do motivo (é a equipe que lê; pode falar da Margem).
  texto: string
  // == a etiqueta Ag. cancelamento da conversa.
  etiqueta: boolean
  // Pode falar em cancelamento com o comprador?
  fala_cancelamento: boolean
  // A troca pode ser sugerida (só falta de estoque); quem decide se há
  // sugestões é o bloco `sugestoes_troca` (a tela não lê este).
  pode_sugerir_troca: boolean
  // Os SKUs em falta (só com a marca de falta de estoque viva), os que ainda estão no pedido.
  skus: string[]
  // A trava da Margem venceu, mas a NF também marcou falta de estoque ou restrição.
  conflito: string | null
  // A 1ª linha das Observações do Bling — só no "movido à mão".
  observacao_topo: string | null
  // A troca de produto em andamento (fase 4c, `TrocaAbertaOut`): o cartão
  // mostra o estado e o Retomar; null sem ela.
  troca_aberta: TrocaAberta | null
  // O "Trocar" pelo DaVinci está liberado (fase 4c: a chave, o piloto, as
  // travas do pedido)? Ausente na API antiga.
  troca_envio?: TrocaEnvio | null
  // O "enviar oferta" pelo DaVinci está liberado (fase 4d)? Ausente na API antiga.
  oferta_envio?: OfertaEnvio | null
}
// Sugestões de TROCA DE PRODUTO (item 4, fase 4b, 05/10/2026): o
// `SugestoesTrocaOut` (schemas/atendimento_painel.py), de
// services/atendimento/troca_sugestoes.py. Só na falta de estoque com a chave
// `atendimento_troca_sugestoes_ativa`; do catálogo do DaVinci (o estoque não
// é o ao vivo), sem nenhuma chamada ao Bling. Quem desenha é o
// AtendimentoTrocaSugestoes (dentro do cartão do Ag. cancelamento e na lista
// Ag. cancelamento), com o "Trocar" (4c) e o "enviar oferta" (4d).
export type SugestaoTroca = {
  sku: string
  nome: string | null
  // 0 = o mesmo produto em outro lote (o robô de lote faria; sem aceite);
  // 1 = o mesmo modelo em outra cor (ou o mesmo produto, com aceite);
  // 2 = outro modelo com a mesma especificação.
  nivel: number
  mesmo_produto: boolean
  // `products.stock` e a hora da linha do produto.
  estoque: number | null
  estoque_em: string | null
  produto_id: number | null
  // Quanto o NOSSO custo muda (%): só para quem vê a Margem (senão null).
  dif_custo_pct: number | null
  // null = elegível; sem_estoque, custo_acima ou custo_abaixo_piso (esmaecida).
  motivo_fora: string | null
  // A oferta ao comprador para ESTA sugestão (só na elegível; o nível 0 não tem).
  texto_oferta: string | null
  // A foto do modelo (03/11/2026, só na que tem oferta); null = sem foto no
  // DaVinci (a oferta vai só com o texto).
  foto?: FotoTroca | null
}
// `FotoTrocaOut`: a miniatura, de onde veio e se é a capa do anúncio.
export type FotoTroca = {
  // A miniatura (CDN da plataforma); a que vai ao comprador o servidor acha de novo.
  url: string
  // loja | outra_loja | catalogo.
  origem: string
  // A mesma imagem vale para mais de um modelo no anúncio: pode mostrar outra cor.
  generica?: boolean
  // A foto é de um kit com acessório que este produto não leva (o fone do kit).
  acessorio_a_mais?: boolean
}
export type ItemTroca = {
  sku_original: string
  quantidade: number
  nome_original: string | null
  sugestoes: SugestaoTroca[]
  fora: SugestaoTroca[]
  // O texto da oferta da 1ª sugestão (null no nível 0 ou sem sugestão).
  texto_oferta: string | null
  sem_parecido: boolean
  motivo_sem_sugestao: string | null
}
export type SugestoesTroca = {
  itens: ItemTroca[]
  // "o item em falta já não está no pedido: <skus>".
  aviso: string | null
  // Quando o catálogo (estoque do DaVinci) foi lido — memória de 10 min.
  catalogo_lido_em: string | null
  // Quem pediu vê a Margem (recebe `dif_custo_pct`).
  ve_custo: boolean
  // A montagem quebrou (o resto do painel segue).
  falhou: boolean
}
export type ItemMargem = {
  sku: string | null
  produto: string | null
  quantidade: number | null
  margem: number | null
  margem_minima: number | null
  abaixo_da_minima: boolean | null
  // M-506 (05/12/2026): item sem categoria de venda, sem conta ou sem Margem mínima na conta.
  motivo_sem_minima?: { codigo: string, frase: string } | null
  status: string | null
  data_especial: boolean
  aguardando_repasse: boolean
  lucro?: number | null
  custo?: number | null
}
export type MargemPainel = {
  na_margem: boolean
  status: string | null
  margem: number | null
  margem_minima: number | null
  abaixo_da_minima: boolean | null
  // M-506: as frases dos itens sem mínima (no lugar do número da mínima).
  motivos_sem_minima?: string[]
  lucro?: number | null
  itens: ItemMargem[]
  aviso: string | null
  falhou: boolean
}
export type ObservacoesBling = {
  observacoes: string | null
  observacoes_internas: string | null
  lido_em: string | null
  do_cache: boolean
  erro: string | null
  codigo: string | null
}
export type EnvioFoto = {
  pode: boolean
  motivo: string | null
  codigo: string | null
  tipos: string[]
  max_bytes: number
  legenda_obrigatoria: boolean
  legenda_permitida: boolean
  // O teto da legenda quando é menor que o do texto (Zap: 1.024, 27/10/2026).
  legenda_max?: number | null
  // Várias de uma vez (03/11/2026): quantas a tela deixa escolher e se vão
  // numa mensagem só (o ML, com o texto) ou uma mensagem por imagem (os chats).
  max_anexos?: number
  numa_mensagem?: boolean
  // PDF (28/10/2026): 'arquivo' = chega como PDF (pós-venda do ML); 'imagem' =
  // o chat não aceita arquivo e o PDF vira imagem; null = sem anexo aqui.
  pdf?: 'arquivo' | 'imagem' | null
  // A NF cheia do pedido para o atalho "NF" (o número), ou por que não há.
  nf_numero?: string | null
  nf_motivo?: string | null
  // O vídeo (19/11/2026): se sai por esta conversa; o porquê quando não sai;
  // os tipos e o teto do arquivo que a tela manda; a duração máxima (s).
  video?: boolean
  video_motivo?: string | null
  video_tipos?: string[]
  video_max_bytes?: number
  video_max_s?: number
}
export type Painel = {
  pedido: { numero_bling: string; bling_id: number | null; numeroloja: string | null; situacao_id: string | null; situacao: string | null } | null
  estoque: { itens: ItemEstoque[]; fonte: string; falhou: boolean }
  margem: MargemPainel | null
  ve_margem: boolean
  observacoes_bling: ObservacoesBling | null
  links: { bling: string | null; plataforma: { url: string; rotulo: string } | null }
  // O tipo mora no botão (AtendimentoAdsPower.vue).
  adspower: PerfilAdsPower
  // O "Ver anúncio" do cabeçalho (o tipo mora no botão, AtendimentoVerAnuncio.vue);
  // ausente na API antiga.
  anuncios?: AnunciosPainel | null
  envio_foto: EnvioFoto
  // Só com o pedido em "Aguardando Cancelamento" (item 4); ausente na API antiga.
  ag_cancelamento?: AgCancelamento | null
  // Só na falta de estoque com a chave da troca ligada (fase 4b); ausente na API antiga.
  sugestoes_troca?: SugestoesTroca | null
  // A troca de produto aberta do pedido em QUALQUER situação (fase 4c): a
  // parada no meio com o pedido fora de 83955 (em 9 ou já em 6) só vem aqui.
  troca_aberta?: TrocaAberta | null
  // O brinde do pedido não pago (05/11/2026): só com a oferta enviada e o pedido
  // pago. Os botões moram em AtendimentoBrindeAcoes.
  brinde?: BrindePainel | null
  // A aba Cupom (M-887), também sem pedido pago; ausente na API antiga.
  cupom?: CupomDoPedido | null
  gerado_em: string | null
}
// `BrindePainelOut` (schemas/atendimento_painel.py).
export type BrindePainel = {
  integration_id: string | null
  pedido: string | null
  numero_bling: string | null
  tipo: string | null
  rotulo: string | null
  sku_sugerido: string | null
  estado: string | null
  pode_adicionar: boolean
  motivo: string | null
  erro: string | null
}

// Margem em fração (0.165) → "16,5%" (como a aba Margem).
export function pct(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—'
  return `${(Number(v) * 100).toFixed(1).replace('.', ',')}%`
}

// O saldo do lote comprado contra a quantidade: verde cobre, vermelho não
// cobre, cinza sem dado. O saldo é o disponível no Bling (já sem o que está
// reservado para pedidos em aberto).
export function situacaoDoSaldo(it: Pick<ItemEstoque, 'existe' | 'saldo' | 'quantidade' | 'cobre'>): { nivel: 'cobre' | 'falta' | 'sem_dado'; texto: string } {
  if (it.existe === false) return { nivel: 'sem_dado', texto: 'SKU fora do catálogo do DaVinci' }
  if (it.saldo === null || it.saldo === undefined) return { nivel: 'sem_dado', texto: 'sem saldo lido' }
  if (it.cobre === true) return { nivel: 'cobre', texto: `cobre ${it.quantidade ?? ''}`.trim() }
  if (it.cobre === false) return { nivel: 'falta', texto: `não cobre ${it.quantidade ?? ''}`.trim() }
  return { nivel: 'sem_dado', texto: '' }
}
</script>

<script setup lang="ts">
// Painel da direita da Caixa (Atendimento, 25/09/2026). Desde a M-886 (14/12/2026, o dono: "só com a
// ficha da tela Pedidos") é a ficha do pedido da conversa em 3 abas: **Pedido | Produto | Cupom**.
// A ficha vem do GET /conversas/{id}/ficha (M-882), com a máscara do cliente pronta do servidor, e é
// relida a cada painel novo (a conversa relê o painel a cada 2 min e no "atualizar").
// - Pedido: em cima, só quando aparecem, a devolução do pedido (Shopee e TikTok), o Ag. cancelamento
//   e a troca parada no meio; depois "Alterar cliente e endereço" (só quem tem Pedidos, M-883), Dados
//   do cliente, Endereço de entrega, Transportador, Detalhes da venda e Dados adicionais, com os
//   rótulos da tela Pedidos (erp_local/static/pedidos2-paineis.js, pvResumoHtml); no fim, os e-mails
//   da venda. Sem ficha (pergunta, pedido não pago, conta que o sistema não lê): o retrato do pedido
//   na plataforma (`pedido_mkt`, só leitura) ou o que o índice da Caixa guarda dele ou o porquê.
// - Produto: AtendimentoFichaProdutos (itens, Incluir, Alterar, lixeira, Totais e Alterações).
// - Cupom: o brinde da oferta do pedido não pago (`painel.cupom`, M-887): o centro, a faixa e o
//   brinde, a oferta com o texto que o cliente leu, e o brinde no pedido (AtendimentoBrindeAcoes).
//   Fora da Shopee e do TikTok, só o centro, o total e a faixa.
// Saíram daqui na M-886: margem, estoque por lote, garantia, avaliação, observações do Bling,
// reembolso (é em Pedidos › Reembolsos), outras compras, "No DaVinci" e o cartão do cliente.
// - Aguardando Cancelamento (item 4, fase 4a, 02/10/2026): com o pedido em 83955, o cartão do PORQUÊ
//   (AtendimentoAgCancelamento), em `painel.ag_cancelamento`, com as sugestões de troca
//   (`painel.sugestoes_troca`), o "Trocar" e o "enviar oferta" (fases 4b a 4d). O diálogo da troca
//   (AtendimentoTroca) mora AQUI, fora do cartão. A troca parada no meio com o pedido FORA de 83955
//   (o PATCH 6 que falhou deixa o pedido em Atendido) vem em `painel.troca_aberta`, numa faixa
//   própria com o Retomar.
// - Devolução (04/11/2026; o dono: "o negócio é pra aquele pedido"): AtendimentoDevolucaoPedido, ou
//   AtendimentoDevolucaoTiktok no TikTok (18/11/2026), com as respostas da loja. Os dados vêm da
//   mesma resposta do cartão do topo, que manda para cá ("ver no pedido").
import {
  Copy,
  Package,
  RotateCcw,
  X,
} from 'lucide-vue-next'
import {
  cartaoProdutoDe,
  copiar,
  erroDaApi,
  fmtDataHora,
  fmtDataPlataforma,
  fmtDinheiro,
  PLATAFORMAS_EXTERNAS,
  plataformaInfo,
  retratoDe,
  statusPedidoCls,
  type Anexo,
  type CartaoProduto,
  type ConversaDetalhe,
  type Contexto,
  type PedidoMkt,
} from '~/components/AtendimentoPlataforma.vue'
import { ordenarReclamacoes, type ReclamacoesResposta } from '~/components/AtendimentoReclamacao.vue'
import { quemTroca, rotuloEstado, useAcessoDaTroca, type EscolhaTroca } from '~/components/AtendimentoTroca.vue'
import {
  brindeDoCupom,
  CAMPOS_DO_COMPRADOR,
  CARREGANDO,
  compradorDaFicha,
  dataHoraDaFicha,
  fraseDoErro,
  mudancasDoComprador,
  NAO_LEU,
  ofertaDoCupom,
  semAvisoDePagamento,
  situacaoDoBrinde,
  VAZIO,
  type CampoDaFicha,
  type Comprador,
  type FichaPedido,
} from '~/lib/fichaPedido'

const props = withDefaults(defineProps<{
  conversa: ConversaDetalhe
  contexto: Contexto | null
  pedidoMkt: PedidoMkt | null
  canEdit: boolean
  // `flags.leitura_ativa` do /resumo. Desligada, o "atualizar" nem aparece:
  // o backend recusaria (409 leitura_desligada) sem ir à loja. Sem a prop,
  // ligada (prop booleana ausente viraria `false` no Vue).
  leituraAtiva?: boolean
  // `pedido_atualizavel` do detalhe: os mesmos portões do POST (loja
  // conectada, canal não desligado, leitura ligada). `false` esconde o
  // "atualizar"; ausente (API antiga), vale o resto das condições.
  atualizavel?: boolean | null
  // Painel do pedido (GET /conversas/{id}/painel): daqui, o Ag. cancelamento, a troca e o brinde.
  // null enquanto carrega (ou se falhou).
  painel?: Painel | null
  painelCarregando?: boolean
  painelErro?: string | null
  // "E-mails da venda" (RF1/RF5, 09/10/2026): o `sinalDeEmails` da conversa
  // (AtendimentoEmailVenda). 0 = a conversa não tem e-mail: o bloco não aparece.
  emailsSinal?: number
  // As reclamações e devoluções (GET /conversas/{id}/reclamacoes, que o cartão
  // do topo busca). null = ainda não veio (ou falhou): o bloco não aparece.
  reclamacoes?: ReclamacoesResposta | null
}>(), {
  leituraAtiva: true, atualizavel: null, painel: null, painelCarregando: false, painelErro: null, emailsSinal: 0, reclamacoes: null,
})
const emit = defineEmits<{
  (e: 'fechar'): void
  (e: 'atualizado', r: { pedido_mkt: PedidoMkt | null; produto: CartaoProduto | null }): void
  // Reler o painel; `true` = reler também o que o painel guarda por minutos.
  (e: 'recarregarPainel', atualizar: boolean): void
  // A foto e o vídeo do comprador na devolução do TikTok: a conversa abre grande.
  (e: 'abrirImagem', i: { url: string; nome: string; tipo?: 'imagem' | 'video' }): void
  // A resposta à devolução saiu (18/11/2026): a conversa relê o cartão e a nota.
  (e: 'devolucaoRespondida'): void
}>()
const { api } = useApi()
const toasts = useToasts()

type Aba = 'pedido' | 'produto' | 'cupom'
const ABAS: { v: Aba; l: string }[] = [
  { v: 'pedido', l: 'Pedido' },
  { v: 'produto', l: 'Produto' },
  { v: 'cupom', l: 'Cupom' },
]
const aba = ref<Aba>('pedido')

// ─── a ficha do pedido (M-882) ──────────────────────────────────────────────
// Relida a cada painel novo. Se a releitura falha, fica a que já estava na tela.
const urlFicha = computed(() => `/api/atendimento/conversas/${encodeURIComponent(props.conversa.id)}/ficha`)
const lida = ref<FichaPedido | null>(null)
const fichaErro = ref(false)
let geracaoFicha = 0
async function carregarFicha(atualizar = false) {
  const g = ++geracaoFicha
  let nova: FichaPedido | null = null
  try {
    nova = await api<FichaPedido>(`${urlFicha.value}${atualizar ? '?atualizar=1' : ''}`)
  } catch {
    // A rota não respondeu: o mesmo que o sistema de pedidos fora do ar.
  }
  if (g !== geracaoFicha) return
  const falhou = !nova || nova.motivo === 'erp_fora'
  if (falhou && lida.value && !fichaErro.value) return
  fichaErro.value = falhou
  lida.value = nova
}
const ficha = computed(() => (lida.value?.estado === 'ficha' ? lida.value : null))
const lendoFicha = computed(() => !lida.value && !fichaErro.value)
onMounted(() => { void carregarFicha() })
watch(() => props.painel, (novo, antes) => {
  if (novo && antes && novo !== antes) void carregarFicha(true)
})
// O pedido da conversa mudou (a devolução prendeu ou soltou o foco): a ficha do
// outro pedido sai da tela já, e o que estava sendo digitado nela também.
watch(() => props.conversa.pedido_marketplace, (novo, antes) => {
  if (novo === antes) return
  lida.value = null
  fichaErro.value = false
  if (editar.value) {
    editar.value = null
    toasts.info('O pedido da conversa mudou', 'Abra o "Alterar cliente e endereço" de novo, já no pedido certo.')
  }
  void carregarFicha()
})
// Um produto mudou (aba Produto): a ficha já, e o painel (Ag. cancelamento, brinde).
function aoMudarProduto() {
  void carregarFicha(true)
  emit('recarregarPainel', false)
}

const grupos = computed<{ titulo: string; campos: CampoDaFicha[] }[]>(() => {
  const f = ficha.value
  if (!f) return []
  const { cliente: c, endereco: e, transportador: t, detalhes: d, adicionais: a } = f
  const corrigido = (a?.corrigido || []).map((x) => `${x.quem || VAZIO}, ${dataHoraDaFicha(x.quando)}: ${x.campos.join(', ')}`).join('\n')
  return [
    { titulo: 'Dados do cliente', campos: [
      { rotulo: 'Cliente', valor: c?.nome }, { rotulo: 'CPF/CNPJ', valor: c?.documento },
      { rotulo: 'Conta', valor: c?.conta }, { rotulo: 'Situação na conta', valor: c?.situacao_na_conta },
    ] },
    { titulo: 'Endereço de entrega', campos: [
      { rotulo: 'Nome', valor: e?.nome }, { rotulo: 'CEP', valor: e?.cep }, { rotulo: 'UF', valor: e?.uf },
      { rotulo: 'Cidade', valor: e?.cidade }, { rotulo: 'Bairro', valor: e?.bairro }, { rotulo: 'Endereço', valor: e?.endereco },
      { rotulo: 'Número', valor: e?.numero }, { rotulo: 'Complemento', valor: e?.complemento }, { rotulo: 'Telefone', valor: e?.telefone },
    ] },
    { titulo: 'Transportador', campos: [{ rotulo: 'Logística', valor: t?.logistica }, { rotulo: 'Serviço', valor: t?.servico }] },
    { titulo: 'Detalhes da venda', campos: [
      { rotulo: 'Número do pedido', valor: d?.numero_pedido, mono: true }, { rotulo: 'Data da venda', valor: d?.data_venda },
      { rotulo: 'Número loja virtual', valor: d?.numero_loja_virtual, mono: true }, { rotulo: 'Origem canal venda', valor: d?.origem },
      { rotulo: 'Situação', valor: d?.situacao },
    ] },
    { titulo: 'Dados adicionais', campos: [
      { rotulo: 'Comprador guardado em', valor: dataHoraDaFicha(a?.guardado_em) }, { rotulo: 'O que falta na leitura', valor: a?.falta },
      ...(corrigido ? [{ rotulo: 'Corrigido à mão', valor: corrigido }] : []),
    ] },
  ]
})

// ─── "Alterar cliente e endereço" (M-883) ───────────────────────────────────
// Como na tela Pedidos: fica guardado só no DaVinci, nada vai à conta. O que a
// pessoa digita mora aqui: trocar de aba ou reler a ficha não apaga.
const editar = ref<{ antes: Comprador; agora: Comprador; numero: string | null; enviando: boolean } | null>(null)
function abrirComprador() {
  const f = ficha.value
  if (!f?.pode_alterar_cliente) return
  editar.value = { antes: compradorDaFicha(f), agora: compradorDaFicha(f), numero: f.numero, enviando: false }
  void nextTick(() => rolagemPainel.value?.querySelector<HTMLElement>('[data-ficha-campo]')?.focus())
}
async function salvarComprador() {
  const ed = editar.value
  if (!ed || ed.enviando) return
  ed.enviando = true
  try {
    const r = await api<FichaPedido & { changed?: string[] }>(`${urlFicha.value}/comprador`, {
      method: 'POST',
      // O `numero` só confere: se o pedido da conversa mudou no meio, o servidor recusa.
      body: { ...mudancasDoComprador(ed.antes, ed.agora), numero: ed.numero },
    })
    const mudou = r.changed || []
    const falta = r.adicionais?.falta
    if (mudou.length) toasts.success(`Guardado: ${mudou.join(', ')}.`, falta && falta !== 'Nada' ? `Ainda falta: ${falta}.` : undefined)
    else toasts.info('Nada mudou.')
    if (editar.value !== ed) return // o pedido da conversa mudou: a ficha dele já está a caminho
    editar.value = null
    // A resposta já é a ficha relida; a leitura que estava a caminho é de antes dela.
    // Guardou e o sistema de pedidos caiu antes da releitura: fica a ficha que já estava.
    if (r.estado === 'ficha') {
      geracaoFicha += 1
      lida.value = r
    } else void carregarFicha(true)
  } catch (e: any) {
    ed.enviando = false
    // Sem a resposta do servidor não dá para saber se guardou: a ficha relida mostra.
    if (!e?.data?.detail) void carregarFicha(true)
    toasts.error(fraseDoErro(e, 'Não foi possível guardar agora. Nada mudou.'))
  }
}

// ─── sem ficha: o retrato do pedido na plataforma ───────────────────────────
const pm = computed(() => retratoDoPedido(props.pedidoMkt, props.conversa))
const itensPm = computed(() => pm.value?.itens || [])
// Os pedidos do ML por trás do número: com mais de um, cada produto mostra o dele.
const variosPedidos = computed(() => pm.value?.pedidos?.length || 0)
const moeda = computed(() => pm.value?.moeda || 'BRL')
// O pedido que espera o pagamento, sem retrato (TikTok): o que o índice da Caixa guarda.
const naoPago = computed<CampoDaFicha[] | null>(() => {
  const f = lida.value
  if (f?.motivo !== 'aguardando_pagamento') return null
  return [
    { rotulo: 'Status', valor: f.status }, { rotulo: 'Total', valor: fmtDinheiro(f.total, 'BRL') },
    { rotulo: 'Data', valor: dataHoraDaFicha(f.criado_em) }, { rotulo: 'Itens', valor: f.itens_resumo },
  ]
})

// ─── atualizar o retrato (POST, trava de 60 s) ──────────────────────────────
// Só Shopee e ML têm retrato pela API por enquanto.
const temRetratoNaApi = computed(() => ['shopee', 'ml'].includes(props.conversa.plataforma))
// O POST exige a permissão de edição (quem só vê levaria 403): sem ela, o
// botão nem aparece — o retrato ainda se renova sozinho no sync. Com a
// leitura desligada (no servidor ou só nesta loja, que o 409 conta), também
// não: o clique só daria o aviso de recusa.
// O código do 409: `leitura_desligada` = no servidor (todas as lojas);
// `canal_desligado` = só esta loja. A frase do painel sem retrato depende disso.
const recusa = ref<'leitura_desligada' | 'canal_desligado' | null>(null)
const leituraDesligada = computed(() => props.leituraAtiva === false || recusa.value !== null)
const lePedidoDaLoja = computed(() => props.canEdit && temRetratoNaApi.value && !leituraDesligada.value && props.atualizavel !== false && !props.conversa.somente_leitura)
const podeAtualizar = computed(() => lePedidoDaLoja.value && !!(props.conversa.pedido_marketplace || pm.value?.pedido))
const atualizando = ref(false)
async function atualizar() {
  if (atualizando.value) return
  const id = props.conversa.id
  const falta = TRAVA_MS - (Date.now() - (ultimaAtualizacao.get(id) || 0))
  if (falta > 0) {
    toasts.info('Pedido atualizado há pouco', `Dá para buscar de novo em ${Math.ceil(falta / 1000)} s.`)
    return
  }
  atualizando.value = true
  ultimaAtualizacao.set(id, Date.now())
  try {
    // Falha da loja não é erro HTTP: volta 200 com o retrato que já havia e
    // o `motivo` (recente = clique dentro do minuto; limite = teto por loja/
    // pessoa no minuto, nem foi à loja; sem_alteracao; falhou).
    const r = await api<{ pedido_mkt?: unknown; produto?: unknown; atualizado?: boolean; motivo?: string | null }>(
      `/api/atendimento/conversas/${encodeURIComponent(id)}/pedido/atualizar`,
      { method: 'POST' },
    )
    if (props.conversa.id !== id) return
    emit('atualizado', { pedido_mkt: retratoDe(r?.pedido_mkt), produto: cartaoProdutoDe((r?.produto ?? null) as Anexo | null) })
    if (r?.atualizado) toasts.success('Pedido atualizado da plataforma')
    else if (r?.motivo === 'recente') toasts.info('Pedido atualizado há pouco', 'Espere um minuto para buscar de novo.')
    // Teto do minuto (por loja e por pessoa): sem isto caía no aviso de que
    // a plataforma não devolveu o pedido — e ela nem foi consultada.
    else if (r?.motivo === 'limite') toasts.info('Muitas atualizações desta conta agora', 'Para não sobrecarregar a API da conta, tente de novo em 1 minuto.')
    else if (r?.motivo === 'falhou') toasts.warning('Não consegui falar com a conta agora', 'O painel continua com o que já tinha — tente de novo em instantes.')
    // `sem_alteracao`: foi à loja e ela não devolveu o pedido (API fora,
    // pedido não encontrado) — quando devolve, mesmo igual, vem `atualizado`.
    else toasts.warning('A plataforma não devolveu o pedido agora', 'O painel continua com o que já tinha — tente de novo em instantes.')
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui atualizar o pedido')
    // Recusado antes de ir à loja (conversa ocupada, sem pedido na
    // plataforma): pode tentar de novo sem esperar o minuto.
    ultimaAtualizacao.delete(id)
    // Leitura desligada (geral ou desta loja): não é erro de quem clicou — o
    // botão some e o painel fica com o retrato que já tinha.
    const code = e?.data?.detail?.code
    if (code === 'leitura_desligada' || code === 'canal_desligado') {
      recusa.value = code
      toasts.info(er.texto)
    } else {
      toasts.error(er.texto, er.motivos)
    }
  } finally {
    atualizando.value = false
  }
}

async function copiarTexto(t: string | number | null | undefined, rotulo: string) {
  if (t === null || t === undefined || t === '') return
  const s = String(t)
  if (await copiar(s)) toasts.success(`${rotulo} copiado`)
  else window.prompt(rotulo, s)
}

const numeroMarketplace = computed(() => props.conversa.pedido_marketplace || pm.value?.pedido || props.contexto?.pedido?.numeroloja || null)
// O símbolo do título da troca (Prévia 180, M-1030): a plataforma da conversa, só quando ela é a
// do pedido (WhatsApp, Instagram, Facebook e o site são canais: aí o símbolo vem da prévia).
const plataformaDoTitulo = computed(() => {
  const p = props.conversa.plataforma
  return p && !PLATAFORMAS_EXTERNAS.includes(p) ? p : null
})

// Por que não há retrato — em linguagem de gente.
const semRetrato = computed(() => {
  // `de` traz o artigo certo ("do TikTok", "da Amazon").
  const de = plataformaInfo(props.conversa.plataforma).de
  if (props.conversa.plataforma === 'instagram') return 'Direct do Instagram: sem pedido de marketplace por aqui.'
  // Magalu: a pergunta é pré-venda (no anúncio) e o chat pode ter começado
  // pelo produto, antes da compra — sem nº não é a API que falta.
  if (props.conversa.plataforma === 'magalu' && !numeroMarketplace.value) {
    return props.conversa.canal === 'pergunta'
      ? 'Pergunta de pré-venda (no anúncio): ainda não há pedido.'
      : 'Conversa sem pedido ligado — o comprador pode ter escrito pelo anúncio, antes de comprar.'
  }
  if (!temRetratoNaApi.value) return `O pedido ${de} ainda não vem pela API.`
  if (!numeroMarketplace.value) return 'Conversa sem pedido ligado (pergunta de pré-venda ou mensagem solta).'
  const nao = 'O pedido ainda não foi buscado na plataforma'
  if (props.leituraAtiva === false || recusa.value === 'leitura_desligada') return `${nao} — a leitura das contas está desligada no servidor.`
  if (recusa.value === 'canal_desligado') return `${nao} — a leitura desta conta está desligada, então ele não é buscado agora.`
  // `pedido_atualizavel=false` sem o motivo: canal desligado, loja
  // arquivada/desconectada ou (sem o /resumo carregado) a leitura geral
  // desligada. Nesses casos não há botão nem "próxima leitura" que traga.
  if (props.atualizavel === false) return `${nao} — a leitura desta conta está desligada (ou a conta não está conectada), então ele não é buscado agora.`
  // "clique em buscar" só quando o botão está lá.
  return podeAtualizar.value ? `${nao} — clique em buscar.` : `${nao} — ele chega na próxima leitura da conta.`
})

const fotosFalhas = reactive(new Set<number>())
// As fotos falhas são por posição: o item 2 de um pedido não vale para o do outro.
watch(() => props.conversa.pedido_marketplace, () => fotosFalhas.clear())

// ─── Ag. cancelamento, troca e brinde (o painel) ────────────────────────────
const pnl = computed(() => props.painel)
// O porquê do "Aguardando Cancelamento" (item 4); null fora de 83955.
const agCancelamento = computed(() => pnl.value?.ag_cancelamento ?? null)
// O brinde do pedido não pago (05/11/2026): os botões, quando o pedido da oferta chegou pago.
const brindePedido = computed(() => {
  const b = pnl.value?.brinde
  return b?.integration_id && b.pedido ? { ...b, integration_id: b.integration_id, pedido: b.pedido } : null
})
const cupom = computed(() => pnl.value?.cupom ?? null)
// "Brinde no pedido": onde existe a oferta. Se só o bloco do cupom falhou, os botões seguem na tela.
const mostraBrindeNoPedido = computed(() => (cupom.value ? !cupom.value.sem_oferta : !!brindePedido.value))
// As sugestões de troca (fase 4b): vão dentro do cartão do porquê.
const sugestoesTroca = computed(() => pnl.value?.sugestoes_troca ?? null)
const numeroBling = computed(() => pnl.value?.pedido?.numero_bling ?? null)
// O diálogo da troca de produto (fase 4c) mora aqui, fora do cartão: a troca
// tira o pedido de 83955, o painel relido (a cada 2 min ou ao fechar) some
// com o cartão — e o resultado não pode sumir junto. O pedido e a troca
// aberta ficam guardados na abertura; ao fechar depois de uma escrita, o
// painel é relido (`mudou`).
const trocaDialogo = ref(false)
const trocaNumero = ref<string | null>(null)
const trocaEscolha = ref<EscolhaTroca | null>(null)
const trocaAbertaDoDialogo = ref<AgCancelamento['troca_aberta']>(null)
// A troca aberta do pedido: a do cartão (em 83955) ou a do painel (fora dele).
const trocaAbertaDoPedido = computed(() => agCancelamento.value?.troca_aberta ?? pnl.value?.troca_aberta ?? null)
// A faixa da troca parada no meio fora de 83955 (sem o cartão do porquê).
const trocaForaDe83955 = computed(() => (agCancelamento.value ? null : (pnl.value?.troca_aberta ?? null)))
function abrirTroca(escolha: EscolhaTroca | null) {
  const aberta = escolha ? null : trocaAbertaDoPedido.value
  if (!numeroBling.value || (!escolha && !aberta)) return
  trocaNumero.value = numeroBling.value
  trocaEscolha.value = escolha
  trocaAbertaDoDialogo.value = aberta
  trocaDialogo.value = true
}
// Quem retoma a troca parada fora de 83955 (o mesmo critério do cartão).
const acessoTroca = useAcessoDaTroca()

// ─── devolução dentro do pedido (04/11/2026) ────────────────────────────────
// Quem decide é o `do_pedido` do backend (a tela não compara nº para decidir).
// A conferência do nº é só a rede: o detalhe é relido a cada 15 s e as
// reclamações a cada 2 min, e a devolução de um pedido não pode aparecer no
// painel do outro enquanto a resposta nova não chega.
// TikTok (18/11/2026): a encerrada do pedido também (`detalhe_plataforma`), com o histórico.
const devolucoesDoPedido = computed(() => ordenarReclamacoes(props.reclamacoes?.itens || [])
  .filter((r) => r.do_pedido && (r.aberta || r.detalhe_plataforma) && r.pedido_marketplace === props.conversa.pedido_marketplace))
const rolagemPainel = ref<HTMLElement | null>(null)
// O "ver no pedido" do cartão do topo: volta para a aba Pedido e rola até o bloco.
async function mostrarDevolucao(id: string) {
  aba.value = 'pedido'
  await nextTick()
  const blocos = Array.from(rolagemPainel.value?.querySelectorAll<HTMLElement>('[data-devolucao-pedido]') ?? [])
  const bloco = blocos.find((b) => b.dataset.devolucaoPedido === id) ?? blocos[0]
  bloco?.scrollIntoView({ block: 'center', behavior: 'smooth' })
}
defineExpose({ mostrarDevolucao })
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <!-- abas -->
    <div class="flex shrink-0 items-stretch border-b px-1" role="tablist" aria-label="painel da conversa">
      <button
        v-for="a in ABAS"
        :key="a.v"
        type="button"
        role="tab"
        :aria-selected="aba === a.v"
        class="-mb-px inline-flex items-center gap-1 border-b-2 px-3 py-2.5 text-sm"
        :class="aba === a.v ? 'border-primary font-medium text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
        @click="aba = a.v"
      >
        {{ a.l }}
      </button>
      <button type="button" class="my-auto ml-auto rounded p-1 hover:bg-muted" title="esconder o painel" aria-label="esconder o painel" @click="emit('fechar')">
        <X class="size-4" />
      </button>
    </div>

    <div ref="rolagemPainel" class="min-h-0 flex-1 overflow-y-auto overscroll-contain text-sm">
      <!-- ═══ PEDIDO ═══ -->
      <div v-if="aba === 'pedido'" class="space-y-4 px-3 py-3">
        <!-- devolução deste pedido (o "ver no pedido" do cartão do topo rola até aqui) -->
        <template v-for="r in devolucoesDoPedido" :key="r.id">
          <AtendimentoDevolucaoTiktok
            v-if="r.detalhe_plataforma"
            :r="r"
            :perfil="pnl?.adspower ?? null"
            :conversa-id="conversa.id"
            :pode-responder="canEdit"
            @abrir-midia="(m) => emit('abrirImagem', m)"
            @respondido="emit('devolucaoRespondida')"
          />
          <AtendimentoDevolucaoPedido
            v-else
            :r="r"
            :perfil="pnl?.adspower ?? null"
            :conversa-id="conversa.id"
          />
        </template>
        <!-- ENCAIXE (item 4): o cartão de Ag. cancelamento (fase 4a), com as
             sugestões de troca dentro (fase 4b), o "Trocar" (4c) e o
             "enviar oferta" (4d) — AQUI, no alto da aba. -->
        <AtendimentoAgCancelamento
          v-if="agCancelamento"
          :ag="agCancelamento"
          :sugestoes="sugestoesTroca"
          :numero="numeroBling"
          :conversa-id="conversa.id"
          @trocar="abrirTroca"
          @retomar="abrirTroca(null)"
          @mudou="emit('recarregarPainel', false)"
        />
        <!-- A troca parada no meio com o pedido FORA de 83955 (fase 4c): o
             PATCH 6 que falhou deixa o pedido em Atendido (9), o limbo que
             nenhum robô pega — o estado e o Retomar não podem sumir. -->
        <section
          v-if="trocaForaDe83955"
          class="flex flex-wrap items-start gap-x-2 gap-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-2 text-[11px]"
          data-troca-aberta-fora
          :data-estado="trocaForaDe83955.estado"
        >
          <RotateCcw class="mt-px size-3.5 shrink-0 text-amber-700 dark:text-amber-300" />
          <div class="min-w-0 flex-1 break-words">
            <p><span class="font-medium">Troca de produto parada no meio:</span> {{ rotuloEstado(trocaForaDe83955.estado) }}</p>
            <p class="text-muted-foreground">
              <span class="font-mono">{{ trocaForaDe83955.sku_antigo }}</span> → <span class="font-mono">{{ trocaForaDe83955.sku_novo }}</span> · {{ quemTroca(trocaForaDe83955) }}
            </p>
            <p v-if="trocaForaDe83955.erro">{{ trocaForaDe83955.erro }}</p>
          </div>
          <button
            v-if="acessoTroca.trocar && trocaForaDe83955.pode_retomar"
            type="button"
            class="inline-flex shrink-0 items-center gap-1 rounded border bg-background px-1.5 py-0.5 text-[10px] hover:bg-muted"
            data-retomar-troca
            @click="abrirTroca(null)"
          >
            <RotateCcw class="size-3" /> Retomar
          </button>
          <span v-else-if="!trocaForaDe83955.pode_retomar" class="shrink-0 text-[10px] text-muted-foreground">alguém está conduzindo agora</span>
        </section>

        <p v-if="lendoFicha" class="text-xs text-muted-foreground" data-ficha-estado>{{ CARREGANDO }}</p>
        <p v-else-if="fichaErro" class="text-xs text-muted-foreground" data-ficha-estado>{{ NAO_LEU }}</p>

        <template v-if="ficha">
          <form v-if="editar" class="space-y-1.5 rounded-md border bg-muted/40 p-2.5 text-xs" data-ficha-comprador @submit.prevent="salvarComprador">
            <h3 class="text-[11px] font-bold uppercase tracking-wide text-muted-foreground">Alterar cliente e endereço</h3>
            <template v-for="(campos, lado) in CAMPOS_DO_COMPRADOR" :key="lado">
              <h4 v-if="lado === 'recipient'" class="pt-1 text-[11px] font-semibold text-muted-foreground">Endereço de entrega</h4>
              <label v-for="c in campos" :key="c.chave" class="flex items-center gap-2">
                <span class="w-24 shrink-0 text-muted-foreground">{{ c.rotulo }}</span>
                <input v-model="editar.agora[lado][c.chave]" type="text" maxlength="120" autocomplete="off" class="h-7 min-w-0 flex-1 rounded border bg-background px-2 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary" :disabled="editar.enviando" :data-ficha-campo="`${lado}.${c.chave}`" />
              </label>
            </template>
            <p class="text-[11px] text-muted-foreground">A correção fica guardada só no DaVinci: a etiqueta e a nota que a conta emite seguem com o dado da conta.</p>
            <div class="flex justify-end gap-2">
              <button type="button" class="rounded-md border bg-background px-2 py-1 font-medium hover:bg-muted disabled:opacity-50" :disabled="editar.enviando" data-ficha-comprador-cancelar @click="editar = null">Cancelar</button>
              <button type="submit" class="rounded-md bg-primary px-2 py-1 font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50" :disabled="editar.enviando" data-ficha-comprador-salvar>{{ editar.enviando ? 'Salvando…' : 'Salvar' }}</button>
            </div>
          </form>
          <button v-else-if="ficha.pode_alterar_cliente" type="button" class="rounded-md border px-2 py-1 text-xs font-medium hover:bg-muted" title="Corrigir o cliente e o endereço de entrega desta venda. Fica guardado só aqui." data-ficha-alterar-cliente @click="abrirComprador">Alterar cliente e endereço</button>

          <div class="divide-y" data-ficha-pedido>
            <AtendimentoFichaGrupo v-for="g in grupos" :key="g.titulo" :titulo="g.titulo" :campos="g.campos" />
          </div>
        </template>

        <!-- sem ficha: o retrato do pedido na plataforma; sem ele, o não pago do índice ou o porquê -->
        <template v-else-if="!lendoFicha">
          <template v-if="pm">
            <section class="space-y-1">
              <div class="flex items-center gap-2">
                <span v-if="pm.status_texto || pm.status" class="rounded border px-1.5 py-px text-xs" :class="statusPedidoCls(pm.status, pm.status_texto)">{{ pm.status_texto || pm.status }}</span>
                <button
                  v-if="podeAtualizar"
                  type="button"
                  class="ml-auto rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                  :disabled="atualizando"
                  :title="`atualizar da plataforma${pm.atualizado_em ? ` (retrato de ${fmtDataHora(pm.atualizado_em)})` : ''}`"
                  aria-label="atualizar o pedido da plataforma"
                  @click="atualizar"
                >
                  <RotateCcw class="size-4" :class="{ 'animate-spin': atualizando }" />
                </button>
              </div>
              <!-- Com mais de um pedido (06/11/2026), o nº de cada um vai no produto dele. -->
              <div v-if="pm.pedido && variosPedidos <= 1" class="flex items-center gap-1 font-medium">
                <span class="min-w-0 truncate font-mono text-[13px]" :title="pm.pedido">{{ pm.pedido }}</span>
                <button type="button" class="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground" title="copiar nº do pedido" aria-label="copiar nº do pedido" @click="copiarTexto(pm.pedido, 'Nº do pedido')"><Copy class="size-3.5" /></button>
              </div>
              <div v-if="pm.criado_em" class="text-xs text-muted-foreground">{{ fmtDataPlataforma(pm.criado_em) }} (UTC-03:00)</div>
            </section>

            <!-- itens -->
            <ul v-if="itensPm.length" class="space-y-3">
              <li v-for="(it, i) in itensPm" :key="i" class="flex gap-2.5">
                <img
                  v-if="it.imagem && !fotosFalhas.has(i)"
                  :src="it.imagem"
                  alt=""
                  loading="lazy"
                  referrerpolicy="no-referrer"
                  class="size-14 shrink-0 rounded border object-cover"
                  @error="fotosFalhas.add(i)"
                />
                <span v-else class="flex size-14 shrink-0 items-center justify-center rounded border bg-muted text-muted-foreground"><Package class="size-5" /></span>
                <div class="min-w-0 flex-1 text-xs">
                  <div class="flex items-start gap-2">
                    <div class="line-clamp-2 min-w-0 flex-1 text-[13px] font-medium leading-5" :title="it.titulo || ''">
                      <AtendimentoIconePlataforma :plataforma="conversa.plataforma" :tamanho="13" decorativo class="-mt-0.5 mr-0.5" />{{ it.titulo || 'Produto' }}
                    </div>
                    <div v-if="it.preco !== null && it.preco !== undefined" class="shrink-0 text-right tabular-nums">
                      <div class="text-[13px]">{{ fmtDinheiro(it.preco, moeda) }}</div>
                      <s v-if="it.preco_original && it.preco_original > it.preco" class="text-[11px] text-muted-foreground">{{ fmtDinheiro(it.preco_original, moeda) }}</s>
                    </div>
                  </div>
                  <div v-if="it.variacao" class="mt-0.5 truncate text-muted-foreground" :title="it.variacao">Variação: {{ it.variacao }}</div>
                  <div v-if="it.pedido && variosPedidos > 1" class="mt-0.5 flex items-center gap-1 text-muted-foreground" data-pedido-do-item>
                    <span class="shrink-0">Pedido:</span>
                    <span class="min-w-0 truncate font-mono" :title="it.pedido">{{ it.pedido }}</span>
                    <button type="button" class="shrink-0 rounded p-0.5 hover:bg-muted hover:text-foreground" title="copiar nº do pedido deste produto" aria-label="copiar nº do pedido deste produto" @click="copiarTexto(it.pedido, 'Nº do pedido')"><Copy class="size-3" /></button>
                  </div>
                  <div class="mt-0.5 flex items-center gap-2 text-muted-foreground">
                    <span v-if="it.sku" class="min-w-0 truncate">SKU: <span class="font-mono">{{ it.sku }}</span></span>
                    <span v-if="it.quantidade !== null && it.quantidade !== undefined" class="ml-auto shrink-0 tabular-nums">× {{ it.quantidade }}</span>
                  </div>
                </div>
              </li>
            </ul>

            <!-- valores e pagamento -->
            <dl class="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1.5 text-xs">
              <template v-if="pm.valor_pago !== null && pm.valor_pago !== undefined">
                <dt class="text-muted-foreground">Valor pago pelo comprador</dt>
                <dd class="text-right font-semibold tabular-nums">{{ fmtDinheiro(pm.valor_pago, moeda) }}</dd>
              </template>
              <template v-if="pm.total !== null && pm.total !== undefined && pm.total !== pm.valor_pago">
                <dt class="text-muted-foreground">Total do pedido</dt>
                <dd class="text-right tabular-nums">{{ fmtDinheiro(pm.total, moeda) }}</dd>
              </template>
              <template v-if="pm.frete !== null && pm.frete !== undefined">
                <dt class="text-muted-foreground">Frete</dt>
                <dd class="text-right tabular-nums">{{ fmtDinheiro(pm.frete, moeda) }}</dd>
              </template>
              <dt class="text-muted-foreground">Método de pagamento</dt>
              <dd class="text-right">{{ pm.pagamento_metodo || '—' }}</dd>
              <dt class="text-muted-foreground">Tempo de pagamento</dt>
              <dd class="text-right tabular-nums">{{ pm.pago_em ? fmtDataPlataforma(pm.pago_em) : '—' }}</dd>
            </dl>

            <div class="flex items-center gap-2 text-[11px] text-muted-foreground">
              <span v-if="pm.atualizado_em">Lido {{ plataformaInfo(conversa.plataforma).de }} em {{ fmtDataHora(pm.atualizado_em) }}</span>
              <button v-if="podeAtualizar" type="button" class="ml-auto inline-flex items-center gap-1 rounded border px-1.5 py-0.5 hover:bg-muted disabled:opacity-50" :disabled="atualizando" @click="atualizar">
                <RotateCcw class="size-3" :class="{ 'animate-spin': atualizando }" /> atualizar
              </button>
            </div>
          </template>
          <AtendimentoFichaGrupo v-else-if="naoPago" titulo="Pedido" :campos="naoPago" data-ficha-nao-pago />
          <div v-else-if="!fichaErro" class="space-y-2 rounded-md border border-dashed px-3 py-4 text-center text-xs text-muted-foreground" data-sem-ficha>
            <Package class="mx-auto size-6 opacity-60" />
            <div>{{ semRetrato }}</div>
            <div v-if="numeroMarketplace" class="flex items-center justify-center gap-1 font-mono text-foreground">
              {{ numeroMarketplace }}
              <button type="button" class="rounded p-0.5 opacity-60 hover:bg-muted hover:opacity-100" title="copiar nº do pedido" @click="copiarTexto(numeroMarketplace, 'Nº do pedido')"><Copy class="size-3" /></button>
            </div>
            <button v-if="podeAtualizar" type="button" class="inline-flex items-center gap-1 rounded border bg-background px-2 py-1 text-foreground hover:bg-muted disabled:opacity-50" :disabled="atualizando" @click="atualizar">
              <RotateCcw class="size-3.5" :class="{ 'animate-spin': atualizando }" /> buscar na plataforma
            </button>
          </div>
        </template>

        <!-- E-MAILS DA VENDA (RF5): caixa → loja, pastas e quantos — só quando há e-mail -->
        <AtendimentoEmailVenda v-if="conversa.email && emailsSinal" :conversa-id="conversa.id" :sinal="emailsSinal" />
      </div>

      <!-- ═══ PRODUTO ═══ -->
      <!-- v-show: trocar de aba não fecha a caixa aberta nem perde a gravação a caminho -->
      <div v-show="aba === 'produto'">
        <AtendimentoFichaProdutos v-if="ficha" :key="ficha.numero || ''" :ficha="ficha" @mudou="aoMudarProduto" />
        <p v-else class="px-3 py-3 text-xs text-muted-foreground" data-ficha-produtos-vazio>{{ lendoFicha ? CARREGANDO : fichaErro ? NAO_LEU : VAZIO }}</p>
      </div>

      <!-- ═══ CUPOM ═══ -->
      <div v-if="aba === 'cupom'" class="px-3 py-3" data-ficha-cupom>
        <div v-if="cupom || mostraBrindeNoPedido" class="divide-y">
          <template v-if="cupom">
            <AtendimentoFichaGrupo titulo="Brinde do cupom" :campos="brindeDoCupom(cupom)" />
            <AtendimentoFichaGrupo titulo="Oferta" :campos="ofertaDoCupom(cupom)">
              <p v-if="cupom.sem_oferta" class="text-[11px] leading-4 text-muted-foreground" data-cupom-sem-oferta>{{ semAvisoDePagamento(cupom) }}</p>
              <p v-else-if="cupom.mensagem?.texto" class="whitespace-pre-line break-words rounded-md bg-muted p-2 text-xs" data-cupom-mensagem>{{ cupom.mensagem.texto }}</p>
            </AtendimentoFichaGrupo>
          </template>
          <AtendimentoFichaGrupo
            v-if="mostraBrindeNoPedido"
            titulo="Brinde no pedido"
            :campos="[{ rotulo: 'Situação', valor: situacaoDoBrinde(brindePedido?.estado ?? cupom?.situacao) }]"
            data-brinde-pedido
          >
            <template v-if="brindePedido">
              <p v-if="brindePedido.estado === 'expirado'" class="text-xs text-destructive">Brinde não adicionado em 12 h: a NF seguiu sem ele.</p>
              <p v-if="brindePedido.estado === 'incerto' && brindePedido.erro" class="text-xs text-amber-700 dark:text-amber-400">{{ brindePedido.erro }}</p>
              <AtendimentoBrindeAcoes
                :key="`${brindePedido.integration_id}-${brindePedido.pedido}`"
                :integration-id="brindePedido.integration_id"
                :pedido="brindePedido.pedido"
                :rotulo="brindePedido.rotulo"
                :sku="brindePedido.sku_sugerido"
                :pode-adicionar="brindePedido.pode_adicionar"
                :motivo="brindePedido.motivo"
                @mudou="emit('recarregarPainel', false)"
              />
            </template>
            <p v-if="cupom?.nome && cupom.mensagem" class="text-[11px] leading-4 text-muted-foreground" data-cupom-frase>Se o cliente pagar depois da mensagem, o brinde entra sozinho no pedido (R$ 0,01) e aparece também em Produto e em Alterações.</p>
          </AtendimentoFichaGrupo>
        </div>
        <p v-else class="text-xs text-muted-foreground">{{ pnl ? VAZIO : painelCarregando ? CARREGANDO : painelErro ? NAO_LEU : VAZIO }}</p>
      </div>
    </div>

    <!-- A troca de produto (item 4, fase 4c): fora do cartão, que some quando o pedido sai de 83955. -->
    <AtendimentoTroca
      v-if="trocaDialogo && trocaNumero"
      v-model:aberto="trocaDialogo"
      :numero="trocaNumero"
      :numero-loja="pnl?.pedido?.numeroloja ?? numeroMarketplace"
      :plataforma="plataformaDoTitulo"
      :escolha="trocaEscolha"
      :conversa-id="conversa.id"
      :troca-aberta="trocaAbertaDoDialogo"
      @mudou="emit('recarregarPainel', false)"
    />
  </div>
</template>
