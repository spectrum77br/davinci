<script setup lang="ts">
// A aba Produto do painel da direita da Caixa (M-886, 14/12/2026): os itens do pedido de venda como
// na ficha da tela Pedidos (pedidos2-paineis.js: pvProdutosHtml, pvTrocarHtml, pvIncluirHtml,
// pvTirarHtml, pvAlteracoesHtml), com Incluir, Alterar, estoque, componentes e a lixeira; embaixo, os
// Totais e as Alterações. Sem margem.
// - Os botões saem só dos `pode_*` da ficha e do número do pedido (lib/fichaPedido.ts).
// - Uma caixa por vez ("Trocar por", "Incluir produto" ou a pergunta da lixeira). Cada caixa nasce
//   com a sua Idempotency-Key: tentar de novo depois de um erro não grava duas vezes. Trocar a
//   escolha depois de já ter mandado é outro pedido: chave nova.
// - Quem relê a ficha é o painel (`mudou`).
// - `soLeitura` (M-905, a Garantia): só os itens e os Totais, sem botões, avisos nem Alterações.
import { Trash2 } from 'lucide-vue-next'
import {
  estoqueDe,
  fraseDoErro,
  mesmoSku,
  novaChave,
  podeAlterar,
  podeIncluir,
  podeTirar,
  quantidadeDaFicha,
  quemFica,
  textoDeTirar,
  valorDaFicha,
  VAZIO,
  type CampoDaFicha,
  type FichaPedido,
  type FichaProduto,
} from '~/lib/fichaPedido'

const props = defineProps<{ ficha: FichaPedido; soLeitura?: boolean }>()
const emit = defineEmits<{ (e: 'mudou'): void }>()
const { api } = useApi()
const toasts = useToasts()

const MAX_ACHADOS = 8
const ESPERA_DA_BUSCA = 250
const NAO_ALTEROU = 'Não foi possível alterar agora. Tente de novo.'

type Achado = { sku: string; nome: string | null; disponivel: number | null }
type Caixa = {
  tipo: 'trocar' | 'incluir' | 'tirar'
  // O produto da caixa pelo CÓDIGO: a lista pode ser relida com a caixa aberta.
  sku: string
  quantidade: number
  q: string
  escolhido: string
  enviando: boolean
  chave: string
  enviado: string
  busca: { estado: 'vazio' | 'carregando' | 'ok' | 'erro'; itens: Achado[]; total: number }
}

const altera = computed(() => !props.soLeitura && podeAlterar(props.ficha))
const inclui = computed(() => !props.soLeitura && podeIncluir(props.ficha))
const tira = computed(() => !props.soLeitura && podeTirar(props.ficha))
const colunas = computed(() => (tira.value ? 4 : 3))
const porQueNaoAltera = computed(() => (!props.soLeitura && props.ficha.numero && !props.ficha.pode_alterar ? props.ficha.motivo : null))
const avisoDaNota = computed(() => (altera.value ? props.ficha.aviso_nota : null))
const totais = computed<CampoDaFicha[]>(() => {
  const t = props.ficha.totais
  return [
    { rotulo: 'Nº de itens', valor: quantidadeDaFicha(t?.itens) },
    { rotulo: 'Soma das quantidades', valor: quantidadeDaFicha(t?.quantidades) },
    { rotulo: 'Total dos itens', valor: valorDaFicha(t?.produtos) },
    { rotulo: 'Frete', valor: valorDaFicha(t?.frete) },
    ...(t?.ve_frete_plataforma ? [{ rotulo: 'Frete da plataforma', valor: valorDaFicha(t.frete_plataforma) }] : []),
    { rotulo: 'Desconto', valor: valorDaFicha(t?.desconto) },
    { rotulo: 'Total da venda', valor: valorDaFicha(t?.total), forte: true },
  ]
})

