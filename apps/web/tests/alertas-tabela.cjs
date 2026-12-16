// Run from apps/web: node tests/alertas-tabela.cjs
// Alertas (M-19, 23/11/2026): a tela /alertas virou tabela no padrão da Tabela
// de Preços, com a barra Buscar | Equipe ▾ | Plataforma ▾ | Contas ▾ | Layout ▾
// e filtros/paginação no servidor. Executa as funções reais da página e do
// composable (sem API nem DOM) e confere a marcação da tabela e da barra.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/alertas.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (texto) => {
  const out = ts.transpileModule(texto, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const funcao = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return js(n.getText(source))
}
const constante = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  return js(st.getText(source))
}

// M-778 (11/12/2026): o nome da plataforma vem do cadastro de Plataforma (composables/usePlataformas.ts,
// a base M-756). Aqui, um dublê com as 11 de hoje (reativo, como o de verdade), que o teste renomeia.
const { ref } = require('vue')
const ONZE = [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site']]
const cadastro = ref([])
const usarCadastro = (pares) => { cadastro.value = pares.map(([codigo, nome], k) => ({ codigo, nome, ordem: k + 1, simbolo: '' })) }
usarCadastro(ONZE)
const usePlataformas = () => ({
  lista: () => cadastro.value,
  nome: (c, padrao) => cadastro.value.find((p) => p.codigo === c)?.nome ?? (padrao ?? c),
  ordem: (c) => cadastro.value.find((p) => p.codigo === c)?.ordem ?? 9999,
})
assert.match(setup, /import \{ usePlataformas \} from '~\/composables\/usePlataformas'/)
assert.doesNotMatch(setup, /const PLATAFORMAS\b/, 'saiu o dicionário fixo')

const nomes = [
  'rotuloEquipeFiltro', 'rotuloPlataforma', 'plataformasEmOrdem', 'rotuloEquipe', 'plataformaDaLinha', 'contaDaLinha',
  'quando', 'corGravidade', 'marcadas', 'leituraAtual', 'alternar', 'rotuloFiltro',
]
const f = new Function('usePlataformas', [
  constante('plataformas'),
  ...nomes.map(funcao),
  `return { ${nomes.join(', ')} }`,
].join('\n'))(usePlataformas)

// ---------- 1) colunas Equipe / Plataforma / Conta
assert.equal(f.rotuloEquipe({ escopo: 'adm', equipe: null }), 'ADM')
assert.equal(f.rotuloEquipe({ escopo: 'pessoal', equipe: null }), 'Pessoal')
// M-936: o Nome do cadastro, como o servidor manda; equipe que saiu do cadastro, "—" (nunca o código).
assert.equal(f.rotuloEquipe({ escopo: 'equipe', equipe: 101, equipe_nome: 'Equipe 1' }), 'Equipe 1')
assert.equal(f.rotuloEquipe({ escopo: 'equipe', equipe: 102, equipe_nome: 'Israel' }), 'Israel')
assert.equal(f.rotuloEquipe({ escopo: 'equipe', equipe: 104, equipe_nome: null }), '—')
assert.equal(f.rotuloEquipe({ escopo: 'equipe', equipe: 104 }), '—')
assert.equal(f.rotuloEquipe({ escopo: 'equipe', equipe: null }), '—')
assert.equal(f.plataformaDaLinha({ escopo: 'equipe', plataforma: 'ml' }), 'ML')
assert.equal(f.plataformaDaLinha({ escopo: 'equipe', plataforma: 'tiktok' }), 'TikTok')
assert.equal(f.plataformaDaLinha({ escopo: 'equipe', plataforma: 'nova' }), 'nova')
// M-778: Netshoes e Site ganham nome; o Bling (ERP) fica com o nome de hoje; fora do cadastro, cru.
assert.equal(f.plataformaDaLinha({ escopo: 'equipe', plataforma: 'netshoes' }), 'Netshoes')
assert.equal(f.plataformaDaLinha({ escopo: 'equipe', plataforma: 'site' }), 'Site')
assert.equal(f.rotuloPlataforma('bling'), 'Bling')
assert.equal(f.rotuloPlataforma('aliexpress'), 'AliExpress')
assert.equal(f.rotuloPlataforma(null), '—')
// ADM e Pessoal mostram "—" em Plataforma e Conta.
assert.equal(f.plataformaDaLinha({ escopo: 'adm', plataforma: 'ml' }), '—')
assert.equal(f.contaDaLinha({ escopo: 'pessoal', conta: 'atlas' }), '—')
assert.equal(f.contaDaLinha({ escopo: 'equipe', conta: 'atlas' }), 'atlas')
assert.equal(f.contaDaLinha({ escopo: 'equipe', conta: null }), '—')
assert.equal(f.rotuloEquipeFiltro('adm'), 'ADM')
assert.equal(f.rotuloEquipeFiltro('pessoal'), 'Pessoal')
assert.equal(f.rotuloEquipeFiltro('adm', { adm: 'outra' }), 'ADM')
assert.equal(f.rotuloEquipeFiltro('102', { 102: 'Equipe 2' }), 'Equipe 2')
assert.equal(f.rotuloEquipeFiltro('102', { 101: 'Equipe 1' }), '—')
assert.equal(f.rotuloEquipeFiltro('102'), '—')

// ---------- 1b) M-778: o filtro Plataforma — só as do servidor (as que têm alerta), sem opção vazia,
// em A–Z pelo nome que aparece; grava o código. A rota de opções devolve em A–Z pelo código.
{
  const doServidor = ['aliexpress', 'amazon', 'bling', 'carrefour', 'magalu', 'ml', 'netshoes', 'shein', 'shopee', 'site', 'temu', 'tiktok', 'xyz']
  const nomesNoFiltro = () => f.plataformasEmOrdem(doServidor).map(f.rotuloPlataforma)
  assert.deepEqual(nomesNoFiltro(), ['AliExpress', 'Amazon', 'Bling', 'Carrefour', 'Magalu', 'ML', 'Netshoes', 'Shein', 'Shopee', 'Site', 'Temu', 'TikTok', 'xyz'])
  // Os mesmos itens (os códigos), só em outra ordem; nada novo, nada some, nenhuma opção vazia.
  assert.deepEqual([...f.plataformasEmOrdem(doServidor)].sort(), [...doServidor].sort())
  assert.deepEqual(f.plataformasEmOrdem(['ml', '', 'shopee']), ['ml', 'shopee'], 'sem opção vazia')
  assert.deepEqual(f.plataformasEmOrdem([]), [])
  // Renomear o ml para "Mercado Livre" no cadastro: o nome e a posição mudam na hora; o código não.
  usarCadastro(ONZE.map(([c, n]) => [c, c === 'ml' ? 'Mercado Livre' : n]))
  assert.equal(f.plataformaDaLinha({ escopo: 'equipe', plataforma: 'ml' }), 'Mercado Livre')
  assert.deepEqual(f.plataformasEmOrdem(['magalu', 'ml', 'netshoes']).map(f.rotuloPlataforma), ['Magalu', 'Mercado Livre', 'Netshoes'])
  assert.deepEqual(f.plataformasEmOrdem(['shopee', 'ml', 'amazon']), ['amazon', 'ml', 'shopee'])
  // Plataforma nova no cadastro (com alerta): o Nome do cadastro, no lugar dela em A–Z.
  usarCadastro([...ONZE, ['kabum', 'KaBuM']])
  assert.equal(f.rotuloPlataforma('kabum'), 'KaBuM')
  assert.deepEqual(f.plataformasEmOrdem(['magalu', 'kabum', 'carrefour']).map(f.rotuloPlataforma), ['Carrefour', 'KaBuM', 'Magalu'])
  usarCadastro(ONZE)
}

// ---------- 2) Quando (dd/mm hh:mm em Brasília) e a bolinha da gravidade
assert.equal(f.quando('2026-11-23T12:05:00Z'), '23/11 09:05')
assert.equal(f.quando('2026-11-24T02:30:00Z'), '23/11 23:30')
assert.equal(f.corGravidade('error'), 'bg-red-500')
assert.equal(f.corGravidade('warning'), 'bg-orange-500')
assert.equal(f.corGravidade('info'), 'bg-blue-500')

// ---------- 3) filtros: desmarcadas vazio = sem filtro; Layout
assert.equal(f.marcadas(['adm', '101'], []), null)
assert.deepEqual(f.marcadas(['adm', '101', 'pessoal'], ['101']), ['adm', 'pessoal'])
assert.deepEqual(f.marcadas(['adm'], ['adm']), [])
assert.equal(f.leituraAtual(true, true), 'todos')
assert.equal(f.leituraAtual(true, false), 'nao_lidos')
assert.equal(f.leituraAtual(false, true), 'lidos')
assert.equal(f.leituraAtual(false, false), null)
assert.deepEqual(f.alternar(['a', 'b'], 'a', true), ['b'])
assert.deepEqual(f.alternar(['b'], 'a', false), ['b', 'a'])
assert.deepEqual(f.alternar(['a'], 'a', false), ['a'])
assert.equal(f.rotuloFiltro('Contas', ['x', 'y', 'z'], ['y']), 'Contas (2)')
assert.equal(f.rotuloFiltro('Contas', ['x', 'y'], []), 'Contas')

// ---------- 4) a query do composable (o servidor filtra e pagina)
{
  const arquivo = path.resolve(__dirname, '../composables/useAlerts.ts')
  const src = ts.createSourceFile(arquivo, fs.readFileSync(arquivo, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const n = src.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === 'montarQueryAlertas')
  assert.ok(n, 'montarQueryAlertas existe')
  const montar = new Function(`${js(n.getText(src).replace(/^export /, ''))}\nreturn montarQueryAlertas`)()
  assert.equal(montar({}).toString(), '')
  assert.equal(
    montar({ q: ' dg003 ', equipes: ['101', 'pessoal'], plataformas: null, leitura: 'nao_lidos', limit: 100, offset: 200 }).toString(),
    'q=dg003&equipes=101&equipes=pessoal&leitura=nao_lidos&limit=100&offset=200',
  )
  // Nenhuma caixa marcada vai como "campo=" (o servidor devolve nada).
  assert.equal(montar({ contas: [] }).toString(), 'contas=')
  assert.equal(montar({ leitura: 'todos', unread_only: true, tipos: ['tarefa_atribuida'] }).toString(), 'tipos=tarefa_atribuida&unread_only=true')
}

// ---------- 5) a marcação: barra e tabela no padrão da Tabela de Preços
const limpo = tpl.replace(/\s+/g, ' ')
// M-417 (03/12/2026): a barra vai no topo de Cadastros (components/IntegracoesTopo.vue).
assert.match(limpo, /<IntegracoesTopo titulo="Alertas" [^>]*>(?:(?!<\/IntegracoesTopo>).)*<template #barra> <div class="relative flex-1 min-w-\[200px\] max-w-sm">/, 'a barra no topo, com a busca primeiro')
assert.ok(limpo.includes('placeholder="Buscar por SKU, conta ou aviso…"'))
assert.ok(limpo.includes('placeholder="Buscar conta…"'))
// M-778: o filtro Plataforma vem da lista em A–Z pelo nome; cada caixa grava o código.
assert.ok(limpo.includes('<label v-for="p in plataformasDoFiltro" :key="p"'))
assert.ok(limpo.includes(':data-plataforma="p" @change="plataformasDesmarcadas = alternar(plataformasDesmarcadas, p,'))
assert.ok(limpo.includes('{{ rotuloPlataforma(p) }}'))
assert.ok(limpo.includes('<p v-if="!plataformasDoFiltro.length"'))
assert.ok(limpo.includes('{{ rotuloPlataforma(c.plataforma) }}'), 'a lista de Contas também com o nome do cadastro')
assert.match(setup, /const plataformasDoFiltro = computed\(\(\) => plataformasEmOrdem\(op\.value\.plataformas\)\)/)
// M-936: cada caixa do Equipe ▾ com o Nome do cadastro, na ordem do servidor; grava o código.
assert.ok(limpo.includes('<label v-for="v in op.equipes" :key="v"'))
assert.ok(limpo.includes('{{ rotuloEquipeFiltro(v, op.nomes_equipes) }}'))
assert.ok(limpo.includes('{{ rotuloEquipe(a) }}'))
assert.match(setup, /const op = ref<OpcoesAlertas>\(\{ equipes: \[\], nomes_equipes: \{\}, plataformas: \[\], contas: \[\] \}\)/)
assert.match(setup, /equipes: marcadas\(op\.value\.equipes, equipesDesmarcadas\.value\)/)
for (const filtro of ['equipe', 'plataforma', 'contas']) {
  assert.ok(limpo.includes(`class="btn btn-sm h-7 py-0" data-filtro="${filtro}"`), filtro)
}
assert.ok(limpo.includes('class="btn btn-sm h-7 py-0" data-acao="layout"'))
assert.equal((limpo.match(/>Marcar todas</g) || []).length, 3)
for (const caixa of ['Todos', 'Não lidos', 'Lidos']) assert.ok(new RegExp(`/> ${caixa} </label>`).test(limpo), caixa)
assert.ok(limpo.includes('não lidos · {{ total.toLocaleString'))
// M-241 (02/12/2026): no padrão do tema (.tabela-padrao): uma moldura só (0,75px, raio 4px); o
// cabeçalho (11px/700 na cor do tema) e a linha com o mouse vêm da classe comum.
assert.ok(limpo.includes('class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))]"'))
assert.ok(limpo.includes('<table class="tabela-padrao w-full text-xs border-collapse">'))
assert.ok(limpo.includes('<thead class="sticky top-0 z-10"> <tr>'))
assert.ok(limpo.includes('class="h-[34px]" data-linha-alerta'))
assert.ok(!/text-\[11px\] font-semibold leading-\[14px\]|hover:bg-muted\/20|border-t /.test(limpo.slice(limpo.indexOf('<table'), limpo.indexOf('</table>'))))
const cabecalhos = [...limpo.matchAll(/<th [^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim()).filter(Boolean)
assert.deepEqual(cabecalhos, ['Quando', 'Equipe', 'Plataforma', 'Conta', 'Tipo', 'Aviso', 'Detalhe'])
// Aviso em negrito se não lido; ✓ só nos não lidos; detalhe numa linha com o texto no title.
assert.ok(limpo.includes(":class=\"!a.read_at && 'font-semibold'\""))
assert.ok(limpo.includes('v-if="!a.read_at" type="button"'))
assert.ok(limpo.includes(':title="a.message || \'\'"'))
// Saíram os selects antigos.
assert.ok(!limpo.includes('todas severidades'))
assert.ok(!limpo.includes('somente não lidos'))
// "marcar todos lidos" continua, agora na barra.
assert.ok(limpo.includes('marcar todos lidos'))

console.log('alertas-tabela: ok')
