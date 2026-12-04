// Run from apps/web: node tests/marketing-conferencia-sfc.cjs
//
// Conferência (06/10/2026; ML e Amazon desde 07/10/2026):
// components/MarketingConferencia.vue, a sub-aba "Conferência" da Tabela de Preços. Desde a
// M-425 (04/12/2026) as abas (Shopee | Mercado Livre | Amazon | TikTok e Resumo | Horário |
// Conferência) são do components/PrecosConferencia.vue (tests/pricing-conferencia-sfc.cjs);
// aqui a barra e o conteúdo de cada uma, e o que sobrou em pages/marketing.vue (as 4 abas e os
// endereços antigos).
//
// Trava o que a tela promete:
//  - a barra (M-427): Layout (centros de custo e modo de exibição) | Excel | Atualizar (uma
//    plataforma ou Geral, com a mensagem do servidor) | "Atualizado em"; sem Tipo, Gerar agora
//    nem aviso;
//  - o Layout vale no Resumo (M-429), no Horário (M-428) e no Excel (M-430); sem /api/segments
//    nada é filtrado;
//  - a rodada coletando aparece no andamento, que relê a cada 20 s, só com a aba visível e
//    montada; acabou, a aba aberta relê os números;
//  - só quem edita atualiza, cancela e mexe nas contas;
//  - o TikTok não pede rodada nem contas.
// Só dados FALSOS aqui; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate, compileScript } = require('vue/compiler-sfc')
const { renderToString } = require('vue/server-renderer')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

// ---------------------------------------------------------------- SFCs compilam
function compilar(rel) {
  const filename = path.join(__dirname, '..', rel)
  const source = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(source, { filename })
  assert.deepEqual(errors, [], `${rel}: SFC parseia`)
  const id = `${path.basename(rel, '.vue')}-check`
  const compilado = compileTemplate({ source: descriptor.template.content, filename, id })
  assert.deepEqual(compilado.errors, [], `${rel}: template compila`)
  // O render compilado precisa ser JS válido (imports do vue resolvem via require).
  new Function('exports', 'require', transpile(compilado.code))({}, require)
  // O <script setup> também: macro, import e tipo passam pelo compilador.
  compileScript(descriptor, { id })
  return { script: descriptor.scriptSetup.content, tpl: descriptor.template.content }
}
const tela = compilar('components/MarketingConferencia.vue')
const pagina = compilar('pages/marketing.vue')

