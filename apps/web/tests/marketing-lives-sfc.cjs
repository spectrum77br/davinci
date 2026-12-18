// Run from apps/web: node tests/marketing-lives-sfc.cjs
//
// Marketing › Lives (03/11/2026): components/MarketingLives.vue e os helpers
// puros em utils/lives.ts. Trava: o link decide a plataforma (Shopee/TikTok,
// e host parecido não passa), métrica ausente é travessão e não 0, o aviso de
// "robô sem sinal" e a aba no Marketing. Só dados falsos; nenhuma rede.
// M-998 (17/12/2026): os helpers da tabela (colunas, datas em São Paulo, Tempo
// em minutos, números 1.000, Descrição, filtros e Excel). A tela montada:
// tests/marketing-lives-tabela-m998.cjs e tests/marketing-lives-lote-m562.cjs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileTemplate, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

// ---------------------------------------------------------------- SFC
const filename = path.join(__dirname, '..', 'components', 'MarketingLives.vue')
const source = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(source, { filename })
assert.deepEqual(errors, [], 'SFC parseia')
const compilado = compileTemplate({ source: descriptor.template.content, filename, id: 'lives-check' })
assert.deepEqual(compilado.errors, [], 'template compila')
new Function('exports', 'require', transpile(compilado.code))({}, require)
compileScript(descriptor, { id: 'lives-check' })
const script = descriptor.scriptSetup.content
const tpl = descriptor.template.content
// O código sem os comentários (o histórico no cabeçalho do arquivo cita o que saiu).
const fonteSemComentario = () => (script.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '') + tpl.replace(/<!--[\s\S]*?-->/g, ''))

// ---------------------------------------------------------------- helpers puros
const utils = fs.readFileSync(path.join(__dirname, '..', 'utils', 'lives.ts'), 'utf8')
const ini = utils.indexOf('// ---------- helpers puros')
const fim = utils.indexOf('// ---------- fim helpers puros')
assert.ok(ini > 0 && fim > ini, 'marcadores dos helpers presentes')
const H = {}
new Function('exports', transpile(utils.slice(ini, fim)))(H)

assert.equal(H.plataformaDoLink('https://live.shopee.com.br/share?from=live&session=123'), 'shopee')
assert.equal(H.plataformaDoLink(' https://s.shopee.com.br/abc '), 'shopee')
assert.equal(H.plataformaDoLink('https://shp.ee/x'), 'shopee')
assert.equal(H.plataformaDoLink('https://www.tiktok.com/@loja/live'), 'tiktok')
assert.equal(H.plataformaDoLink('https://vm.tiktok.com/ZM123/'), 'tiktok')
assert.equal(H.plataformaDoLink('https://shopee.com.br.golpe.com/x'), null, 'host parecido não passa')
assert.equal(H.plataformaDoLink('live.shopee.com.br/share'), null, 'sem https não é link')
assert.equal(H.plataformaDoLink(''), null)

assert.equal(H.duracaoTxt(null), '—')
assert.equal(H.duracaoTxt(45), '45 s')
assert.equal(H.duracaoTxt(600), '10 min')
assert.equal(H.duracaoTxt(5430), '1 h 30 min')
assert.equal(H.tamanhoTxt(null), '—')
assert.equal(H.tamanhoTxt(17302976), '17 MB')
assert.equal(H.tamanhoTxt(1.5 * 1024 ** 3), '1,5 GB')
assert.equal(H.numTxt(undefined), '—', 'métrica ausente é travessão')
assert.equal(H.numTxt(0), '0', 'zero medido aparece')
assert.equal(H.numTxt(6641), '6.641')

const t = Date.parse('2026-11-03T20:10:00Z')
assert.equal(H.minutosSemSinal(null, t), null)
assert.equal(H.minutosSemSinal('2026-11-03T20:05:30Z', t), 4)

