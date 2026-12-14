<script lang="ts">
// M-858 (Prévia 152, 13/12/2026): Cadastros › Atendimento › Zap, a CONTA de cada número (o nome dele no
// DaVinci), escolhida num menu de BOLINHAS (escolha única, nunca caixinhas). É usado na coluna Conta da
// tabela (pages/cadastro-atendimento-zap.vue) e na edição do número em Apps da Meta
// (components/AtendimentoZapNumeros.vue: o nome não aceita mais digitar).
// O que o servidor manda e as rotas estão TODOS aqui, num lugar só: são da M-855 (atend-servidor,
// contrato_atendimento_1412.md, seção 3).
//   GET /api/atendimento/zap/numeros: `numeros` = os 23 da Meta, como sempre (o Apps da Meta usa), e
//   a lista nova `linhas` = os 36 telefones do Cadastros › Contas › Celular. Servidor de antes (sem
//   `linhas`): as linhas saem dos `numeros` (linhasDaTela).
//   PATCH …/numeros/{linha.id}/nome {nome | null} → a linha. A recusa (409 nome_ja_usado, 422
//   nome_fora_das_opcoes) traz a frase em detail.mensagem.
//   PUT|DELETE …/numeros/{linha.id}/simbolo → a linha. Número de marca: o Trocar grava o LOGO DA MARCA
//   (PUT /api/marcas/{marca.id}/logo); a rota do número recusa (409 numero_de_marca).
export type OpcaoNome = { nome: string; usado_no_final: string | null }
export type MarcaDoNumero = { id: string; nome: string; logo_url: string | null; logo_fundo?: string | null; has_logo?: boolean }
export type LinhaZap = {
  id: string
  telefone: string
  display_phone_number: string
  final: string
  nome: string | null
  opcoes_nome: OpcaoNome[]
  simbolo: string | null
  marca: MarcaDoNumero | null
  tem_meta: boolean
  numero_ref: string | null
}

import { MARCAS_ERROS } from '~/lib/apiError'

const ZAP_NUMEROS = '/api/atendimento/zap/numeros'
const pedaco = (v: string) => encodeURIComponent(v)
export const ROTAS_LINHA = {
  nome: (id: string) => `${ZAP_NUMEROS}/${pedaco(id)}/nome`,
  simbolo: (id: string) => `${ZAP_NUMEROS}/${pedaco(id)}/simbolo`,
  logoDaMarca: (marcaId: string) => `/api/marcas/${pedaco(marcaId)}/logo`,
}
// Os formatos do logo da marca (os do "Escolher logo" da Marcas x sites: pages/marcas.vue, LOGO_TIPOS).
export const LOGO_DA_MARCA = {
  tipos: ['image/png', 'image/jpeg', 'image/gif'],
  extensoes: ['png', 'jpg', 'jpeg', 'gif'],
  maxBytes: 1024 * 1024,
  formatos: 'PNG, JPG ou GIF',
  // A rota do logo de hoje recusa só com o código (logo_too_large, logo_tipo_invalido): a frase da Marcas.
  erros: MARCAS_ERROS,
}
export const DICA_TROCAR_NUMERO = 'Imagem quadrada (o WhatsApp corta).'

const soDigitos = (v: string | null | undefined) => String(v ?? '').replace(/\D/g, '')
// A linha que sai de um número da Meta (o servidor de antes não manda `linhas`).
export function linhaDoNumero(n: { id: string; display_phone_number: string; nome_na_barra: string | null }): LinhaZap {
  const telefone = soDigitos(n.display_phone_number)
  return {
    id: n.id,
    telefone,
    display_phone_number: n.display_phone_number,
    final: telefone.slice(-4),
    nome: n.nome_na_barra || null,
    opcoes_nome: [],
    simbolo: null,
    marca: null,
    tem_meta: true,
    numero_ref: n.id,
  }
}
// As linhas da tabela: as `linhas` do servidor ou, sem elas, os `numeros` de hoje.
export function linhasDaTela(tela: { numeros: Array<{ id: string; display_phone_number: string; nome_na_barra: string | null }>; linhas?: LinhaZap[] | null } | null | undefined): LinhaZap[] {
  if (!tela) return []
  if (Array.isArray(tela.linhas)) return tela.linhas
  return (tela.numeros || []).map(linhaDoNumero)
}
// O nome mostrado: minúsculo; sem nome, '' (a tela põe "—" cinza). Nunca o nome da Meta nem o telefone.
export function nomeDaConta(l: Pick<LinhaZap, 'nome'> | null | undefined): string {
  return String(l?.nome ?? '').trim().toLocaleLowerCase('pt-BR')
}
const AZ = new Intl.Collator('pt-BR', { sensitivity: 'base' })
// As bolinhas: as opções do servidor em A–Z (minúsculas). O nome de agora, se o servidor não o
// trouxer nas opções, entra também (marcado), para poder ser tirado.
export function opcoesDaConta(l: Pick<LinhaZap, 'nome' | 'opcoes_nome'>): OpcaoNome[] {
  const vistas = new Map<string, OpcaoNome>()
  for (const op of l.opcoes_nome || []) {
    const nome = String(op?.nome ?? '').trim()
    if (nome && !vistas.has(nome.toLocaleLowerCase('pt-BR'))) vistas.set(nome.toLocaleLowerCase('pt-BR'), { nome, usado_no_final: op.usado_no_final || null })
  }
  const atual = String(l.nome ?? '').trim()
  if (atual && !vistas.has(atual.toLocaleLowerCase('pt-BR'))) vistas.set(atual.toLocaleLowerCase('pt-BR'), { nome: atual, usado_no_final: null })
  return [...vistas.values()].sort((a, b) => AZ.compare(a.nome, b.nome))
}
// Clicar numa bolinha: a marcada tira o nome (null); outra grava ela.
export function nomeAoClicar(atual: string | null | undefined, op: OpcaoNome): string | null {
  return String(atual ?? '').trim().toLocaleLowerCase('pt-BR') === op.nome.toLocaleLowerCase('pt-BR') ? null : op.nome
}
</script>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Loader2, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