// ---------------------------------------------------------------- higiene estática
const { script, tpl } = tela
const BASE = '/api/marketing/conferencia-shopee'
assert.match(script, /const BASE = '\/api\/marketing\/conferencia-shopee'/, 'prefixo do router')
for (const trecho of [
  '`${BASE}/execucoes?limite=30&plataforma=${p}`',
  '`${BASE}/execucoes/${encodeURIComponent(id)}`',
  '`${BASE}/atualizar`, { method: \'POST\', body: { plataforma: qual } }',
  '/cancelar`, { method: \'POST\' }',
  '`${BASE}/resumo.xlsx?${q}`',
  '`${BASE}/contas?plataforma=${p}`',
  '`${BASE}/contas/${encodeURIComponent(c.id)}`, { method: \'PUT\', body: campos }',
]) assert.ok(script.includes(trecho), `endpoint: ${trecho}`)
assert.match(script, /useCan\('marketing', 'edit'\)/, 'escrita atrás de marketing:edit')
assert.match(script, /INTERVALO_ACOMPANHAMENTO = 20_000/, 'relê a cada 20 s')
assert.match(script, /visibilitychange/, 'para quando a aba some')
assert.match(script, /onBeforeUnmount\(\(\) => \{\s*desmontado = true\s*window\.clearTimeout\(timer\)\s*document\.removeEventListener/, 'desmontou, para')
assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(script + tpl), 'sem armazenamento do navegador')
// Escrita só com edit.
assert.match(tpl, /<PopoverRoot v-if="canEdit">[\s\S]{0,400}data-acao="atualizar"/, 'Atualizar só com edit')
assert.match(tpl, /v-if="canEdit"\s+type="button"[^>]*\s:disabled="cancelando"/, 'Cancelar também')
assert.match(tpl, /<p v-else-if="!canEdit"[^>]*>\s*Só quem edita o Marketing vê as contas da conferência\.\s*<\/p>\s*<section v-else class="rounded-xl border bg-card">/, 'Contas só com edit')
// M-425: o que saiu da tela (o Threema fica em Cadastros › Envios Threema).
{
  const texto = tpl.replace(/<!--[\s\S]*?-->/g, '')
  for (const fora of [
    'Relatório\n', 'Escolher o relatório', 'recarregar', 'Quem recebe no Threema', 'InformarThreemaModal', 'Baixar:', 'Recalcular',
    // M-427: o Atualizar ficou no lugar do Tipo e do Gerar agora; o andamento, no do aviso.
    'Gerar agora', 'Tipo', 'Tem uma conferência coletando', 'Ver andamento',
    'comparadoCom', 'gerado em', 'semana parcial', 'pill-info" data-grupo', 'Sem dados', 'Afiliados incompletos', 'Nenhum relatório',
  ]) assert.ok(!texto.includes(fora), `saiu da tela: ${fora}`)
  assert.ok(!/CHAVE_THREEMA|recalcular|isAdmin|useAuthStore|avisosDoGrupo|tipoNovo|andamentoAberto|\bgerar\b/.test(script), 'nem sobrou no código')
}
// Nada cita o Bling na tela (comentário e bling_loja_id não contam).
{
  const codigo = script.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
  assert.ok(!/Bling/.test(codigo + tpl.replace(/<!--[\s\S]*?-->/g, '')), 'sem Bling na tela')
}
// As abas são de quem monta; aqui o conteúdo da aba aberta.
assert.ok(!/role="tablist"|aba-padrao|\bPLATAFORMAS\b/.test(tpl + script), 'sem fileira de abas')
assert.match(script, /const props = defineProps<\{\s*plataforma: PlataformaResumo\s*aba: 'resumo' \| 'horario' \| 'conferencia'\s*departamento\?: string\s*centros: Centro\[\]\s*\}>\(\)/, 'props')
assert.ok(!/query\.conf|conf: p/.test(script), 'o ?conf= não é lido nem escrito aqui')
// A barra (M-427) no desenho da barra da Tabela de Preços: botões 12px/28px e menus de 256px;
// cheios na cor do tema, o Atualizar sempre e o Layout com algum centro desmarcado.
{
  const barra = tpl.slice(tpl.indexOf('data-barra-conferencia'), tpl.indexOf('<!-- andamento da coleta -->'))
  const botoes = [...barra.matchAll(/class="btn btn-sm ([^"]*)"/g)].map((m) => m[1])
  assert.deepEqual(botoes, ['h-7 py-0', 'h-7 py-0', 'btn-primary h-7 py-0'], 'Layout, Excel e Atualizar')
  assert.match(barra, /:class="filtroLigado && 'border-primary bg-primary text-primary-foreground /)
  assert.equal((barra.match(/<ChevronDown /g) || []).length, 2, 'seta no Layout e no Atualizar')
  assert.equal((barra.match(/<PopoverContent[^>]* class="z-\[70\] w-64 /g) || []).length, 2)
  // Atualizar no celular: 40px por opção (o menu abre fora do <main>, onde vale o mínimo do site).
  assert.match(barra, /<PopoverClose[^>]* class="flex h-6 [^"]*max-lg:h-10"/)
  // Modo: escolha única. Clicar na marcada não desmarca.
  assert.match(barra, /:checked="modo === m\.chave"\s+@change="modo = m\.chave; \(\$event\.target as HTMLInputElement\)\.checked = true"/)
}
// A planilha antiga do Resumo, o relatório dela e os arquivos dele saíram da tela (M-429 e M-430).
assert.ok(!/planilhaResumo|class="planilha|\/arquivo\/|useRoute\(/.test(script + tpl), 'sem o código antigo')
// Celular: tabelas largas sempre dentro de rolagem horizontal.
const tabelas = tpl.match(/<table /g).length
const rolagens = tpl.match(/overflow-x-auto rounded border-\[0\.75px\]/g).length
assert.equal(rolagens, tabelas, 'toda tabela dentro de overflow-x-auto')
// Cor fixa sempre com a variante do escuro.
for (const m of tpl.matchAll(/(?<!dark:)\btext-(?:emerald|red|amber)-\d00\b(?![^"]*dark:)/g)) {
  assert.fail(`cor sem dark: perto de "${tpl.slice(m.index - 40, m.index + 40)}"`)
}

// ---------------------------------------------------------------- página: as abas
// 08/10/2026: as abas Mercado Livre e Shopee (painéis de Ads) saíram. 03/11/2026: entrou a
// aba Lives. 04/12/2026 (Marco): a Conferência saiu do Marketing e virou a sub-aba
// "Conferência" da Tabela de Preços; aqui ficam Criativos | Roteiros | Desempenho | Lives e
// os endereços antigos da Conferência levam para /pricing/conferencia.
{
  const s = pagina.script
  const t = pagina.tpl
  assert.match(s, /type Aba = 'criativos' \| 'roteiros' \| 'desempenho' \| 'lives'\n/, 'só as 4 abas')
  assert.match(s, /const canCriativos = useCan\('marketing_criativos', 'view'\)/, 'permissão de Criativos')
  assert.match(s, /if \(!canCriativos\.value && !canLives\.value\) await navigateTo\('\/403'\)/, 'guarda 403 (quem só tem Lives entra)')
  // ?aba= lido no setup e escrito na troca.
  assert.match(s, /const aba = ref<Aba>\(abaDaUrl\(\) \?\? abaPadrao\(\)\)/, 'lê ?aba=, senão o padrão')
  assert.match(s, /watch\(aba, \(a\) => \{\s*void router\.replace\(\{ query: \{ \.\.\.route\.query, aba: a \} \}\)\s*\}\)/, 'escreve a aba na URL')
  // Nada da Conferência nem dos painéis de Ads sobrou na página (nem rede, nem estado).
  // Comentários contam a história; o que vale é o código e a tela.
  const codigo = s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  const tela = t.replace(/<!--[\s\S]*?-->/g, '')
  for (const fora of [
    'plataformaAds', '/api/marketing/metrics/summary', '/api/marketing/timeseries', '/api/marketing/credit-alerts',
    '/api/marketing/agent/status', '/api/marketing/trigger-all', '/schedule`', '/commands`', '/schedules/',
    'setInterval', 'summary', 'timeseries', 'heatmap', 'scheduleState', 'creditAlerts', 'agentPresence',
    'flashBusy', 'executorBadge', 'canAds', 'emOutraAba', 'canConferencia', "useCan('marketing', 'view')",
  ]) assert.ok(!codigo.includes(fora), `página sem: ${fora}`)
  for (const fora of [
    'Mercado Livre', 'Shopee', 'Heatmap', 'Agenda automática', 'Oferta Relâmpago', 'Alertas de crédito',
    'Evolução', 'Executor local', 'rodar ciclo agora', 'recarregar', "platform = p",
    'Conferência', 'MarketingConferencia', 'PrecosConferencia',
  ]) assert.ok(!tela.includes(fora), `não aparece mais no Marketing: ${fora}`)
  // Um botão por aba, cada um com a permissão de antes; Criativos primeiro.
  const botoes = [...t.matchAll(/<button v-if="(\w+)"[\s\S]*?@click="aba = '(\w+)'">/g)].map((m) => `${m[2]}:${m[1]}`)
  assert.deepEqual(botoes, ['criativos:canCriativos', 'roteiros:canCriativos', 'desempenho:canCriativos', 'lives:canLives'])
  assert.match(t, /<MarketingCriativos\s+v-if="aba === 'criativos' && canCriativos"\s+@abrir-roteiro="abrirRoteiro"/)
  assert.match(t, /<MarketingRoteiros\s+v-else-if="aba === 'roteiros' && canCriativos"\s+ref="roteirosEl"\s+:foco="focoRoteiro"/)
  assert.match(t, /<MarketingDesempenho v-else-if="aba === 'desempenho' && canCriativos" \/>/)
  assert.match(t, /<div v-if="canCriativos \|\| canLives" class="flex max-w-full">/, 'barra de abas pra quem vê alguma')
  // 02/12/2026 (M-239): abas no padrão do tema (.abas-padrao quebra a fileira no celular),
  // cada uma .aba-padrao e a aberta .aba-ativa; sem o fundo cinza em volta. Título 22px/600.
  assert.match(t, /<div class="abas-padrao">/)
  assert.ok(!t.includes('bg-muted/40') && !t.includes('bg-background shadow-sm'), 'sem o fundo cinza nem a aba branca antiga')
  for (const a of ['criativos', 'roteiros', 'desempenho', 'lives']) {
    assert.match(t, new RegExp(`class="aba-padrao"\\s+:class="aba === '${a}' && 'aba-ativa'"\\s+@click="aba = '${a}'"`), `aba ${a}`)
  }
  // M-394: o título pelo PageHeader, como na Tabela de Preços (22px/600, sem símbolo).
  assert.match(t, /<PageHeader title="Marketing" \/>/)

  // abaDaUrl e abaPadrao de verdade, com permissões falsas.
  const ini = s.indexOf('function abaDaUrl')
  const corpo = transpile(s.slice(ini, s.indexOf('const aba = ref')), ts.ModuleKind.ESNext)
  const aba = (q, perms) => new Function('route', 'canCriativos', 'canLives', `${corpo}; return abaDaUrl() ?? abaPadrao()`)(
    { query: q }, { value: !!perms.criativos }, { value: !!perms.criativos || !!perms.lives },
  )
  assert.equal(aba({}, { criativos: true }), 'criativos', 'padrão: Criativos')
  assert.equal(aba({}, { lives: true }), 'lives', 'quem só tem Lives cai nela')
  assert.equal(aba({ aba: 'roteiros' }, { criativos: true }), 'roteiros')
  assert.equal(aba({ aba: 'roteiros' }, { lives: true }), 'lives', 'Roteiros sem permissão cai no padrão')
  assert.equal(aba({ aba: 'lives' }, { criativos: true }), 'lives')
  for (const velha of ['conferencia', 'ml', 'shopee', 'qualquer']) {
    assert.equal(aba({ aba: velha }, { criativos: true }), 'criativos', `?aba=${velha} não é mais aba daqui`)
  }

  // O middleware da página: os endereços da Conferência levam para /pricing/conferencia
  // (antes de montar), com o relatório, o marketplace e a conta dos Horários do link.
  const mIni = s.indexOf('middleware: [')
  assert.ok(mIni > 0, 'página tem o middleware dos links antigos')
  const mFim = s.indexOf('\n  ],', mIni)
  const lista = transpile(`const lista = [${s.slice(mIni + 'middleware: ['.length, mFim)}\n]`, ts.ModuleKind.ESNext)
  const mwDe = (user) => new Function('navigateTo', 'useAuthStore', `${lista}; return lista[0]`)(
    (alvo, opts) => ({ alvo, opts }), () => ({ user }),
  )
  const com = (...recursos) => ({ role: 'user', permissions: Object.fromEntries(recursos.map((r) => [r, { view: true }])) })
  const ID = '11111111-1111-4111-8111-111111111111'
  const admin = mwDe({ role: 'admin', permissions: {} })
  // o link do aviso do Threema (o de antes de 04/12/2026)
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'conferencia', execucao: ID }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: { execucao: ID }, hash: '' }, opts: { replace: true } })
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'conferencia', conf: 'ml', execucao: ID, horario: 'h1', seg: 'mala' }, hash: '#h' }),
    { alvo: { path: '/pricing/conferencia', query: { conf: 'ml', execucao: ID, horario: 'h1' }, hash: '#h' }, opts: { replace: true } },
    'o segmento dos Horários agora é o departamento: o ?seg= sai')
  // os mais antigos: ?aba=ml e ?aba=shopee
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'ml' }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: { conf: 'ml' }, hash: '' }, opts: { replace: true } })
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'shopee', conf: 'amazon', x: '1' }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: { x: '1' }, hash: '' }, opts: { replace: true } })
  // as abas que ficaram não saem do lugar
  for (const q of [{}, { aba: 'criativos' }, { aba: 'lives' }, { aba: 'qualquer' }]) {
    assert.equal(admin({ path: '/marketing', query: q, hash: '' }), undefined, `sem redirecionar: ${JSON.stringify(q)}`)
  }
  // quem só tem `marketing` (a Conferência): aqui não sobrou aba, a tela dele é lá
  const soConferencia = mwDe(com('marketing'))
  assert.deepEqual(soConferencia({ path: '/marketing', query: {}, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: {}, hash: '' }, opts: { replace: true } })
  assert.deepEqual(soConferencia({ path: '/marketing', query: { aba: 'criativos' }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: {}, hash: '' }, opts: { replace: true } })
  // quem tem `marketing` e alguma aba daqui só sai pelo endereço da Conferência
  const osDois = mwDe(com('marketing', 'marketing_lives'))
  assert.equal(osDois({ path: '/marketing', query: {}, hash: '' }), undefined)
  assert.equal(osDois({ path: '/marketing', query: { aba: 'conferencia' }, hash: '' }).alvo.path, '/pricing/conferencia')
  // quem NÃO tem `marketing` fica aqui (lá o middleware o devolveria), e sem login também
  const semMarketing = mwDe(com('marketing_criativos'))
  assert.equal(semMarketing({ path: '/marketing', query: { aba: 'conferencia', execucao: ID }, hash: '' }), undefined)
  assert.equal(mwDe(null)({ path: '/marketing', query: { aba: 'ml' }, hash: '' }), undefined)
}

