<script setup lang="ts">
// App Uranyx › Smart Cooking › editor de uma receita nossa (contrato 2, seção
// 8.1, passo 3), numa versão: /app-uranyx/maquina-receita/<id>?idioma=pt-BR.
// Carrega a receita completa (GET maquina/receitas/{id}/completa) e os
// catálogos (modos, utensílios, categorias de ingrediente, categorias da
// receita) e edita uma cópia; 1,5 s depois de parar de mexer, a API do app
// confere (POST validar) e os problemas aparecem embaixo de cada campo e na
// lista. Salvar = PUT completa com a revisão (409: outra pessoa salvou antes;
// a faixa oferece recarregar ou copiar o que se fez). A situação muda na hora
// (PUT situacao; com mudança não salva, salva antes). Também: criar a versão
// em outro idioma (POST versoes), apagar esta versão, a prévia de como a
// máquina recebe e, numa receita do fornecedor aberta aqui, só a leitura com
// "Duplicar como receita nossa". A aba "Smart Cooking" fica marcada.
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ArrowLeft, Copy, Eye, Languages, Loader2, RefreshCw, Save, Trash2 } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  carregarCategoriasMaquina, conflitoMaquina, copiaProfunda, confirmacaoApagarReceitaLocal, entradaDaReceita,
  erroAppUranyx, idCampoMaquina, IDIOMA_MAQUINA_LABEL, IDIOMA_RECEITA_LOCAL_PADRAO, idiomasReceitaLocal, linhasDoErro,
  juntarProblemasMaquina, normalizarResumoMaquina, prefixosCampoMaquina, problemasPorCampo, rotaEditorReceitaMaquina,
  rotuloSituacaoLinhaMaquina, TABS_APP_URANYX_RECEITA_MAQUINA, temErro,
  type CatalogoModosMaquina, type CategoriaIngredienteMaquina, type CategoriaMaquina, type ProblemaReceitaMaquina,
  type ReceitaLocalMaquina, type ResumoMaquina, type SituacaoLinhaMaquina, type UtensilioMaquina,
} from '~/lib/appUranyx'

definePageMeta({ middleware: ['admin', 'app-uranyx'] })

const { chamar, indisponivel } = useAppUranyx()
const toasts = useToasts()
const route = useRoute()
const router = useRouter()

const ESPERA_VALIDAR_MS = 1500
const LISTA = '/app-uranyx/smart-cooking'

const id = computed(() => Number(route.params.id))
const idioma = computed(() => String(route.query.idioma || IDIOMA_RECEITA_LOCAL_PADRAO))

// ─── estado ─────────────────────────────────────────────────────────────────
// `receita` = como está no servidor; `form` = a cópia que se edita; `base` = o
// texto do corpo do servidor (sem a revisão), para saber se mudou.
const receita = ref<ReceitaLocalMaquina | null>(null)
const form = ref<ReceitaLocalMaquina | null>(null)
const base = ref('')
const resumo = ref<ResumoMaquina | null>(null)
const catalogo = ref<CatalogoModosMaquina | null>(null)
const utensilios = ref<UtensilioMaquina[]>([])
const categoriasIngrediente = ref<CategoriaIngredienteMaquina[]>([])
const categorias = ref<CategoriaMaquina[]>([])
// O que não carregou dos catálogos (a receita abre mesmo assim).
const avisosCarga = ref<string[]>([])

const carregando = ref(false)
const erroCarga = ref<string | null>(null)
const salvando = ref(false)
const mudandoSituacao = ref(false)
const criandoVersao = ref(false)
const apagando = ref(false)
const validando = ref(false)
const ocupado = computed(() => salvando.value || mudandoSituacao.value || criandoVersao.value || apagando.value)

// Os problemas que a API do app mandou (GET, PUT, validar) e os `campos` do
// último 422 (forma, ou receita_incompleta).
const problemas = ref<ProblemaReceitaMaquina[]>([])
const camposErro = ref<Record<string, string>>({})
const codigoErro = ref('validacao')
const erro = ref<string | null>(null)
const errosLinhas = ref<string[]>([])
// 409 de revisão: outra pessoa salvou depois que a receita abriu aqui.
const conflito = ref(false)

