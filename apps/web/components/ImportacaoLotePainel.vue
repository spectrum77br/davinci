<script setup lang="ts">
// Painel (coluna lateral) do lote da Importação — M-275 (02/12/2026), pedido do dono: "Quando
// clica em cima do lote, ele abre a coluna lateral. Se clicar novamente […], ele deve sumir";
// saldo 0 sem realizado; prazo sem "dias"; na DUIMP, o número e "um botão ao lado" do PDF ("inserir
// ou apagar"); "o mesmo botão em simulação"; "todas as funções" de hoje (as que estavam no
// cabeçalho dos lotes da grade e saíram de lá na M-279).
//
// Quem abre e fecha é a página (o nome do lote, no cabeçalho da grade; o X daqui pede `fechar`).
// Painel de 318px à direita da grade (em tela estreita, por cima dela), com rolagem. No alto, na cor
// do cabeçalho do tema: "AG299", "Celular · aberto" (ou "fechado") e o X. Linhas só com traço
// horizontal (rótulo 11px/700, valor 12px; vazio "—"), nesta ordem: DUIMP (número e o botão do PDF)
// · Abertura · Fechamento (com "Fechar lote" ou "Reabrir") · Prazo do processo · Valor previsto ·
// Valor realizado · Saldo · Simulação (o botão do PDF) · Transportadora · Taxa · Frete % · Adicional
// (nos 3 departamentos) · Tag · Pagamento (se houver) · Entrada de estoque (se houver, nos 3
// departamentos). Rodapé: "7 produtos · 636 peças" e "Excluir lote".
//
// M-680 (09/12/2026), pedido do dono: "Coloque dentro do lote para qual estoque (tag) será
// direcionado os produtos. Não haverá mais opção de escolha individual para qual lote vai o
// produto." A linha Tag (depois de Adicional): o menu com as tags_envio do GET
// /api/importacao/config (a lista de Cadastros › Tag de envio, que quem abriu o painel passa em
// `tagsEnvio`); "—" enquanto a Tag do lote for null. Grava PATCH /lotes/{id} {tag} pela mesma fila
// dos outros campos; falhou, o menu volta à Tag gravada. Quem não edita, lote fechado ou com item
// já lançado (bling_stock_sent > 0): só o texto. Fechar o lote (o botão ou a data digitada) sem Tag
// (a escolhida e ainda gravando conta) não pergunta: a data volta e o aviso diz "Escolha a Tag do
// lote antes de fechar."; a recusa do servidor mostra o detail.message (senão o código). A entrada
// de estoque vale em todo departamento (Celular, Eletro e Mala).
//
// Grava campo a campo (PATCH /lotes/{id}, a rota de sempre), em fila (uma de cada vez: a resposta
// de um campo não desfaz o outro). Texto e número gravam ao sair do campo ou no Enter (change);
// datas também, mas só data inteira (data pela metade não grava e não fecha o lote). Só leitura:
// previsto, saldo, prazo e, no Celular, o realizado (calculado no servidor). Fechar o painel, trocar
// de lote ou sair da tela grava o que ficou digitado (gravarPendente).
//
// Permissões (as do servidor): grava quem tem importacao.edit; exclui o lote quem tem
// importacao.delete; administrador, tudo. Só ver: texto, sem links; o PDF abre; sem arquivo, "—".
//
// Pelo departamento DO LOTE (lote.categoria), não o aberto na tela: a aba Lote (outro pedido) usa o
// mesmo painel. As respostas vão para quem abriu por funções (`onAtualizado`, `onFechamento`,
// `onExcluido`, `onErro`, `onRecarregar`), não eventos: a gravação que termina depois de o painel
// fechar (fechar grava o pendente) ainda chega à lista. Textos sem "Bling" nem "DI".
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { isoToday } from '~/lib/date'
import {
  lerData, lerFretePct, lerNumero, lerValor, linhaPagamento, loteFechado, nomeDoLote,
  perguntaExcluir, perguntaFechar, perguntaPagamento, perguntaReabrir, realizadoCalculado,
  saldoVermelho, stockPending, stockProcessed, stockRunning, subtituloDoLote, temPdf, textoAdicional,
  textoData, textoFretePct, textoPrazo, textoRealizado, textoRodape, textoSaldo, textoTaxa, textoValor,
  type EntradaEstoque, type LoteImportacao, type TipoPdf,
} from '~/lib/importacaoLote'

type Campo = 'di_numero' | 'abertura' | 'fechamento' | 'realizado' | 'transportadora' | 'taxa' | 'frete_pct' | 'adicional' | 'tag'
// M-680: o lote com a Tag (M-679: `tag` em todo lote das rotas; null = não escolhida). O tipo da
// lib (LoteImportacao, lib/importacaoLote.ts) ainda não tem o campo.
type LoteComTag = LoteImportacao & { tag?: string | null }

