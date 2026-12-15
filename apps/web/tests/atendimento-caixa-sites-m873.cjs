// Run from apps/web: node tests/atendimento-caixa-sites-m873.cjs
// M-873 (o dono, 14/12/2026): Atendimento › Caixa › SITES. "Coloque o site e os e-mails todos embaixo dele,
// com uma setinha para expandir e recolher." "deve aparecer somente os que estão com flag atendimento
// ticado. E os e-mails correspondente." A coluna DE VERDADE (components/AtendimentoCaixaOrigens.vue) montada
// num DOM do jsdom, com cliques; dados FALSOS no formato do /resumo e do /email/contagens. Trava:
//  - uma linha por site (a marca marcada), A–Z; começa fechada; a setinha e o nome abrem e fecham;
//  - aberto: TODOS os e-mails da marca, A–Z, recuados, com o globo, o cinza, o número, a dica e o clique de antes;
//  - as caixas SAC/Admin/Laudo no e-mail da caixa SAC (sem ela, no primeiro); a 7buyers (sem leitura no
//    Atendimento) ligada pelo nome da marca; some a linha repetida e a da Makisa;
//  - o número do site = a soma dos e-mails; zero, sem número; todos cinza, o site cinza; "Todas" não muda;
//  - aberto/fechado vai na lista das contas abertas (a que a página guarda no navegador);
//  - Filtrar Sites por marca; a coluna recolhida; a marca desmarcada: o site some e a conversa fica em "Sem conta".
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
const transpile = (fonte) => ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const sfc = (rel) => {
  const { descriptor, errors } = parse(fs.readFileSync(path.join(raiz, rel), 'utf8'), { filename: rel })
  assert.deepEqual(errors, [], rel)
  return descriptor
}
const rodar = (codigo, globais = {}) => {
  const exp = {}
  new Function('exports', 'require', ...Object.keys(globais), transpile(codigo))(exp, requerer, ...Object.values(globais))
  return exp
}
// Dos outros componentes a coluna só usa as funções (o <script> sem setup).
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/composables/usePlataformas') return { usePlataformas: () => ({ lista: () => [], nome: () => null }) }
  if (!nome.startsWith('~/')) return require(nome)
  const rel = nome.slice(2)
  if (!libs.has(nome)) libs.set(nome, rodar(/\.vue$/.test(rel) ? sfc(rel).script?.content || '' : fs.readFileSync(path.join(raiz, `${rel}.ts`), 'utf8')))
  return libs.get(nome)
}
const ARQUIVO = 'components/AtendimentoCaixaOrigens.vue'
const C = rodar(compileScript(sfc(ARQUIVO), { id: ARQUIVO, inlineTemplate: true }).content, { computed: Vue.computed })
const COLUNA = C.default