// ---------------------------------------------------------------- Resumo | Horário | Conferência
// M-425: cada aba desenha só o seu bloco, embaixo da barra das três (M-427).
const raizTela = parse(`<template>${tpl}</template>`).descriptor.template.ast.children.find((n) => n.type === 1)
{
  const cond = (n) => (n.props.find((p) => p.type === 7 && /^(if|else-if|else)$/.test(p.name)) || {})
  const blocos = raizTela.children.filter((n) => n.type === 1)
  assert.deepEqual(blocos.map((n) => [n.tag, cond(n).name, cond(n).exp?.content]), [
    ['div', undefined, undefined],
    ['template', 'if', "aba === 'resumo'"],
    ['MarketingHorarios', 'else-if', "aba === 'horario'"],
    ['p', 'else-if', '!canEdit'],
    ['section', 'else', undefined],
  ], 'uma cadeia só: um bloco por aba')
  const [barra, resumo, horario, , contas] = blocos.map((n) => n.loc.source)
  assert.match(barra, /^<div class="flex flex-wrap items-center gap-2" data-barra-conferencia>/)
  assert.ok(resumo.includes('<ConferenciaResumoTabela') && resumo.includes('Coletando as contas') && !/Contas da conferência/.test(resumo))
  // O Resumo e o Horário no mesmo ref: o Atualizar relê o que está aberto.
  for (const aberta of [resumo, horario]) assert.ok(aberta.includes('ref="aberta"'))
  assert.ok(contas.includes('Contas da conferência'))
  assert.ok(!script.includes('/api/marketing/schedules') && !script.includes('/api/marketing/accounts'), 'a Conferência não lê os horários: o componente lê')
}

// ---------------------------------------------------------------- lib real
const L = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/conferencia.ts'), 'utf8')))(L)
const R = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../lib/conferenciaResumo.ts'), 'utf8')))(R, () => L)
const apiError = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/apiError.ts'), 'utf8')))(apiError)

// ---------------------------------------------------------------- dados falsos
const ID_PRONTO = '11111111-1111-4111-8111-111111111111'
const ID_COLETANDO = '33333333-3333-4333-8333-333333333333'
const ID_NOVO = '55555555-5555-4555-8555-555555555555'
const SEMANAS = [
  { inicio: '2026-09-28', fim: '2026-10-04', rotulo: '28/09–04/10' },
  { inicio: '2026-09-21', fim: '2026-09-27', rotulo: '21/09–27/09' },
  { inicio: '2026-09-14', fim: '2026-09-20', rotulo: '14/09–20/09' },
  { inicio: '2026-09-07', fim: '2026-09-13', rotulo: '07/09–13/09' },
]
const execResumo = (id, status, criado, over = {}) => ({
  id, tipo: 'semanal', origem: 'agenda', status, criado_em: criado, finalizado_em: null, semanas: SEMANAS,
  resumo: { contas: 3, ok: 2, sem_dados: 1 }, ...over,
})
const LISTA = [
  execResumo(ID_COLETANDO, 'coletando', '2026-10-08T16:30:00Z', { tipo: 'parcial' }),
  execResumo(ID_PRONTO, 'pronto', '2026-10-06T16:30:00Z'),
]
const coleta = (nome, status, over = {}) => ({
  id: `col-${nome}`, nome, grupo: 'celular', status, erro: null, tentativas: 1, adiamentos: 0, concluido_em: null, ...over,
})
function detalhe(id, status) {
  return {
    execucao: {
      ...execResumo(id, status, '2026-10-06T16:30:00Z'),
      afiliados_ate: '2026-10-04', esperar_afiliados_ate: '2026-10-06T18:00:00Z',
      corte: '2026-10-06T20:30:00Z', prazo: '2026-10-06T21:00:00Z',
    },
    coletas: [
      coleta('Alfa', 'ok', { grupo: 'mala', concluido_em: '2026-10-06T16:41:00Z' }),
      coleta('Beta', status === 'coletando' ? 'coletando' : 'sem_automacao', { erro: status === 'coletando' ? null : 'perfil com Firefox' }),
      coleta('Gama', status === 'coletando' ? 'pendente' : 'ok', {
        adiamentos: status === 'coletando' ? 1 : 0, adiamentos_perfil: status === 'coletando' ? 1 : 0,
      }),
    ],
  }
}
const CONTAS = [
  { id: 'k1', adspower_user_id: 'perfil1', nome: 'Zeta', grupo: 'celular', ativo: true, ordem: 0, conta_key: 'zeta', observacao: null },
  { id: 'k2', adspower_user_id: 'perfil2', nome: 'Alfa', grupo: 'mala', ativo: true, ordem: 0, conta_key: 'alfa', observacao: null },
  { id: 'k3', adspower_user_id: 'perfil3', nome: 'Beta', grupo: 'celular', ativo: false, ordem: 0, conta_key: null, observacao: null },
]

// Os centros de custo, como a Tabela de Preços passa (departamentosDasTarefas, já A–Z).
const centro = (nome) => ({ slug: nome.toLowerCase(), nome, segmentId: `s-${nome}` })
const CENTROS = ['Celular', 'Eletro', 'Mala'].map(centro)

// ---------------------------------------------------------------- script setup com tudo falso
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const semImports = (s) => s.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
const ICONES = ['Ban', 'ChevronDown', 'ChevronRight', 'Download', 'Loader2', 'RefreshCw']
const NOMES_L = Object.keys(L)
const RETORNO = `return {
  rodada, andamento, coletas, concluidas, pctConcluidas, prazosTxt, detalheColeta, aberta, atualizadoEm, contasNoHorario,
  temIds, slugsMarcados, centrosMarcados, idsMarcados, filtroLigado, marcarCentros, MODOS, modo, linhaAberta, abrirLinha,
  OPCOES_ATUALIZAR, atualizar, atualizando, cancelar, cancelando, baixarExcel, baixando,
  contasAberto, contas, contasCarregando, contasOrdenadas, contasErro, nomes, salvarConta, salvarNome, salvandoConta, carregarContas,
  contasPorIntegracao, semVinculo, lojas, integracoes, versaoContas, salvarLoja, salvarIntegracao, usadaPor,
  canEdit, COLETA_TXT, PILL_TOM, ROTULO_GRUPO,
}`
const fabrica = new AsyncFunction(
  'defineProps',
  'computed', 'onBeforeUnmount', 'onMounted', 'ref', 'watch',
  'useApi', 'useToasts', 'useCan', 'apiErrMsg', 'consultaDoResumo',
  'window', 'document', 'URL', 'Blob',
  ...ICONES, ...NOMES_L,
  transpile(semImports(script), ts.ModuleKind.ESNext) + '\n' + RETORNO,
)

function relogioFalso() {
  let id = 0
  const fila = new Map()
  return {
    setTimeout: (fn, ms) => { fila.set(++id, { fn, ms }); return id },
    clearTimeout: (i) => { fila.delete(i) },
    pendentes: () => [...fila.values()],
    async disparar(ms) {
      const achado = [...fila].find(([, t]) => ms === undefined || t.ms === ms)
      assert.ok(achado, `havia um timer${ms ? ` de ${ms} ms` : ''}`)
      fila.delete(achado[0])
      await achado[1].fn()
      await esperar()
    },
  }
}
const esperar = () => new Promise(setImmediate)

