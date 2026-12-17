<script setup lang="ts">
import { CheckCircle2, ExternalLink, History, Loader2, Undo2 } from 'lucide-vue-next'
import { cabecalhoFala, falasDaConversa, type MensagemConversa } from '~/lib/chamadosTela'

// M-821 (12/12/2026, dono pelo Harry): clicou na linha da aba Chamados, abre aqui — no lugar do
// Raio-X — a conversa INTEIRA do chamado (GET /api/chamados/{id}/mensagens, só as falas:
// `na_conversa`, a mesma regra da coluna Msgs), a mais nova em cima, cada fala com
// "dd/mm/aaaa hh:mm | Robô / Humano (nome) / Plataforma". Botões: Instrução pro robô (só registra a
// instrução; a marca "Revisar" saiu com a Revisão), Encerrar (quem encerra e o chamado ainda não
// fechou de vez) e Reabrir (só fechado de vez). Sem quem encerra: nada (o "Pedir conclusão" saiu).
// Ajuste da análise de 13/12: o Raio-X era o ÚNICO lugar que preenchia ou corrigia o Protocolo e
// o Canal de um chamado já criado (o robô de leitura só acompanha chamado com protocolo; a
// Logística e o Flex mandam "preencher o nº na aba Chamados") — os dois continuam aqui.
// Quem salva e quem fala com o servidor é o painel: aqui só avisa.
type Anexo = { id: string; filename: string }
type Mensagem = MensagemConversa & { anexos?: Anexo[] }
type Linha = {
  id: string
  pedido_bling: string | null
  pedido_marketplace: string | null
  // M-1029 (Prévia 180): o CÓDIGO da plataforma (o painel manda já normalizado), para o símbolo.
  plataforma?: string | null
  chamado: string | null
  chamado_url: string | null
  canal: string
  resolvido: boolean
  mensagens_total: number
  mensagens_conversa?: number | null
  instrucao_pendente?: string | null
}

const props = defineProps<{
  row: Linha
  canEdit: boolean
  podeEncerrar: boolean
  busy: boolean
  // "ML · Marquezini · Devolução · Humano" — quem monta é o painel (cadastro de Plataforma).
  resumo: string
  canais: { value: string; label: string; hint: string }[]
  mensagens: Mensagem[]
  carregando: boolean
  erro: string | null
  // Devolve o erro, ou null se a instrução foi registrada.
  instruir: (texto: string) => Promise<string | null>
}>()

const emit = defineEmits<{
  (e: 'fechar' | 'historico' | 'encerrar' | 'reabrir'): void
  (e: 'salvar', campos: Record<string, unknown>): void
}>()

const falas = computed(() => falasDaConversa(props.mensagens))

const instrucao = ref('')
const enviando = ref(false)
const erroInstrucao = ref('')
const inputCls = 'h-8 w-full rounded-md border bg-background px-2 text-xs disabled:opacity-70'

watch(() => props.row.id, () => {
  instrucao.value = ''
  erroInstrucao.value = ''
})

async function enviarInstrucao() {
  const texto = instrucao.value.trim()
  if (!texto) {
    erroInstrucao.value = 'Escreva a instrução.'
    return
  }
  enviando.value = true
  erroInstrucao.value = (await props.instruir(texto)) || ''
  enviando.value = false
  if (!erroInstrucao.value) instrucao.value = ''
}

function anexoUrl(id: string) {
  return `/api/chamados/anexos/${id}`
}
</script>

