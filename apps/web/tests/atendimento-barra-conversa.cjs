// node tests/atendimento-barra-conversa.cjs — a barra de botões da conversa, embaixo do nome.
// 14/12/2026 (M-894), o Eduardo: "Tire os símbolos, reduza as mensagens, melhore a distribuição".
// Aqui:
//  - o template do AtendimentoConversa: a barra depois da linha do nome, sem ícone nem giro, com o
//    texto curto em qualquer largura; a ordem (conversa | traço | loja); o ↻ e o "Vincular à
//    garantia" fora do cabeçalho; os imports que ficaram sem uso;
//  - a barra renderizada (Vue SSR), com dublês: os textos de cada estado, o "Pedido" só com o
//    painel fechado, só leitura e Zap sem traço sobrando;
//  - o `tracoDaBarra` de verdade (o trecho do setup);
//  - o AdsPower sem ícone nem setinha, com o balão do erro no lugar, e os E-mails sem ícone.
require('./requerer-til.cjs')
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
function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(tpl.errors, [], `${rel}: template compila`)
  return { tpl: descriptor.template.content, setup: descriptor.scriptSetup.content, fonte }
}
const semComentarios = (s) => s.replace(/<!--[\s\S]*?-->/g, '')
const lucide = (setup) => (setup.match(/import \{([^}]*)\} from 'lucide-vue-next'/) || [])[1].split(/[\s,]+/).filter(Boolean)

const C = sfc('../components/AtendimentoConversa.vue')
const ADS = sfc('../components/AtendimentoAdsPower.vue')
const EMAILS = sfc('../components/AtendimentoEmailVenda.vue')

// A barra: da tag dela até o </div> que a fecha.
function pedacoDaBarra() {
  const ini = C.tpl.lastIndexOf('<div', C.tpl.indexOf('data-barra-conversa'))
  let p = 0
  for (const m of C.tpl.slice(ini).matchAll(/<div\b|<\/div>/g)) {
    p += m[0] === '</div>' ? -1 : 1
    if (p === 0) return { ini, fim: ini + m.index + 6, html: C.tpl.slice(ini, ini + m.index + 6) }
  }
  throw new Error('a barra não fecha')
}
const barra = pedacoDaBarra()

