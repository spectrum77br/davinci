// node tests/conciliacao-gerente-m723.cjs — M-723 (10/12/2026, Prévia 135): a aba "Gerente" da
// Conciliação (Tarefas e Resumo, a mesma tela da Vendas › Gerente) com a lista PRÓPRIA
// (area = 'conciliacao'). O que estas travas protegem:
//  - M-799 (11/12/2026): a 1ª aba da fileira, aberta na entrada, e as demais em A–Z (Extrato do dia,
//    Margem, Pedidos, Resumo); só para quem tem o ver de `conciliacao` (quem só tem a Margem entra
//    na tela, não vê o Gerente e abre no Extrato do dia; o administrador vê);
//  - com o Gerente aceso, nenhuma aba de marketplace acesa e nada da conta (conta X, Melhor Envio,
//    Enviar transações, Sincronizar agora, Recarregar, Excel);
//  - o endereço: ?visao=gerente&gerente=tarefas|resumo (o F5 volta para a sub-aba); o ?visao=resumo
//    continua sendo o Resumo da faixa;
//  - o GerenteArea com area="conciliacao", e a sub-aba escolhida volta pelo v-model:aba;
//  - lib/gerentes.ts: as frases da lista vazia da Conciliação.
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem tem o ver de `conciliacao` não vê mais o Gerente
// e abre na 1ª visão que vê (o Extrato do dia); o ?visao=gerente&gerente=chamados abre a sub-aba Chamados.
// Vue SSR com a API falsa (o molde de conciliacao-rateio-sfc.cjs). Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const compiled = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(compiled.errors, [], `${rel}: template compila`)
  const script = compileScript(descriptor, { id: path.basename(rel) })
  return { descriptor, fonte, filename, render: compiled.code, bindings: script.bindings }
}
const modulo = (rel) => {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(__dirname, rel), 'utf8')))(require, mod, mod.exports)
  return mod.exports
}
const LIB = modulo('../lib/conciliacao.ts')
const DATA = modulo('../lib/date.ts')
const GERENTES = modulo('../lib/gerentes.ts')
// M-764/M-765: a lista de plataformas da tela (o composable de verdade; fora do Nuxt fica a reserva)
const PLAT = modulo('../composables/usePlataformas.ts')

const icone = (nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) })
function renderDe(sfcx) {
  const compilado = {}
  new Function('exports', 'require', transpile(sfcx.render))(compilado, require)
  return compilado.render
}
function nomesDoSetup(sfcx) {
  return Object.keys(sfcx.bindings).filter((n) => new RegExp(`^(?:const|let|function|async function) ${n}\\b`, 'm').test(sfcx.descriptor.scriptSetup.content))
}
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
function setupDe(sfcx, params) {
  const src = sfcx.descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
  const nomes = Object.keys(params)
  return new AsyncFunction(...nomes, transpile(src, ts.ModuleKind.ESNext) + `\nreturn { ${nomesDoSetup(sfcx).join(', ')} }`)(...nomes.map((n) => params[n]))
}
const semComentarios = (h) => h.replace(/<!--[\s\S]*?-->/g, '')
const esperar = () => new Promise((r) => setTimeout(r, 0))
const assentar = async () => { for (let i = 0; i < 4; i++) await esperar() }