const previaAberta = ref(false)
const duplicarAberto = ref(false)
const paraVersao = ref('')
// Saindo de propósito (apagou): o aviso de mudança não salva não pergunta.
let saindo = false

function texto(r: ReceitaLocalMaquina | null): string {
  return r ? JSON.stringify(entradaDaReceita({ ...r, revisao: undefined })) : ''
}

const textoForm = computed(() => texto(form.value))
const mudou = computed(() => !!form.value && textoForm.value !== base.value)
const editavel = computed(() => !!receita.value?.editavel)

const listaProblemas = computed(() => juntarProblemasMaquina(problemas.value, camposErro.value, codigoErro.value))
const porCampo = computed(() => problemasPorCampo(listaProblemas.value))
const comErro = computed(() => temErro(listaProblemas.value))

const situacao = computed<SituacaoLinhaMaquina>(() => receita.value?.situacao ?? 'rascunho')
const idiomasDaReceita = computed(() => (receita.value?.idiomas ?? []).map((i) => i.idioma))
const idiomasNovos = computed(() => idiomasReceitaLocal(resumo.value).filter((i) => !idiomasDaReceita.value.includes(i)))
const rotasDesligadas = computed(() => !!resumo.value && resumo.value.idiomas_receita_local.length > 0 && !resumo.value.rotas_receitas_locais)

// ─── carga ──────────────────────────────────────────────────────────────────
let seq = 0
async function carregar() {
  const meu = ++seq
  const qual = { id: id.value, idioma: idioma.value }
  carregando.value = true
  erroCarga.value = null
  erro.value = null
  errosLinhas.value = []
  conflito.value = false
  camposErro.value = {}
  avisosCarga.value = []
  cancelarValidacao()
  if (!Number.isInteger(qual.id) || qual.id <= 0) {
    erroCarga.value = 'Número de receita inválido.'
    carregando.value = false
    return
  }
  const avisos: string[] = []
  const opcional = <T,>(p: Promise<T>, padrao: T, aviso: string) => p.catch((e) => {
    avisos.push(`${aviso}: ${erroAppUranyx(e, aviso).texto}`)
    return padrao
  })
  try {
    const [r, modos, us, cis, res] = await Promise.all([
      chamar<ReceitaLocalMaquina>(`maquina/receitas/${qual.id}/completa`, { query: { idioma: qual.idioma } }),
      opcional(chamar<CatalogoModosMaquina>('maquina/modos'), null, 'O catálogo de modos não carregou'),
      opcional(chamar<UtensilioMaquina[]>('maquina/utensilios', { query: { idioma: qual.idioma } }), [] as UtensilioMaquina[], 'Os utensílios não carregaram'),
      opcional(chamar<CategoriaIngredienteMaquina[]>('maquina/ingredientes/categorias', { query: { idioma: qual.idioma } }), [] as CategoriaIngredienteMaquina[], 'As categorias de ingrediente não carregaram'),
      opcional(chamar('maquina/resumo').then(normalizarResumoMaquina), null, 'O resumo não carregou'),
    ])
    const cats = await opcional(carregarCategoriasMaquina(chamar, qual.idioma, res?.idiomas_recuo), [] as CategoriaMaquina[], 'As categorias não carregaram')
    if (meu !== seq) return
    catalogo.value = modos && Array.isArray(modos.modos) ? modos : null
    utensilios.value = Array.isArray(us) ? us : []
    categoriasIngrediente.value = Array.isArray(cis) ? cis : []
    resumo.value = res
    categorias.value = cats
    avisosCarga.value = avisos
    preencher(r)
    saindo = false
  } catch (e: any) {
    if (meu !== seq) return
    const er = erroAppUranyx(e, 'Não deu para abrir a receita')
    erroCarga.value = er.status === 404 ? `A receita nº ${qual.id} não existe em ${qual.idioma}.` : er.texto
    receita.value = null
    form.value = null
  } finally {
    if (meu === seq) carregando.value = false
  }
}

