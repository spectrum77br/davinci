<script setup lang="ts">
// Cadastros › Usuários, a janela da pessoa (08/12/2026, no lugar da página de Configurações). Na forma
// da M-965 (16/12/2026, Prévia 167): sem frase nenhuma, e cada lista é um campo com setinha que mostra
// só os escolhidos (components/UsuarioCaixas.vue).
//
//   Grupos    a pessoa abre a soma deles; o Salvar pergunta antes quando ela perde alguma tela.
//   Dados     nome, status e os logins (Tuta, UpSeller, AdsPower, Threema). A Equipe única e o Duoke
//             saíram da janela e do banco (M-977, 16/12/2026).
//   Contas    as equipes das contas que a pessoa vê (`sales_teams`); também dizem de que equipes ela
//             recebe a Cobrança das Tarefas (M-977).
//   Produtos  os centros de custo que ela enxerga (`centros_custo`, M-983, 16/12/2026; a cerca é do
//             servidor, M-982): NULL = todos, também os criados depois.
//   Estoque   as tags de envio.
//   Marketing as equipes de marketing.
//   Senha     definir ou trocar (o botão dela; o Salvar também grava a digitada).
//   Mudanças  (18/12/2026) a caixinha Ver da tela Mudanças do ADMINISTRADOR, que não entra em grupo. Só aparece para
//             os aprovadores das Mudanças (`mudancas` no /me), que são os únicos que a mudam (o servidor recusa os
//             outros com 404). Quem não é administrador ganha a Mudanças pelo grupo.
// O administrador abre e vê tudo: esses campos ficam travados. O e-mail e o login do Bling não
// aparecem, não vão no Salvar e continuam no banco. Os avisos do Salvar continuam: o do Threema (quem
// recebe envios) e o do Imobilizado (RN08: desativar quem responde por bens ativos).
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { Loader2, Save, X } from 'lucide-vue-next'
import { RESOURCE_LABELS } from '~/composables/useCan'
import { errosDaApi, formatBRL, type Pessoa } from '~/lib/imobilizado'
import { EQUIPES_RESERVA, compararNomes, equipesDaApi, type Equipe } from '~/lib/equipes'
import { normalizarThreema, textoAvisoPessoa, threemaIdValido, type EnviosDaPessoa } from '~/lib/enviosThreema'
import { PAPEIS, STATUS, erroDaApi, mesmosGrupos, resumoDasMudancas, type Grupo, type ListaDeGrupos, type Mudancas } from '~/lib/acessoGrupos'
import { CAMPO_DA_SENHA_NOVA, DICA_DA_SENHA, SENHA_LETRAS_E_NUMEROS, campoDaSenha, faltaNaSenha } from '~/lib/senha'
import { TAGS_DE_ENVIO, tagComPonto } from '~/lib/tagsDeEnvio'

type UserDetail = {
  id: string
  open_id?: string
  name: string | null
  role: 'admin' | 'user'
  status: 'pending' | 'active' | 'suspended'
  tuta: string | null
  upseller: string | null
  adspower: string | null
  threema: string | null
  stock_tags: string[] | null
  sales_teams: number[] | null
  marketing_teams: string[] | null
  centros_custo?: string[] | null
  grupos: { id: number, nome: string }[]
  has_password: boolean
  disabled_at: string | null
}

const props = withDefaults(defineProps<{
  userId: string
  /** As tags do cadastro Tag de envio, sem o ponto (a lista lê). */
  tagsDeEnvio?: readonly string[]
}>(), { tagsDeEnvio: () => TAGS_DE_ENVIO })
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

// ── Mudanças (18/12/2026, Eduardo: "em mudanças libere para o usuario harry conseguir ver tbm") ──
// A caixinha do administrador: Ver = a lista e o detalhe da tela Mudanças, sem aprovar. `antes` = como está gravada.
type QuemVe = { ver: boolean, aprova: boolean, administrador: boolean }
const souAprovador = computed(() => auth.user?.mudancas === true)
const mudancas = reactive({ carregada: false, ver: false, antes: false, aprova: false })
const mostraMudancas = computed(() => souAprovador.value && isAdminUser.value && mudancas.carregada)
const mudancasMudou = computed(() => mostraMudancas.value && !mudancas.aprova && mudancas.ver !== mudancas.antes)
async function carregarMudancas() {
  if (!souAprovador.value || !isAdminUser.value) return
  try {
    const r = await api<QuemVe>(`/api/sistema-mudancas/quem-ve/${props.userId}`)
    if (descartado) return
    Object.assign(mudancas, { carregada: true, ver: r.ver === true, antes: r.ver === true, aprova: r.aprova === true })
  } catch { /* sem a resposta, a seção não aparece e o Salvar não mexe nela */ }
}

