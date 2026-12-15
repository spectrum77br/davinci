// Run from apps/web: node tests/atendimento-atualizar-m893.cjs
// M-893 (o dono, 14/12/2026): Atendimento › Caixa. "Coloque o botão atualizar do lado do botão arquivadas."
// Atualizar amarelo (a cor do tema, igual ao da Garantia) logo depois do Arquivadas; sai o do topo; ele relê
// também a conversa aberta e o painel. Roda o código DE VERDADE da página e da conversa (os trechos):
//  - um clique: uma leitura da lista, do /resumo e das contagens, e o tique da conversa sobe uma vez;
//  - abrir a página lê tudo sem subir o tique (a conversa escolhida é lida uma vez só, por ela mesma);
//  - a conversa à mostra relê (conversa e painel); a escondida, a sem conversa e a que está enviando, não;
//  - gira e fica desligado enquanto a lista carrega; as duas conversas da Caixa recebem o tique, a da aba
//    E-mail não.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { compile } = require('vue/dist/vue.cjs.js')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const tirarTipos = (fonte) => ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const corte = (texto, de, ate) => {
  const i = texto.indexOf(de)
  const j = texto.indexOf(ate, i + de.length)
  assert.ok(i >= 0 && j > i, `achou ${de}`)
  return texto.slice(i, j)
}
const pagina = ler('pages/atendimento.vue')
const conversa = ler('components/AtendimentoConversa.vue')
const BOTAO = (/<button type="button"[^\n]*data-acao="caixa-atualizar"[^\n]*<\/button>/.exec(pagina) || [''])[0]

;(async () => {
  // ------------------------------------------------ o botão e o clique
  {
    assert.ok(BOTAO, 'o Atualizar está na barra da Caixa')
    assert.match(BOTAO, /class="btn btn-sm btn-primary h-7 py-0"/, 'a cor do tema, na altura do Layout')
    assert.match(ler('components/AtendimentoAbaGarantia.vue'), /<button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar"/, 'igual ao da Garantia')
    const chamadas = []
    const carregando = Vue.ref(false)
    let soltar
    const corpo = corte(pagina, 'async function atualizarTudo', 'function selecionar(')
    const p = new Function('conversaTique', 'carregarResumo', 'carregarContagensEmail', 'carregarLista', 'carregarModelos', 'naCaixa', 'selecionada', 'emailConversa', 'aba',
      `${tirarTipos(corpo)}\nreturn { atualizarTudo, atualizarDaBarra }`)(
      Vue.ref(0), async () => chamadas.push('resumo'), async () => chamadas.push('contagens'),
      () => { chamadas.push('lista'); carregando.value = true; return new Promise((r) => { soltar = () => { carregando.value = false; r() } }) },
      async () => chamadas.push('modelos'), { value: true }, { value: 'c1' }, { value: null }, { value: 'caixa' },
    )
    const tique = Vue.ref(0)
    const comTique = new Function('conversaTique', 'atualizarTudo', `${tirarTipos(corte(pagina, 'function atualizarDaBarra', 'function selecionar('))}\nreturn atualizarDaBarra`)(tique, p.atualizarTudo)
    const el = document.createElement('div')
    const app = Vue.createApp({ setup: () => ({ carregando, atualizarDaBarra: comTique }), render: compile(BOTAO) })
    app.component('RefreshCw', { render: () => Vue.h('svg') })
    app.mount(el)
    const b = el.querySelector('button')
    assert.equal(b.textContent.trim(), 'Atualizar')
    assert.equal(b.title, 'Atualizar a lista e a conversa aberta')
    b.click()
    await Vue.nextTick()
    assert.deepEqual([...chamadas].sort(), ['contagens', 'lista', 'modelos', 'resumo'], 'um clique, uma leitura de cada')
    assert.equal(tique.value, 1, 'e o tique da conversa sobe')
    assert.equal(b.disabled, true, 'desligado até a lista voltar')
    assert.ok(el.querySelector('svg').classList.contains('animate-spin'), 'girando')
    b.click()
    assert.equal(tique.value, 1, 'desligado não conta outro clique')
    soltar()
    await Vue.nextTick()
    assert.equal(b.disabled, false)
    assert.ok(!el.querySelector('svg').classList.contains('animate-spin'))
    app.unmount()
    // A abertura da página chama o atualizarTudo, que não sobe o tique (a conversa é lida uma vez só).
    const semTique = corte(pagina, 'async function atualizarTudo', 'function atualizarDaBarra')
    assert.doesNotMatch(semTique.replace(/^\s*\/\/.*$/gm, ''), /conversaTique/)
    assert.match(pagina, /iniciou = true\n  void atualizarTudo\(\)/)
    assert.equal((pagina.match(/conversaTique\.value\+\+/g) || []).length, 1)
  }

  // ------------------------------------------------ a conversa relê: à mostra, sim; escondida ou enviando, não
  {
    const linha = (/^watch\(\(\) => props\.atualizarTique, .*$/m.exec(conversa) || [''])[0]
    assert.ok(linha, 'a conversa ouve o tique')
    assert.ok(conversa.indexOf(linha) > conversa.indexOf('function atualizarTudo'))
    assert.match(conversa, /\n  atualizarTique\?: number\n\}>\(\)/)
    // O que ela relê: a conversa e o painel (com ?atualizar=1), o mesmo do ↻.
    const relida = corte(conversa, 'function atualizarTudo', '\n}\n')
    assert.match(relida, /void carregar\(props\.conversaId\)/)
    assert.match(relida, /void carregarPainel\(props\.conversaId, true\)/)
    const releituras = async (o) => {
      const props = Vue.reactive({ conversaId: 'c1', ativa: true, atualizarTique: 0, ...o.props })
      let n = 0
      new Function('watch', 'props', 'enviando', 'atualizarTudo', tirarTipos(linha))(Vue.watch, props, Vue.ref(!!o.enviando), () => { n++ })
      await Vue.nextTick()
      assert.equal(n, 0, 'montar a conversa não relê')
      props.atualizarTique++
      await Vue.nextTick()
      return n
    }
    assert.equal(await releituras({}), 1, 'à mostra: relê uma vez')
    assert.equal(await releituras({ props: { ativa: undefined } }), 1, 'sem a prop `ativa`, como o polling: relê')
    assert.equal(await releituras({ props: { ativa: false } }), 0, 'escondida: não')
    assert.equal(await releituras({ enviando: true }), 0, 'no meio de um envio: não')
    assert.equal(await releituras({ props: { conversaId: '' } }), 0)
  }

  // ------------------------------------------------ quem recebe o tique
  {
    const conversas = [...pagina.matchAll(/<AtendimentoConversa\n[\s\S]*?\/>/g)].map((m) => m[0])
    assert.equal(conversas.length, 3)
    assert.match(conversas[0], /:ativa="naCaixa && !emailNaTela"\s+:termo-busca="filtros\.q"\s+:atualizar-tique="conversaTique"/, 'o chat da Caixa')
    assert.match(conversas[1], /:conversa-id="emailNaCaixa"[\s\S]*:ativa="naCaixa"\s+:atualizar-tique="conversaTique"/, 'o e-mail na Caixa')
    assert.match(conversas[2], /:conversa-id="emailConversa"/)
    assert.doesNotMatch(conversas[2], /atualizar-tique/, 'a da aba E-mail não (a aba tem o Atualizar dela)')
  }
  console.log('atendimento-atualizar-m893: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