// O texto que acabou de chegar do servidor: a mudança que ele causa no `form`
// não pede conferência (os problemas vieram junto).
let textoPreenchido: string | null = null

function preencher(r: ReceitaLocalMaquina) {
  receita.value = r
  form.value = copiaProfunda(r)
  base.value = texto(r)
  textoPreenchido = base.value
  problemas.value = Array.isArray(r.problemas) ? r.problemas : []
  camposErro.value = {}
}

// Os campos só de leitura que voltam do servidor, sem mexer no que se edita.
function juntarSoLeitura(r: ReceitaLocalMaquina) {
  const f = form.value
  if (!f) return
  f.revisao = r.revisao
  f.situacao = r.situacao
  f.versao = r.versao
  f.idiomas = r.idiomas
  f.editada_em = r.editada_em
  f.sumiu = r.sumiu
}

watch(() => [route.params.id, route.query.idioma], () => {
  void carregar()
})

// ─── validar (1,5 s parado) ─────────────────────────────────────────────────
let timerValidar: ReturnType<typeof setTimeout> | null = null
let seqValidar = 0

function cancelarValidacao() {
  if (timerValidar) clearTimeout(timerValidar)
  timerValidar = null
  seqValidar++
  validando.value = false
}

watch(textoForm, (novo) => {
  if (novo === textoPreenchido) {
    textoPreenchido = null
    return
  }
  textoPreenchido = null
  if (!novo || !editavel.value) return
  if (timerValidar) clearTimeout(timerValidar)
  timerValidar = setTimeout(() => {
    void validar()
  }, ESPERA_VALIDAR_MS)
})

async function validar() {
  timerValidar = null
  const f = form.value
  const r = receita.value
  if (!f || !r || !r.editavel) return
  const meu = ++seqValidar
  const enviado = textoForm.value
  validando.value = true
  try {
    const resp = await chamar<{ problemas: ProblemaReceitaMaquina[] }>(`maquina/receitas/${r.id}/validar`, {
      method: 'POST',
      query: { idioma: r.idioma },
      body: entradaDaReceita({ ...f, revisao: undefined }),
    })
    if (meu !== seqValidar || enviado !== textoForm.value) return
    problemas.value = Array.isArray(resp?.problemas) ? resp.problemas : []
    camposErro.value = {}
  } catch (e: any) {
    if (meu !== seqValidar) return
    const er = erroAppUranyx(e, 'Não deu para conferir a receita')
    if (er.status === 422 && Object.keys(er.campos).length) {
      // Forma: os campos com a frase de cada um (a lista de regras não veio).
      camposErro.value = er.campos
      codigoErro.value = 'validacao'
    }
    // Outro erro (rede, API do app fora): a conferência volta na próxima mudança ou no Salvar.
  } finally {
    if (meu === seqValidar) validando.value = false
  }
}

// ─── salvar ─────────────────────────────────────────────────────────────────
function mostrarErro(e: unknown, padrao: string): void {
  const er = erroAppUranyx(e, padrao)
  const tipo = conflitoMaquina(er)
  if (tipo === 'revisao') {
    conflito.value = true
    erro.value = null
    errosLinhas.value = []
    return
  }
  // 409 de sequência esgotada: a mensagem da API do app como veio.
  erro.value = er.texto
  errosLinhas.value = tipo ? [] : linhasDoErro(er)
  if (er.status === 422 && Object.keys(er.campos).length) {
    camposErro.value = er.campos
    codigoErro.value = er.codigo || 'validacao'
  }
}