const props = withDefaults(defineProps<{
  linha: LinhaZap
  // Quem mexe no Zap. Sem isso, só o nome (sem menu).
  podeEditar?: boolean
  // Na edição do número (Apps da Meta) o botão do nome parece um campo.
  comoCampo?: boolean
}>(), { podeEditar: false, comoCampo: false })
const emit = defineEmits<{ gravou: [linha: LinhaZap | null] }>()

const { api } = useApi()
const aberto = ref(false)
const salvando = ref(false)
const erro = ref<string | null>(null)
watch(aberto, (v) => { if (v) erro.value = null })

const nome = computed(() => nomeDaConta(props.linha))
const opcoes = computed(() => opcoesDaConta(props.linha))
const marcada = (op: OpcaoNome) => nome.value === op.nome.toLocaleLowerCase('pt-BR')

function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return d
  if (d?.mensagem) return String(d.mensagem)
  if (d?.code === 'forbidden') return 'Só o administrador muda o nome do número.'
  return d?.message || d?.code || e?.message || 'Não consegui gravar o nome.'
}

async function escolher(op: OpcaoNome) {
  if (!props.podeEditar || salvando.value || op.usado_no_final) return
  salvando.value = true
  erro.value = null
  try {
    const resposta = await api<LinhaZap>(ROTAS_LINHA.nome(props.linha.id), { method: 'PATCH', body: { nome: nomeAoClicar(props.linha.nome, op) } })
    aberto.value = false
    emit('gravou', resposta && typeof resposta === 'object' ? resposta : null)
  } catch (e: any) {
    // Recusa: em vermelho, o menu fica aberto e nada muda.
    erro.value = msgErro(e)
  } finally {
    salvando.value = false
  }
}
</script>

<template>
  <span v-if="!podeEditar" :class="nome ? '' : 'text-muted-foreground'" data-conta="texto">{{ nome || '—' }}</span>
  <PopoverRoot v-else v-model:open="aberto">
    <PopoverTrigger as-child>
      <button
        type="button"
        class="max-w-full truncate hover:underline"
        :class="[nome ? '' : 'text-muted-foreground', comoCampo ? 'mt-1 flex h-9 w-full items-center rounded-md border bg-background px-3 text-left text-sm' : '']"
        :aria-label="`Conta do número ${linha.display_phone_number}: ${nome || 'sem nome'}. Escolher`"
        data-acao="conta"
        @click.stop
        @keydown.enter.stop
      >{{ nome || '—' }}</button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="bottom"
        align="center"
        :side-offset="4"
        :collision-padding="8"
        class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-left shadow-lg"
        data-menu-conta
        @click.stop
      >
        <div class="flex items-start justify-between gap-2 pb-1">
          <p class="text-[11px] leading-snug text-muted-foreground" data-titulo-menu>Nomes das contas deste número em Cadastros › Contas › Celular</p>
          <button type="button" class="-mr-1 -mt-1 shrink-0 rounded p-1 hover:bg-muted" title="Fechar" aria-label="Fechar" data-acao="fechar" @click="aberto = false">
            <X class="size-3.5" />
          </button>
        </div>
        <p v-if="erro" class="pb-1 text-xs text-destructive" role="alert" data-aviso="recusa">{{ erro }}</p>
        <p v-if="!opcoes.length" class="py-1 text-xs text-muted-foreground" data-aviso="sem-opcao">Nenhuma conta usa este número</p>
        <div v-else role="radiogroup" :aria-label="`Conta do número ${linha.display_phone_number}`" class="max-h-60 overflow-y-auto border-t pt-1">
          <label
            v-for="op in opcoes"
            :key="op.nome"
            class="flex items-center gap-2 rounded px-1 py-1 text-xs"
            :class="op.usado_no_final ? 'cursor-not-allowed opacity-50' : 'cursor-pointer hover:bg-muted/50'"
            :data-opcao="op.nome"
          >
            <input
              type="radio"
              class="size-3.5 shrink-0 accent-primary"
              :name="`conta-${linha.id}`"
              :value="op.nome"
              :checked="marcada(op)"
              :disabled="!!op.usado_no_final || salvando"
              @click.prevent="escolher(op)"
            />
            <span class="truncate">{{ op.nome.toLocaleLowerCase('pt-BR') }}</span>
            <span v-if="op.usado_no_final" class="shrink-0 text-muted-foreground" data-usado>· já usado no final {{ op.usado_no_final }}</span>
            <Loader2 v-if="salvando && marcada(op)" class="ml-auto size-3 animate-spin" />
          </label>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