const props = defineProps<{
  lote: LoteComTag
  // Rodapé: os produtos com quantidade no lote e a soma das quantidades.
  produtos: number
  pecas: number
  // A entrada de estoque deste lote está sendo vigiada neste navegador (fechou agora).
  vigiando?: boolean
  // A chamada à API de quem abriu (a página conta as gravações no ar); sem ela, a do useApi.
  api?: (path: string, opts?: any) => Promise<any>
  // M-680: as opções do menu da Tag (tags_envio do GET /api/importacao/config); null ou vazio =
  // ainda não lidas (o menu fica só com a Tag do lote).
  tagsEnvio?: string[] | null
  onAtualizado?: (lote: LoteImportacao) => void
  // A data de fechamento mudou (fechou, reabriu ou trocou): o Resumo muda.
  onFechamento?: (lote: LoteImportacao) => void
  onExcluido?: (lote: LoteImportacao) => void
  onErro?: (mensagem: string) => void
  onRecarregar?: () => void
}>()
const emit = defineEmits<{ fechar: [] }>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)
const toasts = useToasts()
const auth = useAuthStore()
const podeEditar = computed(() => Boolean(auth.isAdmin || auth.user?.permissions?.importacao?.edit))
const podeExcluir = computed(() => Boolean(auth.isAdmin || auth.user?.permissions?.importacao?.delete))

const nome = computed(() => nomeDoLote(props.lote))
const subtitulo = computed(() => subtituloDoLote(props.lote))
const fechado = computed(() => loteFechado(props.lote))
const celular = computed(() => realizadoCalculado(props.lote))
const pagamento = computed(() => linhaPagamento(props.lote, podeEditar.value))
const rodape = computed(() => textoRodape(props.produtos, props.pecas))

/**
 * M-680: a linha Entrada de estoque em todo departamento (antes só Celular e Mala), com os mesmos
 * textos: lote fechado com itens e algo processado ou em andamento: "lançando 5 de 22", "2 com
 * erro", "3 pulados" ou "22 produtos lançados"; dica "22 enviados, 0 pulados, 0 erros" (e os
 * pendentes). Feita aqui porque a entradaEstoque de lib/importacaoLote.ts (fora desta mudança)
 * ainda devolve null fora de Celular e Mala; as contas (stockProcessed, stockPending,
 * stockRunning) são as de lá.
 */
function entradaEmTodoDepartamento(l: LoteImportacao, vigiando: boolean): EntradaEstoque | null {
  const total = l.bling_stock_total ?? 0
  const rodando = stockRunning(l, vigiando)
  if (!l.fechamento || total <= 0 || !(stockProcessed(l) > 0 || rodando)) return null
  const enviados = l.bling_stock_sent ?? 0
  const pulados = l.bling_stock_skipped ?? 0
  const erros = l.bling_stock_errors ?? 0
  const pendentes = stockPending(l)
  const dica = `${enviados} enviados, ${pulados} pulados, ${erros} erros` + (pendentes > 0 ? `, ${pendentes} pendentes` : '')
  if (rodando) return { texto: `lançando ${stockProcessed(l)} de ${total}`, dica, tom: 'lancando' }
  if (erros > 0) return { texto: `${erros} com erro`, dica, tom: 'erro' }
  if (pulados > 0) return { texto: `${pulados} ${pulados === 1 ? 'pulado' : 'pulados'}`, dica, tom: 'pulado' }
  return { texto: `${enviados} ${enviados === 1 ? 'produto lançado' : 'produtos lançados'}`, dica, tom: 'ok' }
}
const estoque = computed(() => entradaEmTodoDepartamento(props.lote, !!props.vigiando))

const ROTULO: Record<Campo, string> = {
  di_numero: 'DUIMP',
  abertura: 'Abertura',
  fechamento: 'Fechamento',
  realizado: 'Valor realizado',
  transportadora: 'Transportadora',
  taxa: 'Taxa',
  frete_pct: 'Frete %',
  adicional: 'Adicional',
  tag: 'Tag',
}

// ── O que está nos campos ─────────────────────────────────────────────────────
// rascunho = digitado e ainda não gravado (sai ao sair do campo); gravando = enviado, esperando a
// resposta (o campo mostra o que foi enviado, sem piscar o valor velho). Chave "lote|campo": o
// rascunho é do lote em que foi digitado. `incompleta` = o navegador disse que a data está pela
// metade (validity.badInput), para o rascunho gravado ao fechar o painel não ler isso como "apagou".
const rascunho = reactive<Record<string, string>>({})
const gravando = reactive<Record<string, string>>({})
const incompletas = reactive<Record<string, boolean>>({})
const chave = (loteId: string, campo: Campo) => `${loteId}|${campo}`