// ── O formulário ──────────────────────────────────────────────────────
const form = reactive({
  name: '',
  tuta: '',
  upseller: '',
  adspower: '',
  threema: '',
  grupos: [] as number[],
  sales_teams: [] as number[],
  stock_tags: [] as string[],
  marketing_teams: [] as string[],
  centros_custo: [] as string[],
  status: 'pending' as 'pending' | 'active' | 'suspended',
})
function resetForm() {
  const u = user.value
  if (!u) return
  form.name = u.name || ''
  form.tuta = u.tuta || ''
  form.upseller = u.upseller || ''
  form.adspower = u.adspower || ''
  form.threema = u.threema || ''
  form.grupos = (u.grupos ?? []).map((g) => g.id)
  form.sales_teams = [...(u.sales_teams || [])]
  form.stock_tags = [...(u.stock_tags || [])]
  form.marketing_teams = [...(u.marketing_teams || [])]
  form.centros_custo = centrosGravados()
  form.status = u.status
}

// ── As listas dos campos com setinha ──────────────────────────────────
const grupos = ref<Grupo[]>([])
const opcoesGrupos = computed(() => grupos.value.map((g) => ({ valor: g.id, rotulo: g.nome })).sort((a, b) => compararNomes(a.rotulo, b.rotulo)))
const gruposMudaram = computed(() => !isAdminUser.value && !mesmosGrupos(form.grupos, (user.value?.grupos ?? []).map((g) => g.id)))
/** O que a pessoa ganha e perde com os grupos marcados (nada é gravado). */
function conferirGrupos(): Promise<Mudancas> {
  return api<Mudancas>(`/api/users/${props.userId}/grupos`, { method: 'PUT', query: { so_conferir: true }, body: { grupo_ids: [...form.grupos] } })
}

// M-923 (Prévia 165, 15/12/2026): a lista de Cadastros › Venda › Equipe, pelo Nome em A–Z. Sem ela (a
// leitura falhou), valem as três de reserva. As Equipes das contas gravam o código (101 = Equipe 1).
// Código que não é de equipe (201, 10001) não aparece e continua com a pessoa.
const equipes = ref<Equipe[]>([...EQUIPES_RESERVA])
const opcoesEquipes = computed(() => equipes.value.map((e) => ({ valor: e.id, rotulo: e.nome })))
async function carregarEquipes() {
  try {
    equipes.value = equipesDaApi(await api<unknown>('/api/equipes')) ?? equipes.value
  } catch { /* fica a reserva */ }
}

// As do cadastro e a que só esta pessoa ainda tem (a tag saiu do cadastro), em A–Z.
const opcoesTags = computed(() => [...new Set([...props.tagsDeEnvio, ...(user.value?.stock_tags ?? [])])].sort().map((t) => ({ valor: t, rotulo: tagComPonto(t) })))

// M-983 (Prévia 173, 16/12/2026): os centros de custo de Cadastros › Centro de custo, pelo nome em A–Z
// (centro novo aparece sozinho). NULL na pessoa = todos marcados. Sem a lista (a leitura falhou), o
// campo fica travado e o Salvar não mexe nos centros.
type Centro = { id: string, nome: string }
const centros = ref<Centro[] | null>(null)
const opcoesCentros = computed(() => (centros.value ?? []).map((c) => ({ valor: c.id, rotulo: c.nome })).sort((a, b) => compararNomes(a.rotulo, b.rotulo)))
/** Os da pessoa que estão na lista (NULL = todos). */
function centrosGravados(): string[] {
  const todos = opcoesCentros.value.map((o) => o.valor)
  const dela = user.value?.centros_custo
  return dela == null ? todos : todos.filter((id) => dela.includes(id))
}
/** O que vai no Salvar: null = todos (também os criados depois); [] = nenhum (não salva). */
function centrosParaGravar(): string[] | null {
  const marcados = opcoesCentros.value.map((o) => o.valor).filter((id) => form.centros_custo.includes(id))
  return marcados.length === opcoesCentros.value.length ? null : marcados
}
const centrosMudaram = computed(() => {
  if (isAdminUser.value || !centros.value) return false
  const antes = user.value?.centros_custo == null ? null : centrosGravados()
  const agora = centrosParaGravar()
  return antes === null || agora === null ? antes !== agora : !mesmosGrupos(antes, agora)
})

