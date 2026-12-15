// Run from apps/web: node tests/atendimento-caixa-plataforma-m879.cjs
// M-879 (o dono, 14/12/2026): Atendimento › Caixa. "Preciso que tire nas contas o nome da plataforma, pois
// ela já é exibida na frente da conta por um símbolo." "Tire o botão zerar não lidas. você consegue continuar
// filtrando a plataforma, pois o símbolo indica qual plataforma está usando." A coluna DE VERDADE
// (components/AtendimentoCaixaOrigens.vue) montada num DOM do jsdom, com cliques; dados FALSOS no formato do
// /resumo. Trava:
//  - V (`filtroDasConversas`): tudo marcado = ''; só ML = ML + Instagram, Facebook, sites e WhatsApp; nada
//    marcado = só as quatro (nunca ''); "presencial" (que a lista recusa com 422) nunca entra;
//  - a coluna sem o título da plataforma, as contas coladas na mesma ordem, com o símbolo na frente;
//  - "Todas" = V: aceso nele, o clique volta para ele; conta, rede, site e WhatsApp continuam escolhendo só ela;
//  - V vale quando as caixinhas mudam ou quando a coluna aparece — nunca na releitura de 30 s —, e o filtro
//    antigo de um título clicado vira V;
//  - na Caixa Humano e no celular ele não vale (a página);
//  - o "Zerar não lidas" saiu.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const raiz = path.resolve(__dirname, '..')
const ler = (rel) => fs.readFileSync(path.join(raiz, rel), 'utf8')
const transpile = (fonte) => ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const sfc = (rel) => {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  return descriptor
}
const rodar = (codigo, globais = {}) => {
  const exp = {}
  new Function('exports', 'require', ...Object.keys(globais), transpile(codigo))(exp, requerer, ...Object.values(globais))
  return exp
}
const NOMES = { ml: 'ML', shopee: 'Shopee', amazon: 'Amazon', aliexpress: 'AliExpress', temu: 'Temu', tiktok: 'TikTok', shein: 'Shein', magalu: 'Magalu', carrefour: 'Carrefour', netshoes: 'Netshoes', site: 'Site' }
const CADASTRO = Object.keys(NOMES)
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/composables/usePlataformas') return { usePlataformas: () => ({ lista: () => CADASTRO.map((codigo, i) => ({ codigo, nome: NOMES[codigo], ordem: i + 1, simbolo: '' })), nome: (c) => NOMES[c] || c }) }
  if (!nome.startsWith('~/')) return require(nome)
  const rel = nome.slice(2)
  if (!libs.has(nome)) libs.set(nome, rodar(/\.vue$/.test(rel) ? sfc(rel).script?.content || '' : ler(`${rel}.ts`)))
  return libs.get(nome)
}
const ARQUIVO = 'components/AtendimentoCaixaOrigens.vue'
const C = rodar(compileScript(sfc(ARQUIVO), { id: ARQUIVO, inlineTemplate: true }).content, { computed: Vue.computed })
const COLUNA = C.default

