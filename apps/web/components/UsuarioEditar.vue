<script setup lang="ts">
// Cadastros › Usuários, a janela "Editar" (08/12/2026). Pedido do Marco: a página da pessoa de
// Configurações › Usuários (com a matriz de caixinhas) sai e vira esta janela, "algo como foi feito
// na aba de e-mail" (Atendimento › E-mail › Administração): a lista e, em Editar, tudo da pessoa.
// As permissões agora são dos GRUPOS (Cadastros › Usuários grupos): aqui se marca em quais a pessoa
// está, e ela abre a soma deles. As lojas e as tags de estoque seguem por pessoa (a decisão de
// 08/12/2026: "pode ser por pessoa, já temos a equipe de vendas 1, 2 e 3").
//
//   Grupos    as caixinhas dos grupos; ao mexer, a tela mostra o que a pessoa ganha e perde antes
//             de salvar (PUT /api/users/{id}/grupos?so_conferir=true). Quem ainda não entrou em
//             nenhum continua abrindo o que já abria; administrador abre tudo, sem grupo.
//   Dados     nome, e-mail, status e os logins (Tuta, UpSeller, Bling, AdsPower, Duoke, Threema).
//   Lojas     a Equipe (a lista de Cadastros › Venda › Equipe, M-923), as contas das equipes que a pessoa vê (`sales_teams`) e as
//             contas no atendimento (UsuarioLojasAtendimento, com o salvar dela).
//   Estoque   as tags de estoque e a trava de vídeo.
//   Marketing as equipes de marketing.
//   Senha     definir ou trocar (o botão dela).
// Um Salvar só para Grupos, Dados, Lojas (equipe e contas das equipes), Estoque e Marketing. Os
// avisos de antes continuam: o do Threema (quem recebe envios) e o do Imobilizado (RN08: desativar
// quem responde por bens ativos abre a transferência).
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Loader2, Save, X } from 'lucide-vue-next'
import { RESOURCE_LABELS } from '~/composables/useCan'
import { errosDaApi, formatBRL, type Pessoa } from '~/lib/imobilizado'
import { EQUIPES_RESERVA, compararNomes, equipePeloCodigo, equipesDaApi, nomePeloNumero, type Equipe } from '~/lib/equipes'
import { normalizarThreema, textoAvisoPessoa, threemaIdValido, type EnviosDaPessoa } from '~/lib/enviosThreema'
import {
  PAPEIS, STATUS, TAGS_DE_ESTOQUE, erroDaApi, mesmosGrupos, resumoDasMudancas, semMudanca, telasLigadas,
  type Grupo, type ListaDeGrupos, type Mudancas,
} from '~/lib/acessoGrupos'
import { campoDaSenha, campoDeSenhaNova, faltaNaSenha } from '~/lib/senha'

type UserDetail = {
  id: string
  open_id?: string
  email: string | null
  name: string | null
  role: 'admin' | 'user'
  status: 'pending' | 'active' | 'suspended'
  tuta: string | null
  upseller: string | null
  bling_login: string | null
  adspower: string | null
  duoke: string | null
  threema: string | null
  stock_tags: string[] | null
  // Trava de vídeo (17/09): tags cujas solicitações de vídeo trancam a aba Pedidos deste usuário
  // (subconjunto de stock_tags). null = nunca tranca.
  video_trava_tags: string[] | null
  commercial_team: number | null
  sales_teams: number[] | null
  marketing_teams: string[] | null
  permissions: Record<string, any>
  grupos: { id: number, nome: string }[]
  has_password: boolean
  disabled_at: string | null
}

const props = defineProps<{ userId: string }>()
const emit = defineEmits<{ (e: 'fechar'): void, (e: 'mudou'): void }>()

const auth = useAuthStore()
const { api } = useApi()

const user = ref<UserDetail | null>(null)
const carregando = ref(true)
const erro = ref<string | null>(null)
const salvando = ref(false)
let descartado = false

const isAdminUser = computed(() => user.value?.role === 'admin')
const isSelf = computed(() => user.value?.id === auth.user?.id)

// ── Dados, Estoque e Marketing (o formulário) ─────────────────────────
const form = reactive({
  name: '',
  email: '',
  tuta: '',
  upseller: '',
  bling_login: '',
  adspower: '',
  duoke: '',
  threema: '',
  stock_tags: [] as string[],
  video_trava_tags: [] as string[],
  commercial_team: null as number | null,
  marketing_teams: [] as string[],
  status: 'pending' as 'pending' | 'active' | 'suspended',
})
function resetForm() {
  const u = user.value
  if (!u) return
  form.name = u.name || ''
  form.email = u.email || ''
  form.tuta = u.tuta || ''
  form.upseller = u.upseller || ''
  form.bling_login = u.bling_login || ''
  form.adspower = u.adspower || ''
  form.duoke = u.duoke || ''
  form.threema = u.threema || ''
  form.stock_tags = [...(u.stock_tags || [])]
  form.video_trava_tags = [...(u.video_trava_tags || [])]
  // M-945: administrador não entra em equipe (o servidor recusa, admin_sem_equipe): fica "Sem equipe".
  form.commercial_team = u.role === 'admin' ? null : u.commercial_team ?? null
  form.marketing_teams = [...(u.marketing_teams || [])]
  form.status = u.status
}