// ------------------------------------------------ os dados (os do CONFERIR, com números inventados)
const e = (marca_id, marca, email, o = {}) => ({ email, marca_id, marca, caixa: null, ligado: true, externo_ref: `site:${marca}`, nao_lidas_duoke: 0, ...o })
const SITES = [
  // Fora de ordem de propósito: a tela ordena.
  e('m-ur', 'uranyx', 'sac@uranyx.com.br', { caixa: 'sac', nao_lidas_duoke: 1 }),
  e('m-ur', 'uranyx', 'adm@uranyx.com.br'),
  e('m-ur', 'uranyx', 'sac@uranyx.com', { ligado: false, externo_ref: null }),
  e('m-ur', 'uranyx', 'admin@uranyx.com.br', { caixa: 'admin' }),
  e('m-ch', 'charlots', 'sac@poofy.com.br', { caixa: 'sac', ligado: false, externo_ref: null }),
  e('m-ch', 'charlots', 'sac@charlots.com.br', { caixa: 'sac' }),
  e('m-ch', 'charlots', 'adm@charlots.com.br'),
  e('m-7b', '7buyers', 'sac@7buyers.com.br', { caixa: 'sac', ligado: false, externo_ref: null }),
  e('m-7b', '7buyers', 'adm@7buyers.com.br', { ligado: false, externo_ref: null }),
]
const n = (emails, nao_lidas = 0) => ({ emails, abertas: 0, aguardando: 0, total: 0, nao_lidas })
const cx = (...l) => l.map((chave) => ({ chave, rotulo: { sac: 'SAC', admin: 'Admin', laudo: 'Laudo' }[chave] }))
const NA_BARRA = [
  { site: 'charlots', externo_ref: 'site:charlots', nome: 'Charlots', pastas: ['*charlots'], status: 'liga', caixas: cx('sac', 'admin', 'laudo'), grupos: { sac: n(12, 1), admin: n(2), laudo: n(0) } },
  { site: 'uranyx', externo_ref: 'site:uranyx', nome: 'Uranyx', pastas: ['*uranyx'], status: 'liga', caixas: cx('sac', 'admin'), grupos: { sac: n(95), admin: n(8) } },
  { site: 'makisa', externo_ref: 'site:makisa', nome: 'Makisa', pastas: ['*makisa'], so_email: true, status: 'liga', caixas: cx('sac', 'admin'), grupos: { sac: n(4, 2), admin: n(1) } },
  { site: '7buyers', externo_ref: 'site:7buyers', nome: '7buyers', pastas: ['*7buyers'], so_email: true, status: 'liga', caixas: cx('sac', 'admin'), grupos: { sac: n(5), admin: n(3) } },
]
const loja = (site, o = {}) => ({ integration_id: null, externo_ref: `site:${site}`, plataforma: 'site', conta: site[0].toUpperCase() + site.slice(1), aguardando: 0, vencidas: 0, nao_lidas_duoke: 0, ...o })
const RESUMO = {
  plataformas: [], flags: {}, canais: [],
  lojas: [loja('uranyx', { nao_lidas_duoke: 1 }), loja('charlots')],
  contas: [{ id: 'c1', account_name: 'atlas', plataforma: 'ml', sales_team: 1, arquivada: false, nao_lidas_duoke: 0 }],
  redes: [], sites: SITES, whatsapp: [],
}
const filtros = (o = {}) => ({ plataforma: '', integration_id: '', canal: '', filtro: 'todas', q: '', externo_ref: '', rede_social_id: '', plataforma_topo: '', ...o })