function guardado(lote: LoteComTag, campo: Campo): string {
  switch (campo) {
    case 'di_numero': return lote.di_numero ?? ''
    case 'abertura': return lote.abertura ?? ''
    case 'fechamento': return lote.fechamento ?? ''
    case 'realizado': return textoRealizado(lote.realizado)
    case 'transportadora': return lote.transportadora ?? ''
    case 'taxa': return textoTaxa(lote.taxa)
    case 'frete_pct': return textoFretePct(lote.frete_pct)
    case 'adicional': return textoAdicional(lote.adicional)
    case 'tag': return String(lote.tag ?? '').trim()
  }
}
function mostrar(campo: Campo): string {
  const k = chave(props.lote.id, campo)
  return rascunho[k] ?? gravando[k] ?? guardado(props.lote, campo)
}
function rascunhar(campo: Campo, ev: Event) {
  const el = ev.target as HTMLInputElement
  const k = chave(props.lote.id, campo)
  rascunho[k] = el.value
  incompletas[k] = Boolean(el.validity?.badInput)
}
function esquecer(k: string) {
  delete rascunho[k]
  delete incompletas[k]
}
// Enter sai do campo (e o sair grava).
function sair(ev: Event) {
  (ev.target as HTMLElement).blur()
}

// ── Gravar ────────────────────────────────────────────────────────────────────
let fila: Promise<unknown> = Promise.resolve()
function enfileirar<T>(fn: () => Promise<T>): Promise<T> {
  const vez = fila.then(fn, fn)
  fila = vez.catch(() => undefined)
  return vez
}
/**
 * PATCH /lotes/{id} na fila. `comMensagem` (M-680, fechar o lote): a recusa mostra o
 * detail.message do servidor (ex.: tag_vazia, "Escolha a Tag do lote antes de fechar."), se
 * houver; senão, como antes, "Falha ao fechar lote: " e o código.
 */
async function patch(
  lote: LoteImportacao,
  corpo: Record<string, unknown>,
  k: string,
  texto: string,
  falha = 'Falha ao salvar lote',
  comMensagem = false,
): Promise<LoteImportacao | null> {
  gravando[k] = texto
  try {
    return await enfileirar(async () => {
      const novo = await chamar(`/api/importacao/lotes/${lote.id}`, { method: 'PATCH', body: corpo })
      props.onAtualizado?.(novo)
      return novo as LoteImportacao
    })
  } catch (e: any) {
    const detalhe = e?.data?.detail
    const mensagem = comMensagem && typeof detalhe?.message === 'string' ? detalhe.message.trim() : ''
    props.onErro?.(mensagem || `${falha}: ${detalhe?.code || 'erro'}`)
    return null
  } finally {
    if (gravando[k] === texto) delete gravando[k]
  }
}

const numeroOuNull = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const mesmoNumero = (a: number | null, b: number | null) =>
  a == null || b == null ? a === b : Math.abs(a - b) < 1e-9

/**
 * Grava um campo. `alvo` = o campo na tela (para voltar o texto quando nada é gravado); null quando
 * é o rascunho gravado ao fechar o painel ou trocar de lote. `incompleta` = data pela metade.
 */
async function salvarCampo(lote: LoteImportacao, campo: Campo, texto: string, alvo: HTMLInputElement | null, incompleta = false) {
  const k = chave(lote.id, campo)
  esquecer(k)
  const voltar = () => {
    if (alvo) alvo.value = guardado(lote.id === props.lote.id ? props.lote : lote, campo)
  }
  switch (campo) {
    case 'di_numero':
    case 'transportadora': {
      const novo = texto.trim() || null
      if (novo === ((lote[campo] ?? '').trim() || null)) return voltar()
      await patch(lote, { [campo]: novo }, k, texto)
      return
    }
    case 'realizado':
    case 'taxa':
    case 'frete_pct':
    case 'adicional': {
      const lido = campo === 'frete_pct' ? lerFretePct(texto) : campo === 'realizado' ? lerValor(texto) : lerNumero(texto)
      if (lido != null && Number.isNaN(lido)) {
        voltar()
        props.onErro?.(`${ROTULO[campo]}: "${texto.trim()}" não é um número.`)
        return
      }
      // Realizado apagado = 0 (como antes); os outros apagados = vazio.
      const valor = campo === 'realizado' ? (lido ?? 0) : lido
      if (mesmoNumero(valor, numeroOuNull(lote[campo]))) return voltar()
      await patch(lote, { [campo]: valor }, k, texto)
      return
    }
    case 'abertura': {
      const d = lerData(texto, incompleta)
      if (d.tipo !== 'data') {
        voltar()
        props.onErro?.(d.tipo === 'incompleta'
          ? 'Abertura: data incompleta (dia, mês e ano). Nada foi gravado.'
          : 'Abertura: a data não pode ficar vazia.')
        return
      }
      if (d.iso === lote.abertura) return voltar()
      await patch(lote, { abertura: d.iso }, k, d.iso)
      return
    }
    case 'fechamento': {
      const d = lerData(texto, incompleta)
      if (d.tipo === 'incompleta') {
        voltar()
        props.onErro?.('Fechamento: data incompleta (dia, mês e ano). Nada foi gravado.')
        return
      }
      await mudarFechamento(lote, d.tipo === 'data' ? d.iso : null, alvo)
    }
  }
}