// ─── a caixa aberta ─────────────────────────────────────────────────────────
const caixa = ref<Caixa | null>(null)
const raiz = ref<HTMLElement | null>(null)
let espera: ReturnType<typeof setTimeout> | null = null
let geracao = 0
function fechar() {
  if (caixa.value?.enviando) return
  if (espera) clearTimeout(espera)
  geracao += 1
  caixa.value = null
}
onBeforeUnmount(() => { if (espera) clearTimeout(espera) })
// O clique de novo no mesmo botão fecha.
function abrir(tipo: Caixa['tipo'], p?: FichaProduto) {
  const aberta = caixa.value
  if (aberta?.enviando) return
  const sku = p?.sku || ''
  fechar()
  if (aberta && aberta.tipo === tipo && mesmoSku(aberta.sku, sku)) return
  caixa.value = {
    tipo, sku, quantidade: Math.max(1, Math.round(p?.quantidade || 1)), q: '', escolhido: '', enviando: false,
    chave: novaChave(), enviado: '', busca: { estado: 'vazio', itens: [], total: 0 },
  }
  // Na lixeira o foco vai ao "Cancelar": dois Enter seguidos não tiram o produto.
  void nextTick(() => raiz.value?.querySelector<HTMLElement>(tipo === 'tirar' ? '[data-ficha-cancelar]' : '[data-ficha-busca]')?.focus())
}
// O mesmo código em duas linhas: a caixa abre na primeira, como na tela Pedidos.
const linhaDaCaixa = computed(() => {
  const c = caixa.value
  return c && c.tipo !== 'incluir' ? props.ficha.produtos.findIndex((p) => mesmoSku(c.sku, p.sku)) : -1
})

// ─── a busca (Trocar por e Incluir) ─────────────────────────────────────────
// Espera a pessoa parar de digitar; só a última resposta vale.
function buscar() {
  const c = caixa.value
  if (!c) return
  if (espera) clearTimeout(espera)
  const g = ++geracao
  const q = c.q.trim()
  if (!q) {
    c.busca = { estado: 'vazio', itens: [], total: 0 }
    c.escolhido = ''
    return
  }
  c.busca = { ...c.busca, estado: 'carregando' }
  espera = setTimeout(async () => {
    const p = new URLSearchParams({ q, quantidade: String(c.tipo === 'incluir' ? 1 : c.quantidade) })
    for (const sku of c.tipo === 'incluir' ? props.ficha.produtos.map((x) => x.sku) : [c.sku]) if (sku) p.append('sem', sku)
    if (c.tipo === 'incluir') p.set('incluir', '1')
    let busca: Caixa['busca']
    try {
      const r = await api<{ itens?: Achado[]; total?: number }>(`${rota('produtos-com-estoque')}?${p}`)
      busca = { estado: 'ok', itens: (r.itens || []).slice(0, MAX_ACHADOS), total: Number(r.total) || 0 }
    } catch {
      busca = { estado: 'erro', itens: [], total: 0 }
    }
    if (g !== geracao) return
    c.busca = busca
    if (!busca.itens.some((x) => x.sku === c.escolhido)) c.escolhido = ''
  }, ESPERA_DA_BUSCA)
}
const notaDaBusca = computed(() => {
  const c = caixa.value
  if (!c || !c.q.trim()) return ''
  const { estado, itens, total } = c.busca
  if (estado === 'carregando') return 'Buscando…'
  if (estado === 'erro') return 'Não foi possível buscar agora.'
  if (!total) return 'Nada encontrado com estoque disponível.'
  return total > itens.length ? `Mostrando ${itens.length} de ${total}; continue digitando.` : ''
})
function escolher(sku: string) {
  const c = caixa.value
  if (c && !c.enviando) c.escolhido = c.escolhido === sku ? '' : sku
}

// ─── gravar ─────────────────────────────────────────────────────────────────
const rota = (acao: string) => `/api/pedidos-venda/${encodeURIComponent(props.ficha.numero || '')}/${acao}`
const ACAO = { trocar: 'trocar-produto', incluir: 'incluir-produto', tirar: 'tirar-produto' } as const
const FEITO = { trocar: 'Produto trocado no pedido', incluir: 'Produto incluído no pedido', tirar: 'Produto tirado do pedido' } as const
function corpoDe(c: Caixa) {
  if (c.tipo === 'trocar') return { sku_antes: c.sku, sku_depois: c.escolhido }
  if (c.tipo === 'incluir') return { sku: c.escolhido }
  return { sku: c.sku, sku_recebe: quemFica(props.ficha, c.sku)?.sku || '' }
}
async function gravar() {
  const c = caixa.value
  if (!c || c.enviando || (c.tipo !== 'tirar' && !c.escolhido)) return
  const body = corpoDe(c)
  const texto = JSON.stringify(body)
  if (c.enviado && c.enviado !== texto) c.chave = novaChave()
  c.enviado = texto
  c.enviando = true
  const qual = props.ficha.numero_loja || props.ficha.numero
  try {
    const r = await api<{ aviso?: string | null }>(rota(ACAO[c.tipo]), { method: 'POST', body, headers: { 'Idempotency-Key': c.chave } })
    c.enviando = false
    fechar()
    if (r?.aviso) toasts.warning(r.aviso)
    else toasts.success(`${FEITO[c.tipo]} ${qual}.`)
    emit('mudou')
  } catch (e) {
    c.enviando = false
    toasts.error(fraseDoErro(e, NAO_ALTEROU))
  }
}
</script>

