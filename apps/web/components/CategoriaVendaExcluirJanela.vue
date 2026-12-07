<script setup lang="ts">
// M-579 (Harry 06/12/2026): o conteúdo próprio da janela "Excluir selecionadas" de Cadastros ›
// Categoria de venda — o slot `janela` da SelecaoLoteBarra (a peça da M-550). A lista com o
// detalhe de cada uma ("Celular › regular — 25 produtos") é da peça; aqui fica o que é da tela:
//  a) as sem uso, com a confirmação de hoje: os avisos do servidor (nome reservado, produtos da
//     tela Produtos que ficam sem categoria) e, na do meio, as colunas que andam na aba Contas e a
//     margem/frete que somem ("Não dá para desfazer.");
//  b) as em uso: o quadro vermelho de hoje de cada uma, o TOTAL que muda de categoria, com o
//     destino o que acontece com os preços, e "Isso não volta sozinho.";
//  c) o menu "Transferir os produtos para": "Não transferir" (já escolhida) e as outras ativas do
//     centro das em uso, fora as marcadas (a lista de hoje, que vem do servidor). Em uso de 2+
//     centros: só "Não transferir" e "Para transferir, marque em uso de um centro só".
// O destino vai no v-model (o id; '' = "Não transferir"); a página manda no lote (`destino_id`).
// O detalhe de cada uma vem do "só conferir" da rota de lote
// (apps/api/app/services/categorias_venda_lote.py, `conferir`); a que o servidor barrou aparece na
// lista da peça com o motivo e não entra aqui.
import { computed, watch, type PropType } from 'vue'
import type { DetalhesLote } from '~/composables/useSelecaoLote'

type Destino = { id: string; nome: string }
type DetalheVenda = {
  texto?: string
  falhou?: boolean
  centro_custo?: string
  centro_id?: string
  em_uso?: boolean
  produtos?: number
  contas?: number
  produtos_tela_produtos?: number
  mensagem?: string | null
  avisos?: string[]
  sobem?: string[]
  contas_centro?: number
  destinos?: Destino[]
}
type Linha = { id: string; nome: string; centro_custo?: string | null }

const props = defineProps({
  itens: { type: Array as PropType<Linha[]>, required: true },
  detalhes: { type: Object as PropType<DetalhesLote | null>, default: null },
  modelValue: { type: String, default: '' },
})
const emit = defineEmits<{ 'update:modelValue': [valor: string] }>()

const numero = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.')
const qtd = (n: number, um: string, varios: string) => (n === 1 ? `1 ${um}` : `${numero(n)} ${varios}`)
const nomeDe = (t: Linha) => `${t.centro_custo || '—'} › ${t.nome}`
// ["A", "B", "C"] → “A”, “B” e “C”
function entreAspas(nomes: string[]): string {
  const l = nomes.map((n) => `“${n}”`)
  return l.length === 1 ? l[0] : `${l.slice(0, -1).join(', ')} e ${l[l.length - 1]}`
}

// O detalhe que chegou (a consulta que falhou fica de fora: a peça já mostra o motivo).
function detalhe(t: Linha): DetalheVenda | null {
  const d = props.detalhes?.[String(t.id)]
  return d && typeof d === 'object' && d.falhou !== true ? (d as DetalheVenda) : null
}
const conferidas = computed(() =>
  props.itens.map((t) => ({ t, d: detalhe(t) })).filter((x): x is { t: Linha; d: DetalheVenda } => !!x.d),
)
const emUso = computed(() => conferidas.value.filter((x) => x.d.em_uso === true))
const semUso = computed(() => conferidas.value.filter((x) => x.d.em_uso !== true))