// O campo é do lote à vista (data-lote): o "sair do campo" que o navegador dispara quando o campo
// some (trocou de lote, fechou o painel) não grava no lote errado nem de novo — o que ficou
// digitado já foi gravado por gravarPendente.
function doLoteAberto(el: HTMLElement): boolean {
  return montado && el.dataset.lote === props.lote.id
}
function gravarCampo(campo: Campo, ev: Event) {
  const el = ev.target as HTMLInputElement
  if (doLoteAberto(el)) void salvarCampo(props.lote, campo, el.value, el)
}
function gravarData(campo: 'abertura' | 'fechamento', ev: Event) {
  const el = ev.target as HTMLInputElement
  if (doLoteAberto(el)) void salvarCampo(props.lote, campo, el.value, el, Boolean(el.validity?.badInput))
}

// ── Tag do lote (M-680) ───────────────────────────────────────────────────────
// Para qual estoque (tag de envio) vão os produtos do lote ao fechar. O menu só com o lote aberto,
// nada lançado e quem edita; senão, o texto.
const SEM_TAG = 'Escolha a Tag do lote antes de fechar.'
const tagEditavel = computed(() => podeEditar.value && !fechado.value && !((props.lote.bling_stock_sent ?? 0) > 0))
// O que o menu mostra: a Tag gravando (sem piscar a de antes) ou a gravada; "" = "—".
const tagNaTela = computed(() => mostrar('tag'))
// As opções: as tags_envio, na ordem do cadastro; a Tag do lote fora da lista (a lista ainda não
// lida, ou a tag saiu do cadastro) entra no fim, para o menu não mostrar outra.
const opcoesTag = computed(() => {
  const lista: string[] = []
  for (const t of props.tagsEnvio ?? []) {
    const s = String(t ?? '').trim()
    if (s && !lista.includes(s)) lista.push(s)
  }
  const atual = tagNaTela.value
  return atual && !lista.includes(atual) ? [...lista, atual] : lista
})
/** Tag escolhida: a gravada ou a que ainda está gravando (a fila leva o fechamento depois dela). */
function temTag(lote: LoteComTag): boolean {
  return !!(gravando[chave(lote.id, 'tag')] || guardado(lote, 'tag'))
}
async function escolherTag(ev: Event) {
  const el = ev.target as HTMLSelectElement
  if (!doLoteAberto(el)) return
  const lote = props.lote
  const nova = el.value
  // Falhou (ou nada mudou): o menu volta à Tag gravada.
  const voltar = () => {
    el.value = guardado(lote.id === props.lote.id ? props.lote : lote, 'tag')
  }
  if (!nova || nova === guardado(lote, 'tag')) return voltar()
  const novo = await patch(lote, { tag: nova }, chave(lote.id, 'tag'), nova)
  if (!novo) voltar()
}

/**
 * Fechar, reabrir ou trocar a data de fechamento. Fechar (o botão ou a data digitada em lote
 * aberto) pergunta como antes; reabrir (o botão ou a data apagada) pergunta "Reabrir o lote EL02?
 * Ao fechar de novo, entra outra linha no Resumo."; cancelou, a data volta. Trocar a data de um
 * lote já fechado grava sem perguntar (como antes). M-680: fechar sem Tag não pergunta nem grava
 * (a data volta e o aviso diz por quê). A espera das setinhas de destino (antesDeFechar) saiu com
 * elas: o destino agora é a Tag do lote.
 */
async function mudarFechamento(lote: LoteComTag, iso: string | null, alvo: HTMLInputElement | null) {
  const atual = lote.fechamento || null
  const k = chave(lote.id, 'fechamento')
  esquecer(k)
  const voltar = () => {
    if (alvo) alvo.value = atual ?? ''
  }
  if (iso === atual) return voltar()
  const fechando = !!iso && !atual
  if (fechando) {
    if (!temTag(lote)) {
      voltar()
      props.onErro?.(SEM_TAG)
      return
    }
    if (!confirm(perguntaFechar(lote, iso!, isoToday()))) return voltar()
  } else if (!iso && atual) {
    if (!confirm(perguntaReabrir(lote))) return voltar()
  }
  const novo = fechando
    ? await patch(lote, { fechamento: iso }, k, iso!, 'Falha ao fechar lote', true)
    : await patch(lote, { fechamento: iso }, k, iso ?? '')
  if (novo) props.onFechamento?.(novo)
  else voltar()
}
function fecharLote() {
  if (podeEditar.value && !fechado.value) void mudarFechamento(props.lote, isoToday(), null)
}
function reabrir() {
  if (podeEditar.value && fechado.value) void mudarFechamento(props.lote, null, null)
}