assert.equal(H.sparkline([[0, 10, 0]]), '', 'um ponto só não desenha')
assert.equal(H.sparkline([[0, 6000, 0], [60, 6400, 0]], 100, 20), '0.0,19.0 100.0,1.0', 'escala do menor ao maior')
assert.equal(H.sparkline([[0, null, 0], [60, 5, 0], [120, 10, 0]], 100, 20), '0.0,19.0 100.0,1.0', 'ponto sem número fica fora')
assert.equal(H.sparkline([[0, 7, 0], [60, 7, 0]], 100, 20), '0.0,10.0 100.0,10.0', 'série plana no meio')

// ---------------------------------------------------------------- M-998: a tabela
const chaves = H.COLUNAS_LIVES.map((c) => c.chave)
assert.deepEqual(H.COLUNAS_LIVES.map((c) => c.rotulo), [
  'Plataforma', 'Conta', 'Usuário', 'Descrição', 'Início', 'Fim', 'Tempo (min)', 'Espectadores média',
  'Espectadores total', 'Seguidores', 'Live',
  'Cadastrada em', 'Comentários', 'Compartilhamentos', 'Curtidas', 'Espectadores pico', 'Link da plataforma',
  'Observação', 'Situação',
], 'as ligadas e, depois, as desligadas A–Z (M-1034: sem "Quem apresenta")')
assert.ok(!H.FILTROS_LIVES.includes('apresentador'), 'M-1034: sem o Filtrar de "Quem apresenta"')
assert.deepEqual(H.lerColunasOcultasLives('apresentador,curtidas'), ['curtidas'], 'M-1034: a coluna guardada que saiu é esquecida')
const desligadas = H.COLUNAS_LIVES.filter((c) => H.COLUNAS_LIVES_DESLIGADAS.includes(c.chave)).map((c) => c.rotulo)
assert.deepEqual(desligadas, [...desligadas].sort((a, b) => a.localeCompare(b, 'pt-BR')), 'desligadas em A–Z')
assert.deepEqual(chaves.slice(11), [...H.COLUNAS_LIVES_DESLIGADAS], 'as desligadas no fim')
assert.deepEqual(H.COLUNAS_LIVES.filter((c) => c.esquerda).map((c) => c.chave), ['descricao', 'observacao'], 'Descrição e Observação à esquerda')
assert.deepEqual(H.lerColunasOcultasLives(null), [...H.COLUNAS_LIVES_DESLIGADAS], '1ª vez: as de fábrica')
assert.deepEqual(H.lerColunasOcultasLives(''), [], 'guardado vazio: todas à vista')
assert.deepEqual(H.lerColunasOcultasLives('curtidas,xx, live,curtidas'), ['curtidas', 'live'], 'só as que existem, sem repetir')