async function salvar(): Promise<boolean> {
  const f = form.value
  const r = receita.value
  if (!f || !r || !r.editavel || ocupado.value) return false
  salvando.value = true
  erro.value = null
  errosLinhas.value = []
  cancelarValidacao()
  const enviado = textoForm.value
  const meu = seq
  try {
    const resp = await chamar<ReceitaLocalMaquina>(`maquina/receitas/${r.id}/completa`, {
      method: 'PUT',
      query: { idioma: r.idioma },
      body: entradaDaReceita({ ...f, revisao: r.revisao }),
    })
    if (meu !== seq) return true
    // Quem não mexeu durante o PUT recebe a receita como o servidor gravou
    // (ingrediente novo com número, passos renumerados); quem mexeu fica com o
    // que digitou e só ganha a revisão nova.
    if (textoForm.value === enviado) preencher(resp)
    else {
      receita.value = resp
      juntarSoLeitura(resp)
      base.value = texto(resp)
      problemas.value = Array.isArray(resp.problemas) ? resp.problemas : []
      camposErro.value = {}
    }
    toasts.success('Receita salva', `${resp.nome} (${resp.idioma}) · ${rotuloSituacaoLinhaMaquina(resp.situacao, true)}`)
    return true
  } catch (e: any) {
    if (meu === seq) mostrarErro(e, 'Não deu para salvar a receita')
    else toasts.error('Não deu para salvar a receita', erroAppUranyx(e, 'Não deu para salvar a receita').texto)
    return false
  } finally {
    salvando.value = false
  }
}

// ─── situação ───────────────────────────────────────────────────────────────
async function mudarSituacao(s: SituacaoLinhaMaquina) {
  const r0 = receita.value
  if (!r0 || ocupado.value || s === situacao.value) return
  if (mudou.value && r0.editavel && !(await salvar())) return
  const r = receita.value
  if (!r) return
  mudandoSituacao.value = true
  erro.value = null
  errosLinhas.value = []
  const meu = seq
  try {
    const resp = await chamar<ReceitaLocalMaquina>(`maquina/receitas/${r.id}/situacao`, {
      method: 'PUT',
      query: { idioma: r.idioma },
      body: { situacao: s, revisao: r.revisao },
    })
    if (meu !== seq) return
    receita.value = resp
    juntarSoLeitura(resp)
    problemas.value = Array.isArray(resp.problemas) ? resp.problemas : problemas.value
    camposErro.value = {}
    const avisos = problemas.value.filter((p) => p.campo === 'situacao').map((p) => p.mensagem)
    toasts.success(`${rotuloSituacaoLinhaMaquina(s, true)}: ${resp.nome} (${resp.idioma})`, avisos.length ? avisos : undefined)
  } catch (e: any) {
    if (meu === seq) mostrarErro(e, 'Não deu para mudar a situação')
  } finally {
    mudandoSituacao.value = false
  }
}

// ─── versões (idiomas) ──────────────────────────────────────────────────────
function abrirIdioma(i: string) {
  if (i === idioma.value || ocupado.value) return
  void router.push(rotaEditorReceitaMaquina(id.value, i))
}

async function criarVersao() {
  const para = paraVersao.value
  const r0 = receita.value
  if (!para || !r0 || ocupado.value) return
  if (mudou.value && !(await salvar())) return
  const r = receita.value
  if (!r) return
  criandoVersao.value = true
  try {
    const nova = await chamar<ReceitaLocalMaquina>(`maquina/receitas/${r.id}/versoes`, {
      method: 'POST',
      query: { de: r.idioma, para },
    })
    toasts.success(`Versão ${para} criada`, 'Em rascunho, com os textos da origem: traduza e salve.')
    paraVersao.value = ''
    void router.push(rotaEditorReceitaMaquina(r.id, nova?.idioma || para))
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para criar a versão')
    if (er.status === 409) {
      toasts.info(`A versão ${para} já existe`, 'Abrindo ela.')
      paraVersao.value = ''
      void router.push(rotaEditorReceitaMaquina(r.id, para))
    } else {
      toasts.error('Não deu para criar a versão', [er.texto, ...linhasDoErro(er)])
    }
  } finally {
    criandoVersao.value = false
  }
}