// Equipes de marketing: nomes livres. As da pessoa, como ela tem escrito, e as já usadas no DaVinci.
const marketingUsadas = ref<string[] | null>(null) // null = não veio: "todas" não dá para dizer
const marketingNovas = ref<string[]>([])
const opcoesMarketing = computed(() => {
  const nomes = new Map<string, string>()
  for (const nome of [...(user.value?.marketing_teams ?? []), ...(marketingUsadas.value ?? []), ...marketingNovas.value].map((n) => n.trim())) {
    if (nome && !nomes.has(nome.toLowerCase())) nomes.set(nome.toLowerCase(), nome)
  }
  return [...nomes.values()].sort(compararNomes).map((nome) => ({ valor: nome, rotulo: nome }))
})
async function carregarMarketing() {
  marketingUsadas.value = await api<string[]>('/api/marketing/creatives/equipes').catch(() => null)
}
function adicionarMarketing(nome: string) {
  marketingNovas.value.push(nome)
  // Já existe com outra maiúscula: marca a que existe.
  const valor = opcoesMarketing.value.find((o) => o.valor.toLowerCase() === nome.toLowerCase())!.valor
  if (!form.marketing_teams.includes(valor)) form.marketing_teams.push(valor)
}

// ── Senha ─────────────────────────────────────────────────────────────
// Letras e números, pelo menos 2 de cada (M-978, 16/12/2026; até ali, 4 números). As fracas, a
// igual ao nome e a de OUTRO administrador (cannot_set_admin_password) quem recusa é o servidor.
// Senha nova também destrava a pessoa. A senha longa do administrador saiu na M-978.
const newPassword = ref('')
const settingPassword = ref(false)
const passwordMsg = ref<string | null>(null)
const ehGerente = computed(() => !!user.value?.open_id?.startsWith('gerente:')) // a IA: a senha dela fica em outra tela
const canSetPassword = computed(() => !ehGerente.value && (!isAdminUser.value || isSelf.value))
// Devolve se gravou: o Salvar da janela também grava a senha digitada (antes fechava e a jogava fora).
async function setPassword(): Promise<boolean> {
  passwordMsg.value = faltaNaSenha(newPassword.value) || null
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
const campoNome = ref<HTMLInputElement | null>(null)
const erroNome = ref<string | null>(null)
function recusarNome(frase: string) {
  erroNome.value = frase
  campoNome.value?.focus() // a janela rola até ele
}
async function salvar(ignorarImobilizado = false, jaConfirmado = false) {
  const u = user.value
  if (!u || salvando.value) return
  erro.value = erroNome.value = null
  if (!form.name.trim()) return recusarNome('Preencha o nome.')
  const threemaNovo = normalizarThreema(form.threema)
  if (threemaNovo && !threemaIdValido(threemaNovo)) {
    erro.value = 'O ID do Threema tem 8 letras/números (ex.: ABCD1234): confira.'
    return
  }
  // Nenhum centro marcado não salva (o servidor também recusa a lista vazia).
  if (centrosMudaram.value && centrosParaGravar()?.length === 0) {
    erro.value = 'Marque ao menos um centro de custo.'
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
        const perde = resumoDasMudancas((await conferirGrupos()).perde, RESOURCE_LABELS)
        if (perde && !confirm(`${u.name || 'A pessoa'} deixa de ter: ${perde}.\n\nSalvar assim mesmo?`)) return
      }
    }
    if (newPassword.value && !(await setPassword())) {
      erro.value = `Nada foi salvo. Senha de acesso: ${passwordMsg.value}`
      return
    }
    const body: Record<string, any> = {}
    for (const k of ['name', 'tuta', 'upseller', 'adspower', 'threema'] as const) body[k] = form[k] || null
    body.status = form.status
    // Tags de envio: a lista vazia limpa.
    body.stock_tags = [...form.stock_tags]
    body.marketing_teams = [...form.marketing_teams]
    // As das contas só vão se alguém mexeu (administrador, nunca: M-945), e exatamente as marcadas: a
    // lista vazia quer dizer outra coisa (vê as contas de todas).
    if (!isAdminUser.value && !mesmosGrupos(form.sales_teams, u.sales_teams ?? [])) body.sales_teams = [...form.sales_teams].sort((a, b) => a - b)
    // Os centros também só vão se mudaram (administrador, nunca): todos marcados = null.
    if (centrosMudaram.value) body.centros_custo = centrosParaGravar()
    user.value = await api<UserDetail>(`/api/users/${props.userId}`, {
      method: 'PATCH', body, query: ignorarImobilizado ? { ignorar_imobilizado: true } : undefined,
    })
    emit('mudou')
    if (gruposMudaram.value) {
      const r = await api<{ usuario: UserDetail }>(`/api/users/${props.userId}/grupos`, { method: 'PUT', body: { grupo_ids: [...form.grupos] } })
      user.value = r.usuario
      emit('mudou')
    }
    if (mudancasMudou.value) {
      const r = await api<QuemVe>(`/api/sistema-mudancas/quem-ve/${props.userId}`, { method: 'PUT', body: { ver: mudancas.ver } })
      Object.assign(mudancas, { ver: r.ver === true, antes: r.ver === true })
      emit('mudou')
    }
    emit('fechar')
  } catch (e: any) {
    if (String(e?.data?.detail?.code).startsWith('nome_')) recusarNome(erroDaApi(e))
    else if (!(await avisarImobilizado(e))) {
      erro.value = e?.data?.detail?.code === 'equipe_inexistente' ? 'Essa equipe não existe mais em Cadastros › Venda › Equipe.' : erroDaApi(e)
    }
  } finally {
    salvando.value = false
  }
}