function toggleStockTag(slug: string) {
  const i = form.stock_tags.indexOf(slug)
  if (i >= 0) {
    form.stock_tags.splice(i, 1)
    // Sem a tag de estoque o usuário nem vê o pedido — a trava perde o sentido.
    const j = form.video_trava_tags.indexOf(slug)
    if (j >= 0) form.video_trava_tags.splice(j, 1)
  } else {
    form.stock_tags.push(slug)
  }
}
// Trava de vídeo: só tags que o usuário tem em Tags de estoque.
function toggleVideoTravaTag(slug: string) {
  if (!form.stock_tags.includes(slug)) return
  const i = form.video_trava_tags.indexOf(slug)
  if (i >= 0) form.video_trava_tags.splice(i, 1)
  else form.video_trava_tags.push(slug)
}

// ── Grupos ────────────────────────────────────────────────────────────
const grupos = ref<Grupo[]>([])
// As telas que um grupo pode ligar (a lista do servidor): a conta das "N telas" de quem não tem grupo.
const telasDeGrupo = ref<string[]>([])
const marcados = ref<number[]>([])
const gravados = computed(() => (user.value?.grupos ?? []).map((g) => g.id))
const gruposMudaram = computed(() => !isAdminUser.value && !mesmosGrupos(marcados.value, gravados.value))
const telasDeAntes = computed(() => telasLigadas(user.value?.permissions, telasDeGrupo.value))
function alternarGrupo(id: number, sim: boolean) {
  const resto = marcados.value.filter((g) => g !== id)
  marcados.value = sim ? [...resto, id] : resto
}

// O que a pessoa ganha e perde com os grupos marcados agora (nada é gravado).
const previa = ref<Mudancas | null>(null)
const conferindo = ref(false)
let pedidoPrevia = 0
function conferirGrupos(): Promise<Mudancas> {
  return api<Mudancas>(`/api/users/${props.userId}/grupos`, { method: 'PUT', query: { so_conferir: true }, body: { grupo_ids: [...marcados.value] } })
}
watch(marcados, async () => {
  const pedido = ++pedidoPrevia
  previa.value = null
  if (!gruposMudaram.value) { conferindo.value = false; return }
  conferindo.value = true
  try {
    const r = await conferirGrupos()
    if (pedido === pedidoPrevia && !descartado) previa.value = r
  } catch (e) {
    if (pedido === pedidoPrevia && !descartado) erro.value = erroDaApi(e, 'Não consegui conferir os grupos.')
  } finally {
    if (pedido === pedidoPrevia) conferindo.value = false
  }
})
const textoGanha = computed(() => resumoDasMudancas(previa.value?.ganha ?? [], RESOURCE_LABELS))
const textoPerde = computed(() => resumoDasMudancas(previa.value?.perde ?? [], RESOURCE_LABELS))

// ── Lojas: a Equipe ───────────────────────────────────────────────────
// M-923 (Prévia 165, 15/12/2026): a lista de Cadastros › Venda › Equipe, pelo Nome em A–Z; grava o
// número. Sem a lista (a leitura falhou), valem as três de reserva e a pessoa abre do mesmo jeito.
const equipes = ref<Equipe[]>([...EQUIPES_RESERVA])
async function carregarEquipes() {
  try {
    equipes.value = equipesDaApi(await api<unknown>('/api/equipes')) ?? equipes.value
  } catch { /* fica a reserva */ }
}
let equipesProntas = Promise.resolve() // nunca falha; as contas das equipes esperam por ela