/** Grava o que ficou digitado no lote (ao fechar o painel, trocar de lote ou sair da tela). */
function gravarPendente(lote: LoteImportacao | null | undefined) {
  if (!lote) return
  const prefixo = `${lote.id}|`
  for (const k of Object.keys(rascunho)) {
    if (!k.startsWith(prefixo)) continue
    void salvarCampo(lote, k.slice(prefixo.length) as Campo, rascunho[k], null, !!incompletas[k])
  }
}

async function excluir() {
  const lote = props.lote
  if (!podeExcluir.value || !confirm(perguntaExcluir(lote))) return
  for (const k of Object.keys(rascunho)) if (k.startsWith(`${lote.id}|`)) esquecer(k)
  try {
    await enfileirar(() => chamar(`/api/importacao/lotes/${lote.id}`, { method: 'DELETE' }))
    props.onExcluido?.(lote)
  } catch (e: any) {
    props.onErro?.(`Falha ao excluir lote: ${e?.data?.detail?.code || 'erro'}`)
  }
}

function fecharPainel() {
  gravarPendente(props.lote)
  emit('fechar')
}

// ── Janelas: PDF (DUIMP e Simulação) e pagamento ─────────────────────────────
const janelaPdf = ref<TipoPdf | null>(null)
// 02/12/2026: o lote da janela do pagamento, guardado à parte (null = fechada). A resposta do envio
// da DUIMP pode chegar com outro lote no painel (a janela do PDF fecha e a pessoa troca de lote
// enquanto o arquivo sobe): a pergunta é sobre o lote do envio, e a janela abre com ele. Antes abria
// com o lote à vista e o "Lançar pagamento" gravava as parcelas no lote errado. Sendo o lote do
// painel, vale o do painel (o que muda nele chega à janela).
const pagamentoDe = ref<LoteImportacao | null>(null)
const lotePagamento = computed<LoteImportacao | null>(() => {
  const l = pagamentoDe.value
  return l && l.id === props.lote.id ? props.lote : l
})
let montado = true
function abrirPdf(tipo: TipoPdf) {
  if (!temPdf(props.lote, tipo) && !podeEditar.value) return
  janelaPdf.value = tipo
}
function aoPdf(tipo: TipoPdf, novo: LoteImportacao, info: { inserido: boolean }) {
  props.onAtualizado?.(novo)
  if (tipo === 'duimp' && info.inserido) oferecerPagamento(novo)
}
const aoPdfDuimp = (novo: LoteImportacao, info: { inserido: boolean }) => aoPdf('duimp', novo, info)
const aoPdfSimulacao = (novo: LoteImportacao, info: { inserido: boolean }) => aoPdf('simulacao', novo, info)
// A janela do pagamento: o lote lançado vai para a lista; o parcial relê os lotes.
const aoPagamento = (novo: LoteImportacao) => props.onAtualizado?.(novo)
const aoRecarregar = () => props.onRecarregar?.()
// Inserida a DUIMP, a oferta do pagamento (como antes): já lançado, nada; sem o número, o aviso;
// senão, a pergunta e a janela do pagamento — as duas com o lote do envio (`novo`), mesmo que o
// painel já esteja em outro.
function oferecerPagamento(novo: LoteImportacao) {
  if (!montado || !podeEditar.value || novo.di_pagamento?.status === 'ok') return
  if (!String(novo.di_numero ?? '').trim()) {
    toasts.warning('Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote para poder lançar o pagamento.')
    return
  }
  if (confirm(perguntaPagamento(novo))) {
    janelaPdf.value = null
    pagamentoDe.value = novo
  }
}
function abrirPagamento() {
  if (pagamento.value === 'lancar') pagamentoDe.value = props.lote
}

// Trocou de lote: grava o que ficou digitado no de antes e fecha as janelas dele.
watch(() => props.lote, (novo, velho) => {
  if (velho && novo && novo.id !== velho.id) {
    gravarPendente(velho)
    janelaPdf.value = null
    pagamentoDe.value = null
  }
})
onBeforeUnmount(() => {
  montado = false
  gravarPendente(props.lote)
})

defineExpose({ gravarPendente })
</script>