// ------------------------------------------------ os dados (contas e números inventados)
const ML = ['atlas', 'fiore', 'forpaper', 'kfa', 'marquezini', 'poofy', 'poofy bp']
const conta = (account_name, plataforma, o = {}) => ({ id: `${plataforma}-${account_name.replace(/ /g, '_')}`, account_name, plataforma, sales_team: 1, arquivada: false, nao_lidas_duoke: 0, ...o })
// Fora de ordem de propósito: a coluna ordena.
const CONTAS = [
  ...[...ML].reverse().map((n) => conta(n, 'ml')),
  conta('kia', 'shopee'), conta('agil', 'shopee'), conta('vita', 'aliexpress'), conta('poofy', 'amazon'),
  conta('Temu Um', 'temu'), conta('jlas', 'netshoes'), conta('balcao', 'presencial'),
]
const loja = (o) => ({ integration_id: null, aguardando: 0, vencidas: 0, nao_lidas_duoke: 0, ...o })
const RESUMO = {
  plataformas: [], flags: {}, canais: [],
  lojas: [
    ...ML.map((n) => loja({ integration_id: `i-ml-${n}`, store_info_id: conta(n, 'ml').id, plataforma: 'ml', conta: n, nao_lidas_duoke: 1 })),
    loja({ integration_id: 'i-sh-kia', store_info_id: 'shopee-kia', plataforma: 'shopee', conta: 'kia', nao_lidas_duoke: 2 }),
    // A Temu sem integração (a do robô): o clique dela filtra só a plataforma.
    loja({ store_info_id: 'temu-Temu_Um', plataforma: 'temu', conta: 'Temu Um', nao_lidas_duoke: 1 }),
    loja({ rede_social_id: 'r-ig', plataforma: 'instagram', conta: 'charlots' }),
    loja({ externo_ref: 'site:uranyx', plataforma: 'site', conta: 'Uranyx' }),
    loja({ externo_ref: 'zap:pn1', plataforma: 'whatsapp', conta: 'poofy' }),
  ],
  contas: CONTAS,
  redes: [{ marca_id: 'm-ch', marca: 'charlots', rede: 'instagram', rede_nome: 'Instagram', simbolo: null, rede_social_id: 'r-ig', rede_social_ids: ['r-ig'], ligado: true, nao_lidas_duoke: 0 }],
  sites: [{ email: 'sac@uranyx.com.br', marca_id: 'm-ur', marca: 'uranyx', caixa: 'sac', ligado: true, externo_ref: 'site:uranyx', nao_lidas_duoke: 0 }],
  whatsapp: [{ id: 'z1', telefone: '11900000001', final: '0001', nome: 'poofy', simbolo: null, marca_logo_url: null, marca_logo_fundo: null, ligado: true, canal_id: 'cn1', externo_ref: 'zap:pn1', nao_lidas_duoke: 0 }],
}
const OPCOES = C.opcoesDePlataforma(CONTAS, (c) => NOMES[c] || c).map((o) => o.valor)
// O que fica DESMARCADO para sobrar só o que se pede.
const so = (...c) => OPCOES.filter((x) => !c.includes(x))
const layout = (desmarcadas = [], o = {}) => ({ ...C.layoutPadrao(), filtros: { contas: desmarcadas }, ...o })
const V = (desmarcadas, contas = CONTAS, cadastro = CADASTRO) => C.filtroDasConversas(contas, layout(desmarcadas), cadastro)
const conj = (v) => v.split(',').sort()
const FORA = ['facebook', 'instagram', 'site', 'whatsapp']
const filtros = (o = {}) => ({ plataforma: '', integration_id: '', canal: '', filtro: 'todas', q: '', externo_ref: '', rede_social_id: '', plataforma_topo: '', ...o })
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()
const esperar = async () => { for (let i = 0; i < 4; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }

// A coluna com a página de mentira em volta: `todas` = o V das caixinhas, como a página passa.
async function montar(o = {}) {
  const st = Vue.reactive({
    resumo: RESUMO, layout: layout(), blocos: ['contas', 'redes', 'sites', 'whatsapp'], emails: [], gruposEmail: [], sitesEmail: [],
    diasEmail: 30, filtros: filtros(), emailsAbertos: [], gruposAbertos: [], recolhida: false, emailAberto: null, naTela: true, ...o,
  })
  const mudancas = []
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({
    render: () => Vue.h(COLUNA, {
      ...st, todas: C.filtroDasConversas(st.resumo.contas, st.layout, CADASTRO),
      'onUpdate:filtros': (v) => { mudancas.push(v); st.filtros = v }, 'onUpdate:recolhida': (v) => { st.recolhida = v },
      'onUpdate:emailsAbertos': (v) => { st.emailsAbertos = v }, 'onUpdate:gruposAbertos': (v) => { st.gruposAbertos = v },
    }),
  })
  app.config.warnHandler = (m) => { if (/Duplicate keys/.test(m)) throw new Error(m) }
  const marca = (attr) => ({ props: ['plataforma', 'tamanho'], render() { return Vue.h('span', { [attr]: this.plataforma }) } })
  app.component('AtendimentoIconePlataforma', marca('data-icone'))
  app.component('PlataformaSimbolo', marca('data-simbolo'))
  app.component('AtendimentoLojaGrupoEmails', { render: () => Vue.h('div') })
  app.mount(el)
  await esperar()
  const linha = (chave) => el.querySelector(`[data-linha="${chave}"]`)
  const clicar = async (no) => { assert.ok(no, 'achou o alvo do clique'); no.click(); await esperar() }
  const acesas = () => [...el.querySelectorAll('[data-linha] > button[aria-pressed="true"]')].map((b) => b.parentElement.dataset.linha)
  const todasAceso = () => el.querySelector('[data-lojas-todas]').getAttribute('aria-pressed') === 'true'
  const trocarLayout = async (l) => { st.layout = l; await esperar() }
  return { el, st, app, linha, clicar, acesas, todasAceso, trocarLayout, mudancas }
}

;(async () => {
  // ═══════════════════════════════════════════ 1) V
  {
    assert.equal(V([]), '', 'tudo marcado: sem filtro')
    assert.equal(C.filtroDasConversas(CONTAS, C.layoutPadrao(), CADASTRO), '', 'Layout novo, sem escolha nenhuma')
    assert.equal(V(['kwai']), '', 'caixinha de uma plataforma que não existe mais não é filtro')
    assert.deepEqual(conj(V(so('ml'))), [...FORA, 'ml'].sort(), 'só ML: ML + Redes, Sites e WhatsApp')
    assert.deepEqual(conj(V(so())), FORA, 'nada marcado: só Redes, Sites e WhatsApp (nunca todas)')
    assert.deepEqual(conj(V(['netshoes'])), ['aliexpress', 'amazon', 'ml', 'shopee', 'temu', ...FORA].sort(), 'só a Netshoes desmarcada')
    assert.deepEqual(conj(V(so('netshoes'))), [...FORA, 'netshoes'].sort(), 'a Netshoes a lista aceita (vazia)')
    // "presencial" é opção do botão, mas a lista recusa (422): nunca vai; sozinha, não filtra a conversa de ninguém.
    for (const d of [['shopee'], so('presencial'), so('ml', 'presencial')]) assert.doesNotMatch(V(d), /presencial/)
    assert.equal(V(['presencial']), '')
    // Código fora do cadastro de Plataforma também fica fora; incluído no cadastro, entra.
    const comNova = [...CONTAS, conta('nova', 'novaloja')]
    assert.doesNotMatch(V(['shopee'], comNova), /novaloja/)
    assert.match(V(['shopee'], comNova, [...CADASTRO, 'novaloja']), /novaloja/)
    // Uma conta de plataforma "site" no Cadastro: aí o Site é caixinha do botão e segue ela.
    const comSite = [...CONTAS, conta('loja propria', 'site')]
    assert.deepEqual(conj(V([...so('ml'), 'site'], comSite)), ['facebook', 'instagram', 'ml', 'whatsapp'])
    const todasDeFora = ['instagram', 'facebook', 'site', 'whatsapp'].map((p) => conta('x', p))
    assert.notEqual(C.filtroDasConversas(todasDeFora, layout(FORA), CADASTRO.concat(FORA)), '', 'nem aí vira todas')
    // O texto não depende da ordem em que o /resumo veio (a releitura não troca o filtro à toa).
    assert.equal(V(['shopee'], [...CONTAS].reverse()), V(['shopee']))
    // A lista do servidor aceita as quatro e a Netshoes (routers/atendimento.py, `plataforma_invalida`).
    const constantes = fs.readFileSync(path.resolve(raiz, '../api/app/services/atendimento/constantes.py'), 'utf8')
    assert.match(constantes, /PLATAFORMAS_EXTERNAS = \(PLATAFORMA_SITE, \*PLATAFORMAS_REDE, PLATAFORMA_WHATSAPP\)/)
    assert.match(constantes, /PLATAFORMAS_LISTA = \(\*PLATAFORMAS_CAIXA, \*PLATAFORMAS_EXTERNAS, PLATAFORMA_NETSHOES\)/)
  }

  // ═══════════════════════════════════════════ 2) a coluna sem o título da plataforma
  {
    const t = await montar()
    const contas = t.el.querySelector('[data-bloco="contas"]')
    assert.deepEqual([...contas.querySelectorAll('[data-grupo]')].map((x) => x.dataset.grupo), [], 'nenhum título de plataforma')
    assert.deepEqual([...t.el.querySelectorAll('[data-titulo-bloco]')].map(texto), ['Contas', 'Redes sociais', 'Sites', 'WhatsApp'], 'os títulos dos tipos ficam')
    // A ordem de antes: plataforma A–Z pelo nome (AliExpress, Amazon, ML, Netshoes, presencial, Shopee, Temu), conta A–Z.
    const linhas = [...contas.querySelectorAll('[data-linha]')]
    assert.deepEqual(linhas.map((l) => l.dataset.linha.slice(6)), ['aliexpress-vita', 'amazon-poofy', ...ML.map((n) => conta(n, 'ml').id), 'netshoes-jlas', 'presencial-balcao', 'shopee-agil', 'shopee-kia', 'temu-Temu_Um'])
    // Coladas: as linhas são irmãs seguidas, sem nada no meio; o símbolo vem antes do nome.
    const filhos = [...linhas[0].parentElement.parentElement.children].filter((x) => x.querySelector('[data-linha]'))
    for (let i = 1; i < filhos.length; i++) assert.equal(filhos[i].previousElementSibling, filhos[i - 1], 'nada entre uma conta e a outra')
    assert.equal(linhas[0].querySelector('button').firstElementChild.dataset.simbolo, 'aliexpress')
    assert.match(linhas[0].querySelector('button').title, /^AliExpress · vita\n/, 'a dica da linha igual')
    // O "Sem conta" continua com o título dele.
    t.st.resumo = { ...RESUMO, lojas: [...RESUMO.lojas, loja({ integration_id: 'i-x', plataforma: 'shopee', conta: 'sem cadastro' })] }
    await esperar()
    assert.deepEqual([...t.el.querySelectorAll('[data-grupo]')].map((x) => [x.dataset.grupo, texto(x)]), [['sem_conta', 'Sem conta']])
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 3) o botão filtra as conversas
  {
    const t = await montar()
    assert.equal(t.mudancas.length, 0, 'tudo marcado: a coluna aparece sem mexer no filtro')
    assert.ok(t.todasAceso())
    // Escolheu uma conta da Shopee e deixou só o ML no Plataforma: V no lugar dela.
    await t.clicar(t.linha('conta:shopee-kia').querySelector('button'))
    assert.deepEqual(t.st.filtros, filtros({ plataforma: 'shopee', integration_id: 'i-sh-kia' }))
    await t.trocarLayout(layout(so('ml')))
    assert.deepEqual(conj(t.st.filtros.plataforma), [...FORA, 'ml'].sort())
    assert.deepEqual({ ...t.st.filtros, plataforma: '' }, filtros(), 'sem conta, rede, site nem WhatsApp')
    assert.ok(t.todasAceso(), '"Todas" aceso')
    assert.deepEqual(t.acesas(), [], 'e nenhuma linha')
    assert.deepEqual([...t.el.querySelectorAll('[data-bloco="contas"] [data-linha]')].map((l) => l.dataset.linha), ML.map((n) => `conta:${conta(n, 'ml').id}`), 'a coluna com as 7 contas do ML')
    // Uma conta, a rede, o site e o WhatsApp continuam escolhendo só ela.
    for (const [chave, esperado] of [
      ['conta:ml-atlas', { plataforma: 'ml', integration_id: 'i-ml-atlas' }],
      ['rede:m-ch:instagram', { plataforma: 'instagram', rede_social_id: 'r-ig' }],
      ['zap:11900000001', { plataforma: 'whatsapp', externo_ref: 'zap:pn1' }],
    ]) {
      await t.clicar(t.linha(chave).querySelector('button'))
      assert.deepEqual(t.st.filtros, filtros(esperado), chave)
      assert.deepEqual([t.todasAceso(), t.acesas()], [false, [chave]])
    }
    // "Todas" volta para o filtro do botão (não para todas as plataformas).
    await t.clicar(t.el.querySelector('[data-lojas-todas]'))
    assert.deepEqual(t.st.filtros, filtros({ plataforma: V(so('ml')) }))
    assert.ok(t.todasAceso())
    // Marcar todas: sem filtro de novo.
    await t.trocarLayout(layout([]))
    assert.deepEqual(t.st.filtros, filtros())
    // Limpar (nada marcado): só Redes, Sites e WhatsApp.
    await t.trocarLayout(layout(so()))
    assert.deepEqual(conj(t.st.filtros.plataforma), FORA)
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 4) quando vale: caixinha ou coluna nova, nunca a releitura
  {
    const t = await montar({ layout: layout(so('ml', 'shopee')), filtros: filtros({ plataforma: V(so('ml', 'shopee')) }) })
    assert.equal(t.mudancas.length, 0, 'F5 com o filtro do botão guardado: nada a fazer')
    await t.clicar(t.linha('conta:ml-kfa').querySelector('button'))
    const daConta = filtros({ plataforma: 'ml', integration_id: 'i-ml-kfa' })
    assert.deepEqual(t.st.filtros, daConta)
    // A releitura de 30 s (outro /resumo, os mesmos dados) e outra caixinha (Equipe) não mexem na escolha.
    t.st.resumo = JSON.parse(JSON.stringify(RESUMO))
    await esperar()
    await t.trocarLayout({ ...t.st.layout, filtros: { ...t.st.layout.filtros, equipe: ['2'] } })
    assert.deepEqual(t.st.filtros, daConta, 'a conta escolhida fica')
    // Entrou uma conta de plataforma nova (marcada): o texto muda, mas ninguém mexeu na caixinha.
    const comMagalu = { ...RESUMO, contas: [...CONTAS, conta('nova', 'magalu')] }
    t.st.resumo = comMagalu
    await esperar()
    assert.deepEqual(t.st.filtros, daConta, 'só os dados mudaram: a conta escolhida fica')
    // Em "Todas", o filtro acompanha a plataforma nova.
    await t.clicar(t.el.querySelector('[data-lojas-todas]'))
    assert.match(t.st.filtros.plataforma, /magalu/)
    t.st.resumo = { ...RESUMO, contas: [...comMagalu.contas, conta('nova2', 'shein')] }
    await esperar()
    assert.match(t.st.filtros.plataforma, /shein/)
    assert.ok(t.todasAceso())
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 5) o filtro antigo guardado, ao abrir a página
  {
    const abrir = async (o) => {
      const t = await montar(o)
      const f = t.st.filtros
      t.app.unmount()
      return f
    }
    assert.deepEqual(await abrir({ filtros: filtros({ plataforma: 'shopee' }) }), filtros(), 'o clique num título antes da mudança: vale V (aqui, todas)')
    assert.deepEqual(await abrir({ layout: layout(so('ml')), filtros: filtros({ plataforma: 'ml' }) }), filtros({ plataforma: V(so('ml')) }))
    assert.deepEqual(await abrir({ layout: layout(so('ml')) }), filtros({ plataforma: V(so('ml')) }), 'caixinha marcada antes da mudança, sem filtro guardado')
    // O que acende uma linha fica: a conta, o site (o e-mail dele, mesmo fechado) e a loja só de plataforma.
    for (const f of [{ plataforma: 'ml', integration_id: 'i-ml-kfa' }, { plataforma: 'site', externo_ref: 'site:uranyx' }, { plataforma: 'temu' }]) {
      assert.deepEqual(await abrir({ filtros: filtros(f) }), filtros(f), JSON.stringify(f))
    }
    // A conta que o Plataforma esconde não acende linha nenhuma.
    assert.deepEqual(await abrir({ layout: layout(so('ml')), filtros: filtros({ plataforma: 'shopee', integration_id: 'i-sh-kia' }) }), filtros({ plataforma: V(so('ml')) }))
    // O do menu PLATAFORMA (plataforma_topo) fica.
    const doMenu = filtros({ plataforma: 'shopee', plataforma_topo: 'shopee' })
    assert.deepEqual(await abrir({ filtros: doMenu }), doMenu)
    // Sem a coluna à mostra (celular), nada; a tela cresceu, vale.
    const t = await montar({ naTela: false, layout: layout(so('ml')), filtros: filtros({ plataforma: 'shopee' }) })
    await t.trocarLayout(layout(so('ml', 'shopee')))
    assert.deepEqual(t.mudancas, [])
    t.st.naTela = true
    await esperar()
    assert.deepEqual(t.st.filtros, filtros({ plataforma: V(so('ml', 'shopee')) }))
    t.app.unmount()
    // "Todas" aceso com uma plataforma só: a linha só de plataforma não acende junto.
    const u = await montar({ filtros: filtros({ plataforma: 'temu' }) })
    assert.deepEqual([u.todasAceso(), u.acesas()], [false, ['conta:temu-Temu_Um']])
    u.app.unmount()
    const so1 = { ...RESUMO, contas: [...CONTAS, ...FORA.map((p) => conta('x', p))] }
    const w = await montar({ resumo: so1, layout: layout([...so('temu'), ...FORA]), filtros: filtros({ plataforma: 'temu' }) })
    assert.deepEqual([w.todasAceso(), w.acesas()], [true, []])
    w.app.unmount()
  }

  // ═══════════════════════════════════════════ 6) a página: Caixa Humano e celular
  const pagina = ler('pages/atendimento.vue')
  {
    const corte = (de, ate) => { const i = pagina.indexOf(de); const j = pagina.indexOf(ate, i); assert.ok(i > 0 && j > i, `achou ${de}`); return pagina.slice(i, j) }
    const trecho = corte('// ─── o botão Plataforma filtra as conversas (M-879', '</script>')
    const fazer = (o = {}) => {
      const st = { aba: Vue.ref('caixa'), largura: Vue.ref(true), resumo: Vue.ref(RESUMO), caixaLayout: Vue.ref(layout(so('ml'))), filtros: Vue.ref(filtros()), ...o }
      const globais = {
        computed: Vue.computed, watch: Vue.watch, resumo: st.resumo, caixaLayout: st.caixaLayout, filtros: st.filtros, aba: st.aba,
        barraDeLojasNaTela: st.largura, emHumano: Vue.computed(() => st.aba.value === 'humano'),
        caixaPorOrigem: Vue.computed(() => st.aba.value === 'caixa' && C.temCaixaPorOrigem(st.resumo.value)),
        plataformasDoCadastro: () => CADASTRO.map((codigo) => ({ codigo })), filtroDasConversas: C.filtroDasConversas, ehTodas: C.ehTodas, filtrosDeTodas: C.filtrosDeTodas,
      }
      return { ...st, ...rodar(`${trecho}\nexport { plataformaDeTodas }`, globais) }
    }
    const soMl = filtros({ plataforma: V(so('ml')), filtro: 'aguardando', q: 'maria' })
    // Caixa → Caixa Humano: o filtro do botão volta a vazio (a aba e a busca ficam); voltou, vale de novo.
    let p = fazer({ filtros: Vue.ref(soMl) })
    assert.equal(p.plataformaDeTodas.value, V(so('ml')))
    p.aba.value = 'humano'
    await esperar()
    assert.deepEqual(p.filtros.value, { ...soMl, plataforma: '' })
    p.aba.value = 'caixa'
    await esperar()
    assert.deepEqual(p.filtros.value, soMl)
    // Pela aba E-mail no meio: não mexe; e chegando na Caixa Humano por ela, limpa.
    p.aba.value = 'mail'
    await esperar()
    assert.deepEqual(p.filtros.value, soMl)
    p.aba.value = 'humano'
    await esperar()
    assert.equal(p.filtros.value.plataforma, '')
    // A conta escolhida vai junto para a Caixa Humano e volta (a coluna confere se ela está à mostra).
    const daConta = filtros({ plataforma: 'ml', integration_id: 'i-ml-kfa' })
    p = fazer({ filtros: Vue.ref(daConta) })
    p.aba.value = 'humano'
    await esperar()
    p.aba.value = 'caixa'
    await esperar()
    assert.deepEqual(p.filtros.value, daConta)
    // O escolhido no menu da Caixa Humano (plataforma_topo) também.
    p.aba.value = 'humano'
    await esperar()
    p.filtros.value = filtros({ plataforma: 'shopee', plataforma_topo: 'shopee' })
    p.aba.value = 'caixa'
    await esperar()
    assert.equal(p.filtros.value.plataforma, 'shopee')
    // No celular: o V guardado sai quando o /resumo chega, e a tela estreita tira.
    p = fazer({ largura: Vue.ref(false), resumo: Vue.ref(null), filtros: Vue.ref(soMl) })
    await esperar()
    assert.deepEqual(p.filtros.value, soMl)
    p.resumo.value = RESUMO
    await esperar()
    assert.equal(p.filtros.value.plataforma, '', 'no celular o filtro do botão não vale')
    p.largura.value = true
    await esperar()
    assert.equal(p.filtros.value.plataforma, V(so('ml')), 'a tela cresceu: vale')
    p.largura.value = false
    await esperar()
    assert.equal(p.filtros.value.plataforma, '')
    // Tudo marcado: nada muda em nenhuma troca.
    p = fazer({ caixaLayout: Vue.ref(layout()), filtros: Vue.ref(filtros({ q: 'x' })) })
    for (const a of ['humano', 'caixa']) { p.aba.value = a; await esperar(); assert.deepEqual(p.filtros.value, filtros({ q: 'x' })) }
    // A coluna recebe o V e se está à mostra.
    const coluna = corte('<AtendimentoCaixaOrigens', '/>')
    assert.match(coluna, /:todas="plataformaDeTodas"/)
    assert.match(coluna, /:na-tela="barraDeLojasNaTela"/)
  }

  // ═══════════════════════════════════════════ 7) saiu o Zerar não lidas; a dica do Plataforma
  {
    assert.doesNotMatch(pagina, /[Zz]erar ?[Nn](ão|ao)?[Ll]?|zerando|zerarErro|data-zerar/, 'sem o Zerar não lidas na página')
    const barra = ler('components/AtendimentoCaixaFiltros.vue')
    assert.match(barra, /rotulo="Plataforma" acao="caixa-plataforma" [^>]*dica="Filtra o bloco Contas e as conversas"/)
    assert.equal((barra.match(/dica="/g) || []).length, 1, 'Conta e Equipe continuam só do bloco Contas')
    assert.match(ler('components/AtendimentoCaixaFiltroBotao.vue'), /:title="dica \|\| \(ligado \?/)
  }
  console.log('atendimento-caixa-plataforma-m879: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