<template>
  <div ref="raiz" class="divide-y px-3 py-3" data-ficha-produtos>
    <AtendimentoFichaGrupo titulo="Itens do pedido de venda">
      <template v-if="inclui" #acao>
        <button type="button" class="rounded-md border px-2 py-0.5 text-xs font-medium hover:bg-muted disabled:opacity-50" :disabled="caixa?.enviando" data-ficha-incluir @click="abrir('incluir')">Incluir</button>
      </template>
      <div class="overflow-hidden rounded border">
        <table class="w-full table-fixed text-xs leading-4">
          <colgroup><col /><col class="w-9" /><col class="w-[76px]" /><col v-if="tira" class="w-7" /></colgroup>
          <thead class="bg-muted text-[11px]">
            <tr>
              <th class="px-2 py-1.5 text-left font-semibold">Produto</th>
              <th class="py-1.5 text-right font-semibold">Qtd</th>
              <th class="px-2 py-1.5 text-right font-semibold">Valor total</th>
              <th v-if="tira"><span class="sr-only">Tirar</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!ficha.produtos.length" class="border-t"><td :colspan="colunas" class="px-2 py-1.5 text-muted-foreground">{{ VAZIO }}</td></tr>
            <template v-for="(p, i) in ficha.produtos" :key="`${p.sku}-${i}`">
              <tr class="border-t align-top" data-ficha-produto>
                <td class="px-2 py-1.5">
                  <span class="line-clamp-2 break-words" :title="p.nome || p.sku || ''">{{ p.nome || p.sku || VAZIO }}</span>
                  <span class="block break-words font-mono text-[11px] text-muted-foreground">{{ p.sku || VAZIO }}</span>
                  <span v-if="altera" class="block text-[11px] text-muted-foreground">
                    <template v-if="estoqueDe(ficha, p.sku)"><span
                      :title="estoqueDe(ficha, p.sku)!.falta ? 'Sem estoque disponível para este pedido: dá para trocar por um produto com estoque.' : 'Estoque disponível deste produto.'"
                      data-ficha-estoque
                    >{{ estoqueDe(ficha, p.sku)!.falta ? 'sem estoque' : `estoque ${quantidadeDaFicha(estoqueDe(ficha, p.sku)!.disponivel)}` }}</span> · </template>
                    <button type="button" class="font-medium text-primary hover:underline disabled:opacity-50" :disabled="caixa?.enviando" data-ficha-alterar @click="abrir('trocar', p)">Alterar</button>
                  </span>
                </td>
                <td class="py-1.5 text-right tabular-nums">{{ quantidadeDaFicha(p.quantidade) }}</td>
                <td class="px-2 py-1.5 text-right tabular-nums">{{ valorDaFicha(p.valor_total) }}</td>
                <td v-if="tira" class="pt-1 text-center">
                  <button type="button" class="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50" :disabled="caixa?.enviando" title="Tirar do pedido" :aria-label="`Tirar ${p.sku} do pedido`" data-ficha-tirar @click="abrir('tirar', p)"><Trash2 class="size-3.5" /></button>
                </td>
              </tr>
              <tr v-for="(c, j) in p.componentes" :key="`${p.sku}-${i}-${c.sku}-${j}`" class="border-t align-top" data-ficha-componente>
                <td class="py-1.5 pl-6 pr-2">
                  <span class="line-clamp-2 break-words text-muted-foreground" :title="c.nome || c.sku || ''">{{ c.nome || c.sku || VAZIO }}</span>
                  <span class="block break-words font-mono text-[11px] text-muted-foreground">{{ c.sku || VAZIO }}</span>
                </td>
                <td class="py-1.5 text-right tabular-nums">{{ quantidadeDaFicha(c.quantidade) }}</td>
                <td class="px-2 py-1.5 text-right">{{ VAZIO }}</td>
                <td v-if="tira" />
              </tr>
              <tr v-if="caixa && altera && i === linhaDaCaixa" class="border-t bg-muted/40">
                <td :colspan="colunas" class="p-2">
                  <div v-if="caixa.tipo === 'tirar'" class="space-y-1.5" data-ficha-caixa="tirar">
                    <p class="text-[11px] font-semibold">Tirar este produto do pedido?</p>
                    <p class="text-[11px] text-muted-foreground">{{ textoDeTirar(ficha, p) }}</p>
                    <div class="flex justify-end gap-2">
                      <button type="button" class="rounded-md border bg-background px-2 py-1 font-medium hover:bg-muted disabled:opacity-50" :disabled="caixa.enviando" data-ficha-cancelar @click="fechar">Cancelar</button>
                      <button type="button" class="rounded-md bg-primary px-2 py-1 font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50" :disabled="caixa.enviando" data-ficha-salvar @click="gravar">{{ caixa.enviando ? 'Tirando…' : 'Tirar' }}</button>
                    </div>
                  </div>
                  <AtendimentoFichaBusca v-else v-model:q="caixa.q" titulo="Trocar por" aviso="Só aparecem produtos com estoque disponível." :itens="caixa.busca.itens" :nota="notaDaBusca" :escolhido="caixa.escolhido" :enviando="caixa.enviando" salvar="Salvar" salvando="Salvando…" @buscar="buscar" @escolher="escolher" @cancelar="fechar" @salvar="gravar" />
                </td>
              </tr>
            </template>
            <tr v-if="caixa?.tipo === 'incluir' && inclui" class="border-t bg-muted/40">
              <td :colspan="colunas" class="p-2">
                <AtendimentoFichaBusca v-model:q="caixa.q" titulo="Incluir produto" aviso="Entra com Qtd 1 e valor 0,01; o total da venda não muda." :itens="caixa.busca.itens" :nota="notaDaBusca" :escolhido="caixa.escolhido" :enviando="caixa.enviando" salvar="Incluir" salvando="Incluindo…" @buscar="buscar" @escolher="escolher" @cancelar="fechar" @salvar="gravar" />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="porQueNaoAltera" class="text-xs text-muted-foreground" data-ficha-sem-alterar>{{ porQueNaoAltera }}</p>
      <p v-if="avisoDaNota" class="text-xs text-muted-foreground" data-ficha-aviso-nota>{{ avisoDaNota }}</p>
    </AtendimentoFichaGrupo>

    <AtendimentoFichaGrupo titulo="Totais" :campos="totais" />

    <AtendimentoFichaGrupo v-if="ficha.numero && !soLeitura" titulo="Alterações">
      <p v-if="!ficha.alteracoes.length" class="text-xs text-muted-foreground">Nenhuma alteração neste pedido.</p>
      <div v-else class="overflow-hidden rounded border">
        <table class="w-full table-fixed text-xs leading-4" data-ficha-alteracoes>
          <colgroup><col class="w-[84px]" /><col class="w-[88px]" /><col /></colgroup>
          <thead class="bg-muted text-left text-[11px]">
            <tr><th class="px-2 py-1.5 font-semibold">Data e hora</th><th class="py-1.5 pr-2 font-semibold">Usuário</th><th class="py-1.5 pr-2 font-semibold">Alteração</th></tr>
          </thead>
          <tbody>
            <tr v-for="a in ficha.alteracoes" :key="a.id" class="border-t align-top">
              <td class="px-2 py-1.5 tabular-nums">{{ a.data || VAZIO }}<br />{{ a.hora }}</td>
              <td class="py-1.5 pr-2 [overflow-wrap:anywhere]">{{ a.usuario || VAZIO }}</td>
              <td class="break-words py-1.5 pr-2">{{ a.texto || VAZIO }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </AtendimentoFichaGrupo>
  </div>
</template>