function fechar() {
  if (!salvando.value && !imob.enviando) emit('fechar')
}
// Clicar no fundo fecha a janela; com uma lista aberta, só a lista. Vale onde o clique começou:
// selecionar o texto de um campo e soltar o mouse fora dele não fecha nada.
let comecouNoFundo = false
function apertar(e: Event) {
  comecouNoFundo = e.target === e.currentTarget && !document.querySelector('[data-caixas-menu]')
}

onMounted(async () => {
  void carregarEquipes()
  void carregarMarketing()
  try {
    const [u, lista, listaCentros] = await Promise.all([
      api<UserDetail>(`/api/users/${props.userId}`),
      api<ListaDeGrupos>('/api/acesso/grupos'),
      api<Centro[]>('/api/centros-custo').catch(() => null),
    ])
    if (descartado) return
    user.value = u
    grupos.value = lista.grupos
    centros.value = Array.isArray(listaCentros) ? listaCentros.map((c) => ({ id: String(c.id), nome: String(c.nome) })) : null
    resetForm()
    await carregarMudancas()
  } catch (e) {
    if (!descartado) erro.value = erroDaApi(e, 'Não consegui abrir esta pessoa.')
  } finally {
    if (!descartado) carregando.value = false
  }
})
onBeforeUnmount(() => { descartado = true })

const CAMPO = 'mt-1 h-8 w-full rounded border border-input bg-background px-2 text-sm'
const SECAO = 'text-xs font-semibold uppercase tracking-wider text-muted-foreground'
const LOGINS = [['tuta', 'Tuta'], ['upseller', 'UpSeller'], ['adspower', 'AdsPower'], ['threema', 'Threema']] as const
</script>