// c) o menu: as ativas do centro das em uso (o servidor manda as outras ativas de cada uma, na
// ordem das colunas), fora as marcadas. Em uso de 2+ centros: só "Não transferir".
const centrosEmUso = computed(() => new Set(emUso.value.map((x) => x.d.centro_id ?? x.d.centro_custo)))
const doisCentros = computed(() => centrosEmUso.value.size > 1)
const opcoes = computed<Destino[]>(() => {
  if (!emUso.value.length || doisCentros.value) return []
  const marcadas = new Set(props.itens.map((t) => String(t.id)))
  return (emUso.value[0].d.destinos ?? []).filter((o) => !marcadas.has(String(o.id)))
})
// O destino que sumiu do menu (outra janela, outra seleção) volta para "Não transferir".
watch(
  opcoes,
  (lista) => {
    if (props.modelValue && !lista.some((o) => o.id === props.modelValue)) emit('update:modelValue', '')
  },
  { immediate: true },
)
const destino = computed(() => opcoes.value.find((o) => o.id === props.modelValue) ?? null)
const centroDestino = computed(() => emUso.value[0]?.d.centro_custo ?? '')

// b) o total que muda de categoria (produtos da tela Vendas e contas que apontam direto para ela)
const produtos = computed(() => emUso.value.reduce((s, x) => s + (x.d.produtos ?? 0), 0))
const contas = computed(() => emUso.value.reduce((s, x) => s + (x.d.contas ?? 0), 0))
const telaProdutos = computed(() => emUso.value.reduce((s, x) => s + (x.d.produtos_tela_produtos ?? 0), 0))
const textoTotal = computed(() => {
  const partes: string[] = []
  if (produtos.value) partes.push(qtd(produtos.value, 'produto', 'produtos'))
  if (contas.value) partes.push(qtd(contas.value, 'conta', 'contas'))
  const n = produtos.value + contas.value
  return `Total: ${partes.join(' e ')} ${n === 1 ? 'muda' : 'mudam'} de categoria.`
})
// Com o destino: o que acontece (os textos da lixeira de hoje, M-90, somados).
const textosDestino = computed<string[]>(() => {
  const d = destino.value
  if (!d) return []
  const alvo = `“${d.nome}”`
  const linhas: string[] = []
  const partes: string[] = []
  if (produtos.value) partes.push(produtos.value === 1 ? 'o produto' : `os ${numero(produtos.value)} produtos`)
  if (contas.value) partes.push(contas.value === 1 ? 'a conta' : `as ${numero(contas.value)} contas`)
  if (partes.length) {
    const quem = partes.join(' e ')
    const n = produtos.value + contas.value
    const centro = centroDestino.value ? ` (${centroDestino.value})` : ''
    linhas.push(`${quem.charAt(0).toUpperCase()}${quem.slice(1)} ${n === 1 ? 'passa' : 'passam'} para ${alvo}${centro}.`)
  }
  if (produtos.value) {
    linhas.push(
      produtos.value === 1
        ? `O preço desse produto passa a usar a margem e o frete de ${alvo}.`
        : `Os preços desses produtos passam a usar a margem e o frete de ${alvo}.`,
    )
  }
  if (telaProdutos.value) {
    linhas.push(
      telaProdutos.value === 1
        ? `1 produto da tela Produtos vai junto para ${alvo}.`
        : `${numero(telaProdutos.value)} produtos da tela Produtos vão junto para ${alvo}.`,
    )
  }
  return linhas
})