// `lista` = a da Shopee; `listas` = a dos outros marketplaces ({ ml: [...] }).
// Array ou função (que pode devolver uma Promise, pra segurar a resposta).
// `plataforma`, `aba`, `departamento`, `centros`: as props que o PrecosConferencia passa; `props` volta
// reativo, para trocar a aba e a plataforma da tela montada. `arquivo`: a resposta do Excel.
async function montar({
  lista = LISTA, listas = {}, detalhes = {}, canEdit = true, confirmar = true,
  post, contasResp = CONTAS, contasPlat = {}, integracoesPlat = {}, put, arquivo,
  plataforma = 'shopee', aba = 'resumo', departamento, centros = CENTROS,
} = {}) {
  const props = Vue.reactive({ plataforma, aba, departamento, centros })
  const calls = []
  const toastLog = []
  const confirms = []
  const ancoras = []
  const relogio = relogioFalso()
  const ouvintes = new Map()
  const montados = []
  const desmontados = []
  const salvas = new Map()
  const api = (url, opts = {}) => {
    const m = opts.method || 'GET'
    calls.push({ url, opts })
    const lst = new RegExp(`^${BASE}/execucoes\\?limite=30&plataforma=(\\w+)$`).exec(url)
    if (m === 'GET' && lst) {
      const l = lst[1] === 'shopee' ? lista : (listas[lst[1]] ?? [])
      return Promise.resolve(typeof l === 'function' ? l() : l)
    }
    if (m === 'GET' && url.startsWith(`${BASE}/resumo.xlsx?`)) return arquivo(opts)
    const det = new RegExp(`^${BASE}/execucoes/([^/]+)$`).exec(url)
    if (m === 'GET' && det) {
      const id = decodeURIComponent(det[1])
      const d = detalhes[id]
      if (typeof d === 'function') return d()
      if (d) return Promise.resolve(JSON.parse(JSON.stringify(d)))
      return Promise.reject({ statusCode: 404, data: { detail: { code: 'conferencia_nao_encontrada' } } })
    }
    if (m === 'POST' && url === `${BASE}/atualizar`) return post ? post(opts.body) : Promise.reject(new Error('sem POST'))
    if (m === 'POST' && /\/cancelar$/.test(url)) return Promise.resolve({ ok: true })
    const integ = new RegExp(`^${BASE}/contas/integracoes\\?plataforma=(\\w+)$`).exec(url)
    if (m === 'GET' && integ) {
      const i = integracoesPlat[integ[1]] ?? []
      return typeof i === 'function' ? i() : Promise.resolve(JSON.parse(JSON.stringify(i)))
    }
    const cts = new RegExp(`^${BASE}/contas\\?plataforma=(\\w+)$`).exec(url)
    if (m === 'GET' && cts) {
      const c = cts[1] === 'shopee' ? contasResp : (contasPlat[cts[1]] ?? [])
      return typeof c === 'function' ? c() : Promise.resolve(JSON.parse(JSON.stringify(c)))
    }
    const conta = new RegExp(`^${BASE}/contas/([^/]+)$`).exec(url)
    if (m === 'PUT' && conta) {
      if (put) return put(conta[1], opts.body)
      // Guarda o que foi salvo: o PUT seguinte parte dele, como no servidor.
      const c = salvas.get(conta[1])
        ?? [...(Array.isArray(contasResp) ? contasResp : []), ...Object.values(contasPlat).flat()].find((x) => x.id === conta[1])
      salvas.set(conta[1], { ...c, ...opts.body })
      return Promise.resolve({ ...c, ...opts.body })
    }
    return Promise.reject(new Error(`api falso não conhece ${m} ${url}`))
  }
  const f = (kind) => (...a) => toastLog.push([kind, ...a])
  const toasts = { success: f('success'), error: f('error'), warning: f('warning'), info: f('info'), push: () => 1, dismiss: () => {} }
  const documento = {
    visibilityState: 'visible',
    addEventListener: (tipo, fn) => ouvintes.set(tipo, fn),
    removeEventListener: (tipo, fn) => { if (ouvintes.get(tipo) === fn) ouvintes.delete(tipo) },
    createElement: () => { const a = { click() { this.clicado = true }, remove() {} }; ancoras.push(a); return a },
    body: { appendChild: () => {} },
  }
  const janela = {
    setTimeout: relogio.setTimeout,
    clearTimeout: relogio.clearTimeout,
    confirm: (msg) => { confirms.push(msg); return confirmar },
  }
  const urlFalso = { createObjectURL: () => 'blob:falso', revokeObjectURL: () => {} }
  const s = await fabrica(
    () => props,
    Vue.computed, (fn) => desmontados.push(fn), (fn) => montados.push(fn), Vue.ref, Vue.watch,
    () => ({ api }), () => toasts,
    (_r, acao) => Vue.ref(acao === 'view' ? true : canEdit),
    apiError.apiErrMsg, R.consultaDoResumo,
    janela, documento, urlFalso, Blob,
    ...ICONES.map((n) => ({ name: n, render: () => null })), ...NOMES_L.map((n) => L[n]),
  )
  // A aba aberta de mentira: conta quantas vezes a barra mandou reler.
  const releu = { vezes: 0 }
  s.aberta.value = { ler: () => { releu.vezes++ } }
  for (const fn of montados) fn()
  await esperar()
  await esperar()
  return {
    s, calls, toastLog, confirms, ancoras, relogio, documento, ouvintes, props, releu,
    // O que o PrecosConferencia faz ao trocar a aba da plataforma: muda a prop (o watch troca a tela).
    trocar: async (p) => { props.plataforma = p; await Vue.nextTick() },
    desmontar: () => desmontados.forEach((fn) => fn()),
  }
}
const urls = (calls) => calls.map((c) => `${c.opts?.method || 'GET'} ${c.url}`)
const LISTA_URL = (p = 'shopee') => `${BASE}/execucoes?limite=30&plataforma=${p}`
const DET = { [ID_COLETANDO]: detalhe(ID_COLETANDO, 'coletando') }

// A tela inteira (o template de verdade) com o estado dela: o que cada aba mostra.
const renderTela = (() => {
  const c = compileTemplate({ source: tpl, filename: 'tela.vue', id: 'tela-check' })
  const mod = {}
  new Function('exports', 'require', transpile(c.code))(mod, require)
  return mod.render
})()
// Os menus da barra saem fechados; com `menus`, os dois abertos.
async function desenhar(t, { menus = false } = {}) {
  const app = Vue.createSSRApp({
    setup: () => ({
      ...t.s, ...Vue.toRefs(t.props),
      ...Object.fromEntries(['tituloRelatorio', 'contasTxt', 'infoPlataforma', 'rotuloStatusColeta', 'tomStatusColeta'].map((n) => [n, L[n]])),
    }),
    render: renderTela,
  })
  app.config.warnHandler = (msg) => { throw new Error(msg) }
  for (const n of ICONES) app.component(n, { render: () => null })
  for (const n of ['PopoverRoot', 'PopoverTrigger', 'PopoverPortal']) {
    app.component(n, { props: ['asChild'], emits: ['update:open'], setup: (_, { slots }) => () => slots.default() })
  }
  app.component('PopoverContent', { setup: (_, { slots }) => () => (menus ? Vue.h('dialog', slots.default()) : Vue.h('i')) })
  app.component('PopoverClose', { setup: (_, { slots }) => () => Vue.h('button', slots.default()) })
  // O que cada um recebe da tela: a plataforma, o modo e os centros (sem a prop = todos).
  for (const nome of ['ConferenciaResumoTabela', 'MarketingHorarios']) {
    app.component(nome, {
      props: ['plataforma', 'modo', 'centros'],
      setup: (p) => () => Vue.h('i', `${nome}/${Object.values(p).filter(Boolean).join('/')}${p.centros ? '' : '/todos'}`),
    })
  }
  return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}
const textoDe = (html) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