// ─── apagar (esta versão) ───────────────────────────────────────────────────
async function apagar() {
  const r = receita.value
  if (!r || !r.editavel || ocupado.value) return
  if (!window.confirm(confirmacaoApagarReceitaLocal(r))) return
  apagando.value = true
  try {
    await chamar(`maquina/receitas/${r.id}`, { method: 'DELETE', query: { idioma: r.idioma } })
    toasts.success('Versão apagada', `${r.nome} (${r.idioma})`)
    saindo = true
    const outra = (r.idiomas ?? []).find((i) => i.idioma !== r.idioma)
    if (outra) void router.replace(rotaEditorReceitaMaquina(r.id, outra.idioma))
    else void router.push(LISTA)
  } catch (e: any) {
    toasts.error('Não deu para apagar', erroAppUranyx(e, 'Não deu para apagar').texto)
  } finally {
    apagando.value = false
  }
}

// ─── conflito (409 de revisão) ──────────────────────────────────────────────
async function recarregar() {
  if (mudou.value && !window.confirm('Recarregar perde o que você mudou. Continuar?')) return
  await carregar()
}

async function copiarJson() {
  const f = form.value
  if (!f) return
  const json = JSON.stringify(entradaDaReceita({ ...f, revisao: undefined }), null, 2)
  try {
    await navigator.clipboard.writeText(json)
    toasts.success('Copiado', 'O JSON do que você fez está na área de transferência.')
  } catch {
    toasts.error('O navegador não deixou copiar', 'Use "Recarregar" só depois de guardar o que fez.')
  }
}

function trocarFotoPrincipal(c: string | null) {
  if (form.value) form.value.foto = c
}

// ─── ir até o campo do problema ─────────────────────────────────────────────
function irPara(campo: string) {
  for (const p of prefixosCampoMaquina(campo)) {
    const el = document.getElementById(idCampoMaquina(p))
    if (!el) continue
    el.scrollIntoView({ block: 'center', behavior: 'smooth' })
    const alvo = el.matches('input, select, textarea') ? el : el.querySelector('input, select, textarea')
    if (alvo instanceof HTMLElement) alvo.focus({ preventScroll: true })
    return
  }
}

// ─── sair com mudança não salva ─────────────────────────────────────────────
const PERGUNTA_SAIR = 'Há mudanças não salvas nesta receita. Sair assim mesmo?'
function podeSair(): boolean {
  return saindo || !mudou.value || window.confirm(PERGUNTA_SAIR)
}
onBeforeRouteLeave(() => {
  if (!podeSair()) return false
})
onBeforeRouteUpdate((to, from) => {
  if (to.params.id === from.params.id && to.query.idioma === from.query.idioma) return
  if (!podeSair()) return false
})
function avisoAoFechar(e: BeforeUnloadEvent) {
  if (!mudou.value || saindo) return
  e.preventDefault()
  e.returnValue = ''
}

onBeforeUnmount(() => {
  cancelarValidacao()
  seq++
  if (typeof window !== 'undefined') window.removeEventListener('beforeunload', avisoAoFechar)
})

// No fim: o onMounted dos testes roda na hora.
onMounted(() => {
  if (typeof window !== 'undefined') window.addEventListener('beforeunload', avisoAoFechar)
  void carregar()
})
</script>