// O GerenteArea vira uma marca com as props que recebeu.
async function html(sfcx, estado) {
  const app = Vue.createSSRApp({ setup: () => estado, render: renderDe(sfcx) })
  app.config.warnHandler = () => {}
  for (const nome of new Set([...sfcx.descriptor.template.content.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) {
    if (nome === 'GerenteArea') {
      app.component(nome, { props: ['area', 'aba'], setup: (p) => () => Vue.h('div', { 'data-stub-gerente': p.area, 'data-aba': p.aba }) })
    } else app.component(nome, icone(nome))
  }
  return semComentarios(await renderToString(app))
}

const paginaSfc = sfc('../pages/conciliacao.vue')
const LOJA = (conta, platform) => ({ conta, integration_id: `int-${conta}`, platform, inicio: '2026-10-24', ultimo_extrato_em: null, ultimo_fatura_em: null, ultimo_recalculo_em: null, ultimo_erro: null })
// M-764: só aparece a aba da plataforma com loja
const LOJAS = [LOJA('Loja A', 'ml'), LOJA('Loja S', 'shopee'), LOJA('Loja Z', 'amazon'), LOJA('Loja T', 'tiktok')]
const VAZIO = { itens: [], total: 0, resumo: { pedidos: 0, vendido: 0, tarifas_frete: 0, previsto: 0, recebido: 0, diferenca: 0, custo: 0, reembolso: 0, sobrou: 0, margem: null, liberados: 0, rateio: 0, com_rateio: 0, por_situacao: {}, por_etapa: {} } }

const QUEM = {
  conciliacao: { role: 'user', permissions: { conciliacao: { view: true, edit: true } } },
  soMargem: { role: 'user', permissions: { margem: { view: true } } },
  admin: { role: 'admin', permissions: {} },
}

async function montar({ user = QUEM.conciliacao, query = {} } = {}) {
  const chamadas = []
  const enderecos = []
  const perms = user.role === 'admin' ? null : user.permissions
  const estado = await setupDe(paginaSfc, {
    ...LIB,
    isoDateBrt: DATA.isoDateBrt,
    podeVerGerente: GERENTES.podeVerGerente, usePlataformas: PLAT.usePlataformas,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {},
    definePageMeta: () => {},
    useApi: () => ({
      api: async (url) => {
        chamadas.push(url)
        if (url === '/api/conciliacao/lojas') return structuredClone({ lojas: LOJAS })
        if (url === '/api/conciliacao/pedidos') return structuredClone(VAZIO)
        throw new Error(`rota inesperada: ${url}`)
      },
    }),
    useCan: (recurso, acao) => Vue.ref(perms === null ? true : !!perms?.[recurso]?.[acao]),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    useAuthStore: () => ({ user }),
    useRouter: () => ({ replace: async (r) => { enderecos.push(r.query) }, resolve: () => ({ href: '' }) }),
    useRoute: () => ({ query }),
    confirm: () => true,
  })
  await assentar()
  return { estado, chamadas, enderecos, html: () => html(paginaSfc, { ...LIB, ...estado }) }
}
const abasDaFaixa = (h) => {
  const fileiras = [...h.matchAll(/<div class="abas-padrao">([\s\S]*?)<\/div>/g)].map((m) => m[1])
  return fileiras.map((f) => [...f.matchAll(/<button[^>]*class="aba-padrao( aba-ativa)?[^"]*"[^>]*>\s*([^<]*?)\s*<\/button>/g)].map((b) => `${b[2]}${b[1] ? '*' : ''}`))
}

;(async () => {
  // ---------- lib/gerentes.ts: quem vê e as frases
  {
    assert.equal(GERENTES.ehAreaGerente('conciliacao'), true)
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, o ver de conciliacao via).
    assert.equal(GERENTES.podeVerGerente(QUEM.conciliacao, 'conciliacao'), false, 'o ver de conciliacao não abre mais')
    assert.equal(GERENTES.podeVerGerente({ role: 'user', permissions: { conciliacao: { view: true, edit: true, delete: true }, margem: { view: true } } }, 'conciliacao'), false)
    assert.equal(GERENTES.podeVerGerente(QUEM.soMargem, 'conciliacao'), false, 'quem só tem a Margem não vê')
    assert.equal(GERENTES.podeVerGerente({ role: 'user', permissions: { conciliacao: { view: false, edit: true } } }, 'conciliacao'), false)
    assert.equal(GERENTES.podeVerGerente(QUEM.admin, 'conciliacao'), true)
    assert.equal(GERENTES.podeVerGerente(null, 'conciliacao'), false)
    assert.equal(GERENTES.podeVerGerente({ role: 'user', erp: true }, 'conciliacao'), false, 'o ERP não abre a Conciliação')
    assert.equal(GERENTES.fraseTarefasVazia('conciliacao'), 'Nenhuma tarefa da Conciliação ainda. Use Incluir para criar a primeira.')
    assert.equal(GERENTES.fraseResumoVazio('conciliacao'), 'Nenhuma linha. O resumo aparece quando as tarefas da Conciliação forem feitas.')
    // O Estoque continua como estava.
    assert.equal(GERENTES.fraseTarefasVazia('estoque'), 'Nenhuma tarefa do Estoque ainda. Use Incluir para criar a primeira.')
    // M-823: a sub-aba Chamados da Conciliação: os chamados de origem Conciliação.
    assert.deepEqual(GERENTES.origensDoGerente('conciliacao'), ['conciliacao'])
    console.log('PASS lib/gerentes: Conciliação = só o administrador (M-823); frases')
  }

  // ---------- a faixa (M-799): Gerente 1º e aceso na entrada, as demais em A–Z. M-823 (Eduardo 12/12/2026): o
  // Gerente é só do administrador. Quem não vê o Gerente abre na 1ª visão que pode ver (o Extrato do dia).
  {
    const adm = await montar({ user: QUEM.admin })
    let h = await adm.html()
    assert.deepEqual(abasDaFaixa(h)[1], ['Gerente*', 'Extrato do dia', 'Margem', 'Pedidos', 'Resumo'])
    assert.equal(adm.estado.visao.value, 'gerente', 'a tela abre no Gerente')
    assert.match(h, /<div data-stub-gerente="conciliacao" data-aba="tarefas"><\/div>/)
    // M-823: quem tem o ver de conciliacao (sem a Margem): sem o Gerente, abre no Extrato do dia (até aqui, no Gerente).
    const m = await montar()
    h = await m.html()
    assert.deepEqual(abasDaFaixa(h)[1], ['Extrato do dia*', 'Pedidos', 'Resumo'], 'sem Gerente e sem Margem')
    assert.equal(m.estado.visao.value, 'extrato')
    assert.doesNotMatch(h, /data-stub-gerente/)
    const naoAdm = await montar({ query: { visao: 'gerente', gerente: 'chamados' } })
    assert.equal(naoAdm.estado.visao.value, 'extrato', 'M-823: ?visao=gerente de quem não é administrador cai no Extrato')
    assert.doesNotMatch(await naoAdm.html(), /data-stub-gerente/)
    const margem = await montar({ user: QUEM.soMargem })
    assert.deepEqual(abasDaFaixa(await margem.html())[1], ['Extrato do dia*', 'Margem', 'Pedidos', 'Resumo'], 'só Margem: sem Gerente, abre na 1ª que vê')
    assert.equal(margem.estado.visao.value, 'extrato')
    assert.equal(margem.estado.loja.value, 'Loja A', 'o Extrato abre numa loja')
    // ?visao=gerente de quem não vê: cai na 1ª que pode ver (o Extrato do dia).
    const fora = await montar({ user: QUEM.soMargem, query: { visao: 'gerente', gerente: 'resumo' } })
    assert.equal(fora.estado.visao.value, 'extrato')
    assert.doesNotMatch(await fora.html(), /data-stub-gerente/)
    // ... e com "todas as contas" no endereço, o Extrato vai para a 1ª loja da aba
    const todas = await montar({ user: QUEM.soMargem, query: { visao: 'gerente', loja: 'todas' } })
    assert.equal(todas.estado.visao.value, 'extrato')
    assert.equal(todas.estado.loja.value, 'Loja A')
    const todasSemVisao = await montar({ user: QUEM.soMargem, query: { loja: 'todas' } })
    assert.equal(todasSemVisao.estado.loja.value, 'Loja A', 'sem ?visao=, a entrada no Extrato também não fica em "todas"')
    // Links diretos continuam abrindo a visão pedida.
    for (const v of ['extrato', 'pedidos', 'resumo']) {
      const d = await montar({ query: { visao: v } })
      assert.equal(d.estado.visao.value, v, `?visao=${v}`)
    }
    const mg = await montar({ user: QUEM.admin, query: { visao: 'margem' } })
    assert.equal(mg.estado.visao.value, 'margem')
    const semMg = await montar({ query: { visao: 'margem' } })
    // M-823: a entrada de quem não é administrador é o Extrato do dia (até aqui, o Gerente).
    assert.equal(semMg.estado.visao.value, 'extrato', '?visao=margem de quem não vê a Margem: a entrada (Extrato do dia)')
    console.log('PASS faixa: Gerente 1º e aberto (só o administrador), demais em A–Z; quem não vê o Gerente abre no Extrato')
  }

  // ---------- o Gerente aceso: nada de marketplace nem de conta; o endereço acompanha
  {
    const m = await montar({ user: QUEM.admin })
    m.estado.tab.value = 'amazon'
    await assentar()
    m.estado.visao.value = 'gerente'
    await assentar()
    const h = await m.html()
    const [marketplaces, visoes] = abasDaFaixa(h)
    assert.ok(marketplaces.length >= 4 && marketplaces.every((x) => !x.endsWith('*')), 'nenhum marketplace aceso')
    assert.deepEqual(visoes, ['Gerente*', 'Extrato do dia', 'Margem', 'Pedidos', 'Resumo'])
    assert.match(h, /<div data-stub-gerente="conciliacao" data-aba="tarefas"><\/div>/)
    for (const t of ['Recarregar', 'Excel', 'Sincronizar agora', 'Melhor Envio', 'Enviar transações', 'conta <b>', 'Todas as contas']) {
      assert.ok(!h.includes(t), `sem "${t}" com o Gerente aceso`)
    }
    assert.ok(!/data-stub|ConciliacaoResumo|MargemPainel/.test(h.replace(/data-stub-gerente/g, '')), 'só o Gerente embaixo')
    assert.deepEqual(m.enderecos.at(-1), { visao: 'gerente', gerente: 'tarefas' })
    m.estado.gerenteAba.value = 'resumo'
    await assentar()
    assert.deepEqual(m.enderecos.at(-1), { visao: 'gerente', gerente: 'resumo' })
    assert.match(await m.html(), /data-stub-gerente="conciliacao" data-aba="resumo"/)
    // Sair do Gerente volta ao endereço de antes (sem o ?gerente).
    m.estado.visao.value = 'pedidos'
    await assentar()
    assert.equal(m.enderecos.at(-1).gerente, undefined)
    assert.equal(m.enderecos.at(-1).visao, 'pedidos')
    const hp = await m.html()
    for (const t of ['Recarregar', 'Excel', 'Sincronizar agora', 'Melhor Envio']) assert.ok(hp.includes(t), `"${t}" volta nos Pedidos`)
    assert.ok(abasDaFaixa(hp)[0].some((x) => x === 'Amazon*'), 'e o marketplace aceso')
    console.log('PASS Gerente aceso: sem marketplace e sem conta; ?visao=gerente&gerente=…')
  }

  // ---------- o F5: ?visao=gerente&gerente=resumo volta para lá; ?visao=resumo é o de sempre
  // (M-823: o Gerente, só o administrador.)
  {
    const r = await montar({ user: QUEM.admin, query: { visao: 'gerente', gerente: 'resumo' } })
    assert.equal(r.estado.visao.value, 'gerente')
    assert.equal(r.estado.gerenteAba.value, 'resumo')
    assert.match(await r.html(), /data-stub-gerente="conciliacao" data-aba="resumo"/)
    // M-823: + a sub-aba Chamados (?gerente=chamados).
    const ch = await montar({ user: QUEM.admin, query: { visao: 'gerente', gerente: 'chamados' } })
    assert.equal(ch.estado.gerenteAba.value, 'chamados')
    assert.match(await ch.html(), /data-stub-gerente="conciliacao" data-aba="chamados"/)
    const t = await montar({ user: QUEM.admin, query: { visao: 'gerente', gerente: 'xyz' } })
    assert.equal(t.estado.gerenteAba.value, 'tarefas', 'sub-aba desconhecida: Tarefas')
    const resumo = await montar({ query: { visao: 'resumo' } })
    assert.equal(resumo.estado.visao.value, 'resumo')
    const h = await resumo.html()
    assert.doesNotMatch(h, /data-stub-gerente/)
    assert.match(h, /<conciliacaoresumo|data-icone="ConciliacaoResumo"/i, 'o Resumo da faixa, como antes')
    console.log('PASS F5: ?visao=gerente&gerente=resumo; ?visao=resumo igual')
  }

  // ---------- o template: o GerenteArea com a área e o v-model da sub-aba
  {
    const tpl = paginaSfc.descriptor.template.content
    assert.match(tpl, /<GerenteArea v-if="visao === 'gerente'" v-model:aba="gerenteAba" area="conciliacao" \/>/)
    const g = sfc('../components/GerenteArea.vue').descriptor.scriptSetup.content
    // M-823: a sub-aba é Tarefas | Resumo | Chamados (o tipo SubAba).
    assert.match(g, /type SubAba = 'tarefas' \| 'resumo' \| 'chamados'/)
    assert.match(g, /defineEmits<\{ \(e: 'update:aba', v: SubAba\): void \}>\(\)/)
    assert.match(g, /watch\(escolhida, \(v\) => \{\s*if \(v !== props\.aba\) emit\('update:aba', v\)\s*\}\)/)
    console.log('PASS template: GerenteArea area="conciliacao" v-model:aba')
  }

  // ---------- GerenteArea de verdade: clicar Resumo manda update:aba
  {
    const g = sfc('../components/GerenteArea.vue')
    const emitidos = []
    const props = Vue.reactive({ area: 'conciliacao', aba: 'tarefas' })
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, quem tinha o ver de conciliacao).
    const LIB_G = {
      fraseResumoVazio: GERENTES.fraseResumoVazio, fraseTarefasVazia: GERENTES.fraseTarefasVazia,
      podeVerResumo: GERENTES.podeVerResumo, podeVerTarefas: GERENTES.podeVerTarefas,
      origensDoGerente: GERENTES.origensDoGerente, origensParaAbrir: GERENTES.origensParaAbrir, temChamados: GERENTES.temChamados,
    }
    const s = await setupDe(g, {
      computed: Vue.computed, ref: Vue.ref, watch: Vue.watch,
      defineProps: () => props,
      defineEmits: () => (ev, v) => emitidos.push([ev, v]),
      ...LIB_G,
      useAuthStore: () => ({ user: QUEM.admin }),
      useCentrosDasTarefas: () => Vue.ref([]),
    })
    assert.equal(s.aba.value, 'tarefas')
    s.escolhida.value = 'resumo'
    await Vue.nextTick()
    assert.deepEqual(emitidos, [['update:aba', 'resumo']])
    assert.equal(s.aba.value, 'resumo')
    // O pai devolve o mesmo valor: não manda de novo.
    props.aba = 'resumo'
    await Vue.nextTick()
    assert.deepEqual(emitidos, [['update:aba', 'resumo']])
    // M-823: a sub-aba Chamados também volta pelo update:aba (as origens da Conciliação).
    s.escolhida.value = 'chamados'
    await Vue.nextTick()
    assert.deepEqual(emitidos.at(-1), ['update:aba', 'chamados'])
    assert.equal(s.aba.value, 'chamados')
    assert.deepEqual(s.origens.value, ['conciliacao'])
    assert.deepEqual(s.origensAbrir.value, ['conciliacao'])
    // Quem só tem a Margem e (M-823) quem tem o ver de conciliacao: "Sem acesso ao Gerente." (a página nem mostra a aba).
    for (const user of [QUEM.soMargem, QUEM.conciliacao]) {
      const sem = await setupDe(g, {
        computed: Vue.computed, ref: Vue.ref, watch: Vue.watch,
        defineProps: () => ({ area: 'conciliacao', aba: 'chamados' }), defineEmits: () => () => {},
        ...LIB_G,
        useAuthStore: () => ({ user }), useCentrosDasTarefas: () => Vue.ref([]),
      })
      assert.equal(sem.aba.value, '', JSON.stringify(user))
    }
    console.log('PASS GerenteArea: a sub-aba volta pelo update:aba')
  }
  console.log('conciliacao-gerente-m723: ok')
})().catch((e) => { console.error(e); process.exit(1) })