// ── Lojas: as contas das equipes (`sales_teams`) ──────────────────────
// M-924 (Prévia 165, 15/12/2026): uma caixinha por equipe do cadastro, pelo Nome em A–Z, com as contas
// dela; o código é o `id` da equipe (101 = Equipe 1), o mesmo `sales_team` da conta. Depois, só os
// códigos desta pessoa que não são equipe (os de outra pessoa não aparecem aqui). Sem nenhuma marcada,
// a pessoa vê as contas de todas.
type AccountAccessStore = { sales_team: number | null, account_name: string | null, platform: string }
const selectedAccountAccess = ref<number[]>([])
const accountAccessStores = ref<AccountAccessStore[]>([])
const accountAccessLoaded = ref(false)
const accountAccessError = ref<string | null>(null)
const accountAccessOptions = computed(() => {
  const contas = new Map<number, Set<string>>()
  for (const store of accountAccessStores.value) {
    if (store.sales_team == null || !store.account_name) continue
    if (!contas.has(store.sales_team)) contas.set(store.sales_team, new Set())
    contas.get(store.sales_team)!.add(`${store.account_name} (${store.platform})`)
  }
  const contasDe = (code: number) => [...(contas.get(code) ?? [])].sort(compararNomes).join(' · ')
  const semEquipe = [...new Set([...(user.value?.sales_teams || []), ...selectedAccountAccess.value])]
    .filter((code) => !equipePeloCodigo(equipes.value, code))
    .sort((a, b) => a - b)
  return [
    ...equipes.value.map((e) => ({ code: e.id, nome: e.nome as string | null, label: contasDe(e.id) || '—' })),
    ...semEquipe.map((code) => ({ code, nome: null, label: contasDe(code) || `Vínculo de acesso ${code}` })),
  ]
})
const accountAccessDirty = computed(() => {
  const selected = [...selectedAccountAccess.value].sort((a, b) => a - b)
  const saved = [...(user.value?.sales_teams || [])].sort((a, b) => a - b)
  return JSON.stringify(selected) !== JSON.stringify(saved)
})
function resetAccountAccess() {
  selectedAccountAccess.value = [...(user.value?.sales_teams || [])]
}
async function loadAccountAccessOptions() {
  accountAccessError.value = null
  try {
    const [stores, archivedStores] = await Promise.all([
      api<AccountAccessStore[]>('/api/pricing/store-info'),
      api<AccountAccessStore[]>('/api/pricing/store-info?archived=true'),
      equipesProntas,
    ])
    accountAccessStores.value = [...stores, ...archivedStores]
    accountAccessLoaded.value = true
  } catch {
    accountAccessError.value = 'Não foi possível carregar as contas das equipes. Feche e abra de novo para mexer nelas.'
  }
}
function toggleAccountAccess(code: number) {
  const index = selectedAccountAccess.value.indexOf(code)
  if (index >= 0) selectedAccountAccess.value.splice(index, 1)
  else selectedAccountAccess.value.push(code)
}

// ── Marketing: nomes livres, com as opções já usadas e as da pessoa ───
const marketingTeamOptions = ref<string[]>([])
async function loadMarketingTeamOptions() {
  const own = user.value?.marketing_teams || []
  try {
    const opts = await api<string[]>('/api/marketing/creatives/equipes')
    const map = new Map<string, string>()
    for (const t of [...opts, ...own]) {
      const k = t.trim().toLowerCase()
      if (k && !map.has(k)) map.set(k, t.trim())
    }
    marketingTeamOptions.value = [...map.values()].sort((a, b) => a.localeCompare(b))
  } catch {
    marketingTeamOptions.value = [...own].sort((a, b) => a.localeCompare(b))
  }
}
function toggleMarketingTeam(t: string) {
  const i = form.marketing_teams.indexOf(t)
  if (i >= 0) form.marketing_teams.splice(i, 1)
  else form.marketing_teams.push(t)
}
const newMarketingTeam = ref('')
function addMarketingTeam() {
  const t = newMarketingTeam.value.trim().slice(0, 64)
  if (!t) return
  const k = t.toLowerCase()
  if (!form.marketing_teams.some((x) => x.toLowerCase() === k)) form.marketing_teams.push(t)
  if (!marketingTeamOptions.value.some((x) => x.toLowerCase() === k)) {
    marketingTeamOptions.value = [...marketingTeamOptions.value, t].sort((a, b) => a.localeCompare(b))
  }
  newMarketingTeam.value = ''
}

// ── Senha ─────────────────────────────────────────────────────────────
// 4 números (M-948); a senha fácil (1234, 0000…) e a de OUTRO administrador
// (cannot_set_admin_password) quem recusa é o servidor. Senha nova também destrava a pessoa.
// O administrador só mexe na dele aqui: se ela for a longa, o /me diz.
const newPassword = ref('')
const settingPassword = ref(false)
const passwordMsg = ref<string | null>(null)
const canSetPassword = computed(() => !isAdminUser.value || isSelf.value)
const senhaLonga = computed(() => isSelf.value && !!auth.user?.senha_longa)
// Devolve se gravou: o Salvar da janela também grava a senha digitada (antes fechava e a jogava fora).
async function setPassword(): Promise<boolean> {
  passwordMsg.value = faltaNaSenha(newPassword.value, senhaLonga.value) || null
  if (passwordMsg.value) return false
  settingPassword.value = true
  try {
    await api(`/api/users/${props.userId}/password`, { method: 'POST', body: { password: newPassword.value } })
    newPassword.value = ''
    passwordMsg.value = 'Senha definida.'
    if (user.value) user.value.has_password = true
    emit('mudou')
    return true
  } catch (e: any) {
    passwordMsg.value = erroDaApi(e)
    return false
  } finally {
    settingPassword.value = false
  }
}