const esperar = async () => { for (let i = 0; i < 4; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

async function montar(o = {}) {
  const st = Vue.reactive({
    resumo: RESUMO, layout: C.layoutPadrao(), blocos: ['contas', 'redes', 'sites', 'whatsapp'], emails: [], gruposEmail: [], sitesEmail: NA_BARRA,
    diasEmail: 30, filtros: filtros(), emailsAbertos: [], gruposAbertos: [], recolhida: false, emailAberto: null, ...o,
  })
  const abertos = []
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({
    render: () => Vue.h(COLUNA, {
      ...st,
      'onUpdate:filtros': (v) => { st.filtros = v }, 'onUpdate:recolhida': (v) => { st.recolhida = v },
      'onUpdate:emailsAbertos': (v) => { st.emailsAbertos = v }, 'onUpdate:gruposAbertos': (v) => { st.gruposAbertos = v },
      onAbrirEmails: (x) => { abertos.push(x) },
    }),
  })
  app.config.warnHandler = (m) => { if (/Duplicate keys/.test(m)) throw new Error(m) }
  app.component('AtendimentoIconePlataforma', { props: ['plataforma', 'tamanho'], render() { return Vue.h('span', { 'data-icone': this.plataforma }) } })
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho'], render() { return Vue.h('span', { 'data-simbolo': this.plataforma }) } })
  app.component('AtendimentoLojaGrupoEmails', { props: ['escolha', 'total'], render() { return Vue.h('div', { 'data-lista': `${this.escolha.site}:${this.escolha.grupo}` }) } })
  app.mount(el)
  await esperar()
  const bloco = () => el.querySelector('[data-bloco="sites"]')
  const linhas = () => [...bloco().querySelectorAll('[data-linha]')]
  // O nome escrito na linha (sem o número).
  const nomes = () => linhas().map((l) => texto(l.querySelector('button .truncate')))
  const linha = (nome) => linhas().find((l) => texto(l.querySelector('button .truncate')) === nome)
  const botao = (nome) => linha(nome).querySelector('button')
  const clicar = async (no) => { assert.ok(no, 'achou o alvo do clique'); no.click(); await esperar() }
  // Todos os números vermelhos da linha.
  const vermelhos = (nome) => [...linha(nome).querySelectorAll('[data-numero], [data-site-nao-lidas]')].map(texto)
  return { el, st, app, bloco, nomes, linha, botao, clicar, vermelhos, abertos }
}

;(async () => {
  // ═══════════════════════════════════════════ 1) fechado: só os sites
  {
    const t = await montar()
    assert.deepEqual(t.nomes(), ['7buyers', 'charlots', 'uranyx'], 'uma linha por site, A–Z; sem Makisa e sem a segunda 7buyers')
    assert.doesNotMatch(texto(t.el), /@/, 'fechado: nenhum e-mail à mostra')
    assert.doesNotMatch(t.el.innerHTML, /[Mm]akisa|data-linha="ext:site/, 'as linhas "só de e-mail" saíram')
    for (const s of ['7buyers', 'charlots', 'uranyx']) {
      assert.ok(t.linha(s).querySelector('[data-icone="site"]'), `${s}: o mesmo globo`)
      assert.equal(t.botao(s).getAttribute('aria-expanded'), 'false', `${s}: começa fechado`)
      const seta = t.botao(s).querySelector('[data-icone="ChevronRight"]')
      assert.ok(seta && !seta.classList.contains('rotate-90'), `${s}: a setinha > das contas`)
      assert.equal(t.botao(s).lastElementChild, seta.parentElement, `${s}: à direita`)
      assert.match(seta.parentElement.className, /absolute right-0\.5/, `${s}: no lugar da seta da conta (M-895)`)
    }
    // O número = a soma dos e-mails: uranyx 1 (o chat), charlots 1 (o e-mail não lido na caixa SAC), 7buyers nada.
    assert.deepEqual([t.vermelhos('7buyers'), t.vermelhos('charlots'), t.vermelhos('uranyx')], [[], ['1'], ['1']])
    // Nenhum site cinza: a 7buyers tem as caixas SAC/Admin lidas na sac@7buyers (revisão da M-873).
    assert.deepEqual(['7buyers', 'charlots', 'uranyx'].map((s) => t.botao(s).hasAttribute('data-cinza')), [false, false, false])
    // O "Todas" é o de antes (só as conversas: 1), não soma o site duas vezes.
    assert.equal(texto(t.el.querySelector('[data-lojas-todas]')), 'Todas1')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 2) uranyx aberta
  {
    const t = await montar()
    await t.clicar(t.botao('uranyx'))
    assert.deepEqual(t.nomes(), ['7buyers', 'charlots', 'uranyx', 'adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br'], 'os 4 e-mails embaixo, A–Z')
    assert.equal(t.botao('uranyx').getAttribute('aria-expanded'), 'true')
    assert.ok(t.botao('uranyx').querySelector('[data-icone="ChevronRight"]').classList.contains('rotate-90'), 'a setinha virada para baixo')
    assert.deepEqual(t.st.emailsAbertos, ['site-marca:m-ur'], 'vai na lista das contas abertas (a que o navegador lembra)')
    assert.deepEqual(t.st.filtros, filtros(), 'abrir não filtra a lista')
    // Recuados, como as pastas debaixo da conta; o site não.
    assert.ok(t.linha('adm@uranyx.com.br').parentElement.classList.contains('ml-5'))
    assert.ok(!t.linha('uranyx').parentElement.classList.contains('ml-5'))
    // Cada e-mail como antes: o globo, o cinza, o número e a dica.
    assert.deepEqual(['adm@uranyx.com.br', 'admin@uranyx.com.br', 'sac@uranyx.com', 'sac@uranyx.com.br'].map((x) => t.botao(x).hasAttribute('data-cinza')), [false, false, true, false])
    assert.ok(t.linha('sac@uranyx.com').querySelector('[data-icone="site"]'))
    assert.deepEqual(t.vermelhos('sac@uranyx.com.br'), ['1'])
    assert.equal(t.botao('sac@uranyx.com').getAttribute('title'), 'sac@uranyx.com · uranyx\nCaixa que o Atendimento não lê\n0 mensagem(ns) não lida(s) do cliente')
    assert.equal(t.botao('sac@uranyx.com.br').getAttribute('title'), 'sac@uranyx.com.br · uranyx · caixa SAC\n1 mensagem(ns) não lida(s) do cliente')
    // As caixas do site na linha do sac@, com a seta própria: SAC 95 / Admin 8.
    const setas = [...t.bloco().querySelectorAll('[data-ampliar-emails]')].map((x) => x.dataset.ampliarEmails)
    assert.deepEqual(setas, ['site:sac@uranyx.com.br'], 'só o e-mail da caixa SAC tem a seta das caixas')
    await t.clicar(t.bloco().querySelector('[data-ampliar-emails="site:sac@uranyx.com.br"]'))
    const caixas = [...t.bloco().querySelectorAll('[data-email-grupo]')].map((x) => `${texto(x.querySelector('[data-email-pasta]'))} ${texto(x.querySelector('[data-email-numero]'))}`)
    assert.deepEqual(caixas, ['SAC 95', 'Admin 8'])
    // O clique na caixa abre os e-mails dela, como antes.
    await t.clicar(t.bloco().querySelector('[data-email-grupo="sac"]'))
    assert.equal(t.abertos.length, 1)
    assert.deepEqual([t.abertos[0].site, t.abertos[0].grupo, t.abertos[0].chave], ['uranyx', 'sac', 'site:sac@uranyx.com.br'])
    // O clique no admin@ filtra as conversas dele, como hoje; o cinza não filtra.
    await t.clicar(t.botao('admin@uranyx.com.br'))
    assert.deepEqual([t.st.filtros.plataforma, t.st.filtros.externo_ref], ['site', 'site:uranyx'])
    assert.equal(t.botao('admin@uranyx.com.br').getAttribute('aria-pressed'), 'true')
    const antes = JSON.stringify(t.st.filtros)
    await t.clicar(t.botao('sac@uranyx.com'))
    assert.equal(JSON.stringify(t.st.filtros), antes)
    // Fechar (pelo nome) e abrir de novo: volta igual, com a caixa do sac@ como estava.
    await t.clicar(t.botao('uranyx'))
    assert.deepEqual(t.nomes(), ['7buyers', 'charlots', 'uranyx'])
    assert.equal(JSON.stringify(t.st.filtros), antes, 'fechar não mexe no filtro')
    await t.clicar(t.botao('uranyx').querySelector('[data-icone="ChevronRight"]'))
    assert.equal(t.nomes().length, 7, 'a setinha também abre')
    assert.equal(t.bloco().querySelectorAll('[data-email-grupo]').length, 2, 'as caixas do sac@ continuam abertas')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 3) charlots e 7buyers abertas (já lembradas como abertas)
  {
    const t = await montar({ emailsAbertos: ['site-marca:m-ch', 'site-marca:m-7b', 'site:sac@charlots.com.br', 'site:sac@7buyers.com.br'] })
    assert.deepEqual(t.nomes(), ['7buyers', 'adm@7buyers.com.br', 'sac@7buyers.com.br', 'charlots', 'adm@charlots.com.br', 'sac@charlots.com.br', 'sac@poofy.com.br', 'uranyx'])
    const caixasDe = (chave) => [...t.bloco().querySelector(`[data-emails-loja="${chave}"]`).querySelectorAll('[data-email-grupo]')].map((x) => `${texto(x.querySelector('[data-email-pasta]'))} ${texto(x.querySelector('[data-email-numero]'))}`)
    assert.deepEqual(caixasDe('site:sac@charlots.com.br'), ['SAC 12', 'Admin 2', 'Laudo 0'])
    assert.deepEqual(caixasDe('site:sac@7buyers.com.br'), ['SAC 5', 'Admin 3'], 'as caixas que estavam na linha "7buyers" do fim')
    assert.deepEqual(t.vermelhos('sac@charlots.com.br'), ['1'])
    assert.ok(t.botao('sac@poofy.com.br').hasAttribute('data-cinza'))
    // 7buyers: o adm@ (nada lido) cinza; o sac@ com as caixas lidas não (nem a dica "não lê").
    assert.deepEqual(['adm@7buyers.com.br', 'sac@7buyers.com.br'].map((x) => t.botao(x).hasAttribute('data-cinza')), [true, false])
    assert.doesNotMatch(t.botao('sac@7buyers.com.br').getAttribute('title'), /não lê/)
    assert.match(t.botao('adm@7buyers.com.br').getAttribute('title'), /Caixa que o Atendimento não lê/)
    t.app.unmount()
  }
  {
    // Todos os e-mails cinza (a 7buyers sem as caixas na barra): o site cinza.
    const t = await montar({ sitesEmail: NA_BARRA.filter((s) => s.site !== '7buyers') })
    assert.deepEqual(['7buyers', 'charlots', 'uranyx'].map((s) => t.botao(s).hasAttribute('data-cinza')), [true, false, false])
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 4) a soma, o zero e a leitura parada
  {
    // Chat 2 + e-mail não lido 1 no sac@ da charlots: as duas bolinhas de antes na linha dele, e 3 no site.
    const t = await montar({ resumo: { ...RESUMO, sites: SITES.map((s) => (s.email === 'sac@charlots.com.br' ? { ...s, nao_lidas_duoke: 2 } : s)) }, emailsAbertos: ['site-marca:m-ch'] })
    assert.deepEqual(t.vermelhos('sac@charlots.com.br'), ['1', '2'])
    assert.deepEqual(t.vermelhos('charlots'), ['3'])
    t.app.unmount()
    // Um e-mail do site sem leitura: o aviso aparece no site mesmo fechado (nada fica escondido).
    const p = await montar({ resumo: { ...RESUMO, lojas: [loja('uranyx', { nao_lidas_duoke: 1, status_canal: 'sem_escopo' }), loja('charlots')] } })
    assert.ok(p.linha('uranyx').querySelector('[data-icone="TriangleAlert"]'))
    assert.match(p.botao('uranyx').getAttribute('title'), /não está sendo lido/)
    assert.equal(p.linha('charlots').querySelector('[data-icone="TriangleAlert"]'), null)
    p.app.unmount()
  }

  // ═══════════════════════════════════════════ 5) as caixas sem a SAC; a ligação pelo nome; chaves repetidas
  {
    // Sem a caixa SAC na lista (a M-874 deixa excluir): as caixas vão no primeiro e-mail do site.
    const semSac = SITES.filter((s) => s.email !== 'sac@uranyx.com.br')
    assert.equal(semSac[[...C.caixasDosSites(semSac, NA_BARRA)].find(([, s]) => s.site === 'uranyx')[0]].externo_ref, 'site:uranyx')
    const mapa = new Map([...C.caixasDosSites(SITES, NA_BARRA)].map(([i, s]) => [s.site, SITES[i].email]))
    assert.deepEqual(Object.fromEntries(mapa), { charlots: 'sac@charlots.com.br', uranyx: 'sac@uranyx.com.br', '7buyers': 'sac@7buyers.com.br' }, 'a Makisa não liga a ninguém')
    // "7 Buyers" = 7buyers; "charlots park" não é a charlots.
    const outro = [e('m1', '7 Buyers', 'x@7.test', { ligado: false, externo_ref: null }), e('m2', 'charlots park', 'y@park.test', { ligado: false, externo_ref: null })]
    assert.deepEqual([...C.caixasDosSites(outro, NA_BARRA)].map(([i, s]) => [outro[i].marca, s.site]), [['7 Buyers', '7buyers']])
    // O mesmo e-mail em duas marcas: duas linhas, sem chave repetida.
    const t = await montar({ resumo: { ...RESUMO, sites: [...SITES, e('m-pk', 'charlots park', 'sac@charlots.com.br', { externo_ref: 'site:charlots' })] }, emailsAbertos: ['site-marca:m-ch', 'site-marca:m-pk'] })
    const chaves = [...t.bloco().querySelectorAll('[data-linha]')].map((x) => x.dataset.linha)
    assert.equal(new Set(chaves).size, chaves.length)
    assert.deepEqual(t.nomes().slice(-4), ['sac@poofy.com.br', 'charlots park', 'sac@charlots.com.br', 'uranyx'])
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 6) Filtrar Sites, marca desmarcada, os outros filtros
  {
    const layout = (o) => ({ ...C.layoutPadrao(), ...o })
    let t = await montar({ layout: layout({ filtros: { sites: ['charlots'] } }) })
    assert.deepEqual(t.nomes(), ['7buyers', 'uranyx'], 'Filtrar Sites por marca')
    t.app.unmount()
    assert.deepEqual(C.opcoesDeSite(SITES).map((o) => o.rotulo), ['7buyers', 'charlots', 'uranyx'], 'as opções = os sites')
    // Arquivadas, Plataforma, Conta e Equipe não tiram site.
    t = await montar({ layout: layout({ arquivadas: true, filtros: { contas: ['ml'], conta: ['atlas'], equipe: ['1'] } }) })
    assert.deepEqual(t.nomes(), ['7buyers', 'charlots', 'uranyx'])
    t.app.unmount()
    // Marca desmarcada na Marcas x sites: o /resumo não manda mais os e-mails dela e o site some; a conversa
    // que ele tem fica em "Sem conta" (a regra da M-860: nenhuma conversa some), como na rede desmarcada.
    t = await montar({ resumo: { ...RESUMO, sites: SITES.filter((s) => s.marca !== 'charlots') } })
    assert.deepEqual(t.nomes(), ['7buyers', 'uranyx'])
    assert.ok([...t.el.querySelectorAll('[data-bloco="contas"] [data-tipo="sem_conta"]')].some((x) => texto(x) === 'Charlots'))
    t.app.unmount()
    // Nenhuma marcada.
    t = await montar({ resumo: { ...RESUMO, sites: [] } })
    assert.equal(texto(t.bloco().querySelector('[data-bloco-vazio="sites"]')), 'Nada para mostrar')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 7) a coluna recolhida (só os símbolos): um globo por site
  {
    const t = await montar({ recolhida: true, emailsAbertos: ['site-marca:m-ur'], emailAberto: { chave: 'site:sac@charlots.com.br', grupo: 'sac' } })
    const ls = [...t.bloco().querySelectorAll('[data-linha]')]
    assert.deepEqual(ls.map((x) => x.dataset.linha), ['site-marca:m-7b', 'site-marca:m-ch', 'site-marca:m-ur'], 'mesmo lembrado aberto: sem lugar para os e-mails')
    assert.ok(ls[1].querySelector('button').classList.contains('ring-1'), 'o site do e-mail aberto fica aceso')
    await t.clicar(ls[2].querySelector('button'))
    assert.equal(t.st.filtros.externo_ref, 'site:uranyx', 'recolhida, o clique filtra o site (como o símbolo do e-mail filtrava)')
    assert.deepEqual(t.st.emailsAbertos, ['site-marca:m-ur'])
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 8) a página guarda os abertos no navegador, por pessoa
  {
    const pagina = fs.readFileSync(path.join(raiz, 'pages/atendimento.vue'), 'utf8')
    assert.match(pagina, /<AtendimentoCaixaOrigens[^>]*v-model:emails-abertos="lojasEmailsAbertos"/)
    assert.match(pagina, /watch\(lojasEmailsAbertos, \(v\) => gravarAbertos\(chaveDosEmailsAbertos\(\), v\)\)/)
    assert.match(pagina, /return `\$\{EMAILS_ABERTOS_KEY\}:\$\{auth\.user\?\.id \|\| 'anonimo'\}`/)
  }
  console.log('atendimento-caixa-sites-m873: ok')
  process.exit(0)
})().catch((err) => { console.error(err); process.exit(1) })