<template>
  <aside class="painel-lote" :data-painel-lote="lote.id" :aria-label="`Painel do lote ${nome}`">
    <div class="painel-topo">
      <div class="min-w-0 flex-1">
        <div class="painel-nome truncate" :title="nome" data-nome-painel>{{ nome }}</div>
        <div class="painel-sub" data-sub-painel>{{ subtitulo }}</div>
      </div>
      <button
        type="button"
        class="painel-x"
        title="Fechar"
        aria-label="Fechar o painel do lote"
        data-acao="fechar-painel"
        @click="fecharPainel"
      >
        <X class="size-4" />
      </button>
    </div>

    <div :key="lote.id" class="painel-corpo">
      <!-- DUIMP: o número (di_numero) e, à direita, o botão do PDF. -->
      <div class="painel-linha" data-linha="duimp">
        <span class="painel-rotulo">DUIMP</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="text"
            class="painel-campo"
            placeholder="nº da DUIMP"
            autocomplete="off"
            :value="mostrar('di_numero')"
            :data-lote="lote.id"
            data-campo="di_numero"
            @input="rascunhar('di_numero', $event)"
            @change="gravarCampo('di_numero', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto" :title="lote.di_numero || undefined">{{ lote.di_numero || '—' }}</span>
          <button
            v-if="temPdf(lote, 'duimp')"
            type="button"
            class="selo-pdf"
            title="Abrir o PDF da DUIMP"
            data-pdf="duimp"
            @click="abrirPdf('duimp')"
          >PDF</button>
          <button
            v-else-if="podeEditar"
            type="button"
            class="selo-pdf-vazio"
            title="Inserir o PDF da DUIMP"
            data-pdf="duimp"
            @click="abrirPdf('duimp')"
          >+ PDF</button>
          <span v-else class="painel-sem-pdf" data-pdf-vazio="duimp">—</span>
        </div>
      </div>

      <div class="painel-linha" data-linha="abertura">
        <span class="painel-rotulo">Abertura</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="date"
            class="painel-campo painel-data"
            placeholder="dd/mm/aaaa"
            :value="mostrar('abertura')"
            :data-lote="lote.id"
            data-campo="abertura"
            @input="rascunhar('abertura', $event)"
            @blur="gravarData('abertura', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ textoData(lote.abertura) }}</span>
        </div>
      </div>

      <div class="painel-linha" data-linha="fechamento">
        <span class="painel-rotulo">Fechamento</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="date"
            class="painel-campo painel-data"
            placeholder="dd/mm/aaaa"
            :value="mostrar('fechamento')"
            :data-lote="lote.id"
            data-campo="fechamento"
            @input="rascunhar('fechamento', $event)"
            @blur="gravarData('fechamento', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ textoData(lote.fechamento) }}</span>
          <button
            v-if="podeEditar && !fechado"
            type="button"
            class="painel-link"
            data-acao="fechar-lote"
            @click="fecharLote"
          >Fechar lote</button>
          <button
            v-else-if="podeEditar && fechado"
            type="button"
            class="painel-link"
            data-acao="reabrir"
            @click="reabrir"
          >Reabrir</button>
        </div>
      </div>

      <div class="painel-linha" data-linha="prazo">
        <span class="painel-rotulo">Prazo do processo</span>
        <div class="painel-valor"><span class="painel-texto">{{ textoPrazo(lote.prazo) }}</span></div>
      </div>
      <div class="painel-linha" data-linha="previsto">
        <span class="painel-rotulo">Valor previsto</span>
        <div class="painel-valor"><span class="painel-texto">{{ textoValor(lote.previsto) }}</span></div>
      </div>
      <!-- Celular: calculado no servidor (só leitura); Eletro e Mala: digitado. -->
      <div class="painel-linha" data-linha="realizado">
        <span class="painel-rotulo">Valor realizado</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar && !celular"
            type="text"
            inputmode="decimal"
            class="painel-campo"
            placeholder="—"
            autocomplete="off"
            :value="mostrar('realizado')"
            :data-lote="lote.id"
            data-campo="realizado"
            @input="rascunhar('realizado', $event)"
            @change="gravarCampo('realizado', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ textoValor(lote.realizado) }}</span>
        </div>
      </div>
      <!-- Saldo: o do servidor; realizado vazio ou 0, R$ 0,00. Vermelho se maior que 0. -->
      <div class="painel-linha" data-linha="saldo">
        <span class="painel-rotulo">Saldo</span>
        <div class="painel-valor">
          <span class="painel-texto" :class="saldoVermelho(lote) ? 'text-red-700' : ''" data-saldo>{{ textoSaldo(lote) }}</span>
        </div>
      </div>

      <div class="painel-linha" data-linha="simulacao">
        <span class="painel-rotulo">Simulação</span>
        <div class="painel-valor">
          <button
            v-if="temPdf(lote, 'simulacao')"
            type="button"
            class="selo-pdf"
            title="Abrir o PDF da Simulação"
            data-pdf="simulacao"
            @click="abrirPdf('simulacao')"
          >PDF</button>
          <button
            v-else-if="podeEditar"
            type="button"
            class="selo-pdf-vazio"
            title="Inserir o PDF da Simulação"
            data-pdf="simulacao"
            @click="abrirPdf('simulacao')"
          >+ PDF</button>
          <span v-else class="painel-texto" data-pdf-vazio="simulacao">—</span>
        </div>
      </div>

      <!-- Transportadora, Taxa, Frete % e Adicional, nos 3 departamentos (em Eletro e Mala só
           informam: não entram em conta nenhuma). Frete % mostra 18 e guarda 0,18. -->
      <div class="painel-linha" data-linha="transportadora">
        <span class="painel-rotulo">Transportadora</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="text"
            class="painel-campo"
            placeholder="—"
            autocomplete="off"
            :value="mostrar('transportadora')"
            :data-lote="lote.id"
            data-campo="transportadora"
            @input="rascunhar('transportadora', $event)"
            @change="gravarCampo('transportadora', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ lote.transportadora || '—' }}</span>
        </div>
      </div>
      <div class="painel-linha" data-linha="taxa">
        <span class="painel-rotulo">Taxa</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="text"
            inputmode="decimal"
            class="painel-campo"
            placeholder="—"
            autocomplete="off"
            :value="mostrar('taxa')"
            :data-lote="lote.id"
            data-campo="taxa"
            @input="rascunhar('taxa', $event)"
            @change="gravarCampo('taxa', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ textoTaxa(lote.taxa) || '—' }}</span>
        </div>
      </div>
      <div class="painel-linha" data-linha="frete_pct">
        <span class="painel-rotulo">Frete %</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="text"
            inputmode="decimal"
            class="painel-campo"
            placeholder="—"
            autocomplete="off"
            :value="mostrar('frete_pct')"
            :data-lote="lote.id"
            data-campo="frete_pct"
            @input="rascunhar('frete_pct', $event)"
            @change="gravarCampo('frete_pct', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ textoFretePct(lote.frete_pct) || '—' }}</span>
        </div>
      </div>
      <div class="painel-linha" data-linha="adicional">
        <span class="painel-rotulo">Adicional</span>
        <div class="painel-valor">
          <input
            v-if="podeEditar"
            type="text"
            inputmode="decimal"
            class="painel-campo"
            placeholder="—"
            autocomplete="off"
            :value="mostrar('adicional')"
            :data-lote="lote.id"
            data-campo="adicional"
            @input="rascunhar('adicional', $event)"
            @change="gravarCampo('adicional', $event)"
            @keydown.enter.prevent="sair"
          />
          <span v-else class="painel-texto">{{ textoAdicional(lote.adicional) || '—' }}</span>
        </div>
      </div>
      <!-- M-680: Tag do lote (para qual estoque vão os produtos). Menu das tags_envio ("—" enquanto
           não escolhida); quem não edita, lote fechado ou com item lançado: o texto. -->
      <div class="painel-linha" data-linha="tag">
        <span class="painel-rotulo">Tag</span>
        <div class="painel-valor">
          <select
            v-if="tagEditavel"
            class="painel-campo painel-menu"
            :value="tagNaTela"
            :data-lote="lote.id"
            data-campo="tag"
            title="Para qual estoque (tag) vão os produtos do lote"
            @change="escolherTag"
          >
            <option v-if="!tagNaTela" value="">—</option>
            <option v-for="t in opcoesTag" :key="t" :value="t">{{ t }}</option>
          </select>
          <span v-else class="painel-texto" data-tag-texto>{{ guardado(lote, 'tag') || '—' }}</span>
        </div>
      </div>

      <!-- Pagamento, como antes: "lançado"; com o PDF e o número, "Lançar pagamento"; só com o
           PDF, "falta o nº da DUIMP"; senão, sem a linha. -->
      <div v-if="pagamento" class="painel-linha" data-linha="pagamento">
        <span class="painel-rotulo">Pagamento</span>
        <div class="painel-valor">
          <span v-if="pagamento === 'lancado'" class="painel-texto text-emerald-700">lançado</span>
          <button
            v-else-if="pagamento === 'lancar'"
            type="button"
            class="painel-link"
            data-acao="lancar-pagamento"
            @click="abrirPagamento"
          >Lançar pagamento</button>
          <span v-else class="painel-texto text-amber-700">falta o nº da DUIMP</span>
        </div>
      </div>

      <!-- Entrada de estoque: lote fechado com itens (M-680: em todo departamento). -->
      <div v-if="estoque" class="painel-linha" data-linha="estoque">
        <span class="painel-rotulo">Entrada de estoque</span>
        <div class="painel-valor">
          <span
            class="painel-texto"
            :class="{
              'text-blue-700 animate-pulse': estoque.tom === 'lancando',
              'text-red-700': estoque.tom === 'erro',
              'text-amber-700': estoque.tom === 'pulado',
              'text-emerald-700': estoque.tom === 'ok',
            }"
            :title="estoque.dica"
          >{{ estoque.texto }}</span>
        </div>
      </div>
    </div>

    <div class="painel-rodape">
      <span class="min-w-0 truncate" data-rodape>{{ rodape }}</span>
      <button
        v-if="podeExcluir"
        type="button"
        class="painel-excluir"
        data-acao="excluir-lote"
        @click="excluir"
      >Excluir lote</button>
    </div>

    <ImportacaoLotePdf
      v-if="janelaPdf === 'duimp'"
      :lote="lote"
      tipo="duimp"
      :pode-editar="podeEditar"
      :api="api"
      @atualizado="aoPdfDuimp"
      @fechar="janelaPdf = null"
    />
    <ImportacaoLotePdf
      v-else-if="janelaPdf === 'simulacao'"
      :lote="lote"
      tipo="simulacao"
      :pode-editar="podeEditar"
      :api="api"
      @atualizado="aoPdfSimulacao"
      @fechar="janelaPdf = null"
    />
    <ImportacaoLotePagamento
      v-if="lotePagamento"
      :lote="lotePagamento"
      :api="api"
      @atualizado="aoPagamento"
      @recarregar="aoRecarregar"
      @fechar="pagamentoDe = null"
    />
  </aside>