// a) a confirmação de hoje de cada uma que sai (as sem uso; as em uso só com o destino): os
// avisos do servidor e, na do meio, as colunas que andam e a margem/frete que somem. A em uso
// também tem o aviso de hoje do nome reservado: aparece quando ela sai (com o destino).
const saem = computed(() => (destino.value ? conferidas.value : semUso.value))
const avisos = computed<string[]>(() => saem.value.flatMap((x) => x.d.avisos ?? []))
// Por centro: as que ficam e andam (as que também saem não andam); com uma só saindo do centro, a
// frase de hoje ("anda uma posição"); com várias, cada coluna anda tantas posições quantas saem
// antes dela, então a frase não diz quantas.
const textosColunas = computed<string[]>(() => {
  const porCentro = new Map<string, { t: Linha; d: DetalheVenda }[]>()
  for (const x of saem.value) {
    const c = x.d.centro_id ?? x.d.centro_custo ?? ''
    porCentro.set(c, [...(porCentro.get(c) ?? []), x])
  }
  const linhas: string[] = []
  for (const grupo of porCentro.values()) {
    const saindo = new Set(grupo.map((x) => x.t.nome))
    const andam = [...new Set(grupo.flatMap((x) => x.d.sobem ?? []))].filter((n) => !saindo.has(n))
    const doMeio = grupo.filter((x) => (x.d.sobem ?? []).length)
    if (!doMeio.length) continue
    const quem = grupo.length === 1 ? nomeDe(grupo[0].t) : grupo[0].d.centro_custo || grupo[0].t.centro_custo || '—'
    if (andam.length) {
      const umaPosicao = grupo.length === 1 ? ' uma posição' : ''
      linhas.push(
        andam.length === 1
          ? `${quem}: na aba Contas, a coluna ${entreAspas(andam)} anda${umaPosicao}, levando a margem e o frete de cada conta.`
          : `${quem}: na aba Contas, as colunas ${entreAspas(andam)} andam${umaPosicao}, levando a margem e o frete de cada conta.`,
      )
    }
    for (const { t, d } of doMeio) {
      const n = d.contas_centro ?? 0
      if (!n) continue
      linhas.push(
        n === 1
          ? `A margem e o frete de “${t.nome}” na conta são apagados.`
          : `A margem e o frete de “${t.nome}” nas ${numero(n)} contas são apagados.`,
      )
    }
  }
  if (linhas.length) linhas.push('Não dá para desfazer.')
  return linhas
})
</script>

<template>
  <div class="space-y-2" data-janela-categoria-venda>
    <!-- a) os avisos de hoje das que saem (âmbar, como a confirmação de hoje). -->
    <ul
      v-if="avisos.length"
      class="max-h-32 overflow-y-auto space-y-1 text-xs text-amber-800 dark:text-amber-300"
      data-aviso="avisos"
    >
      <li v-for="a in avisos" :key="a">{{ a }}</li>
    </ul>
    <!-- b) as em uso: o quadro vermelho de hoje, o total e, com o destino, o que acontece. -->
    <div
      v-if="emUso.length"
      class="max-h-48 overflow-y-auto rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive space-y-1"
      data-aviso="em-uso"
    >
      <p v-for="x in emUso" :key="x.t.id" data-texto="mensagem-hoje">{{ x.d.mensagem }}</p>
      <p class="font-semibold" data-texto="total">{{ textoTotal }}</p>
      <p v-for="t in textosDestino" :key="t" data-texto="destino">{{ t }}</p>
      <p class="font-semibold" data-texto="nao-volta">Isso não volta sozinho.</p>
    </div>
    <!-- a) do meio: as colunas que andam na aba Contas (vermelho, como hoje). -->
    <ul
      v-if="textosColunas.length"
      class="max-h-32 overflow-y-auto list-disc space-y-1 pl-4 text-xs text-destructive"
      data-aviso="colunas"
    >
      <li v-for="t in textosColunas" :key="t">{{ t }}</li>
    </ul>
    <!-- c) o destino dos produtos das em uso. -->
    <div v-if="emUso.length" class="space-y-1">
      <label class="block text-xs text-muted-foreground">
        Transferir os produtos para
        <select
          :value="modelValue"
          class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-60"
          :disabled="!opcoes.length"
          data-campo="transferir-para"
          @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">Não transferir</option>
          <option v-for="o in opcoes" :key="o.id" :value="o.id">{{ o.nome }}</option>
        </select>
      </label>
      <p v-if="doisCentros" class="text-[11px] text-muted-foreground" data-aviso="dois-centros">
        Para transferir, marque em uso de um centro só.
      </p>
      <p v-else-if="!destino" class="text-[11px] text-muted-foreground" data-aviso="nao-transferir">
        Sem transferir, as em uso são recusadas e continuam marcadas.
      </p>
    </div>
  </div>
</template>