// ------------------------------------------------ o template
{
  assert.match(barra.html, /^<div class="mt-1\.5 flex flex-wrap items-center gap-1" data-barra-conversa>/, 'à esquerda, embaixo do nome')
  // Depois da linha do nome (que fecha antes), dentro do cabeçalho.
  const antes = C.tpl.slice(0, barra.ini)
  const linhaDoNome = antes.lastIndexOf('<div class="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">')
  assert.ok(linhaDoNome > 0, 'a linha do nome')
  const abre = (antes.slice(linhaDoNome).match(/<div\b/g) || []).length
  const fecha = (antes.slice(linhaDoNome).match(/<\/div>/g) || []).length
  assert.equal(abre, fecha, 'a linha do nome fecha antes da barra')
  assert.doesNotMatch(antes.slice(linhaDoNome), /alternarPedido|@click="atribuir"|marcarNaoLida|<AtendimentoAdsPower/, 'nenhum botão sobrou na linha do nome')

  const html = semComentarios(barra.html)
  // Sem ícone, nem o giro, nem texto escondido por largura: vale igual no celular.
  for (const nome of lucide(C.setup)) assert.doesNotMatch(html, new RegExp(`<${nome}\\b`), `sem o ícone ${nome} na barra`)
  assert.doesNotMatch(html, /2xl:|[\s"]hidden[\s"]/, 'o texto aparece em qualquer largura')
  // O ↻ saiu (a conversa se relê sozinha e pelo Atualizar da Caixa); a função fica.
  assert.doesNotMatch(C.tpl, /@click="atualizarTudo"/)
  assert.match(C.setup, /^function atualizarTudo\(\) \{/m)
  assert.doesNotMatch(C.tpl, /data-vincular-garantia-cabecalho/, 'sem o "Vincular à garantia" no cabeçalho')
  // Todo botão da barra: com borda, na mesma altura.
  for (const m of html.matchAll(/<Button\b[^>]*?(?:"[^"]*"[^>]*?)*>/g)) {
    assert.match(m[0], /size="sm"/, m[0])
    assert.match(m[0], /variant="outline"/, m[0])
    assert.match(m[0], /class="h-7 px-2 text-xs"/, m[0])
    assert.match(m[0], /title="/, m[0])
  }
  // Os textos curtos.
  for (const r of [
    "{{ atribuidaAMim ? 'Soltar' : 'Atribuir' }}", "{{ conversa.ia_pausada ? 'Retomar IA' : 'Pausar IA' }}",
    "{{ conversa.sem_resposta_necessaria ? 'Precisa de resposta' : 'Não precisa' }}", "{{ conversa.situacao === 'fechada' ? 'Reabrir' : 'Fechar' }}",
    '>Não lida<', '>Seller Central<', '>Seller Center<', '>Portal<', '>Pedido<', "{{ canalExterno === 'carrinho' ? 'Carrinho' : 'Publicação' }}",
  ]) assert.ok(html.includes(r), `o texto ${r}`)
  // A ordem: conversa, traço, loja.
  const ordem = ['!conversa.somente_leitura && canEdit', 'naoLidaVisivel', 'data-barra-traco', '<AtendimentoEmailVenda', 'amazon.caso', '<AtendimentoVerAnuncio', '<AtendimentoAdsPower', 'alternarPedido']
  const onde = ordem.map((x) => html.indexOf(x))
  assert.ok(onde.every((i) => i >= 0), JSON.stringify(onde))
  assert.deepEqual([...onde].sort((a, b) => a - b), onde, `a ordem: ${ordem.join(' < ')}`)
  assert.match(html, /<span v-if="tracoDaBarra" class="mx-1 h-4 w-px shrink-0 bg-border" aria-hidden="true" data-barra-traco \/>/)
  assert.match(html, /<Button v-else-if="!semPainelDePedido && !pedidoVisivel" size="sm" variant="outline"[^>]* title="mostrar o pedido" @click="alternarPedido">Pedido<\/Button>/, 'o Pedido só com o painel fechado')
  // Só saíram do import os que ficaram sem uso.
  const importados = lucide(C.setup)
  for (const nome of ['Archive', 'Mail', 'PanelRightClose', 'PanelRightOpen', 'PanelTopClose', 'PanelTopOpen', 'Pause', 'Play', 'UserMinus', 'UserPlus']) {
    assert.ok(!importados.includes(nome), `${nome} sem uso`)
  }
  for (const nome of importados) assert.match(C.tpl, new RegExp(`<${nome}\\b`), `${nome} importado e usado`)
}

// ------------------------------------------------ o AdsPower e os E-mails
{
  assert.doesNotMatch(ADS.fonte, /ChevronDown|PopoverTrigger|Loader2/, 'sem a setinha nem o giro')
  assert.match(ADS.tpl, /<PopoverAnchor as-child>\s*<div class="inline-flex items-center">\s*<Button\s+size="sm"\s+variant="outline"\s+class="h-7 px-2 text-xs"\s+:disabled="!!motivoDesligado \|\| abrindo \|\| travado"\s+:title="titulo"\s+:aria-label="titulo"\s+@click="abrir"\s*>AdsPower<\/Button>\s*<\/div>\s*<\/PopoverAnchor>/)
  assert.match(ADS.tpl, /<PopoverRoot v-model:open="balao">/, 'o balão continua, aberto pelo erro')
  assert.match(ADS.setup, /\} else \{\s*(?:\/\/[^\n]*\n\s*)*balao\.value = true\s*\}/, 'o erro abre o balão')
  assert.match(ADS.tpl, />abrir numa aba</, 'com o "abrir numa aba"')
  assert.match(ADS.setup, /toasts\.info\(r\.titulo, 'Se o perfil não abrir em alguns segundos, clique de novo em AdsPower\.'\)/)
  const botao = (EMAILS.tpl.match(/<button\s+type="button"\s+class="([^"]*)"[\s\S]*?data-emails-venda-botao\s*>([\s\S]*?)<\/button>/) || [])
  assert.match(botao[1], /\bborder border-input\b/)
  assert.equal(botao[2], 'E-mails <span class="tabular-nums">{{ venda!.total }}</span>', 'sem o ícone')
}

// ------------------------------------------------ o traço (o setup de verdade)
{
  const ini = C.setup.indexOf('const tracoDaBarra = computed')
  assert.ok(ini > C.setup.indexOf('const semPainelDePedido = computed'))
  const js = transpile(C.setup.slice(ini, C.setup.indexOf('\n// O cartão do topo, aberto', ini))) + '\nreturn tracoDaBarra'
  const traco = ({ conversa, canEdit = true, naoLida = false, zap = false }) => new Function('computed', 'conversa', 'props', 'naoLidaVisivel', 'ehZap', js)(
    Vue.computed, Vue.ref(conversa), { canEdit }, Vue.ref(naoLida), Vue.ref(zap),
  ).value
  const c = { id: 'c1', somente_leitura: false }
  assert.equal(traco({ conversa: c }), true)
  assert.equal(traco({ conversa: c, canEdit: false, naoLida: true }), true, 'só a "Não lida" à esquerda')
  assert.equal(traco({ conversa: c, canEdit: false }), false, 'nada à esquerda')
  assert.equal(traco({ conversa: c, zap: true }), false, 'o Zap: nada à direita')
  assert.equal(traco({ conversa: { ...c, somente_leitura: true }, naoLida: false }), false, 'o Direct')
  assert.equal(traco({ conversa: null }), false, 'sem conversa')
}

// ------------------------------------------------ a barra renderizada
async function renderizar(extra = {}) {
  const { code, errors } = compileTemplate({ source: barra.html, filename: 'barra.vue', id: 'barra', compilerOptions: { isTS: true } })
  assert.deepEqual(errors, [])
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(code))(require, mod, mod.exports)
  const conversa = { id: 'c1', plataforma: 'amazon', canal: 'mensagem', somente_leitura: false, situacao: 'aberta', ia_pausada: false, sem_resposta_necessaria: false, atribuido_a: null, email: null, pedido_marketplace: '701-1', ...(extra.conversa || {}) }
  const ctx = {
    canEdit: true, meuId: 'u1', acao: null, atribuidaAMim: false, semPainelDePedido: false, canalExterno: null,
    naoLidaVisivel: false, tracoDaBarra: true, marcandoNaoLida: false, emailsSinal: 1, emailsVendaRef: null,
    amazon: { caso: 'https://sellercentral.amazon.com.br/x' }, sellerCenter: null, portal: null,
    painelDados: null, painelCarregando: false, cartaoExternoAberto: true, pedidoVisivel: true,
    atribuir: () => {}, pausarIa: () => {}, naoPrecisa: () => {}, fecharOuReabrir: () => {}, marcarNaoLida: () => {}, alternarPedido: () => {},
    canalLabel: () => 'Pergunta',
    ...extra,
    conversa,
  }
  const a = Vue.createSSRApp({ setup: () => ctx, render: mod.exports.render })
  a.config.warnHandler = () => {}
  a.component('Button', {
    props: ['as', 'href', 'size', 'variant', 'disabled'],
    inheritAttrs: false,
    setup: (p, { slots, attrs }) => () => Vue.h(p.as === 'a' ? 'a' : 'button', { ...attrs, href: p.href }, slots.default?.()),
  })
  a.component('AtendimentoEmailVenda', { render: () => Vue.h('button', 'E-mails 1') })
  a.component('AtendimentoVerAnuncio', { render: () => Vue.h('button', 'Ver anúncio') })
  a.component('AtendimentoAdsPower', { render: () => Vue.h('button', 'AdsPower') })
  const html = semComentarios(await renderToString(a))
  const textos = [...html.matchAll(/<(?:button|a)\b[^>]*>([^<]*)<\/(?:button|a)>|<span[^>]*data-barra-traco[^>]*>/g)].map((m) => (m[1] === undefined ? '|' : m[1].trim()))
  return { html, textos }
}
async function principal() {
  // A conversa da foto: KFA, Amazon com caso, o painel do pedido aberto.
  const foto = await renderizar()
  assert.deepEqual(foto.textos, ['Atribuir', 'Pausar IA', 'Fechar', '|', 'E-mails 1', 'Seller Central', 'Ver anúncio', 'AdsPower'])
  assert.match(foto.html, /title="atribuir a mim \(a IA continua sugerindo, mas não responde sozinha\)" aria-label="atribuir a mim"/, 'a dica e o aria-label ficam')
  // Os estados trocados e o painel fechado.
  const outro = await renderizar({ atribuidaAMim: true, pedidoVisivel: false, conversa: { ia_pausada: true, situacao: 'fechada' }, amazon: { caso: null } })
  assert.deepEqual(outro.textos, ['Soltar', 'Retomar IA', 'Reabrir', '|', 'E-mails 1', 'Ver anúncio', 'AdsPower', 'Pedido'])
  // E-mail na Caixa: a "Não lida" depois do Fechar, antes do traço; sem o botão dos e-mails da venda.
  const email = await renderizar({ naoLidaVisivel: true, conversa: { email: { assunto: 'x' }, canal: 'email' }, amazon: { caso: null } })
  assert.deepEqual(email.textos, ['Atribuir', 'Pausar IA', 'Fechar', 'Não lida', '|', 'Ver anúncio', 'AdsPower'])
  // Temu: Seller Center. Magalu: Portal.
  const temu = await renderizar({ amazon: { caso: null }, sellerCenter: { url: 'https://seller.kuajingmaihuo.com/', nome: 'Temu Seller' }, conversa: { plataforma: 'temu' } })
  assert.deepEqual(temu.textos.slice(5, 6), ['Seller Center'])
  const magalu = await renderizar({ amazon: { caso: null }, portal: { url: 'https://seller.magazineluiza.com.br/', nome: 'Portal' }, conversa: { plataforma: 'magalu' } })
  assert.deepEqual(magalu.textos.slice(5, 6), ['Portal'])
  // Comentário e carrinho: com o botão do cartão, sem pedido, AdsPower nem IA.
  const comentario = await renderizar({ canalExterno: 'comentario', semPainelDePedido: true, naoLidaVisivel: true, amazon: { caso: null }, conversa: { plataforma: 'instagram', canal: 'comentario' } })
  assert.deepEqual(comentario.textos, ['Atribuir', 'Não precisa', 'Fechar', 'Não lida', '|', 'Publicação'])
  const carrinho = await renderizar({ canalExterno: 'carrinho', semPainelDePedido: true, amazon: { caso: null }, conversa: { plataforma: 'site', canal: 'carrinho' } })
  assert.deepEqual(carrinho.textos, ['Atribuir', 'Fechar', '|', 'Carrinho'])
  // Só leitura (o Direct) e Zap: sem traço sobrando.
  const direct = await renderizar({ tracoDaBarra: false, pedidoVisivel: false, amazon: { caso: null }, conversa: { somente_leitura: true, plataforma: 'instagram', canal: 'direct' } })
  assert.deepEqual(direct.textos, ['E-mails 1', 'Pedido'])
  const zap = await renderizar({ semPainelDePedido: true, tracoDaBarra: false, amazon: { caso: null }, conversa: { plataforma: 'whatsapp', canal: 'zap' } })
  assert.deepEqual(zap.textos.filter((t) => t === '|'), [])
  for (const r of [foto, outro, email, temu, magalu, comentario, carrinho, direct, zap]) assert.doesNotMatch(r.html, /<svg|<i\b/, 'nenhum ícone')
}
principal().then(() => console.log('atendimento-barra-conversa: ok'), (e) => { console.error(e); process.exit(1) })