<template>
  <div class="flex min-h-0 min-w-0 flex-col rounded-md border bg-card" data-conversa>
    <div class="relative flex items-center justify-center rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-xs font-semibold text-white">
      <!-- M-1029 (Prévia 180): símbolo da plataforma + nº do pedido na plataforma; sem ele, o nº de hoje. -->
      <span class="inline-flex items-center gap-1" data-titulo-conversa>Conversa ·
        <PlataformaSimbolo v-if="(row.pedido_marketplace || '').trim() && row.plataforma" :plataforma="row.plataforma" :tamanho="14" />
        {{ row.pedido_marketplace || row.pedido_bling || 'chamado' }}</span>
      <button type="button" class="absolute right-3 text-[11px] font-normal text-white/80 hover:text-white" data-acao="fechar-conversa" @click="emit('fechar')">fechar</button>
    </div>
    <div class="space-y-2.5 px-3 py-2.5 text-xs">
      <div class="text-center text-[11px] text-muted-foreground" data-conversa-resumo>{{ resumo }}</div>

      <dl class="grid grid-cols-[72px_minmax(0,1fr)] items-center gap-x-2 gap-y-1">
        <dt class="text-muted-foreground">Protocolo</dt>
        <dd class="flex items-center gap-1">
          <input
            :value="row.chamado || ''"
            :disabled="!canEdit"
            :class="inputCls"
            placeholder="protocolo / nº do caso"
            data-campo="protocolo"
            @change="(e) => emit('salvar', { chamado: (e.target as HTMLInputElement).value.trim() || null })"
          />
          <a v-if="row.chamado_url" :href="row.chamado_url" target="_blank" rel="noopener" class="shrink-0 text-muted-foreground hover:text-foreground" title="abrir na plataforma"><ExternalLink class="size-3.5" /></a>
        </dd>
        <dt class="text-muted-foreground">Canal</dt>
        <dd>
          <select :value="row.canal" :disabled="!canEdit" :class="inputCls" data-campo="canal" @change="(e) => emit('salvar', { canal: (e.target as HTMLSelectElement).value })">
            <option v-for="c in canais" :key="c.value" :value="c.value" :title="c.hint">{{ c.label }}</option>
          </select>
        </dd>
      </dl>

      <div class="flex flex-wrap items-center justify-center gap-1.5">
        <button
          v-if="!row.resolvido && podeEncerrar"
          type="button"
          class="inline-flex items-center gap-1 rounded-md bg-primary px-2.5 py-1 font-semibold text-primary-foreground disabled:opacity-40"
          :disabled="!canEdit || busy"
          data-acao="encerrar"
          @click="emit('encerrar')"
        >
          <CheckCircle2 class="size-3.5" /> Encerrar
        </button>
        <button
          v-if="row.resolvido"
          type="button"
          class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 font-semibold hover:bg-muted disabled:opacity-40"
          :disabled="!canEdit || busy"
          data-acao="reabrir"
          @click="emit('reabrir')"
        >
          <Undo2 class="size-3.5" /> Reabrir
        </button>
        <button type="button" class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 font-semibold hover:bg-muted" data-acao="historico" title="o histórico completo: a conversa, a IA de Chamado, as instruções e a réplica" @click="emit('historico')">
          <History class="size-3.5" /> histórico completo ({{ row.mensagens_total }})
        </button>
      </div>

      <section v-if="!row.resolvido" class="border-t pt-2" data-instrucao>
        <h4 class="mb-1 text-center font-bold text-[#1f3a5f] dark:text-slate-200">Instrução pro robô</h4>
        <div v-if="row.instrucao_pendente" class="mb-1 truncate rounded border px-2 py-1 text-[11px]" :title="row.instrucao_pendente">
          <span class="font-medium">Pendente:</span> {{ row.instrucao_pendente }}
        </div>
        <input v-model="instrucao" :disabled="!canEdit" :class="inputCls" placeholder="escreva o que o robô deve fazer…" data-campo="instrucao" @input="erroInstrucao = ''" @keydown.enter.prevent />
        <div v-if="erroInstrucao" class="mt-1 text-center text-[11px] text-red-600 dark:text-red-400">{{ erroInstrucao }}</div>
        <div class="mt-1.5 flex justify-center">
          <button type="button" class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 font-semibold hover:bg-muted disabled:opacity-40" :disabled="!canEdit || enviando" title="Registra a instrução; o robô lê na próxima passada" data-acao="instruir" @click="enviarInstrucao">
            <Loader2 v-if="enviando" class="size-3.5 animate-spin" /> enviar instrução
          </button>
        </div>
      </section>
    </div>

    <div class="min-h-0 flex-1 border-t" data-falas>
      <div class="px-3 pt-2 text-center text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        Conversa ({{ falas.length }}) · a mais nova em cima
      </div>
      <div class="max-h-[60vh] space-y-2 overflow-y-auto px-3 py-2">
        <div v-if="carregando" class="text-center text-xs text-muted-foreground"><Loader2 class="mr-1 inline size-3.5 animate-spin" />carregando a conversa…</div>
        <div v-else-if="erro" class="text-center text-xs text-red-600 dark:text-red-400">{{ erro }}</div>
        <div v-else-if="!falas.length" class="text-center text-xs text-muted-foreground" data-sem-falas>sem conversa ainda</div>
        <template v-else>
          <div v-for="m in falas" :key="m.id" class="rounded-md border px-2.5 py-1.5" :data-fala="m.id">
            <div class="text-[11px] font-semibold text-muted-foreground" data-fala-cabecalho>{{ cabecalhoFala(m) }}</div>
            <div class="mt-0.5 whitespace-pre-wrap break-words text-xs leading-relaxed">{{ m.texto }}</div>
            <div v-if="m.anexos?.length" class="mt-1 flex flex-wrap gap-1.5">
              <a v-for="a in m.anexos" :key="a.id" :href="anexoUrl(a.id)" target="_blank" rel="noopener" :title="a.filename">
                <img :src="anexoUrl(a.id)" :alt="a.filename" class="h-14 w-14 rounded border object-cover" />
              </a>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