<template>
  <div class="space-y-4">
    <!-- M-241 (02/12/2026): `legado` = as abas no desenho de antes (o padrão do tema não é desta tela). -->
    <RouteTabs :tabs="TABS_APP_URANYX_RECEITA_MAQUINA" legado />

    <NuxtLink :to="LISTA" class="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft class="size-4" /> Smart Cooking
    </NuxtLink>

    <AppUranyxIndisponivel v-if="indisponivel" :mensagem="indisponivel" :carregando="carregando" @tentar="carregar()" />

    <template v-else>
      <p v-if="carregando && !receita" class="flex items-center gap-2 py-10 text-sm text-muted-foreground">
        <Loader2 class="size-4 animate-spin" /> Carregando a receita…
      </p>
      <div v-else-if="erroCarga" class="space-y-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
        <p>{{ erroCarga }}</p>
        <div class="flex gap-2">
          <Button size="sm" variant="outline" @click="carregar">Tentar de novo</Button>
          <NuxtLink :to="LISTA" class="self-center text-sm underline">voltar à lista</NuxtLink>
        </div>
      </div>

      <template v-else-if="receita && form">
        <PageHeader :title="form.nome || 'Receita sem nome'" :description="`nº ${receita.id} · ${receita.idioma} · ${IDIOMA_MAQUINA_LABEL[receita.idioma] ?? receita.idioma}${receita.copiada_de ? ` · duplicada da nº ${receita.copiada_de.id} (${receita.copiada_de.idioma})` : ''}`">
          <template #actions>
            <Button size="sm" variant="ghost" :disabled="carregando || ocupado" @click="recarregar">
              <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> recarregar
            </Button>
            <Button size="sm" variant="outline" @click="previaAberta = true">
              <Eye class="mr-1 size-4" /> Prévia
            </Button>
            <template v-if="editavel">
              <Button size="sm" variant="ghost" class="text-red-600 hover:text-red-700" :disabled="ocupado" @click="apagar">
                <Trash2 class="mr-1 size-4" /> Apagar {{ receita.idioma }}
              </Button>
              <Button size="sm" :disabled="ocupado || !mudou" @click="salvar">
                <Loader2 v-if="salvando" class="mr-1 size-4 animate-spin" />
                <Save v-else class="mr-1 size-4" /> {{ salvando ? 'Salvando…' : 'Salvar' }}
              </Button>
            </template>
            <Button v-else size="sm" @click="duplicarAberto = true">
              <Copy class="mr-1 size-4" /> Duplicar como receita nossa
            </Button>
          </template>
        </PageHeader>

        <p
          v-if="rotasDesligadas"
          class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
        >
          As máquinas ainda recebem as receitas do fornecedor: nada do que se cria aqui chega a elas até ligar as rotas (passo 2).
        </p>

        <div
          v-if="conflito"
          class="flex flex-wrap items-center gap-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200"
          role="alert"
        >
          <span class="flex-1">Outra pessoa salvou esta receita depois que ela abriu aqui. Recarregar (perde o que você mudou) ou copiar o que você fez.</span>
          <Button size="sm" variant="outline" @click="recarregar">Recarregar</Button>
          <Button size="sm" variant="outline" @click="copiarJson"><Copy class="mr-1 size-4" /> Copiar o que você fez (JSON)</Button>
        </div>

        <div v-if="erro" class="space-y-0.5 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300" role="alert">
          <p>{{ erro }}</p>
          <p v-for="(l, i) in errosLinhas" :key="i">{{ l }}</p>
        </div>

        <ul v-if="avisosCarga.length" class="space-y-0.5 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
          <li v-for="(a, i) in avisosCarga" :key="i">{{ a }}</li>
        </ul>

        <div
          v-if="!editavel"
          class="rounded-md border border-sky-300 bg-sky-50 px-3 py-2 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200"
        >
          Esta é uma receita do fornecedor{{ receita.origem === 'traducao' ? ' (tradução)' : '' }}: aqui ela só se lê, como a
          máquina a recebe. Os textos e a situação dela mudam na gaveta da aba Smart Cooking; para mexer em tudo, duplique.
        </div>

        <section class="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4">
          <div class="flex flex-wrap items-center gap-1.5">
            <span class="text-sm text-muted-foreground">Versões:</span>
            <button
              v-for="v in receita.idiomas"
              :key="v.idioma"
              type="button"
              class="font-mono"
              :class="v.idioma === receita.idioma ? 'pill-info' : 'pill-muted'"
              :disabled="v.idioma === receita.idioma || ocupado"
              :title="`${IDIOMA_MAQUINA_LABEL[v.idioma] ?? v.idioma} · ${rotuloSituacaoLinhaMaquina(v.situacao, true)}`"
              @click="abrirIdioma(v.idioma)"
            >
              {{ v.idioma }}<template v-if="v.situacao !== 'rascunho'"> · {{ v.situacao === 'teste' ? 'teste' : 'pub.' }}</template>
            </button>
          </div>
          <div v-if="editavel && idiomasNovos.length" class="flex items-center gap-1.5">
            <select v-model="paraVersao" class="h-8 rounded-md border bg-background px-2 text-sm" aria-label="Criar versão em outro idioma" :disabled="ocupado">
              <option value="">Criar versão em…</option>
              <option v-for="i in idiomasNovos" :key="i" :value="i">{{ i }} · {{ IDIOMA_MAQUINA_LABEL[i] ?? i }}</option>
            </select>
            <Button v-if="paraVersao" size="sm" variant="outline" :disabled="ocupado" @click="criarVersao">
              <Loader2 v-if="criandoVersao" class="mr-1 size-4 animate-spin" />
              <Languages v-else class="mr-1 size-4" /> Criar
            </Button>
          </div>
          <div v-if="editavel" class="ml-auto flex flex-wrap items-center gap-2">
            <span class="text-sm text-muted-foreground">Situação:</span>
            <AppUranyxMaquinaSituacao
              :valor="situacao"
              :editavel="true"
              :ocupado="mudandoSituacao"
              :desabilitado="ocupado && !mudandoSituacao"
              @escolher="mudarSituacao"
            />
          </div>
          <p v-if="editavel" class="w-full text-xs text-muted-foreground">
            <template v-if="mudou">Mudanças não salvas: Salvar (ou mudar a situação, que salva antes).</template>
            <template v-else>Tudo salvo.</template>
            <template v-if="validando"> Conferindo…</template>
            <template v-else-if="comErro"> Com erros: a receita fica em rascunho até corrigir.</template>
          </p>
        </section>

        <AppUranyxMaquinaProblemas :lista="listaProblemas" @ir="irPara" />

        <fieldset :disabled="!editavel" class="min-w-0 space-y-4">
          <AppUranyxMaquinaEditorGeral :receita="form" :categorias="categorias" :utensilios="utensilios" :por-campo="porCampo" />

          <section :id="idCampoMaquina('foto')" class="space-y-2 rounded-xl border bg-card p-4" aria-label="Foto principal">
            <h2 class="text-sm font-semibold">Foto principal</h2>
            <AppUranyxMaquinaFotoMaquina
              :caminho="form.foto"
              rotulo="Foto principal"
              molduras
              :desabilitado="!editavel"
              @update:caminho="trocarFotoPrincipal"
            />
            <AppUranyxMaquinaProblemas compacto :lista="porCampo.foto ?? []" />
          </section>

          <AppUranyxMaquinaEditorPorcao :receita="form" :por-campo="porCampo" />
          <AppUranyxMaquinaEditorIngredientes :receita="form" :idioma="receita.idioma" :categorias="categoriasIngrediente" :por-campo="porCampo" />
          <AppUranyxMaquinaEditorPassos :receita="form" :catalogo="catalogo" :utensilios="utensilios" :por-campo="porCampo" />
        </fieldset>

        <div v-if="editavel" class="sticky bottom-0 z-10 flex flex-wrap items-center gap-2 border-t bg-background/95 py-3 backdrop-blur">
          <span class="text-sm text-muted-foreground">{{ mudou ? 'Mudanças não salvas.' : 'Tudo salvo.' }}</span>
          <Button class="ml-auto" :disabled="ocupado || !mudou" @click="salvar">
            <Loader2 v-if="salvando" class="mr-1 size-4 animate-spin" />
            <Save v-else class="mr-1 size-4" /> {{ salvando ? 'Salvando…' : 'Salvar' }}
          </Button>
        </div>
      </template>
    </template>

    <AppUranyxMaquinaPrevia
      v-model:open="previaAberta"
      :id="receita?.id ?? null"
      :nome="receita?.nome"
      :idiomas="idiomasDaReceita"
      :categorias="categorias"
    />
    <AppUranyxMaquinaNovaReceita
      v-model:open="duplicarAberto"
      :idiomas="idiomasReceitaLocal(resumo)"
      :recuo="resumo?.idiomas_recuo"
      :origem="receita ? { id: receita.id, idioma: receita.idioma, nome: receita.nome, origem: receita.origem } : null"
      @criada="(r) => router.push(rotaEditorReceitaMaquina(r.id, r.idioma))"
    />
  </div>
</template>