async function run() {
  // Abriu: a rodada coletando aparece no andamento, embaixo da barra, e é relida a cada 20 s.
  {
    let leituras = 0
    let fim = 'coletando'
    const t = await montar({ detalhes: { [ID_COLETANDO]: () => { leituras++; return Promise.resolve(detalhe(ID_COLETANDO, fim)) } } })
    const { s } = t
    assert.deepEqual(urls(t.calls), [`GET ${LISTA_URL()}`, `GET ${BASE}/execucoes/${ID_COLETANDO}`])
    assert.equal(s.rodada.value, ID_COLETANDO)
    assert.equal(s.pctConcluidas.value, 33)
    assert.match(s.prazosTxt.value, /Espera os afiliados de 04\/10 até 15:00\. Conta nova só começa até 17:30; o que faltar às 18:00 fica de fora\./)
    assert.equal(s.detalheColeta(s.coletas.value[2]), 'adiada 1× (perfil em uso)')
    // Só os de perfil em uso têm limite: a tela diz qual foi o motivo.
    const base = { ...s.coletas.value[2], erro: null }
    assert.equal(s.detalheColeta({ ...base, adiamentos: 4, adiamentos_perfil: 0 }), 'adiada 4× (esperando os afiliados)')
    assert.equal(s.detalheColeta({ ...base, adiamentos: 5, adiamentos_perfil: 2 }), 'adiada 5× (2× perfil em uso, 3× esperando os afiliados)')
    assert.equal(s.detalheColeta(s.coletas.value[0]), 'às 13:41')
    s.atualizadoEm.value = 'Atualizado em 02/12/2026 às 14:02'
    assert.match(textoDe(await desenhar(t)),
      /^Layout Excel Atualizar Atualizado em 02\/12\/2026 às 14:02 Coletando as contas 1 de 3 concluídas .* Cancelar .* Beta Celular coletando — .* ConferenciaResumoTabela\/shopee\/semanal/)

    // Navegador em outra aba: não lê; voltou: lê a rodada e a tabela na hora e reagenda.
    t.documento.visibilityState = 'hidden'
    t.ouvintes.get('visibilitychange')()
    await t.relogio.disparar(20000)
    assert.equal(leituras, 1, 'escondida não relê')
    t.documento.visibilityState = 'visible'
    t.ouvintes.get('visibilitychange')()
    await esperar()
    assert.deepEqual([leituras, t.releu.vezes], [2, 1])
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000])

    // Acabou: avisa, a tabela relê e o acompanhamento para.
    fim = 'pronto'
    await t.relogio.disparar(20000)
    assert.deepEqual(t.toastLog, [['success', 'Conferência pronta']])
    assert.equal(t.releu.vezes, 2)
    assert.deepEqual([s.rodada.value, s.andamento.value, t.relogio.pendentes().length], [null, null, 0])
    t.desmontar()
    assert.ok(!t.ouvintes.has('visibilitychange'), 'tirou o ouvinte')
  }

  // Cancelada por outra pessoa: sai do andamento sem o aviso de pronta.
  {
    let fim = 'coletando'
    const t = await montar({ detalhes: { [ID_COLETANDO]: () => Promise.resolve(detalhe(ID_COLETANDO, fim)) } })
    fim = 'cancelado'
    await t.relogio.disparar(20000)
    assert.deepEqual([t.s.andamento.value, t.toastLog], [null, []])
  }

  // A rodada da agenda começou com a tela aberta: aparece ao voltar para a aba do navegador ou para o Resumo.
  for (const volta of ['navegador', 'resumo']) {
    let lista = LISTA.slice(1)
    const t = await montar({ lista: () => lista, detalhes: DET })
    assert.equal(t.s.rodada.value, null)
    lista = LISTA
    if (volta === 'navegador') t.ouvintes.get('visibilitychange')()
    else {
      t.props.aba = 'horario'
      await esperar()
      t.props.aba = 'resumo'
    }
    await esperar()
    await esperar()
    assert.equal(t.s.andamento.value?.execucao.id, ID_COLETANDO, volta)
  }
  // No Horário, voltar para o navegador não relê o mapa.
  {
    const t = await montar({ aba: 'horario', detalhes: DET })
    t.ouvintes.get('visibilitychange')()
    assert.equal(t.releu.vezes, 0)
  }

  // Desmontar no meio do acompanhamento: o timer some e nada mais é lido.
  {
    const t = await montar({ lista: [LISTA[0]], detalhes: DET })
    assert.equal(t.relogio.pendentes().length, 1)
    t.desmontar()
    assert.equal(t.relogio.pendentes().length, 0, 'timer limpo')
  }

  // Releitura que falha não tira o andamento; sem a lista das rodadas, a tabela aparece do mesmo jeito.
  {
    let falhar = false
    const det = { [ID_COLETANDO]: () => (falhar ? Promise.reject(new Error('rede caiu')) : Promise.resolve(detalhe(ID_COLETANDO, 'coletando'))) }
    const t = await montar({ lista: [LISTA[0]], detalhes: det })
    falhar = true
    await t.relogio.disparar(20000)
    assert.equal(t.s.andamento.value.execucao.status, 'coletando', 'continua mostrando')
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000], 'tenta de novo')
    const semLista = await montar({ lista: () => Promise.reject({ statusCode: 500 }) })
    assert.match(textoDe(await desenhar(semLista)), /^Layout Excel Atualizar ConferenciaResumoTabela/)
  }

  // Atualizar: uma plataforma ou Geral, sem perguntar nada; a mensagem de cada uma é a do
  // servidor, a rodada nova aparece no andamento e a aba aberta relê (o Horário também).
  {
    const pedidos = []
    let lista = LISTA.slice(1)
    const t = await montar({
      aba: 'horario',
      lista: () => lista,
      detalhes: { [ID_NOVO]: detalhe(ID_NOVO, 'coletando') },
      post: (body) => {
        pedidos.push(body)
        lista = [execResumo(ID_NOVO, 'coletando', '2026-10-09T12:00:00Z'), ...LISTA.slice(1)]
        return Promise.resolve([
          { plataforma: 'amazon', situacao: 'ja_atualizando', execucao_id: 'e1', mensagem: 'A Amazon já está atualizando.' },
          { plataforma: 'ml', situacao: 'erro', execucao_id: null, mensagem: 'Nenhuma conta ativa no Mercado Livre.' },
          { plataforma: 'shopee', situacao: 'iniciada', execucao_id: ID_NOVO, mensagem: 'Atualização da Shopee iniciada.' },
          { plataforma: 'tiktok', situacao: 'sem_leitura', execucao_id: null, mensagem: 'O TikTok ainda não tem leitura.' },
        ])
      },
    })
    const menu = /data-menu-atualizar>([\s\S]*?)<\/dialog>/.exec(await desenhar(t, { menus: true }))[1]
    assert.equal(textoDe(menu), 'Amazon Geral Mercado Livre Shopee TikTok')
    assert.ok(!menu.includes('<input'), 'sem caixinha')
    for (const o of t.s.OPCOES_ATUALIZAR) await t.s.atualizar(o.chave)
    assert.deepEqual(pedidos, ['amazon', 'geral', 'ml', 'shopee', 'tiktok'].map((plataforma) => ({ plataforma })))
    assert.deepEqual(t.toastLog.slice(0, 4), [
      ['warning', 'A Amazon já está atualizando.'], ['error', 'Nenhuma conta ativa no Mercado Livre.'],
      ['success', 'Atualização da Shopee iniciada.'], ['warning', 'O TikTok ainda não tem leitura.'],
    ])
    assert.equal(t.confirms.length, 0)
    await esperar()
    assert.equal(t.s.andamento.value.execucao.id, ID_NOVO)
    assert.equal(t.releu.vezes, 5)
    assert.equal(t.s.atualizando.value, false)
  }

  // A lista das rodadas pedida antes do Atualizar chega depois dele: não apaga o andamento que apareceu.
  {
    const seguradas = []
    const t = await montar({
      lista: () => new Promise((r) => seguradas.push(r)),
      detalhes: { [ID_NOVO]: detalhe(ID_NOVO, 'coletando') },
      post: () => Promise.resolve([]),
    })
    const pedido = t.s.atualizar('shopee')
    await esperar()
    seguradas[1]([execResumo(ID_NOVO, 'coletando', '2026-10-09T12:00:00Z')])
    await pedido
    seguradas[0](LISTA.slice(1))
    await esperar()
    assert.equal(t.s.andamento.value?.execucao.id, ID_NOVO)
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000], 'segue acompanhando')
  }

  // O pedido de atualizar falhou: frase, não código cru.
  {
    const t = await montar({ detalhes: DET, post: () => Promise.reject({ statusCode: 403, data: { detail: { code: 'forbidden' } } }) })
    await t.s.atualizar('geral')
    assert.deepEqual(t.toastLog, [['error', 'Não consegui atualizar', 'Sem permissão para isso (Marketing › editar).']])
    assert.equal(t.s.atualizando.value, false)
  }

  // Cancelar: confirma e manda.
  {
    const t = await montar({ lista: [LISTA[0]], detalhes: DET })
    await t.s.cancelar()
    assert.equal(t.confirms.length, 1)
    assert.ok(urls(t.calls).includes(`POST ${BASE}/execucoes/${ID_COLETANDO}/cancelar`))
    const t2 = await montar({ lista: [LISTA[0]], detalhes: DET, confirmar: false })
    await t2.s.cancelar()
    assert.ok(!urls(t2.calls).some((u) => u.endsWith('/cancelar')), 'sem confirmar não cancela')
  }

  // Excel (M-430): a plataforma, o modo e os centros da tela, com o nome que vem do servidor.
  {
    const arquivo = (opts) => {
      assert.equal(opts.responseType, 'blob')
      opts.onResponse({ response: { headers: { get: () => 'attachment; filename="conferencia-ml-mensal-04-12-2026.xlsx"' } } })
      return Promise.resolve(new Blob(['x']))
    }
    const t = await montar({ plataforma: 'ml', arquivo })
    const pedidos = () => urls(t.calls).filter((u) => u.includes('/resumo.xlsx')).map((u) => u.split('?')[1])
    t.s.modo.value = 'mensal'
    t.s.slugsMarcados.value = ['eletro', 'mala']
    await t.s.baixarExcel()
    assert.deepEqual([t.ancoras[0].download, t.ancoras[0].clicado], ['conferencia-ml-mensal-04-12-2026.xlsx', true])
    // Nenhum centro marcado: o parâmetro vai vazio (sem ele seriam todos).
    t.s.marcarCentros([])
    await t.trocar('tiktok')
    await t.s.baixarExcel()
    assert.deepEqual(pedidos(), ['plataforma=ml&modo=mensal&centros=s-Eletro%2Cs-Mala', 'plataforma=tiktok&modo=mensal&centros='])
    assert.equal(t.s.baixando.value, false)

    // O erro vem como Blob (responseType blob): lê o JSON e mostra a frase.
    const erro = { statusCode: 403, data: new Blob([JSON.stringify({ detail: { code: 'forbidden' } })]) }
    const t2 = await montar({ arquivo: () => Promise.reject(erro) })
    await t2.s.baixarExcel()
    assert.deepEqual(t2.toastLog, [['error', 'Não deu para baixar o Excel', 'Sem permissão para isso (Marketing › editar).']])
  }

  // Só quem vê: sem Atualizar nem Cancelar; as contas, com a frase no lugar e sem ler a lista.
  {
    const t = await montar({ detalhes: DET, canEdit: false })
    const texto = textoDe(await desenhar(t))
    assert.match(texto, /^Layout Excel Coletando as contas/)
    assert.ok(!texto.includes('Cancelar'))
    t.props.aba = 'conferencia'
    await esperar()
    assert.equal(textoDe(await desenhar(t)), 'Layout Só quem edita o Marketing vê as contas da conferência.')
    assert.ok(!t.calls.some((c) => c.url.includes('/contas')))
  }

  // Contas: carrega ao abrir, ordena Celular antes de Mala (M-23; antes era Mala antes), salva só o que mudou.
  {
    const t = await montar({ detalhes: DET })
    assert.ok(!urls(t.calls).includes(`GET ${BASE}/contas?plataforma=shopee`), 'só carrega ao abrir a aba')
    t.props.aba = 'conferencia'
    await esperar()
    await esperar()
    assert.deepEqual(t.s.contasOrdenadas.value.map((c) => c.nome), ['Beta', 'Zeta', 'Alfa'], 'Celular (A–Z) e depois Mala')
    const zeta = t.s.contas.value.find((c) => c.id === 'k1')
    // nome igual: não salva
    t.s.salvarNome(zeta)
    assert.ok(!t.calls.some((c) => c.opts?.method === 'PUT'))
    // nome vazio: volta o antigo, não salva
    t.s.nomes.value = { ...t.s.nomes.value, k1: '   ' }
    t.s.salvarNome(zeta)
    assert.equal(t.s.nomes.value.k1, 'Zeta')
    assert.ok(!t.calls.some((c) => c.opts?.method === 'PUT'))
    // nome novo: PUT só com o nome
    t.s.nomes.value = { ...t.s.nomes.value, k1: '  Zeta Nova ' }
    t.s.salvarNome(zeta)
    await esperar()
    const put = t.calls.find((c) => c.opts?.method === 'PUT')
    assert.equal(put.url, `${BASE}/contas/k1`)
    assert.deepEqual(put.opts.body, { nome: 'Zeta Nova' })
    assert.equal(t.s.contas.value.find((c) => c.id === 'k1').nome, 'Zeta Nova')
    // grupo e ativo
    await t.s.salvarConta(t.s.contas.value.find((c) => c.id === 'k3'), { ativo: true })
    assert.deepEqual(t.calls.filter((c) => c.opts?.method === 'PUT').at(-1).opts.body, { ativo: true })
    assert.equal(t.s.contas.value.find((c) => c.id === 'k3').ativo, true)
  }

  // Conta: erro ao salvar volta o nome e avisa.
  {
    const t = await montar({ detalhes: DET, put: () => Promise.reject({ statusCode: 404, data: { detail: { code: 'conta_nao_encontrada' } } }) })
    t.props.aba = 'conferencia'
    await esperar()
    await esperar()
    const alfa = t.s.contas.value.find((c) => c.id === 'k2')
    t.s.nomes.value = { ...t.s.nomes.value, k2: 'Outro' }
    t.s.salvarNome(alfa)
    await esperar()
    assert.equal(t.s.nomes.value.k2, 'Alfa', 'voltou o nome')
    assert.deepEqual(t.toastLog.at(-1), ['error', 'Não consegui salvar a conta', 'Essa conta não existe mais.'])
    assert.equal(t.s.salvandoConta.value, null)
  }

  // Trocou de plataforma com a conta ainda salvando: a resposta não dá a lista da outra por lida.
  {
    let responder
    const t = await montar({
      detalhes: DET, aba: 'conferencia',
      contasPlat: { ml: [{ ...CONTAS[0], id: 'm1', nome: 'Do ML' }] },
      put: () => new Promise((ok) => { responder = ok }),
    })
    const k1 = t.s.contas.value.find((c) => c.id === 'k1')
    const salvando = t.s.salvarConta(k1, { ativo: false })
    t.props.aba = 'resumo'
    await t.trocar('ml')
    responder({ ...k1, ativo: false })
    await salvando
    assert.equal(t.s.contas.value, null, 'a lista do ML continua por ler')
    t.props.aba = 'conferencia'
    await esperar()
    await esperar()
    assert.deepEqual(t.s.contas.value.map((c) => c.nome), ['Do ML'])
  }

  // M-423: as contas com tabela e sem cadastro na conferência vêm com id null. Não dá para
  // editá-las aqui (a M-431 cria o cadastro): ficam fora da lista.
  {
    const semCadastro = (nome) => ({ ...CONTAS[0], id: null, nome, ativo: false, sem_cadastro: true })
    const t = await montar({ detalhes: DET, aba: 'conferencia', contasResp: [...CONTAS, semCadastro('Atlas'), semCadastro('Vortan')] })
    assert.deepEqual(t.s.contasOrdenadas.value.map((c) => c.nome), ['Beta', 'Zeta', 'Alfa'])
  }

  // ════════════════════ Mercado Livre e Amazon (07/10/2026) ════════════════════
  await plataformas()
  await layout()

  console.log('marketing-conferencia-sfc: ok')
}