<template>
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
    role="dialog"
    aria-modal="true"
    :aria-label="`Editar ${user?.name || 'usuário'}`"
    data-usuario-editar
    @pointerdown="apertar"
    @click.self="comecouNoFundo && fechar()"
  >
    <form class="flex max-h-[92vh] w-full max-w-3xl flex-col rounded-lg border bg-background shadow-lg" @submit.prevent="salvar()">
      <div class="flex items-center justify-between gap-3 border-b px-5 py-4">
        <h2 class="min-w-0 truncate font-semibold" data-usuario-titulo>{{ user ? user.name || '—' : 'Usuário' }}</h2>
        <button type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>

      <p v-if="carregando" class="flex items-center gap-2 px-5 py-8 text-sm text-muted-foreground"><Loader2 class="size-4 animate-spin" /> Carregando…</p>
      <div v-else-if="user" class="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
        <section class="space-y-2" data-secao="grupos">
          <h3 :class="SECAO">Grupos</h3>
          <UsuarioCaixas v-model="form.grupos" chave="grupos" rotulo="Grupos" :opcoes="opcoesGrupos" :travado="isAdminUser ? PAPEIS.admin : undefined" />
        </section>

        <section class="space-y-2" data-secao="dados">
          <h3 :class="SECAO">Dados</h3>
          <div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label class="block text-xs">Nome *
              <input ref="campoNome" v-model="form.name" type="text" maxlength="255" autocomplete="off" :class="CAMPO" :aria-invalid="!!erroNome" data-campo="nome" />
              <span v-if="erroNome" role="alert" class="mt-1 block text-destructive" data-erro="nome">{{ erroNome }}</span>
            </label>
            <label class="block text-xs">Status
              <select v-model="form.status" :class="CAMPO" data-campo="status">
                <option v-for="(nome, valor) in STATUS" :key="valor" :value="valor">{{ nome }}</option>
              </select>
            </label>
            <label v-for="[chave, nome] in LOGINS" :key="chave" class="block text-xs">{{ nome }}
              <input v-model="form[chave]" type="text" autocomplete="off" :placeholder="chave === 'threema' ? 'ex. CDSA84BZ' : undefined" :class="CAMPO" :data-campo="chave" />
            </label>
          </div>
        </section>

        <section class="space-y-2" data-secao="contas">
          <h3 :class="SECAO">Contas</h3>
          <div class="text-xs">Equipes
            <UsuarioCaixas v-model="form.sales_teams" chave="equipes" rotulo="Equipes" :opcoes="opcoesEquipes" todas="Todas as equipes" :travado="isAdminUser ? 'Todas as equipes' : undefined" />
          </div>
        </section>

        <section class="space-y-2" data-secao="produtos">
          <h3 :class="SECAO">Produtos</h3>
          <div class="text-xs">Centros de custo
            <UsuarioCaixas v-model="form.centros_custo" chave="centros" rotulo="Centros de custo" :opcoes="opcoesCentros" todas="Todos os centros" :travado="isAdminUser ? 'Todos os centros' : centros ? undefined : 'Não carregou'" />
          </div>
        </section>

        <section class="space-y-2" data-secao="estoque">
          <h3 :class="SECAO">Estoque</h3>
          <div class="text-xs">Tags de envio
            <UsuarioCaixas v-model="form.stock_tags" chave="tags" rotulo="Tags de envio" :opcoes="opcoesTags" todas="Todas as tags" :travado="isAdminUser ? 'Todas as tags' : undefined" />
          </div>
        </section>

        <section class="space-y-2" data-secao="marketing">
          <h3 :class="SECAO">Marketing</h3>
          <div class="text-xs">Equipes de marketing
            <UsuarioCaixas v-model="form.marketing_teams" chave="marketing" rotulo="Equipes de marketing" :opcoes="opcoesMarketing" :todas="marketingUsadas ? 'Todas as equipes' : undefined" :travado="isAdminUser ? 'Todas as equipes' : undefined" :adicionar-ate="64" @adicionar="adicionarMarketing" />
          </div>
        </section>

        <!-- 18/12/2026: a caixinha da tela Mudanças do administrador (só os aprovadores veem e mudam). -->
        <section v-if="mostraMudancas" class="space-y-1" data-secao="mudancas">
          <h3 :class="SECAO">Mudanças</h3>
          <label class="inline-flex items-center gap-2 text-xs" :title="mudancas.aprova ? 'Aprova as mudanças: já vê a tela' : undefined">
            <input v-model="mudancas.ver" type="checkbox" class="size-4 accent-primary" :disabled="mudancas.aprova || salvando" data-campo="mudancas-ver" />
            Ver
          </label>
          <p class="text-xs text-muted-foreground" data-dica="mudancas">{{ mudancas.aprova ? 'Aprova as mudanças: já vê a tela.' : 'Só ver a lista e o detalhe; aprovar, recusar e cancelar a aprovação continuam só dos aprovadores.' }}</p>
        </section>

        <!-- A de outro administrador só ele troca (o servidor recusa): sem a seção. -->
        <section v-if="ehGerente || canSetPassword" class="space-y-2" data-secao="senha">
          <h3 :class="SECAO">Senha de acesso</h3>
          <p v-if="ehGerente" class="text-xs text-muted-foreground" data-senha-gerente>É um gerente do OpenBot e não entra por esta tela: a senha dele fica em Cadastros › Usuários › Tarefas › Gerentes do OpenBot.</p>
          <div v-else class="flex items-center gap-2">
            <input v-bind="CAMPO_DA_SENHA_NOVA" :value="newPassword" type="text" autocomplete="new-password" aria-label="Senha de acesso" :placeholder="SENHA_LETRAS_E_NUMEROS" class="h-8 min-w-0 flex-1 rounded border border-input bg-background px-2 text-sm sm:max-w-[14rem]" data-campo="senha" @input="newPassword = campoDaSenha($event)" @keydown.enter.prevent="setPassword" />
            <button type="button" class="btn btn-sm h-8 py-0" :disabled="settingPassword || !!faltaNaSenha(newPassword)" data-acao="senha" @click="setPassword">
              {{ settingPassword ? 'Salvando…' : user.has_password ? 'Trocar senha' : 'Definir senha' }}
            </button>
          </div>
          <p v-if="passwordMsg" class="text-xs" role="status">{{ passwordMsg }}</p>
          <p v-else-if="!ehGerente" class="text-xs text-muted-foreground" data-dica="senha">{{ DICA_DA_SENHA }}</p>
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
          {{ user.name || 'A pessoa' }} é responsável por {{ imob.itens.length }}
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