// ── Imobilizado (RN08, 06/10/2026) ────────────────────────────────────
// Desativar (status) quem ainda responde por bens ativos volta 409 com a lista: a janela oferece
// passar tudo para outra pessoa antes, ou seguir sem transferir.
type ItemImob = { id: number, numero: string, descricao: string, valor: string }
const imob = reactive({ itens: [] as ItemImob[], aberta: false, pessoas: [] as Pessoa[], para_id: '', enviando: false, erro: '' })
async function avisarImobilizado(e: any): Promise<boolean> {
  const det = e?.data?.detail
  if (det?.code !== 'responsavel_imobilizado') return false
  Object.assign(imob, { itens: det.itens || [], aberta: true, para_id: '', erro: '' })
  try {
    const todas = await api<Pessoa[]>('/api/imobilizado/responsaveis')
    imob.pessoas = todas.filter((p) => p.ativo !== false && p.id !== props.userId)
  } catch { imob.pessoas = [] }
  return true
}
async function seguirImobilizado(transferir: boolean) {
  if (!imob.aberta || imob.enviando) return
  if (transferir && !imob.para_id) { imob.erro = 'Escolha quem vai receber os itens.'; return }
  imob.enviando = true
  imob.erro = ''
  try {
    if (transferir) await api('/api/imobilizado/transferir', { method: 'POST', body: { de_id: props.userId, para_id: imob.para_id } })
    imob.aberta = false
    await salvar(!transferir, true)
  } catch (e) {
    imob.erro = errosDaApi(e).geral || Object.values(errosDaApi(e).campos)[0] || 'erro'
  } finally { imob.enviando = false }
}

// Antes de suspender ou mexer no Threema de quem recebe aviso: "Fulano recebe N envios; em X é a
// única" (Cadastros › Threema, tarefa 16). Melhor esforço: se a consulta falhar, segue sem perguntar.
async function textoEnviosThreema(acao: string): Promise<string | null> {
  try {
    return textoAvisoPessoa(await api<EnviosDaPessoa>(`/api/threema/pessoas/${props.userId}/envios`), acao)
  } catch {
    return null
  }
}

// ── Salvar ────────────────────────────────────────────────────────────
// `jaConfirmado`: a volta da janela do Imobilizado (os avisos já foram respondidos).
async function salvar(ignorarImobilizado = false, jaConfirmado = false) {
  const u = user.value
  if (!u || salvando.value) return
  erro.value = null
  const threemaNovo = normalizarThreema(form.threema)
  if (threemaNovo && !threemaIdValido(threemaNovo)) {
    erro.value = 'O ID do Threema tem 8 letras/números (ex.: ABCD1234): confira.'
    return
  }
  if (u.email && !form.email.trim()) {
    erro.value = 'O e-mail não pode ficar vazio: escreva de novo ou feche sem salvar.'
    return
  }
  salvando.value = true
  try {
    if (!jaConfirmado) {
      const antes = normalizarThreema(u.threema)
      const acao = u.status === 'active' && form.status !== 'active'
        ? 'suspender esta pessoa'
        : antes && antes !== threemaNovo
          ? (threemaNovo ? 'trocar o Threema' : 'apagar o Threema')
          : null
      if (acao) {
        const texto = await textoEnviosThreema(acao)
        if (texto && !confirm(texto)) return
      }
      // Perder tela pede a confirmação: a pessoa deixa de abrir na hora.
      if (gruposMudaram.value) {
        const mudou = previa.value ?? await conferirGrupos()
        const perde = resumoDasMudancas(mudou.perde, RESOURCE_LABELS)
        if (perde && !confirm(`${u.name || u.email} deixa de ter: ${perde}.\n\nSalvar assim mesmo?`)) return
      }
    }
    if (newPassword.value && !(await setPassword())) {
      erro.value = `Nada foi salvo. Senha de acesso: ${passwordMsg.value}`
      return
    }
    const body: Record<string, any> = {}
    for (const k of ['name', 'tuta', 'upseller', 'bling_login', 'adspower', 'duoke', 'threema'] as const) body[k] = form[k] || null
    // Quem entra só pelo nome não tem e-mail (M-950): o campo vazio não vai.
    if (u.email || form.email) body.email = form.email
    body.status = form.status
    // Tags de estoque e trava de vídeo: a lista vazia limpa.
    body.stock_tags = [...form.stock_tags]
    body.video_trava_tags = [...form.video_trava_tags]
    body.commercial_team = form.commercial_team
    body.marketing_teams = [...form.marketing_teams]
    // As contas das equipes só vão se a lista carregou e alguém mexeu nela (administrador, nunca: M-945).
    if (!isAdminUser.value && accountAccessLoaded.value && accountAccessDirty.value) body.sales_teams = [...selectedAccountAccess.value]
    user.value = await api<UserDetail>(`/api/users/${props.userId}`, {
      method: 'PATCH', body, query: ignorarImobilizado ? { ignorar_imobilizado: true } : undefined,
    })
    emit('mudou')
    if (gruposMudaram.value) {
      const r = await api<{ usuario: UserDetail }>(`/api/users/${props.userId}/grupos`, { method: 'PUT', body: { grupo_ids: [...marcados.value] } })
      user.value = r.usuario
      emit('mudou')
    }
    emit('fechar')
  } catch (e: any) {
    if (!(await avisarImobilizado(e))) {
      erro.value = e?.data?.detail?.code === 'equipe_inexistente' ? 'Essa equipe não existe mais em Cadastros › Venda › Equipe.' : erroDaApi(e)
    }
  } finally {
    salvando.value = false
  }
}