// ---------------------------------------------------------------- dados falsos do ML e da Amazon
const contaPlat = (plataforma, id, nome, grupo, over = {}) => ({
  id, plataforma, adspower_user_id: null, nome, grupo, ativo: true, ordem: 0, conta_key: null, observacao: null,
  integration_id: `int-${id}`, integracao_nome: `${nome} (integração)`, bling_loja_id: `20500000${id.slice(-1)}`, ...over,
})
const CONTAS_ML = [
  contaPlat('ml', 'm1', 'Marquezini', 'mala'),
  contaPlat('ml', 'm2', 'Atlas', 'celular', {
    ativo: false, integration_id: null, integracao_nome: null, bling_loja_id: null,
    observacao: 'Conta nova do ML: ainda sem integração no DaVinci.',
  }),
  // Integração ligada, mas sem a loja do Bling: também não entra.
  contaPlat('ml', 'm3', 'Velasco', 'celular', { ativo: false, bling_loja_id: null, integracao_arquivada: true }),
]
const INTEGRACOES_ML = [
  { id: 'int-m1', nome: 'Marquezini (integração)', arquivada: false },
  { id: 'int-livre', nome: 'Atlas ML', arquivada: false },
  { id: 'int-m3', nome: 'Velasco (integração)', arquivada: true },
]
const CONTAS_AMZ = [contaPlat('amazon', 'a1', 'Kia', 'celular')]
// A tabela das contas, renderizada com o estado da tela (SSR).
const renderContas = (() => {
  const ini = tpl.indexOf('<table class="tabela-padrao apoio w-full" :class="contasPorIntegracao ? \'min-w-[760px]\' : \'min-w-[640px]\'">')
  assert.ok(ini > 0, 'template tem a tabela das contas')
  const trecho = tpl.slice(ini, tpl.indexOf('</table>', ini) + '</table>'.length)
  const c = compileTemplate({ source: trecho, filename: 'contas.vue', id: 'contas-check' })
  assert.deepEqual(c.errors, [])
  const mod = {}
  new Function('exports', 'require', transpile(c.code))(mod, require)
  return mod.render
})()
function htmlContas(s) {
  const estado = {
    contasOrdenadas: s.contasOrdenadas, nomes: s.nomes, salvandoConta: s.salvandoConta, contasPorIntegracao: s.contasPorIntegracao,
    semVinculo: s.semVinculo, salvarNome: s.salvarNome, salvarConta: s.salvarConta, versaoContas: s.versaoContas,
    integracoes: s.integracoes, usadaPor: s.usadaPor, salvarIntegracao: s.salvarIntegracao, lojas: s.lojas, salvarLoja: s.salvarLoja,
  }
  const app = Vue.createSSRApp({ setup: () => estado, render: renderContas })
  app.component('Loader2', { render: () => null })
  return renderToString(app)
}

