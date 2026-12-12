// node tests/email-padroes-sfc.cjs — compilação e fluxos dos e-mails do Tuta por marca.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate, compileScript } = require('vue/compiler-sfc')
const filename = path.resolve(__dirname, '../pages/email-padroes.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'marca-emails-check' })
assert.deepEqual(template.errors, [])
compileScript(descriptor, { id: 'marca-emails-check' })
// A matriz de assinaturas por canal saiu (05/10); voltou só a assinatura pra colar no Tuta (07/10).
assert.doesNotMatch(descriptor.template.content, /Configurar|iframe/)
assert.doesNotMatch(descriptor.scriptSetup.content, /email-assinaturas/)
assert.match(descriptor.template.content, /Copiar assinatura/)
// 28/10/2026: só SAC e Admin; a assinatura vem da API (a mesma da resposta do
// /atendimento) — a montagem saiu do front.
assert.equal(fs.existsSync(path.resolve(__dirname, '../lib/assinaturaEmail.ts')), false)
assert.doesNotMatch(descriptor.template.content + descriptor.scriptSetup.content, /duvidas@|atacado@|Dúvidas|Atacado/)
// M-150 (28/11/2026): Marca | Empresa | Site | SAC | Admin | botões, nas letras do padrão.
{
  const tpl = descriptor.template.content
  const ths = [...tpl.matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])
  assert.deepEqual(ths, ['Marca', 'Empresa', 'Site', '{{ tipoLabel(t) }}'], 'Empresa e Site logo depois de Marca, antes de SAC e Admin')
  // M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao): cabeçalho 11px/700 na cor do
  // tema (no <th> só o recuo e a largura), linha com o mouse inteira na cor do tema, uma moldura
  // só (0,75px, raio 4px); campos da célula como texto simples, com a borda só no foco.
  assert.match(tpl, /<div class="rounded border-\[0\.75px\] overflow-auto">\s*<table class="tabela-padrao w-full text-sm border-collapse">\s*<thead><tr>/)
  assert.equal((tpl.match(/<th (v-for="t in grid\.tipos" :key="t" )?class="px-2 py-2 min-w-\[\d+px\]">/g) || []).length, 4, 'cabeçalho só com o recuo e a largura')
  assert.doesNotMatch(tpl.slice(tpl.indexOf('<table'), tpl.indexOf('</table>')), /uppercase|text-\[11px\] font-semibold|hover:bg-muted\/30|border-t /)
  assert.match(tpl, /class="h-\[34px\]" :data-marca/, 'linhas de 34px')
  assert.equal((tpl.match(/class="h-6 w-full rounded border border-transparent bg-transparent px-2 text-xs text-center focus:border-input focus:outline-none"/g) || []).length, 2, 'Site e SAC/Admin com 24px, texto simples, borda só no foco')
  assert.match(tpl, /placeholder="https:\/\/…"[\s\S]{0,300}@blur="gravarSite\(row\)"/, 'Site grava ao sair do campo')
  assert.match(tpl, /class="btn btn-sm btn-ghost h-6 py-0"[\s\S]{0,320}padrão/, '"padrão" com 24px')
  assert.match(tpl, /class="btn btn-sm btn-primary h-6 py-0"[^>]*data-acao="salvar"/, '"Salvar" com 24px')
  const menu = tpl.slice(tpl.indexOf('data-menu-empresa'), tpl.indexOf('</PopoverContent>'))
  assert.match(menu, /w-64/, 'menu de 256px')
  assert.match(menu, /rounded-md border bg-background p-2 shadow-lg/, 'recuo 8px, raio 8px, sombra')
  assert.match(menu, /leading-6/, 'opções com linha de 24px')
  assert.match(menu, /type="checkbox" class="size-4 shrink-0 accent-primary"/, 'caixinha de 16px na cor do tema')
  assert.doesNotMatch(menu, /Marcar todas|Limpar/)
  assert.doesNotMatch(tpl.slice(tpl.indexOf('data-coluna="empresa"'), tpl.indexOf('data-coluna="site"')), /Chevron/, 'Empresa sem seta')
  // M-415 (03/12/2026): o topo de Cadastros no lugar do título e da frase; "recarregar" virou
  // Atualizar, na barra; ficam os textos de baixo.
  // M-755 (11/12/2026): a tela virou Cadastros › Cadastros › Atendimento › E-mails: as fileiras do grupo
  // (CadastrosSubAbas) entre o topo e a barra.
  assert.match(tpl, /<CadastrosTopo>\s*(<!--[\s\S]*?-->\s*)?<CadastrosSubAbas \/>\s*<template #barra>\s*<button type="button" class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"[^>]*>[\s\S]*?Atualizar\s*<\/button>\s*<\/template>\s*<\/CadastrosTopo>/)
  assert.doesNotMatch(tpl.replace(/<!--[\s\S]*?-->/g, ''), /<PageHeader|<RouteTabs|recarregar|Os endereços do Tuta/)
  assert.match(tpl, /Os endereços são criados no Tuta/)
}
const script = descriptor.scriptSetup.content.replace(/^import.*$/gm, '')
const transpiled = ts.transpileModule(script, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText
const factory = new Function('ref', 'computed', 'onMounted', 'definePageMeta', 'useCan', 'useApi',
  'apiErrMsg', 'MARCAS_ERROS', 'MARCA_EMAIL_TIPO_LABELS', 'navigator', 'confirm', 'setTimeout',
  'nextTick', 'watch', 'ClipboardItem', 'Blob', 'clearTimeout', 'URLSearchParams',
  transpiled + '\nreturn {grid,rascunhos,error,success,load,salvar,preencher,podePreencher,sujo,sugestao,dominio,copiar,copiado,' +
  'sigMarcaId,sigTipo,sigEmail,sigFone,sigRow,assinaturaHtml,assinaturaTexto,sigCarregando,sigErro,copiarAssinatura,sigAviso,' +
  'canEditMarcas,empresas,empresaLabel,carregarEmpresas,empresaAberta,abrirEmpresa,escolherEmpresa,sites,gravarSite,siteValido};')
// O mapa de mensagens de verdade (o Site sem http(s) usa MARCAS_ERROS.site_invalido).
const apiError = {}
new Function('exports', 'require', ts.transpileModule(fs.readFileSync(path.resolve(__dirname, '../lib/apiError.ts'), 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText)(apiError, require)
const marca = (id, nome, site, extra = {}) => ({
  id, nome, slug: nome, ativo: true, site, sac_fone: null, has_logo: false, updated_at: '2026-10-05',
  nome_exibicao: nome[0].toUpperCase() + nome.slice(1), cor: '#123456', logo_publico: false, fone_formatado: '', ...extra,
})
const EMPRESAS = [
  { id: 'c2', apelido: 'URANYX', razao_social: 'URANYX LLC', cnpj: null },
  { id: 'c1', apelido: '7BUYERS', razao_social: '7BUYERS CLUB SC', cnpj: null },
]
function page({ edit = true, editMarcas = true, fail = false, confirma = true, assinaturaFalha = false, adiar = false, patchFalha = false } = {}) {
  const calls = [], copias = [], timers = [], adiados = []
  const api = async (url, opts = {}) => {
    calls.push({ url, opts })
    if (url === '/api/marca-emails') return {
      tipos: ['sac', 'admin'],
      rows: [
        { marca: marca('m1', 'uranyx', 'https://www.uranyx.com.br/', { sac_fone: '11983517003', fone_formatado: '+55 11 98351-7003', logo_publico: true, cor: '#F47B42', company_id: 'c2', empresa_razao_social: 'URANYX LLC' }), emails: { sac: 'sac@uranyx.com.br', admin: null } },
        { marca: marca('m2', 'locagil', null, { company_id: null, empresa_razao_social: null }), emails: { sac: null, admin: null } },
      ],
    }
    if (url === '/api/marcas/empresas') return EMPRESAS.map((x) => ({ ...x }))
    const m = url.match(/^\/api\/marcas\/(m\d)$/)
    if (m && opts.method === 'PATCH') {
      if (patchFalha) throw new Error('Sem permissão')
      const row = { m1: { company_id: 'c2', site: 'https://www.uranyx.com.br/' }, m2: { company_id: null, site: null } }[m[1]]
      const depois = { ...row, ...opts.body }
      return { id: m[1], ...depois, empresa_razao_social: EMPRESAS.find((c) => c.id === depois.company_id)?.razao_social ?? null }
    }
    const a = url.match(/^\/api\/marca-emails\/(m\d)\/assinatura\?(.*)$/)
    if (a) {
      const q = new URLSearchParams(a[2])
      const out = { html: `<p>${a[1]}|${q.get('tipo')}|${q.get('email')}|${q.get('fone')}</p>`, texto: `${a[1]} ${q.get('tipo')}` }
      // `adiar`: a resposta só chega quando o teste mandar (pedidos sobrepostos).
      if (adiar) return new Promise((ok, falha) => adiados.push({ ok: () => ok(out), falha: () => falha(new Error('Sem rede')) }))
      if (assinaturaFalha) throw new Error('Sem rede')
      return out
    }
    if (opts.method === 'PUT') {
      if (fail) throw new Error('Falha ao salvar')
      return { marca: marca(url.split('/').pop(), 'x', null), emails: { ...opts.body } }
    }
    throw new Error(`Chamada inesperada: ${url}`)
  }
  // setTimeout guardado: `rodar()` dispara os pendentes (a prévia espera 250 ms parada).
  const setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length }
  const clearTimeout = id => { if (id && timers[id - 1]) timers[id - 1].fn = null }
  const rodar = async () => {
    await Vue.nextTick()
    for (const t of timers.splice(0)) if (t.fn) await t.fn()
    await Vue.nextTick()
  }
  const navigator = { clipboard: { writeText: async t => { copias.push(t) }, write: async items => { copias.push(items[0]) } } }
  class ClipboardItem { constructor(d) { this.data = d } }
  class Blob { constructor(parts, o) { this.text = parts.join(''); this.type = o.type } }
  const p = factory(Vue.ref, Vue.computed, () => {}, () => {}, (res) => Vue.ref(res === 'marcas' ? editMarcas : edit), () => ({ api }),
    e => e.message, apiError.MARCAS_ERROS, { sac: 'SAC', admin: 'Admin' }, navigator, () => confirma, setTimeout,
    Vue.nextTick, Vue.watch, ClipboardItem, Blob, clearTimeout, URLSearchParams)
  // Dispara os timers SEM esperar a resposta (o pedido fica em curso).
  const disparar = async () => {
    await Vue.nextTick()
    for (const t of timers.splice(0)) if (t.fn) t.fn()
    await Vue.nextTick()
  }
  return { p, calls, copias, rodar, disparar, adiados }
}
;(async () => {
  {
    const { p, calls } = page()
    await p.load()
    const [uranyx, locagil] = p.grid.value.rows
    assert.equal(p.dominio('https://www.uranyx.com.br/'), 'uranyx.com.br')
    assert.equal(p.sugestao(uranyx.marca, 'admin'), 'admin@uranyx.com.br')
    assert.equal(p.rascunhos.value.m1.sac, 'sac@uranyx.com.br')
    assert.equal(p.rascunhos.value.m1.admin, '')
    assert.equal(p.sujo(uranyx), false)
    // "padrão" só preenche os vazios e só quando a marca tem site.
    assert.equal(p.podePreencher(uranyx), true)
    assert.equal(p.podePreencher(locagil), false)
    p.rascunhos.value.m1.sac = 'contato@uranyx.com.br'
    p.preencher(uranyx)
    assert.deepEqual({ ...p.rascunhos.value.m1 }, { sac: 'contato@uranyx.com.br', admin: 'admin@uranyx.com.br' })
    assert.equal(p.sujo(uranyx), true)
    p.rascunhos.value.m1.sac = ' SAC@Uranyx.com.br '
    await p.salvar(uranyx)
    const put = calls.find(c => c.opts.method === 'PUT')
    assert.equal(put.url, '/api/marca-emails/m1')
    assert.deepEqual(put.opts.body, { sac: 'sac@uranyx.com.br', admin: 'admin@uranyx.com.br' })
    assert.equal(uranyx.emails.admin, 'admin@uranyx.com.br')
    assert.equal(p.sujo(uranyx), false)
    assert.match(p.success.value, /uranyx/)
    // Linha sem mudança não salva.
    await p.salvar(locagil)
    assert.equal(calls.filter(c => c.opts.method === 'PUT').length, 1)
  }
  {
    const { p, calls } = page({ edit: false })
    await p.load()
    p.rascunhos.value.m2.sac = 'sac@locagil.com.br'
    await p.salvar(p.grid.value.rows[1])
    assert.equal(calls.filter(c => c.opts.method === 'PUT').length, 0)
  }
  {
    const { p } = page({ fail: true })
    await p.load()
    const row = p.grid.value.rows[1]
    p.rascunhos.value.m2.sac = 'sac@locagil.com.br'
    await p.salvar(row)
    assert.equal(p.rascunhos.value.m2.sac, 'sac@locagil.com.br')
    assert.equal(row.emails.sac, null)
    assert.match(p.error.value, /locagil: Falha ao salvar/)
  }
  {
    const { p, calls } = page({ confirma: false })
    await p.load()
    p.rascunhos.value.m2.sac = 'sac@locagil.com.br'
    await p.load()
    assert.equal(calls.filter(c => c.url === '/api/marca-emails').length, 1)
    assert.equal(p.rascunhos.value.m2.sac, 'sac@locagil.com.br')
  }
  {
    const { p, copias } = page()
    await p.load()
    await p.copiar('sac@uranyx.com.br')
    assert.deepEqual(copias, ['sac@uranyx.com.br'])
    assert.equal(p.copiado.value, 'sac@uranyx.com.br')
  }
  {
    // Assinatura: a API monta (marca, caixa, e-mail e WhatsApp da tela); a tela
    // espera parar de digitar, e só a última resposta vale.
    const { p, copias, calls, rodar } = page()
    await p.load()
    await rodar()
    assert.equal(p.sigRow.value.marca.id, 'm1')
    assert.equal(p.sigEmail.value, 'sac@uranyx.com.br')
    assert.equal(p.sigFone.value, '+55 11 98351-7003')
    assert.equal(p.assinaturaHtml.value, '<p>m1|sac|sac@uranyx.com.br|+55 11 98351-7003</p>')
    assert.equal(p.sigCarregando.value, false)
    // Admin: o e-mail da caixa vira admin@ (a sugestão do site) e a prévia segue.
    p.sigTipo.value = 'admin'
    await Vue.nextTick()
    assert.equal(p.sigEmail.value, 'admin@uranyx.com.br')
    assert.equal(p.sigCarregando.value, true)
    // Atualizando: o copiar não copia a de antes.
    await p.copiarAssinatura()
    assert.equal(copias.length, 0)
    await rodar()
    assert.equal(p.assinaturaHtml.value, '<p>m1|admin|admin@uranyx.com.br|+55 11 98351-7003</p>')
    // Digitar rápido = um pedido só (o último).
    const antes = calls.filter(c => c.url.includes('/assinatura')).length
    p.sigFone.value = '+55 11 9'
    await Vue.nextTick()
    p.sigFone.value = '+55 11 90000-0000'
    await rodar()
    assert.equal(calls.filter(c => c.url.includes('/assinatura')).length, antes + 1)
    assert.match(p.assinaturaHtml.value, /\+55 11 90000-0000/)
    // Outra marca: o e-mail e o fone voltam ao cadastro dela.
    p.sigMarcaId.value = 'm2'
    await rodar()
    assert.equal(p.assinaturaHtml.value, '<p>m2|admin|admin@marca.com.br|</p>')
    await p.copiarAssinatura()
    const item = copias.at(-1)
    assert.equal(item.data['text/html'].type, 'text/html')
    assert.equal(item.data['text/html'].text, p.assinaturaHtml.value)
    assert.equal(item.data['text/plain'].text, 'm2 admin')
    assert.match(p.sigAviso.value, /copiada/)
  }
  {
    // Pedidos sobrepostos: a resposta velha que chega depois de uma mudança
    // nova não aparece nem libera o copiar; a falha do último limpa a prévia.
    const { p, copias, disparar, adiados } = page({ adiar: true })
    await p.load()
    await disparar()
    adiados.shift().ok()
    await Vue.nextTick(); await Vue.nextTick()
    assert.equal(p.assinaturaHtml.value, '<p>m1|sac|sac@uranyx.com.br|+55 11 98351-7003</p>')
    assert.equal(p.sigCarregando.value, false)
    // Pedido B em curso; a pessoa digita de novo (timer C pendente); B chega.
    p.sigEmail.value = 'sac@uranyx.com.b'
    await disparar()
    p.sigEmail.value = 'sac@uranyx.com.br2'
    await Vue.nextTick()
    adiados.shift().ok()
    await Vue.nextTick(); await Vue.nextTick()
    assert.equal(p.assinaturaHtml.value, '<p>m1|sac|sac@uranyx.com.br|+55 11 98351-7003</p>', 'a resposta de B não aparece')
    assert.equal(p.sigCarregando.value, true, 'C ainda vem: o copiar continua desligado')
    await p.copiarAssinatura()
    assert.equal(copias.length, 0)
    // C falha: a prévia some (nunca fica a de antes para copiar).
    await disparar()
    adiados.shift().falha()
    await Vue.nextTick(); await Vue.nextTick()
    assert.equal(p.assinaturaHtml.value, '')
    assert.match(p.sigErro.value, /Sem rede/)
    assert.equal(p.sigCarregando.value, false)
    await p.copiarAssinatura()
    assert.equal(copias.length, 0)
    // Mudar de novo apaga o erro.
    p.sigTipo.value = 'admin'
    await Vue.nextTick()
    assert.equal(p.sigErro.value, '')
  }
  {
    // "recarregar" refaz a prévia: a que falhou tenta de novo.
    const { p, calls, adiados, disparar } = page({ adiar: true })
    await p.load()
    await disparar()
    adiados.shift().falha()
    await Vue.nextTick(); await Vue.nextTick()
    assert.match(p.sigErro.value, /Sem rede/)
    await p.load()
    await disparar()
    adiados.shift().ok()
    await Vue.nextTick(); await Vue.nextTick()
    assert.equal(p.sigErro.value, '')
    assert.equal(p.assinaturaHtml.value, '<p>m1|sac|sac@uranyx.com.br|+55 11 98351-7003</p>')
    assert.equal(calls.filter(c => c.url.includes('/assinatura')).length, 2)
  }
  {
    // A API falhou: a mensagem aparece e o copiar não copia nada.
    const { p, copias, rodar } = page({ assinaturaFalha: true })
    await p.load()
    await rodar()
    assert.equal(p.assinaturaHtml.value, '')
    assert.match(p.sigErro.value, /Sem rede/)
    await p.copiarAssinatura()
    assert.equal(copias.length, 0)
  }
  {
    // M-150 Empresa: o menu busca as empresas uma vez, em A–Z; marcar grava SÓ company_id e fecha;
    // desmarcar grava vazio; a Assinatura é refeita depois de gravar.
    const { p, calls, rodar } = page()
    await p.load()
    await rodar()
    const [uranyx, locagil] = p.grid.value.rows
    p.abrirEmpresa(locagil, true)
    assert.equal(p.empresaAberta.value, 'm2')
    await p.carregarEmpresas()
    await p.carregarEmpresas()
    assert.equal(calls.filter((c) => c.url === '/api/marcas/empresas').length, 1, 'busca uma vez')
    assert.deepEqual(p.empresas.value.map(p.empresaLabel), ['7BUYERS — 7BUYERS CLUB SC', 'URANYX — URANYX LLC'], 'em A–Z')
    const assinaturas = () => calls.filter((c) => c.url.includes('/assinatura')).length
    const antes = assinaturas()
    await p.escolherEmpresa(locagil, 'c1')
    assert.equal(p.empresaAberta.value, null, 'marcar fecha o menu')
    let patch = calls.filter((c) => c.opts.method === 'PATCH').at(-1)
    assert.equal(patch.url, '/api/marcas/m2', 'pela gravação de Marcas')
    assert.deepEqual(patch.opts.body, { company_id: 'c1' }, 'só o campo mexido')
    assert.equal(locagil.marca.empresa_razao_social, '7BUYERS CLUB SC')
    await rodar()
    assert.equal(assinaturas(), antes + 1, 'a Assinatura usa o valor novo')
    await p.escolherEmpresa(uranyx, 'c2')
    patch = calls.filter((c) => c.opts.method === 'PATCH').at(-1)
    assert.deepEqual(patch.opts.body, { company_id: null }, 'desmarcar a marcada grava vazio')
    assert.equal(uranyx.marca.empresa_razao_social, null)
    // Clique fora / Esc: fecha sem gravar.
    const n = calls.filter((c) => c.opts.method === 'PATCH').length
    p.abrirEmpresa(uranyx, true)
    p.abrirEmpresa(uranyx, false)
    assert.equal(p.empresaAberta.value, null)
    assert.equal(calls.filter((c) => c.opts.method === 'PATCH').length, n)
  }
  {
    // M-150 Site: grava ao sair do campo, só `site`; sem mudança não grava; sem http(s) explica.
    const { p, calls, rodar } = page()
    await p.load()
    await rodar()
    const [uranyx, locagil] = p.grid.value.rows
    assert.equal(p.sites.value.m1, 'https://www.uranyx.com.br/')
    assert.equal(p.sites.value.m2, '')
    await p.gravarSite(uranyx)
    assert.equal(calls.filter((c) => c.opts.method === 'PATCH').length, 0, 'sem mudança não grava')
    p.sites.value.m2 = 'locagil.com.br'
    await p.gravarSite(locagil)
    assert.equal(calls.filter((c) => c.opts.method === 'PATCH').length, 0, 'sem http(s) não vai')
    assert.match(p.error.value, /locagil: Site precisa começar com http/)
    p.sites.value.m2 = ' https://locagil.com.br '
    const antes = calls.filter((c) => c.url.includes('/assinatura')).length
    await p.gravarSite(locagil)
    const patch = calls.filter((c) => c.opts.method === 'PATCH').at(-1)
    assert.deepEqual(patch.opts.body, { site: 'https://locagil.com.br' })
    assert.equal(locagil.marca.site, 'https://locagil.com.br')
    assert.equal(p.sugestao(locagil.marca, 'sac'), 'sac@locagil.com.br', 'a sugestão usa o site novo')
    await rodar()
    assert.equal(calls.filter((c) => c.url.includes('/assinatura')).length, antes + 1, 'a Assinatura é refeita')
    p.sites.value.m2 = ''
    await p.gravarSite(locagil)
    assert.deepEqual(calls.filter((c) => c.opts.method === 'PATCH').at(-1).opts.body, { site: null }, 'vazio = sem site')
    // O Salvar da linha segue só para SAC e Admin.
    p.rascunhos.value.m2.sac = 'sac@locagil.com.br'
    await p.salvar(locagil)
    const put = calls.find((c) => c.opts.method === 'PUT')
    assert.deepEqual(Object.keys(put.opts.body).sort(), ['admin', 'sac'])
  }
  {
    // Quem não pode editar Marcas vê só o texto: o menu não abre e nada grava.
    const { p, calls } = page({ editMarcas: false })
    await p.load()
    const [uranyx] = p.grid.value.rows
    assert.equal(p.canEditMarcas.value, false)
    p.abrirEmpresa(uranyx, true)
    assert.equal(p.empresaAberta.value, null)
    await p.escolherEmpresa(uranyx, 'c1')
    p.sites.value.m1 = 'https://outro.com.br'
    await p.gravarSite(uranyx)
    assert.equal(calls.filter((c) => c.opts.method === 'PATCH' || c.url === '/api/marcas/empresas').length, 0)
  }
  {
    // Falha ao gravar: a mensagem aparece e a linha fica como estava.
    const { p } = page({ patchFalha: true })
    await p.load()
    const [, locagil] = p.grid.value.rows
    await p.escolherEmpresa(locagil, 'c1')
    assert.match(p.error.value, /locagil: Sem permissão/)
    assert.equal(locagil.marca.company_id, null)
  }
  console.log('email-padroes-sfc: ok')
})().catch(e => { console.error(e); process.exit(1) })
