// Run from apps/web: node tests/pricing-conferencia-sfc.cjs
// Tabela de Preços › Conferência (04/12/2026; M-425): components/PrecosConferencia.vue.
//  - 1ª fileira: a plataforma, uma por vez: Shopee | Mercado Livre | Amazon | TikTok;
//  - 2ª fileira: Resumo | Horário | Conferência; trocar a plataforma mantém a escolhida;
//  - os links antigos (?conf=, com ou sem ?execucao= e ?horario=) abrem a plataforma certa;
//  - departamento sem conferência mostra só o aviso.
// Roda o <script setup> de verdade (rota e roteador de mentira) e desenha o template no
// servidor. O que cada aba mostra (e o TikTok sem chamada nenhuma) está no
// marketing-conferencia-sfc.cjs; as fileiras de cima e as permissões, no
// pricing-tarefas-subaba.cjs e no pricing-faturamento.cjs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')

// A lib de verdade (as plataformas e o grupo do departamento).
const L = {}
new Function('exports', 'require', transpile(ler('lib/conferencia.ts')))(L, () => { throw new Error('lib sem import') })

const REL = 'components/PrecosConferencia.vue'
const { descriptor, errors } = parse(ler(REL), { filename: REL })
assert.deepEqual(errors, [])
const compilado = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'conf' })
assert.deepEqual(compilado.errors, [])
const mod = {}
new Function('exports', 'require', transpile(compilado.code))(mod, require)

const NOMES = ['ABAS_PLATAFORMA', 'SUB_ABAS', 'plataforma', 'subAba', 'semConferencia', 'abrirPlataforma', 'abrirSubAba']
const script = transpile(descriptor.scriptSetup.content.replace(/^import [\s\S]*?from '[^']+'\n/gm, ''))
function montar({ query = {}, departamento = 'celular', departamentoNome = 'Celular' } = {}) {
  const route = { query: { ...query } }
  const trocas = []
  const router = { replace: (r) => { trocas.push(r.query); route.query = r.query } }
  const props = Vue.reactive({ departamento, departamentoNome })
  const s = new Function(
    'ref', 'computed', 'defineProps', 'useRoute', 'useRouter', 'grupoDoDepartamento', 'PLATAFORMAS',
    `${script}\nreturn { ${NOMES.join(', ')} }`,
  )(Vue.ref, Vue.computed, () => props, () => route, () => router, L.grupoDoDepartamento, L.PLATAFORMAS)
  return { s, trocas, props }
}

async function desenhar({ s, props }) {
  const app = Vue.createSSRApp({ setup: () => ({ ...s, ...Vue.toRefs(props) }), render: mod.render })
  app.config.warnHandler = (msg) => { throw new Error(msg) }
  app.component('MarketingConferencia', {
    props: ['plataforma', 'aba', 'departamento'],
    setup: (p) => () => Vue.h('section', { 'data-relatorio': `${p.plataforma}/${p.aba}/${p.departamento}` }),
  })
  return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}
// Os botões de uma fileira, a aberta com *.
const fileira = (html, dado) => {
  const dentro = new RegExp(`<div class="abas-padrao" ${dado}>([\\s\\S]*?)</div>`).exec(html)[1]
  return [...dentro.matchAll(/<button type="button" class="aba-padrao( aba-ativa)?">([\s\S]*?)<\/button>/g)]
    .map((m) => m[2].trim() + (m[1] ? '*' : ''))
}

;(async () => {
  // Abre em Shopee › Resumo. Só o nome em cada botão (sem símbolo nem contagem), no desenho padrão.
  const t = montar({ query: { dept: 'celular' } })
  let html = await desenhar(t)
  assert.deepEqual(fileira(html, 'data-abas-plataforma'), ['Shopee*', 'Mercado Livre', 'Amazon', 'TikTok'])
  assert.deepEqual(fileira(html, 'data-sub-abas'), ['Resumo*', 'Horário', 'Conferência'])
  assert.equal((html.match(/<button/g) || []).length, 7)
  assert.match(html, /<\/div><section data-relatorio="shopee\/resumo\/celular"><\/section><\/div>$/)
  // As fileiras a 50px (34px + 16px), sem folga em cima da primeira; o desenho das abas é o global.
  assert.match(html, /^<div class="min-w-0 space-y-4" data-conferencia-precos><div class="abas-padrao" data-abas-plataforma>/)
  assert.equal(descriptor.styles.length, 0)

  // Trocar a plataforma mantém a sub-aba; o ?conf= acompanha e o que era da outra sai do endereço.
  t.s.abrirSubAba('conferencia')
  assert.equal(t.trocas.length, 0)
  for (const [p, conf] of [['ml', { conf: 'ml' }], ['amazon', { conf: 'amazon' }], ['tiktok', { conf: 'tiktok' }], ['shopee', {}]]) {
    t.s.abrirPlataforma(p)
    html = await desenhar(t)
    assert.ok(html.includes(`data-relatorio="${p}/conferencia/celular"`), p)
    assert.deepEqual(t.trocas.at(-1), { dept: 'celular', ...conf })
  }
  t.s.abrirPlataforma('shopee')
  assert.equal(t.trocas.length, 4, 'clicar na aba aberta não mexe no endereço')

  const link = montar({ query: { dept: 'mala', conf: 'ml', execucao: 'e1', horario: 'h1', seg: 'mala' } })
  assert.deepEqual([link.s.plataforma.value, link.s.subAba.value], ['ml', 'horario'], 'o link com a conta do Horário abre nele')
  link.s.abrirSubAba('resumo')
  assert.deepEqual(link.trocas, [{ dept: 'mala', conf: 'ml', execucao: 'e1', seg: 'mala' }], 'F5 volta para o Resumo')
  link.s.abrirPlataforma('amazon')
  assert.deepEqual(link.trocas.at(-1), { dept: 'mala', conf: 'amazon' })

  // Os links antigos: um ?conf= com mais de uma (o filtro que saiu) abre a primeira.
  for (const [conf, plataforma] of [
    [undefined, 'shopee'], ['ml', 'ml'], ['amazon', 'amazon'], ['tiktok', 'tiktok'],
    ['shopee,ml', 'shopee'], ['ml,amazon', 'ml'], ['nenhuma', 'shopee'], ['coisa', 'shopee'],
  ]) assert.equal(montar({ query: { conf } }).s.plataforma.value, plataforma, `?conf=${conf}`)

  // Link do Threema de um relatório de outra plataforma: abre a aba dela e o relatório fica no endereço.
  assert.match(descriptor.template.content, /@outra-plataforma="\(p\) => abrirPlataforma\(p, \[\]\)"/)
  const threema = montar({ query: { execucao: 'e-ml' } })
  threema.s.abrirPlataforma('ml', [])
  assert.deepEqual([threema.s.plataforma.value, threema.trocas], ['ml', [{ execucao: 'e-ml', conf: 'ml' }]])

  // Departamento que não é Celular, Eletro nem Mala (centro de custo novo): só o aviso.
  t.props.departamento = 'brinquedos'
  t.props.departamentoNome = 'Brinquedos'
  html = await desenhar(t)
  assert.doesNotMatch(html, /data-relatorio|aba-padrao/)
  assert.match(html, /A Conferência é de Celular, Eletro e Mala: Brinquedos não tem conferência\./)

  console.log('pricing-conferencia-sfc: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