// M-427: o Layout (centros de custo e modo de exibição) e a barra em cada aba.
async function layout() {
  const marcados = (t) => t.s.centrosMarcados.value.map((c) => c.nome)
  const menu = async (t) => /data-menu-layout>([\s\S]*?)<\/dialog>/.exec(await desenhar(t, { menus: true }))[1]
  const botaoLayout = async (t) => /<button[^>]*data-acao="layout"[^>]*>/.exec(await desenhar(t))[0]
  // O que o Resumo e o Horário recebem.
  const recebe = async (t) => /<i>((?:Conf|Mark)[^<]*)<\/i>/.exec(await desenhar(t))[1]

  // Abre só com o departamento aberto na Tabela de Preços; trocou lá em cima, fica só o novo.
  const t = await montar({ departamento: 'celular' })
  assert.match(await botaoLayout(t), /bg-primary/, 'cheio na cor do tema')
  assert.match(textoDe(await menu(t)), /Centro de custo Filtro ligado/)
  assert.equal(await recebe(t), 'ConferenciaResumoTabela/shopee/semanal/s-Celular')
  t.props.departamento = 'mala'
  await esperar()
  assert.deepEqual(marcados(t), ['Mala'])

  // Aberta já no Horário (o link de uma conta, ou o F5 nela): todos, para a conta do link estar na lista.
  // Trocou o departamento, fica só o novo; clicar na aba Horário não mexe nos marcados.
  const link = await montar({ departamento: 'celular', aba: 'horario' })
  assert.equal(await recebe(link), 'MarketingHorarios/shopee/s-Celular,s-Eletro,s-Mala')
  link.props.departamento = 'mala'
  await esperar()
  assert.equal(await recebe(link), 'MarketingHorarios/shopee/s-Mala')
  link.props.aba = 'resumo'
  await esperar()
  link.props.aba = 'horario'
  await esperar()
  assert.deepEqual(marcados(link), ['Mala'])

  // Mais de um, A–Z, e o modo. O Horário recebe os mesmos centros.
  t.s.slugsMarcados.value = ['mala', 'eletro']
  t.s.modo.value = 'mensal'
  assert.equal(await recebe(t), 'ConferenciaResumoTabela/shopee/mensal/s-Eletro,s-Mala')
  t.props.aba = 'horario'
  assert.equal(await recebe(t), 'MarketingHorarios/shopee/s-Eletro,s-Mala')
  t.s.marcarCentros(CENTROS)
  assert.doesNotMatch(await botaoLayout(t), /bg-primary/)
  assert.match(textoDe(await menu(t)), /Centro de custo Filtrar/)
  t.s.marcarCentros([])
  assert.deepEqual(t.s.idsMarcados.value, [], 'Limpar: nenhum, e não todos')

  // As linhas abrem uma por vez. Modo: Semanal no padrão, uma marcada só, sem Marcar todas · Limpar.
  t.props.aba = 'resumo'
  t.s.modo.value = 'semanal'
  t.s.marcarCentros(CENTROS)
  t.s.abrirLinha('centros')
  let html = await menu(t)
  assert.match(textoDe(html), /Filtrar Marcar todas · Limpar Celular Eletro Mala Modo de exibição Semanal/)
  assert.equal((html.match(/<input[^>]* checked/g) || []).length, 3)
  t.s.abrirLinha('modo')
  html = await menu(t)
  assert.match(textoDe(html), /Centro de custo Filtrar Modo de exibição Semanal Diário Mensal Quinzenal Semanal/)
  assert.equal((html.match(/<input[^>]* checked/g) || []).length, 1)
  t.s.modo.value = 'mensal'
  assert.match(textoDe(await menu(t)), /Modo de exibição Mensal/)

  // A barra nas 4 plataformas e nas 3 abas: Excel, Modo e "Atualizado em" só no Resumo; "N contas" no Horário.
  for (const plataforma of ['shopee', 'ml', 'amazon', 'tiktok']) {
    for (const [aba, meio, fim] of [
      ['resumo', ' Modo de exibição Semanal Excel', ` Atualizado em — ConferenciaResumoTabela/${plataforma}/semanal/s-Mala`],
      ['horario', '', ` 1 conta MarketingHorarios/${plataforma}/s-Mala`],
      ['conferencia', '', ' Contas da conferência'],
    ]) {
      const x = await montar({ plataforma, lista: [], departamento: 'mala' })
      x.props.aba = aba
      x.s.atualizadoEm.value = 'Atualizado em —'
      x.s.contasNoHorario.value = 1
      const texto = textoDe(await desenhar(x, { menus: true }))
      const esperado = `Layout Centro de custo Filtro ligado${meio} Atualizar Amazon Geral Mercado Livre Shopee TikTok${fim}`
      assert.equal(texto.slice(0, esperado.length), esperado)
      // O TikTok ainda não tem rodada nem lista de contas no servidor.
      if (plataforma === 'tiktok') assert.deepEqual(x.calls, [])
    }
  }

  // Centro novo entra sozinho.
  const novo = await montar({ departamento: 'brinquedos', centros: [centro('Brinquedos'), ...CENTROS] })
  assert.deepEqual(marcados(novo), ['Brinquedos'])

  // Sem /api/segments, a Tabela de Preços passa a lista fixa, sem os ids: nada filtrado, nem o que filtrar.
  const semIds = await montar({ departamento: 'celular', centros: CENTROS.map((c) => ({ ...c, segmentId: '' })) })
  assert.equal(await recebe(semIds), 'ConferenciaResumoTabela/shopee/semanal/todos')
  assert.equal(textoDe(await menu(semIds)), 'Centro de custo Modo de exibição Semanal')
  assert.doesNotMatch(await botaoLayout(semIds), /bg-primary/)

  // A escolha é da pessoa até trocar o departamento: mudar de plataforma e de aba não mexe nela.
  novo.s.marcarCentros(CENTROS)
  novo.props.aba = 'horario'
  await novo.trocar('ml')
  await esperar()
  assert.deepEqual(marcados(novo), ['Celular', 'Eletro', 'Mala'])
}