// Datas em São Paulo (dd/mm/aaaa hh:mm) e o campo da janela.
assert.equal(H.dataHoraSP('2026-12-17T23:05:00Z'), '17/12/2026 20:05')
assert.equal(H.dataHoraSP('2026-12-18T02:30:00+00:00'), '17/12/2026 23:30', 'meia-noite em UTC ainda é o dia de antes')
assert.equal(H.dataHoraSP(null), '—')
assert.equal(H.dataHoraSP('lixo'), '—')
assert.equal(H.campoDataHoraSP('2026-12-17T23:05:59Z'), '2026-12-17T20:05')
assert.equal(H.campoDataHoraSP(null), '')
// Tempo (min): inteiro, para baixo; gravando sem duração, até agora.
assert.equal(H.minutosDaLive({ duracao_s: 5399, status: 'gravada', inicio_em: null }), 89)
assert.equal(H.minutosDaLive({ duracao_s: null, status: 'gravada', inicio_em: '2026-12-17T20:00:00Z' }), null)
assert.equal(H.minutosDaLive({ duracao_s: null, status: 'gravando', inicio_em: '2026-12-17T20:00:00Z' }, Date.parse('2026-12-17T20:42:59Z')), 42)
assert.equal(H.minutosEntre('2026-12-17T20:00', '2026-12-17T21:45'), 105)
assert.equal(H.minutosEntre('2026-12-17T21:00', '2026-12-17T20:00'), null, 'fim antes do início')
assert.equal(H.minutosEntre('', '2026-12-17T20:00'), null)
// Números 1.000; vazio "—"; a média com vírgula vira inteiro.
assert.equal(H.inteiroTxt(1500), '1.500')
assert.equal(H.inteiroTxt(52.6), '53')
assert.equal(H.inteiroTxt(0), '0')
assert.equal(H.inteiroTxt(null), '—')
assert.equal(H.inteiroTxt('12'), '—')
assert.equal(H.numeroDaJanela(''), null)
assert.equal(H.numeroDaJanela(' 1.500 '), 1500)
assert.equal(H.numeroDaJanela('1500'), 1500)
for (const ruim of ['1,5', '-3', '1.50', 'abc', '12a']) assert.ok(Number.isNaN(H.numeroDaJanela(ruim)), ruim)
// Descrição: os produtos escolhidos; a live antiga, o texto de antes.
assert.equal(H.descricaoDaLive({ produtos_lista: [{ codigo: 'a', descricao: 'Mala A' }, { codigo: 'b', descricao: 'Mala B' }], produtos: 'velho' }), 'Mala A, Mala B')
assert.equal(H.descricaoDaLive({ produtos_lista: [], produtos: ' Mala ABS 28 ' }), 'Mala ABS 28')
assert.equal(H.descricaoDaLive({ produtos: null }), '')
// Início mais novo primeiro; sem início, a data do cadastro.
const ord = H.ordenarLives([
  { id: 'a', inicio_em: '2026-12-10T20:00:00Z', created_at: '2026-12-01T00:00:00Z' },
  { id: 'b', inicio_em: null, created_at: '2026-12-15T00:00:00Z' },
  { id: 'c', inicio_em: '2026-12-16T20:00:00Z', created_at: '2026-12-01T00:00:00Z' },
])
assert.deepEqual(ord.map((x) => x.id), ['c', 'b', 'a'])
// O texto de cada célula, o filtro e o Excel.
const L = {
  id: 'x', plataforma: 'tiktok', link: 'https://www.tiktok.com/@mentira/live', integration_id: null,
  loja: 'Loja de mentira', produtos: null, observacao: 'obs', status: 'gravada', titulo: null, canal: null, sala_id: null,
  inicio_em: '2026-12-17T23:00:00Z', fim_em: '2026-12-18T00:30:00Z', duracao_s: 5400, arquivo: null, tamanho_bytes: null,
  metricas: { espectadores_media: 52.4, total_espectadores: 1500, seguidores_ganhos: 7, curtidas: 3, espectadores_pico: 80 },
  erro: null, robo_visto_em: null, created_at: '2026-12-17T12:00:00Z', created_by_nome: 'Pessoa de mentira',
  link_mega: 'https://mega.nz/file/abc#chave', produtos_lista: [{ codigo: 'dg082', descricao: 'Mala de mentira' }], da_plataforma: [],
}
const txt = Object.fromEntries(chaves.map((c) => [c, H.textoDaColuna(L, c)]))
assert.deepEqual(txt, {
  plataforma: 'TikTok', conta: 'Loja de mentira', usuario: 'Pessoa de mentira', descricao: 'Mala de mentira',
  inicio: '17/12/2026 20:00', fim: '17/12/2026 21:30', tempo: '90', espectadores_media: '52', total_espectadores: '1.500',
  seguidores: '7', live: 'Abrir', cadastrada: '17/12/2026 09:00', comentarios: '—', compartilhamentos: '—', curtidas: '3',
  espectadores_pico: '80', link: 'Abrir', observacao: 'obs', situacao: 'Gravada',
})
assert.equal(H.textoDaColuna({ ...L, link_mega: null }, 'live'), '—', 'sem link do MEGA: "—"')
assert.equal(H.valorDoFiltroLive(L, 'plataforma'), 'tiktok', 'a plataforma pelo código')
assert.equal(H.valorDoFiltroLive({ ...L, loja: null }, 'conta'), '', 'sem conta: (em branco)')
assert.equal(H.valorDoFiltroLive(L, 'situacao'), 'Gravada')
assert.deepEqual(H.linhasExcelLives([L], [{ chave: 'plataforma', rotulo: 'Plataforma' }, { chave: 'total_espectadores', rotulo: 'Espectadores total' }, { chave: 'live', rotulo: 'Live' }, { chave: 'comentarios', rotulo: 'Comentários' }]), [
  ['Plataforma', 'Espectadores total', 'Live', 'Comentários'],
  ['TikTok', 1500, 'https://mega.nz/file/abc#chave', null],
], 'Excel: número como número, o link inteiro, vazio em branco')
assert.equal(H.nomeArquivoExcelLives('2026-12-17'), 'marketing-lives-2026-12-17.xlsx')