</template>

<style scoped>
/* M-275 (02/12/2026): 318px à direita da grade, que encolhe (a página põe os dois lado a lado);
 * em tela estreita, por cima da grade. Rolagem própria, da altura da grade (M-409, 03/12/2026: quem
 * põe os dois lado a lado diz a altura em --altura-grade). Só traço horizontal
 * (o cinza das tabelas, rgb(229,231,235)); cores do tema no alto. */
.painel-lote {
  position: relative;
  width: 318px;
  min-width: 318px;
  flex-shrink: 0;
  max-height: var(--altura-grade, calc(100vh - 220px));
  overflow-y: auto;
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 4px;
  background-color: hsl(var(--background));
  color: hsl(var(--foreground));
}
@media (max-width: 1023px) {
  .painel-lote {
    position: absolute;
    top: 0;
    right: 0;
    z-index: 40;
    max-width: 100%;
    box-shadow: 0 10px 25px -5px rgb(0 0 0 / 0.2);
  }
}
.painel-topo {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  background-color: hsl(var(--tema-cabecalho));
  color: hsl(var(--tema-cabecalho-texto));
  border-bottom: 0.75px solid rgb(229, 231, 235);
}
.painel-nome {
  font-size: 16px;
  font-weight: 600;
  line-height: 22px;
  text-transform: uppercase;
}
.painel-sub {
  font-size: 12px;
  line-height: 16px;
}
.painel-x {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 4px;
  color: inherit;
}
.painel-x:hover {
  background-color: hsl(var(--background) / 0.6);
}
.painel-linha {
  display: grid;
  grid-template-columns: 108px minmax(0, 1fr);
  align-items: center;
  gap: 8px;
  min-height: 34px;
  padding: 4px 12px;
  border-bottom: 0.75px solid rgb(229, 231, 235);
}
.painel-rotulo {
  font-size: 11px;
  font-weight: 700;
  line-height: 14px;
}
.painel-valor {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 12px;
}
.painel-texto {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.painel-campo {
  flex: 1 1 auto;
  min-width: 0;
  width: 100%;
  height: 24px;
  padding: 0 6px;
  font-size: 12px;
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 4px;
  background-color: hsl(var(--background));
  color: inherit;
}
/* Campo vazio: "—" (o placeholder), como o texto vazio de quem só vê. */
.painel-campo::placeholder {
  color: hsl(var(--muted-foreground));
}
.painel-campo:focus {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
.painel-data {
  flex: 0 1 128px;
}
/* M-680: o menu da Tag, no tamanho dos campos. */
.painel-menu {
  cursor: pointer;
}
.painel-link {
  flex-shrink: 0;
  margin-left: auto;
  color: hsl(var(--primary));
  text-decoration: underline;
  white-space: nowrap;
}
/* O botão do PDF: selo azul-claro "PDF" (tem arquivo) ou tracejado "+ PDF" (não tem). */
.selo-pdf,
.selo-pdf-vazio {
  flex-shrink: 0;
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 6px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}
.selo-pdf {
  border: 1px solid rgb(147, 197, 253);
  background-color: rgb(239, 246, 255);
  color: rgb(29, 78, 216);
}
.selo-pdf-vazio {
  border: 1px dashed rgb(156, 163, 175);
  background-color: transparent;
  color: hsl(var(--muted-foreground));
}
.selo-pdf:hover,
.selo-pdf-vazio:hover {
  border-color: hsl(var(--primary));
}
.painel-sem-pdf {
  flex-shrink: 0;
  margin-left: auto;
}
.painel-rodape {
  position: sticky;
  bottom: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  font-size: 12px;
  background-color: hsl(var(--background));
}
.painel-excluir {
  flex-shrink: 0;
  color: rgb(185, 28, 28);
  text-decoration: underline;
  white-space: nowrap;
}
</style>
