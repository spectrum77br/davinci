<script lang="ts">
// A aba Laudo do resumo da Garantia (M-905, Prévia 162, 15/12/2026): a pessoa escreve o diagnóstico,
// pede o laudo ao Agente, confere o texto, salva e só então tira o PDF. Nada aqui manda e-mail.
import { reactive } from 'vue'
import type { Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import type { LaudoDaGarantia, LeituraDaGarantia } from '~/composables/useGarantiaCaso'

export const SEM_LAUDO = 'Escreva o diagnóstico e clique em Pedir laudo ao Agente, ou escreva o laudo aqui.'
export const SALVE_PRIMEIRO = 'Salve o laudo primeiro'
export const COLEGA_SALVOU = 'Um colega acabou de salvar o laudo deste caso. Confira o texto antes de pedir outro.'
export const MUDOU_POR_BAIXO = 'Este laudo mudou depois que você começou a escrever.'
export const O_SEU_CONTINUA = 'O que você escreveu continua aqui. Confira o do colega e salve de novo.'

// O que está sendo feito em cada caso. Fica fora do componente: trocar de caso, de aba ou esconder o
// painel não apaga o digitado nem perde a resposta do Agente, que demora até 2 minutos.
// `visto`: o último laudo que o servidor mandou. `diagnostico`/`texto`: o digitado; null = o do
// `visto`. `sobre`/`sobreDiagnostico`: o do servidor em cima do qual a pessoa começou a digitar o dela.
type EmCurso = {
  visto: LaudoDaGarantia | null
  diagnostico: string | null
  texto: string | null
  sobre: string | null
  sobreDiagnostico: string | null
  fazendo: 'gerando' | 'salvando' | null
  // Ao lado do botão que falhou.
  erro: { em: 'gerando' | 'laudo'; texto: string } | null
}
const porCaso = reactive(new Map<string, EmCurso>())
// Por pessoa também: quem entra depois no mesmo navegador não recebe o rascunho do outro.
const chaveDo = (pessoa: string | number | null | undefined, caso: number) => `${pessoa ?? ''}:${caso}`
// O texto do laudo digitado aqui ainda não é o gravado: o PDF sairia com o antigo (o Imprimir do meio).
export function laudoPorSalvar(pessoa: string | number | null | undefined, caso: number): boolean {
  const c = porCaso.get(chaveDo(pessoa, caso))
  return !!c && c.texto !== null && c.texto !== (c.visto?.laudo_tecnico ?? '')
}
</script>

<script setup lang="ts">
import { copiar } from '~/components/AtendimentoPlataforma.vue'
import { CARREGANDO, NAO_LEU } from '~/lib/fichaPedido'
import { abrirPdfDoCaso, fraseDoErro, rotaDoCaso } from '~/lib/garantiaCaso'

const props = defineProps<{ caso: Formulario; leitura: LeituraDaGarantia; podeMexer: boolean }>()
const { api } = useApi()
const auth = useAuthStore()
const toasts = useToasts()

function doCaso(id: number): EmCurso {
  const chave = chaveDo(auth.user?.id, id)
  if (!porCaso.has(chave)) porCaso.set(chave, { visto: null, diagnostico: null, texto: null, sobre: null, sobreDiagnostico: null, fazendo: null, erro: null })
  return porCaso.get(chave)!
}
const meu = computed(() => doCaso(props.caso.id))
watch(() => (props.leitura.laudo.estado === 'ok' ? props.leitura.laudo.dados : null), (novo) => {
  if (!novo) return
  const c = meu.value
  c.visto = novo
  // O digitado que ficou igual ao do servidor deixa de ser rascunho.
  if (c.diagnostico?.trim() === (novo.laudo_diagnostico ?? '')) c.diagnostico = null
  if (c.texto === (novo.laudo_tecnico ?? '')) c.texto = null
}, { immediate: true })
// O erro já lido não fica esperando quem volta (trocar de caso também sai desta aba).
onBeforeUnmount(() => { if (!ocupado.value) meu.value.erro = null })

const laudo = computed(() => (props.leitura.laudo.estado === 'sem_acesso' ? null : meu.value.visto))
const aviso = computed(() => {
  const { estado, erro } = props.leitura.laudo
  if (estado === 'sem_acesso') return erro || NAO_LEU
  if (estado === 'erro') return NAO_LEU
  return laudo.value ? null : CARREGANDO
})
const edita = computed(() => props.podeMexer && laudo.value?.pode_editar !== false)
const ocupado = computed(() => meu.value.fazendo !== null)

const diagnostico = computed({
  get: () => meu.value.diagnostico ?? laudo.value?.laudo_diagnostico ?? '',
  set: (v: string) => {
    const c = meu.value
    const doServidor = laudo.value?.laudo_diagnostico ?? ''
    if (c.diagnostico === null) c.sobreDiagnostico = doServidor
    c.diagnostico = v === doServidor ? null : v
  },
})
const texto = computed({
  get: () => meu.value.texto ?? laudo.value?.laudo_tecnico ?? '',
  set: (v: string) => {
    const c = meu.value
    const doServidor = laudo.value?.laudo_tecnico ?? ''
    if (c.texto === null) c.sobre = doServidor
    c.texto = v === doServidor ? null : v
  },
})
const temLaudo = computed(() => !!laudo.value?.laudo_tecnico)
const mudouTexto = computed(() => texto.value !== (laudo.value?.laudo_tecnico ?? ''))
// Um colega gerou ou salvou outro laudo enquanto a pessoa digitava o dela: em cada campo, o dele.
const doColega = computed(() => {
  const c = meu.value
  const l = laudo.value
  return [
    { campo: 'diagnostico', rotulo: 'Diagnóstico', valor: l?.laudo_diagnostico ?? '', mudou: c.diagnostico !== null && c.sobreDiagnostico !== (l?.laudo_diagnostico ?? '') },
    { campo: 'texto', rotulo: 'Laudo', valor: l?.laudo_tecnico ?? '', mudou: c.texto !== null && c.sobre !== (l?.laudo_tecnico ?? '') },
  ].filter((x) => x.mudou)
})
const mudouPorBaixo = computed(() => doColega.value.length > 0)
function ficarComODoColega() {
  for (const { campo } of doColega.value) meu.value[campo as 'diagnostico' | 'texto'] = null
}
const mudouDiagnostico = computed(() => diagnostico.value !== (laudo.value?.laudo_diagnostico ?? ''))
// Salvo e igual ao que o servidor tem: só assim o PDF é o que está na tela.
const salvo = computed(() => laudo.value?.laudo_status === 'salvo' && !mudouTexto.value)
const temOQueSalvar = computed(() => !!texto.value.trim() && (!salvo.value || mudouDiagnostico.value))

// Gerar e salvar: uma coisa por vez em cada caso. A resposta vale para o caso que pediu.
async function mandar(fazendo: 'gerando' | 'salvando', padrao: string, pedir: (rota: string) => Promise<LaudoDaGarantia>) {
  const id = props.caso.id
  const c = doCaso(id)
  c.fazendo = fazendo
  c.erro = null
  try {
    c.visto = await pedir(rotaDoCaso(id, 'laudo'))
    c.diagnostico = null
    c.texto = null
  } catch (e: any) {
    let frase = fraseDoErro(e, padrao)
    if (e?.data?.detail?.code === 'laudo_mudou') {
      frase = `${frase} ${O_SEU_CONTINUA}`
      // O do colega aparece ao lado do que a pessoa escreveu; salvar por cima pergunta.
      try { c.visto = await api<LaudoDaGarantia>(rotaDoCaso(id, 'laudo')) } catch { /* o reler de baixo tenta de novo */ }
    }
    c.erro = { em: fazendo === 'gerando' ? 'gerando' : 'laudo', texto: frase }
  } finally {
    c.fazendo = null
    // Acende o Laudo do Imprimir (coluna do meio) e, no erro, mostra o que ficou gravado.
    void props.leitura.reler('laudo')
  }
}
function gerar() {
  if (!edita.value || ocupado.value || !diagnostico.value.trim()) return
  // Sem `substituir`, o servidor devolve o laudo que já existe para o mesmo diagnóstico.
  const substituir = temLaudo.value
  const { laudo_status: situacao, laudo_salvo_em: salvoEm } = laudo.value!
  if (substituir) {
    const porque = salvo.value ? 'O laudo deste caso já está salvo.' : 'O texto do laudo ainda não foi salvo.'
    if (!window.confirm(`${porque} Pedir outro ao Agente troca o texto${situacao === 'salvo' ? ' e o laudo volta a Rascunho' : ''}. Pedir mesmo assim?`)) return
  } else if (texto.value.trim() && !window.confirm('O texto do laudo que você escreveu ainda não foi salvo. Pedir ao Agente troca o texto. Pedir mesmo assim?')) return
  const body = { laudo_diagnostico: diagnostico.value.trim(), substituir }
  void mandar('gerando', 'O Agente não conseguiu fazer o laudo', async (rota) => {
    // A pessoa aceitou trocar o laudo que está na tela, não o que um colega salvou depois.
    if (substituir) {
      const agora = await api<LaudoDaGarantia>(rota)
      if (agora.laudo_status === 'salvo' && agora.laudo_salvo_em !== salvoEm) throw { data: { detail: { code: 'laudo_salvo', message: COLEGA_SALVOU } } }
    }
    return api<LaudoDaGarantia>(`${rota}/gerar`, { method: 'POST', body })
  })
}
function salvar() {
  if (!edita.value || ocupado.value || !temOQueSalvar.value) return
  if (mudouPorBaixo.value && !window.confirm(`${MUDOU_POR_BAIXO} Salvar o seu por cima?`)) return
  // `visto`: o que esta tela leu por último. Se o banco já for outro, o servidor recusa e nada é gravado.
  const visto = { laudo_tecnico: laudo.value?.laudo_tecnico ?? null, laudo_diagnostico: laudo.value?.laudo_diagnostico ?? null }
  const body = { laudo_diagnostico: diagnostico.value.trim(), laudo_tecnico: texto.value, salvar: true, visto }
  void mandar('salvando', 'Não deu para salvar o laudo', (rota) => api<LaudoDaGarantia>(rota, { method: 'PUT', body }))
}

async function copiarLaudo() {
  if (await copiar(texto.value)) toasts.success('Laudo copiado')
  else window.prompt('Laudo', texto.value)
}
const abrindoPdf = ref(false)
async function abrirPdf() {
  if (!salvo.value || abrindoPdf.value) return
  const c = doCaso(props.caso.id)
  abrindoPdf.value = true
  c.erro = null
  const deuErrado = await abrirPdfDoCaso(api, props.caso, 'laudo')
  abrindoPdf.value = false
  if (deuErrado) c.erro = { em: 'laudo', texto: deuErrado }
}
const CAMPO = 'block w-full resize-y rounded-md border bg-background px-2 py-1.5 text-xs leading-4 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary read-only:bg-muted/40 disabled:opacity-70'
const BOTAO = 'rounded-md border bg-background px-2 py-1 text-xs font-medium hover:bg-muted disabled:opacity-50'
const PRINCIPAL = 'rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50'
</script>

<template>
  <div class="px-3 py-3" data-resumo-laudo>
    <p v-if="aviso" class="pb-2 text-xs text-muted-foreground" data-laudo-estado>{{ aviso }}</p>
    <div v-if="laudo" class="divide-y">
      <AtendimentoFichaGrupo titulo="Diagnóstico">
        <textarea v-model="diagnostico" rows="4" maxlength="4000" :class="CAMPO" :readonly="!edita" :disabled="ocupado" aria-label="Diagnóstico" aria-describedby="garantia-laudo-ajuda" data-laudo-diagnostico />
        <p id="garantia-laudo-ajuda" class="text-[11px] text-muted-foreground">O que foi encontrado no aparelho</p>
        <button v-if="edita" type="button" :class="PRINCIPAL" :disabled="ocupado || !diagnostico.trim()" data-acao="gerar-laudo" @click="gerar">{{ meu.fazendo === 'gerando' ? 'gerando…' : 'Pedir laudo ao Agente' }}</button>
        <p v-if="meu.erro?.em === 'gerando'" class="text-xs text-red-600 dark:text-red-400" role="alert" data-laudo-erro>{{ meu.erro.texto }}</p>
      </AtendimentoFichaGrupo>

      <AtendimentoFichaGrupo titulo="Laudo">
        <template v-if="temLaudo" #acao>
          <span class="rounded border px-1.5 py-px text-[11px]" :class="salvo ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300' : 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'" data-laudo-status>{{ salvo ? 'Salvo' : 'Rascunho' }}</span>
        </template>
        <p v-if="!temLaudo" class="text-xs text-muted-foreground" data-sem-laudo>{{ edita ? SEM_LAUDO : 'Este caso ainda não tem laudo.' }}</p>
        <template v-if="temLaudo || edita">
          <div v-if="mudouPorBaixo" class="space-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-1.5 text-xs" data-laudo-do-colega>
            <p class="text-amber-800 dark:text-amber-300" role="status" data-laudo-mudou>
              {{ MUDOU_POR_BAIXO }}
              <button v-if="!ocupado" type="button" class="underline underline-offset-2" title="descarta o que você escreveu" data-acao="ver-laudo-novo" @click="ficarComODoColega">ficar com o novo</button>
            </p>
            <div v-for="d in doColega" :key="d.campo">
              <div class="text-[11px] text-muted-foreground">{{ d.rotulo }} que está gravado agora</div>
              <div class="max-h-32 overflow-y-auto whitespace-pre-wrap break-words rounded border bg-background px-2 py-1 leading-4" tabindex="0" :data-do-colega="d.campo">{{ d.valor || '(vazio)' }}</div>
            </div>
          </div>
          <textarea v-model="texto" :rows="temLaudo ? 18 : 8" maxlength="20000" :class="CAMPO" :readonly="!edita" :disabled="ocupado" aria-label="Texto do laudo" data-laudo-texto />
          <div class="flex flex-wrap gap-2">
            <button v-if="temLaudo" type="button" :class="BOTAO" :disabled="!texto" data-acao="copiar-laudo" @click="copiarLaudo">Copiar</button>
            <button v-if="temLaudo" type="button" :class="BOTAO" :disabled="!salvo || ocupado || abrindoPdf" :title="salvo ? 'Abrir o laudo em PDF' : SALVE_PRIMEIRO" data-acao="pdf-laudo" @click="abrirPdf">PDF</button>
            <button v-if="edita" type="button" :class="PRINCIPAL" :disabled="ocupado || !temOQueSalvar" data-acao="salvar-laudo" @click="salvar">{{ meu.fazendo === 'salvando' ? 'Salvando…' : 'Salvar' }}</button>
          </div>
          <p v-if="meu.erro?.em === 'laudo'" class="text-xs text-red-600 dark:text-red-400" role="alert" data-laudo-erro>{{ meu.erro.texto }}</p>
          <p v-if="laudo.linha_do_agente" class="text-[11px] text-muted-foreground" data-laudo-agente>{{ laudo.linha_do_agente }}</p>
        </template>
      </AtendimentoFichaGrupo>
    </div>
  </div>
</template>