// ---------------------------------------------------------------- regras da tela
assert.match(script, /useCan\('marketing_criativos', 'edit'\)/, 'editar pede marketing_criativos.edit')
assert.match(script, /const m = roboSumiu\(l\)/, 'aviso de robô sem sinal (no title da linha gravando)')
assert.match(tpl, /:title="dicaDaLinha\(l\)"/, 'o aviso da linha no title')
// M-998: título sem símbolo e sem a frase; sem a linha "0 gravando · …"; tabela no padrão.
assert.match(tpl, /<h2 class="text-lg font-semibold">Lives<\/h2>/)
assert.doesNotMatch(fonteSemComentario(), /Radio|Cole o link de compartilhar da live|gravando ·|gravada\(s\)/)
assert.match(tpl, /<table class="tabela-padrao w-full border-collapse" data-tabela="lives">/)
assert.match(tpl, /<thead class="sticky top-0 z-10">/, 'cabeçalho grudado')
assert.match(script, /m >= 3/, 'robô some depois de 3 min sem sinal')
// M-562: a lixeira do cartão saiu (a da barra exclui várias); gravando/gravada aparecem com "não
// sai" na janela e o servidor recusa (só aguardando/erro saem: tests/marketing-lives-lote-m562.cjs).
assert.doesNotMatch(tpl, /aria-label="Apagar"/, 'sem a lixeira do cartão')
assert.match(script, /const naoSai = \(l: Live\) => l\.status === 'gravando' \|\| l\.status === 'gravada'/, 'gravando/gravada não saem')
assert.match(script, /\/api\/marketing\/lives\/\$\{l\.id\}\/regravar/, 'tentar de novo chama /regravar')

const marketing = fs.readFileSync(path.join(__dirname, '..', 'pages', 'marketing.vue'), 'utf8')
assert.match(marketing, /<MarketingLives v-else-if="aba === 'lives' && canLives" \/>/, 'aba Lives no Marketing')
assert.match(marketing, /q === 'lives' && canLives\.value/, '?aba=lives abre a aba')
// 03/12/2026: `marketing_lives` sozinho abre só a aba Lives; Criativos/Roteiros/Desempenho seguem em marketing_criativos.
assert.match(marketing, /useCan\('marketing_lives', 'view'\)/, 'permissão só de Lives')
assert.match(marketing, /<button v-if="canLives"/, 'botão da aba Lives pela permissão nova')
assert.equal((marketing.match(/<button v-if="canCriativos"/g) || []).length, 3, 'Criativos, Roteiros e Desempenho seguem só com Criativos')
assert.match(script, /useCan\('marketing_lives', 'edit'\)/, '+ Incluir com a permissão de Lives')

console.log('marketing-lives-sfc: ok')