function fechar() {
  if (!salvando.value && !imob.enviando) emit('fechar')
}

onMounted(async () => {
  equipesProntas = carregarEquipes()
  try {
    const [u, lista] = await Promise.all([
      api<UserDetail>(`/api/users/${props.userId}`),
      api<ListaDeGrupos>('/api/acesso/grupos'),
    ])
    if (descartado) return
    user.value = u
    grupos.value = lista.grupos
    telasDeGrupo.value = lista.telas
    marcados.value = (u.grupos ?? []).map((g) => g.id)
    resetForm()
    resetAccountAccess()
    void loadMarketingTeamOptions()
    void loadAccountAccessOptions()
  } catch (e) {
    if (!descartado) erro.value = erroDaApi(e, 'Não consegui abrir esta pessoa.')
  } finally {
    if (!descartado) carregando.value = false
  }
})
onBeforeUnmount(() => { descartado = true })

const CAMPO = 'h-8 w-full rounded border border-input bg-background px-2 text-sm'
const LOGINS = [
  ['tuta', 'Tuta'], ['upseller', 'UpSeller'], ['bling_login', 'Bling login'], ['adspower', 'AdsPower'], ['duoke', 'Duoke'], ['threema', 'Threema'],
] as const
</script>

<template>
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
    role="dialog"
    aria-modal="true"
    :aria-label="`Editar ${user?.name || user?.email || 'usuário'}`"
    data-usuario-editar
    @click.self="fechar"
  >
    <form class="flex max-h-[92vh] w-full max-w-3xl flex-col rounded-lg border bg-background shadow-lg" @submit.prevent="salvar()">
      <div class="flex items-start justify-between gap-3 border-b px-5 py-4">
        <div class="min-w-0">
          <h2 class="truncate font-semibold" data-usuario-titulo>{{ user ? (user.name || user.email) : 'Usuário' }}</h2>
          <p v-if="user" class="break-all text-xs text-muted-foreground">
            <template v-if="user.email">{{ user.email }} · </template>{{ PAPEIS[user.role] }} · {{ STATUS[user.status] }}
          </p>
        </div>
        <button type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>

      <p v-if="carregando" class="flex items-center gap-2 px-5 py-8 text-sm text-muted-foreground"><Loader2 class="size-4 animate-spin" /> Carregando…</p>
      <div v-else-if="user" class="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
        <!-- Grupos -->
        <section class="space-y-2" data-secao="grupos">
          <h3 class="text-sm font-semibold">Grupos</h3>
          <p v-if="isAdminUser" class="rounded border bg-muted/40 px-3 py-2 text-xs" data-grupos-admin>
            Administrador abre tudo: não entra em grupo.
          </p>
          <template v-else>
            <p class="text-xs text-muted-foreground">
              A pessoa abre as telas dos grupos marcados (a soma deles). As telas de cada grupo ficam em Cadastros › Usuários › Grupos.
            </p>
            <p v-if="!gravados.length" class="rounded border bg-muted/40 px-3 py-2 text-xs" data-grupos-sem>
              <template v-if="telasDeAntes">
                Ainda sem grupo: continua abrindo {{ telasDeAntes === 1 ? 'a 1 tela' : `as ${telasDeAntes} telas` }} que já tinha.
                Ao marcar um grupo, passa a valer só o que os grupos liberam.
              </template>
              <template v-else>Ainda sem grupo: hoje não abre nenhuma tela. Marque os grupos dela.</template>
            </p>
            <p v-if="!grupos.length" class="text-xs text-muted-foreground">Nenhum grupo cadastrado ainda (Cadastros › Usuários › Grupos).</p>
            <div v-else class="grid gap-1.5 sm:grid-cols-2">
              <label
                v-for="g in grupos"
                :key="g.id"
                class="flex cursor-pointer items-start gap-2 rounded border px-3 py-2 text-sm hover:bg-muted/50"
                :data-grupo="g.id"
              >
                <input type="checkbox" class="mt-0.5 size-4 shrink-0 accent-primary" :checked="marcados.includes(g.id)" @change="alternarGrupo(g.id, ($event.target as HTMLInputElement).checked)" />
                <span class="min-w-0">
                  <span class="font-medium">{{ g.nome }}</span>
                  <span class="ml-1 text-xs text-muted-foreground">{{ g.telas }} {{ g.telas === 1 ? 'tela' : 'telas' }}</span>
                  <span v-if="g.descricao" class="block truncate text-xs text-muted-foreground" :title="g.descricao">{{ g.descricao }}</span>
                </span>
              </label>
            </div>
            <div v-if="gruposMudaram" class="space-y-1 rounded border px-3 py-2 text-xs" role="status" data-grupos-previa>
              <p v-if="conferindo" class="flex items-center gap-2 text-muted-foreground"><Loader2 class="size-3.5 animate-spin" /> Conferindo o que muda…</p>
              <template v-else-if="previa">
                <p v-if="semMudanca(previa)">Com estes grupos a pessoa continua abrindo as mesmas telas.</p>
                <p v-if="textoGanha" data-grupos-ganha><span class="font-semibold">Passa a ter:</span> {{ textoGanha }}</p>
                <p v-if="textoPerde" class="text-destructive" data-grupos-perde><span class="font-semibold">Deixa de ter:</span> {{ textoPerde }}</p>
              </template>
            </div>
          </template>
        </section>

        <!-- Dados -->
        <section class="space-y-2" data-secao="dados">
          <h3 class="text-sm font-semibold">Dados</h3>
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label class="text-xs">Nome<input v-model="form.name" type="text" maxlength="255" autocomplete="off" :class="CAMPO" /></label>
            <!-- O e-mail é a identidade (entra com ele): o de OUTRO administrador só ele mesmo troca
                 (o servidor recusa, cannot_edit_admin_email, como a senha). -->
            <label class="text-xs">E-mail<input v-model="form.email" type="email" autocomplete="off" :class="CAMPO" :disabled="isAdminUser && !isSelf" :title="isAdminUser && !isSelf ? 'Só o próprio administrador troca o e-mail dele.' : undefined" /></label>
            <label class="text-xs">Status
              <select v-model="form.status" :class="CAMPO" data-campo="status">
                <option v-for="(nome, valor) in STATUS" :key="valor" :value="valor">{{ nome }}</option>
              </select>
            </label>
            <label v-for="[chave, nome] in LOGINS" :key="chave" class="text-xs">{{ nome }}
              <input v-model="form[chave]" type="text" autocomplete="off" :placeholder="chave === 'threema' ? 'ex. CDSA84BZ' : undefined" :class="CAMPO" />
            </label>
          </div>
          <p class="text-[11px] text-muted-foreground">O papel (administrador ou usuário) não muda por aqui.</p>
        </section>

        <!-- Lojas -->
        <section class="space-y-2" data-secao="lojas">
          <h3 class="text-sm font-semibold">Lojas</h3>
          <label class="block text-xs sm:w-1/2">Equipe
            <select v-model="form.commercial_team" :class="[CAMPO, 'disabled:opacity-60']" :disabled="isAdminUser" :title="isAdminUser ? 'Administrador vê todas as contas' : undefined" data-campo="equipe">
              <option :value="null">Sem equipe</option>
              <option v-for="e in equipes" :key="e.id" :value="e.numero">{{ e.nome }}</option>
              <option v-if="user.commercial_team != null && !equipes.some((e) => e.numero === user?.commercial_team)" :value="user.commercial_team">{{ nomePeloNumero(equipes, user.commercial_team) }}</option>
            </select>
          </label>
          <fieldset :disabled="!accountAccessLoaded || isAdminUser" class="space-y-1.5 disabled:opacity-60" data-contas-equipes>
            <legend class="text-xs">Contas das equipes que a pessoa vê</legend>
            <p class="text-[11px]" :class="isAdminUser ? 'text-foreground' : 'text-muted-foreground'" data-ajuda-equipes>
              {{ isAdminUser ? 'Administrador vê todas as contas' : 'Sem nenhuma marcada, vê as contas de todas as equipes (nas telas que os grupos liberam).' }}
            </p>
            <p v-if="accountAccessError" class="text-xs text-destructive" role="alert">{{ accountAccessError }}</p>
            <label
              v-for="option in accountAccessOptions"
              :key="option.code"
              class="flex items-start gap-2 rounded border px-3 py-2 text-xs"
              :class="isAdminUser ? 'cursor-default' : 'cursor-pointer hover:bg-muted/50'"
              :data-vinculo="option.code"
            >
              <input type="checkbox" class="mt-0.5 size-4 shrink-0 accent-primary" :checked="!isAdminUser && selectedAccountAccess.includes(option.code)" @change="toggleAccountAccess(option.code)" />
              <span><strong v-if="option.nome" class="font-semibold">{{ option.nome }} —</strong> {{ option.label }}</span>
            </label>
            <p v-if="accountAccessLoaded && !accountAccessOptions.length" class="text-xs text-muted-foreground">Nenhuma equipe cadastrada.</p>
          </fieldset>
          <!-- As lojas que a pessoa vê no Atendimento, nos e-mails das lojas e na Garantia (30/10/2026). -->
          <UsuarioLojasAtendimento :user-id="userId" :is-admin-user="isAdminUser" />
        </section>

        <!-- Estoque -->
        <section class="space-y-2" data-secao="estoque">
          <h3 class="text-sm font-semibold">Estoque</h3>
          <div>
            <p class="text-xs">Tags de envio</p>
            <div class="mt-1 grid grid-cols-2 gap-1.5 rounded border p-2 sm:grid-cols-4">
              <label v-for="opt in TAGS_DE_ESTOQUE" :key="opt.slug" class="inline-flex cursor-pointer items-center gap-1.5 rounded px-1.5 py-0.5 text-sm hover:bg-muted/50">
                <input type="checkbox" class="size-4 accent-primary" :checked="form.stock_tags.includes(opt.slug)" @change="toggleStockTag(opt.slug)" />
                <span>{{ opt.label }}</span>
              </label>
            </div>
            <p class="mt-1 text-[11px] text-muted-foreground">
              A pessoa vê os produtos e os pedidos das tags marcadas. Quem não é administrador e só tem tags (sem outra tela) fica só no Controle de Estoque.
            </p>
          </div>
          <div>
            <p class="text-xs">Trava de vídeo (aba Pedidos)</p>
            <div class="mt-1 grid grid-cols-2 gap-1.5 rounded border p-2 sm:grid-cols-4">
              <label
                v-for="opt in TAGS_DE_ESTOQUE"
                :key="opt.slug"
                class="inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-sm"
                :class="form.stock_tags.includes(opt.slug) ? 'cursor-pointer hover:bg-muted/50' : 'cursor-not-allowed opacity-40'"
                :title="form.stock_tags.includes(opt.slug) ? '' : 'Marque primeiro em Tags de envio'"
              >
                <input type="checkbox" class="size-4 accent-primary" :checked="form.video_trava_tags.includes(opt.slug)" :disabled="!form.stock_tags.includes(opt.slug)" @change="toggleVideoTravaTag(opt.slug)" />
                <span>{{ opt.label }}</span>
              </label>
            </div>
            <p class="mt-1 text-[11px] text-muted-foreground">
              Uma solicitação de vídeo (tela Devoluções) para pedido dessas tags tranca a aba Pedidos do Controle de Estoque desta pessoa até ela responder. Vazio = nunca tranca.
            </p>
          </div>
        </section>

        <!-- Marketing -->
        <section class="space-y-2" data-secao="marketing">
          <h3 class="text-sm font-semibold">Marketing</h3>
          <div v-if="marketingTeamOptions.length" class="grid grid-cols-2 gap-1.5 rounded border p-2 sm:grid-cols-4">
            <label v-for="t in marketingTeamOptions" :key="t" class="inline-flex cursor-pointer items-center gap-1.5 rounded px-1.5 py-0.5 text-sm hover:bg-muted/50">
              <input type="checkbox" class="size-4 accent-primary" :checked="form.marketing_teams.includes(t)" @change="toggleMarketingTeam(t)" />
              <span>{{ t }}</span>
            </label>
          </div>
          <p v-else class="text-[11px] italic text-muted-foreground">Nenhuma equipe de marketing cadastrada ainda.</p>
          <div class="flex items-center gap-2">
            <input v-model="newMarketingTeam" type="text" autocomplete="off" placeholder="+ adicionar equipe (ex.: vídeo)" class="h-8 w-56 rounded border border-input bg-background px-2 text-sm" @keydown.enter.prevent="addMarketingTeam" />
            <button type="button" class="btn btn-sm h-8 py-0" @click="addMarketingTeam">Adicionar</button>
          </div>
          <p class="text-[11px] text-muted-foreground">Quem não é administrador e tem equipe marcada só vê, na aba Criativos, as linhas da equipe dele.</p>
        </section>

        <!-- Senha -->
        <section class="space-y-2" data-secao="senha">
          <h3 class="text-sm font-semibold">Senha de acesso</h3>
          <p v-if="user.open_id?.startsWith('gerente:')" class="text-xs text-muted-foreground" data-senha-gerente>É um gerente do OpenBot e não entra por esta tela: a senha dele fica em Cadastros › Usuários › Tarefas › Gerentes do OpenBot.</p>
          <p v-else class="text-xs text-muted-foreground">
            A pessoa entra com o nome e esta senha.
            <span v-if="user.has_password">Hoje: senha definida.</span>
            <span v-else>Hoje: sem senha, {{ user.email ? 'entra só por código' : 'não entra' }}.</span>
          </p>
          <div v-if="canSetPassword" class="flex flex-col gap-2 sm:flex-row sm:items-center">
            <input v-bind="campoDeSenhaNova(senhaLonga)" :value="newPassword" type="text" autocomplete="new-password" :placeholder="`${user.has_password ? 'nova senha' : 'definir senha'} (${senhaLonga ? '8 letras ou mais' : '4 números'})`" class="h-8 flex-1 rounded border border-input bg-background px-2 text-sm" data-campo="senha" @input="newPassword = campoDaSenha($event, senhaLonga)" @keydown.enter.prevent="setPassword" />
            <button type="button" class="btn btn-sm h-8 py-0" :disabled="settingPassword || !newPassword" data-acao="senha" @click="setPassword">
              {{ settingPassword ? 'Salvando…' : (user.has_password ? 'Trocar a senha' : 'Definir a senha') }}
            </button>
          </div>
          <p v-else-if="!user.open_id?.startsWith('gerente:')" class="text-xs text-muted-foreground">Não dá para trocar a senha de outro administrador.</p>
          <p v-if="passwordMsg" class="text-xs" role="status">{{ passwordMsg }}</p>
        </section>
      </div>

      <div class="flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3">
        <p v-if="erro" role="alert" class="mr-auto min-w-0 flex-1 text-xs text-destructive" data-usuario-erro>{{ erro }}</p>
        <button type="button" class="btn btn-sm h-8 py-0" :disabled="salvando" @click="fechar">Cancelar</button>
        <button type="submit" class="btn btn-sm btn-primary h-8 py-0" :disabled="salvando || carregando || !user" data-acao="salvar">
          <Loader2 v-if="salvando" class="mr-1 size-3.5 animate-spin" /><Save v-else class="mr-1 size-3.5" /> Salvar
        </button>
      </div>
    </form>

    <!-- RN08 do Imobilizado: a pessoa ainda responde por bens ativos. -->
    <div v-if="imob.aberta && user" class="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-label="Itens do imobilizado com esta pessoa" @click.self="imob.aberta = false">
      <div class="max-h-[90vh] w-full max-w-lg space-y-4 overflow-auto rounded-lg border bg-background p-5">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Itens do imobilizado com esta pessoa</h2>
          <button type="button" class="ml-auto rounded p-1 hover:bg-muted" aria-label="Fechar" @click="imob.aberta = false"><X class="size-4" /></button>
        </div>
        <p class="text-sm text-muted-foreground">
          {{ user.name || user.email }} é responsável por {{ imob.itens.length }}
          {{ imob.itens.length === 1 ? 'item ativo' : 'itens ativos' }}. Transfira para outra pessoa antes de desativar.
        </p>
        <ul class="max-h-56 divide-y overflow-auto rounded-md border text-sm">
          <li v-for="i in imob.itens" :key="i.id" class="flex gap-3 px-3 py-2">
            <span class="whitespace-nowrap font-mono">{{ i.numero }}</span>
            <span class="min-w-0 flex-1 break-words">{{ i.descricao }}</span>
            <span class="whitespace-nowrap tabular-nums">{{ formatBRL(i.valor) }}</span>
          </li>
        </ul>
        <label class="block text-xs">Transferir para
          <select v-model="imob.para_id" :class="CAMPO">
            <option value="">— selecione —</option>
            <option v-for="p in imob.pessoas" :key="p.id" :value="p.id">{{ p.nome }}</option>
          </select>
        </label>
        <p v-if="imob.erro" role="alert" class="text-sm text-destructive">{{ imob.erro }}</p>
        <div class="flex flex-wrap justify-end gap-2">
          <button type="button" class="btn btn-sm h-8 py-0" :disabled="imob.enviando" @click="imob.aberta = false">Cancelar</button>
          <button type="button" class="btn btn-sm h-8 py-0" :disabled="imob.enviando" @click="seguirImobilizado(false)">Desativar sem transferir</button>
          <button type="button" class="btn btn-sm btn-primary h-8 py-0" :disabled="imob.enviando || !imob.para_id" @click="seguirImobilizado(true)">Transferir e desativar</button>
        </div>
      </div>
    </div>
  </div>
</template>