async function plataformas() {
  // O andamento do ML: as frases do servidor (sem AdsPower) e a mesma releitura de 20 s.
  const doMl = { ml: [execResumo(ID_NOVO, 'coletando', '2026-10-09T12:00:00Z', { plataforma: 'ml' })] }
  {
    const t = await montar({ plataforma: 'ml', detalhes: { [ID_NOVO]: detalhe(ID_NOVO, 'coletando') }, listas: doMl })
    assert.match(textoDe(await desenhar(t)), /Coletando as contas .* O servidor lê uma conta por vez/)
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000])
    assert.deepEqual(Object.keys(t.s.COLETA_TXT), ['shopee', 'ml', 'amazon'])
    assert.ok(!/AdsPower|robô do Mac/.test(t.s.COLETA_TXT.amazon + t.s.COLETA_TXT.ml))
  }

  // Trocou no meio do acompanhamento: o andamento da Shopee sai, o timer para e entra a rodada da nova.
  {
    const t = await montar({ detalhes: { ...DET, [ID_NOVO]: detalhe(ID_NOVO, 'coletando') }, listas: doMl })
    await t.trocar('tiktok')
    assert.deepEqual([t.s.andamento.value, t.relogio.pendentes().length], [null, 0])
    await t.trocar('ml')
    await esperar()
    await esperar()
    assert.equal(t.s.andamento.value.execucao.id, ID_NOVO)
  }

  // A lista da Shopee que chega depois da troca não entra no ML.
  {
    let soltar
    const t = await montar({ lista: () => new Promise((r) => { soltar = () => r(LISTA) }), detalhes: DET })
    await t.trocar('ml')
    soltar()
    await esperar()
    await esperar()
    assert.equal(t.s.rodada.value, null)
  }

  // Contas do ML: por integração do DaVinci + loja do Bling, não por perfil do AdsPower.
  {
    const t = await montar({
      contasPlat: { ml: CONTAS_ML, amazon: CONTAS_AMZ }, integracoesPlat: { ml: INTEGRACOES_ML },
    })
    const { s } = t
    t.props.aba = 'conferencia'
    await esperar()
    await esperar()
    assert.ok(urls(t.calls).includes(`GET ${BASE}/contas?plataforma=shopee`))
    assert.equal(s.contasPorIntegracao.value, false)
    assert.equal(s.semVinculo(s.contas.value[0]), false, 'Shopee não depende de integração')
    assert.ok(!urls(t.calls).some((u) => u.includes('/contas/integracoes')), 'Shopee não lista integrações')
    let html = await htmlContas(s)
    assert.match(html, /<th>Perfil AdsPower<\/th>/)
    assert.ok(html.includes('perfil1'), 'Shopee mostra o perfil do AdsPower')
    assert.ok(!html.includes('Integração no DaVinci'))

    // Trocou com a seção aberta: as contas do ML entram no lugar.
    await t.trocar('ml')
    await esperar()
    await esperar()
    assert.ok(urls(t.calls).includes(`GET ${BASE}/contas?plataforma=ml`))
    assert.ok(urls(t.calls).includes(`GET ${BASE}/contas/integracoes?plataforma=ml`), 'lista as integrações do ML')
    assert.deepEqual(s.contasOrdenadas.value.map((c) => c.nome), ['Atlas', 'Velasco', 'Marquezini'], 'Celular antes (M-23)')
    assert.equal(s.contasPorIntegracao.value, true)
    const [atlas, velasco, marq] = s.contasOrdenadas.value
    assert.equal(s.semVinculo(marq), false)
    assert.equal(s.semVinculo(atlas), true, 'sem integração e sem loja')
    assert.equal(s.semVinculo(velasco), true, 'com integração, sem loja do Bling')
    assert.equal(s.usadaPor('int-m1', 'm2'), 'Marquezini', 'integração já usada por outra conta')
    assert.equal(s.usadaPor('int-m1', 'm1'), null, 'a própria não conta')
    assert.equal(s.usadaPor('int-livre', 'm2'), null)
    assert.deepEqual(s.lojas.value, { m1: '205000001', m2: '', m3: '' }, 'rascunho da loja do Bling')
    html = await htmlContas(s)
    assert.match(html, /<th>Integração no DaVinci<\/th>\s*<th>Loja<\/th>/)
    assert.ok(!html.includes('Perfil AdsPower'))
    // Linhas na ordem da tela: Celular A–Z (Atlas, Velasco) e depois Mala (Marquezini).
    const [lAtlas, lVelasco, lMarq] = html.split('<tbody>')[1].split('</tr>').filter((x) => x.includes('<td'))
    const linhas = [lMarq, lAtlas, lVelasco] // os índices de antes: Marquezini, Atlas, Velasco
    assert.match(lAtlas, /value="Atlas"/)
    assert.match(lMarq, /value="Marquezini"/)
    const caixa = (l) => l.split('type="checkbox"')[1].split('>')[0]
    // Marquezini: a integração dela escolhida no select; a loja no campo.
    // (no SSR o valor escolhido sai no value do <select>)
    assert.match(linhas[0], /<select value="int-m1" [^>]*aria-label="Integração no DaVinci">/)
    assert.match(linhas[0], /<option value="int-m1">Marquezini \(integração\)<\/option>/)
    assert.match(linhas[0], /value="205000001"/)
    assert.ok(!/disabled/.test(caixa(linhas[0])), 'Marquezini pode sair/entrar')
    // Atlas: nada ligado; a integração da Marquezini aparece mas não dá pra escolher.
    assert.match(linhas[1], /<select value(="")? [^>]*aria-label="Integração no DaVinci"><option value(="")?>— sem integração —<\/option>/)
    assert.match(linhas[1], /<option value="int-m1" disabled>Marquezini \(integração\) — já em Marquezini<\/option>/)
    assert.match(linhas[1], /<option value="int-livre">Atlas ML<\/option>/)
    assert.match(linhas[1], /Conta nova do ML: ainda sem integração no DaVinci\./, 'a observação aparece')
    assert.match(caixa(linhas[1]), /disabled/, 'sem integração não dá pra ativar')
    assert.match(linhas[1], /cursor-not-allowed/)
    // Velasco: integração arquivada marcada; sem loja, não entra.
    assert.match(linhas[2], /Velasco \(integração\) \(arquivada\)/)
    assert.match(linhas[2], /<span class="pill-warning ml-1">arquivada<\/span>/)
    assert.match(caixa(linhas[2]), /disabled/, 'sem loja do Bling não dá pra ativar')

    // Salvar continua pelo id (a rota não muda).
    await s.salvarConta(marq, { grupo: 'celular' })
    const puts = () => t.calls.filter((c) => c.opts?.method === 'PUT')
    assert.deepEqual(puts().at(-1).url, `${BASE}/contas/m1`)

    // Ligar a integração: PUT só com ela; escolher a mesma não salva.
    const atlasAgora = () => s.contas.value.find((c) => c.id === 'm2')
    s.salvarIntegracao(atlasAgora(), 'int-livre')
    await esperar()
    assert.deepEqual([puts().at(-1).url, puts().at(-1).opts.body], [`${BASE}/contas/m2`, { integration_id: 'int-livre' }])
    assert.equal(atlasAgora().integration_id, 'int-livre')
    const n = puts().length
    s.salvarIntegracao(atlasAgora(), 'int-livre')
    assert.equal(puts().length, n, 'mesma integração: nada')
    // Loja do Bling: só número; vazio desliga; igual não salva.
    s.lojas.value = { ...s.lojas.value, m2: ' 20a ' }
    s.salvarLoja(atlasAgora())
    assert.equal(puts().length, n, 'loja com letra não vai')
    assert.equal(s.lojas.value.m2, '', 'voltou o que estava')
    assert.deepEqual(t.toastLog.at(-1).slice(0, 2), ['error', 'Id da loja inválido'])
    s.lojas.value = { ...s.lojas.value, m2: ' 204438129 ' }
    s.salvarLoja(atlasAgora())
    await esperar()
    assert.deepEqual(puts().at(-1).opts.body, { bling_loja_id: '204438129' })
    assert.equal(s.semVinculo(atlasAgora()), false, 'agora dá pra ativar')
    s.salvarLoja(atlasAgora())
    assert.equal(puts().length, n + 1, 'loja igual: nada')
    s.lojas.value = { ...s.lojas.value, m2: '' }
    s.salvarLoja(atlasAgora())
    await esperar()
    assert.deepEqual(puts().at(-1).opts.body, { bling_loja_id: null }, 'vazio desliga')

    // Contas da Shopee que chegam depois da troca não entram no lugar das da Amazon.
    let soltar
    const t2 = await montar({
      contasResp: () => new Promise((r) => { soltar = () => r(JSON.parse(JSON.stringify(CONTAS))) }),
      contasPlat: { amazon: CONTAS_AMZ },
    })
    t2.props.aba = 'conferencia'
    await esperar()
    assert.equal(typeof soltar, 'function', 'pediu as da Shopee')
    await t2.trocar('amazon')
    await esperar()
    await esperar()
    soltar()
    await esperar()
    assert.deepEqual(t2.s.contas.value.map((c) => c.nome), ['Kia'])
    assert.deepEqual(Object.keys(t2.s.nomes.value), ['a1'])

    // O servidor recusou (ativar sem a loja do Bling): frase certa, rascunho volta e as linhas redesenham.
    const t3 = await montar({
      plataforma: 'ml', contasPlat: { ml: CONTAS_ML },
      integracoesPlat: { ml: () => Promise.reject({ statusCode: 500 }) },
      put: () => Promise.reject({ statusCode: 422, data: { detail: { code: 'conta_sem_loja_bling' } } }),
    })
    t3.props.aba = 'conferencia'
    await esperar()
    await esperar()
    assert.equal(t3.s.integracoes.value, null, 'lista de integrações falhou: fica só o nome')
    const htmlSemLista = await htmlContas(t3.s)
    assert.ok(!htmlSemLista.includes('<select aria-label="Integração no DaVinci"') && !/Integração no DaVinci"[^>]*>\s*<option/.test(htmlSemLista))
    assert.match(htmlSemLista, /<span class="text-foreground">Marquezini \(integração\)<\/span>/)
    assert.match(htmlSemLista, /<span class="pill-muted">sem integração<\/span>/)
    const vel = t3.s.contas.value.find((c) => c.id === 'm3')
    t3.s.lojas.value = { ...t3.s.lojas.value, m3: '999' }
    const versao = t3.s.versaoContas.value
    t3.s.salvarLoja(vel)
    await esperar()
    await esperar()
    assert.deepEqual(t3.toastLog.at(-1), ['error', 'Não consegui salvar a conta', L.ERROS_CONFERENCIA.conta_sem_loja_bling])
    assert.equal(t3.s.lojas.value.m3, '', 'rascunho voltou')
    assert.equal(t3.s.versaoContas.value, versao + 1, 'linhas redesenham (select e caixinha voltam)')
    // Trocou de marketplace: as integrações do ML não ficam no select da Amazon.
    const t4 = await montar({
      plataforma: 'ml', contasPlat: { ml: CONTAS_ML, amazon: CONTAS_AMZ },
      integracoesPlat: { ml: INTEGRACOES_ML, amazon: () => Promise.reject({ statusCode: 500 }) },
    })
    t4.props.aba = 'conferencia'
    await esperar()
    await esperar()
    assert.equal(t4.s.integracoes.value.length, 3)
    await t4.trocar('amazon')
    await esperar()
    await esperar()
    assert.equal(t4.s.integracoes.value, null, 'as do ML saíram')
    assert.deepEqual(t4.s.contas.value.map((c) => c.nome), ['Kia'])
    for (const code of ['conta_sem_integracao', 'conta_sem_loja_bling', 'integracao_em_uso', 'loja_bling_em_uso', 'integracao_invalida', 'campo_so_ml_amazon', 'plataforma_invalida']) {
      assert.ok(L.ERROS_CONFERENCIA[code], `frase para ${code}`)
    }
    assert.ok(!/Bling/.test(JSON.stringify(L.ERROS_CONFERENCIA)), 'as frases de erro também não citam o Bling')
  }
}

run().catch((e) => {
  console.error(e)
  process.exit(1)
})
