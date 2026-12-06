// Run from apps/web: node tests/midias-produto-quadro.cjs
// M-126 (28/11/2026): os quadros "Fotos medidas" e "Fotos salvado" do cadastro do produto (Produtos 2)
// abrem a MESMA janela do quadro Fotos (MidiasProdutoDrawer), mas pelo código do produto e pelo quadro
// (prop `quadro`). O que este teste trava, com o componente de verdade e sem rede:
//  · com `quadro`: só as abas Fotos e Vídeos, sem "Trocar pasta…" (nem desligar), a pasta do 1º envio
//    é a que o servidor disse, e TODAS as rotas são as do quadro (/api/produto-midias/{sku}/{quadro}:
//    upload, midias, arquivo, video, recontar); PDF/ZIP recusados como no quadro Fotos;
//  · sem `quadro` (a Tabela de Preços, Fotos e Embalagem do cadastro): o painel de sempre, com as rotas
//    da linha, a aba Embalagens e o "Trocar pasta…".
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const requerer = (nome) => (nome === 'lucide-vue-next' ? icones : require(nome))
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = () => new Promise((r) => setTimeout(r, 0))

function montar(props, respostas) {
  const filename = path.resolve(__dirname, '../components/MidiasProdutoDrawer.vue')
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'midias', inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'midias', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [])
  const chamadas = []
  const avisos = []
  const emitidos = []
  const montados = []
  const api = async (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET', arquivos: opts.body instanceof FormData ? opts.body.getAll('files').map((f) => f.name) : undefined })
    for (const [chave, valor] of Object.entries(respostas)) {
      if (url === chave || url.startsWith(`${chave}?`)) return structuredClone(typeof valor === 'function' ? valor(url, opts) : valor)
    }
    throw new Error(`rota inesperada: ${url}`)
  }
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    useApi: () => ({ api }),
    useToasts: () => ({ success: (t, l) => avisos.push(['ok', t, l]), error: (t, l) => avisos.push(['erro', t, l]), warning: (t, l) => avisos.push(['aviso', t, l]), info: (t, l) => avisos.push(['info', t, l]) }),
    confirm: () => true,
    window: { addEventListener: () => {}, removeEventListener: () => {} },
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const reativo = Vue.reactive({ ...props })
  const bruto = comp.setup(reativo, { emit: (...a) => emitidos.push(a), expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho, reativo) })
    a.config.warnHandler = () => {}
    return semComentarios(await renderToString(a))
  }
  return { html, estado, chamadas, avisos, emitidos, reativo, async montar() { for (const fn of montados) await fn(); await esperar() } }
}
const arquivo = (nome) => new File([new Uint8Array([1, 2, 3])], nome)

;(async () => {
  // ------------------------------------------------ o quadro do produto (Fotos medidas)
  const base = '/api/produto-midias/dg115.ci/medidas'
  const pasta = '/Produtos 2/Fotos por produto/dg115/Fotos medidas'
  const aplicados = []
  const produto = { id: 'produto-midias/dg115/medidas', sku: 'dg115', name: 'Fotos medidas', department: '', fotos_url: null, fotos_path: null, embalagens_url: null, embalagens_path: null, fotos_count: null, videos_count: null, embalagens_count: null, midias_contadas_em: null }
  const q = montar(
    {
      produto, abaInicial: 'fotos', podeEditar: true, irmaos: [],
      quadro: { titulo: 'Fotos medidas', base, pastaDestino: pasta },
      // Como a moldura (ErpTelas.aplicarQuadro): o que volta entra no produto aberto.
      aplicar: (id, campos) => { aplicados.push([id, campos]); Object.assign(q.reativo.produto, campos) },
    },
    {
      [`${base}/upload`]: { sku: 'dg115.ci', uploaded: 2, quadro: 'medidas', titulo: 'Fotos medidas', sku_base: 'dg115', fotos_path: pasta, fotos_url: 'https://mega.nz/folder/m', fotos_count: 1, videos_count: 1, midias_contadas_em: '2026-11-28T12:00:00Z', pasta_destino: pasta },
      [`${base}/midias`]: (url) => ({ pasta, url: 'https://mega.nz/folder/m', arquivos: url.endsWith('tipo=videos') ? [{ nome: 'b.mp4', ext: 'mp4', imagem: false }] : [{ nome: 'a.jpg', ext: 'jpg', imagem: true }] }),
      [`${base}/recontar`]: { sku: 'dg115.ci', quadro: 'medidas', titulo: 'Fotos medidas', sku_base: 'dg115', fotos_path: pasta, fotos_url: 'https://mega.nz/folder/m', fotos_count: 1, videos_count: 1, midias_contadas_em: '2026-11-28T12:05:00Z', pasta_destino: pasta },
    },
  )
  await q.montar()
  // Sem pasta ainda: nada é pedido ao MEGA; a área de envio diz onde o 1º envio cria a pasta.
  // M-137: sem a linha "Sem pasta ainda — o 1º envio cria …" e sem o texto de lista vazia.
  assert.deepEqual(q.chamadas, [])
  let html = await q.html()
  assert.match(html, /<h3[^>]*>Fotos medidas<\/h3>/)
  assert.match(html, /Do produto: vale para o código dg115 em todas as tags\./)
  assert.match(html, /vão para <span[^>]*>\/Produtos 2\/Fotos por produto\/dg115\/Fotos medidas</)
  assert.doesNotMatch(html, /Sem pasta ainda|Pasta no MEGA:|o 1º envio cria|ainda não tem pasta no MEGA|Nenhuma foto|Nenhum vídeo/)
  assert.deepEqual([...html.matchAll(/data-icone="(?:Image|Film|Package)"[^>]*><\/i>\s*([^<]+?)\s*</g)].map((m) => m[1]), ['Fotos', 'Vídeos'])
  assert.doesNotMatch(html, /data-icone="Package"/)
  assert.doesNotMatch(html, /Embalagens/)
  assert.doesNotMatch(html, /Trocar pasta|Escolher pasta existente|Desligar a pasta|Esta pasta também é usada por/)
  // PDF não entra (o mesmo filtro do quadro Fotos), sem ir ao servidor.
  await q.estado.enviar([arquivo('arte.pdf')])
  assert.deepEqual(q.chamadas, [])
  assert.equal(q.estado.erroEnvio, 'Não aceito aqui: arte.pdf. Aqui entram só fotos e vídeos.')
  // Envio: pela rota do quadro (um envio só, fotos e vídeos); o resultado volta pelo `aplicar`.
  await q.estado.enviar([arquivo('a.jpg'), arquivo('b.mp4')])
  await esperar()
  assert.deepEqual(q.chamadas.slice(0, 2), [
    { url: `${base}/upload`, metodo: 'POST', arquivos: ['a.jpg', 'b.mp4'] },
    { url: `${base}/midias?tipo=fotos`, metodo: 'GET', arquivos: undefined },
  ])
  assert.deepEqual(aplicados, [['produto-midias/dg115/medidas', { fotos_url: 'https://mega.nz/folder/m', fotos_path: pasta, fotos_count: 1, videos_count: 1, midias_contadas_em: '2026-11-28T12:00:00Z' }]])
  assert.deepEqual(q.emitidos.filter((e) => e[0] === 'enviando'), [['enviando', true], ['enviando', false]])
  assert.deepEqual(q.avisos.at(-1), ['ok', 'Enviado para o MEGA', [`2 arquivo(s) em ${pasta}`]])
  // Miniatura, arquivo e vídeo pelas rotas do quadro.
  assert.equal(q.estado.urlArquivo('a.jpg', false, true), `${base}/midias/arquivo?nome=a.jpg&miniatura=1`)
  assert.equal(q.estado.urlArquivo('a.jpg', true), `${base}/midias/arquivo?nome=a.jpg&baixar=1`)
  assert.equal(q.estado.urlVideo({ nome: 'b.mp4', ext: 'mp4', imagem: false }), `${base}/midias/video?nome=b.mp4`)
  html = await q.html()
  assert.match(html, new RegExp(`src="${base.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')}/midias/arquivo\\?nome=a\\.jpg&amp;miniatura=1"`))
  q.estado.aba = 'videos'
  await esperar()
  assert.equal(q.chamadas.at(-1).url, `${base}/midias?tipo=videos`)
  // Recontar: pela rota do quadro; o aviso não fala de embalagem.
  await q.estado.recontar()
  assert.equal(q.chamadas.find((c) => c.url.endsWith('/recontar')).url, `${base}/recontar`)
  assert.deepEqual(q.avisos.find((a) => a[1] === 'Pasta recontada'), ['ok', 'Pasta recontada', ['1 foto(s), 1 vídeo(s)']])
  // Nenhuma rota da linha da Tabela de Preços foi chamada.
  assert.ok(q.chamadas.every((c) => c.url.startsWith(`${base}/`)), JSON.stringify(q.chamadas))

  // ------------------------------------------------ a linha da Tabela de Preços (de sempre)
  const LINHA = '7b0c2c1e-8f0e-4c55-9a51-2f0b8a3c1d10'
  const linha = { id: LINHA, sku: 'dg052,dg053', name: 'uranyx A17', department: 'celular', fotos_url: 'https://mega.nz/folder/x', fotos_path: '/Celular/A17', embalagens_url: null, embalagens_path: null, fotos_count: 3, videos_count: 1, embalagens_count: null, midias_contadas_em: null }
  const l = montar(
    // M-137: pasta dividida com outra linha (irmaos) e aba Embalagens vazia, como o dg115 do pedido.
    { produto: linha, abaInicial: 'fotos', podeEditar: true, irmaos: [{ id: 'outra', sku: 'dg055', name: 'uranyx A17 pro max 12.64' }], aplicar: () => {} },
    {
      [`/api/pricing/mega/products/${LINHA}/midias`]: (url) => ({ pasta: '/Celular/A17', url: 'https://mega.nz/folder/x', arquivos: url.endsWith('tipo=embalagens') ? [] : [{ nome: 'a.jpg', ext: 'jpg', imagem: true }] }),
      [`/api/pricing/mega/products/${LINHA}/fotos/upload`]: { fotos_count: 4 },
    },
  )
  await l.montar()
  assert.deepEqual(l.chamadas.map((c) => c.url), [`/api/pricing/mega/products/${LINHA}/midias?tipo=fotos`])
  const htmlLinha = await l.html()
  assert.match(htmlLinha, /Embalagens/)
  assert.match(htmlLinha, /Trocar pasta…/)
  assert.doesNotMatch(htmlLinha, /Do produto: vale para o código/)
  // M-137: o botão do cabeçalho é só "Abrir" (mesmo ícone e link); Copiar link fica; sem a linha da
  // pasta e sem a faixa azul da pasta dividida, mesmo com outra linha na mesma pasta.
  assert.match(htmlLinha, /href="https:\/\/mega\.nz\/folder\/x"[^>]*class="btn btn-sm h-7 py-0"><i data-icone="ExternalLink"[^>]*><\/i>\s*Abrir\s*<\/a>/)
  assert.match(htmlLinha, /data-icone="Copy"[^>]*><\/i>\s*Copiar link/)
  assert.doesNotMatch(htmlLinha, /Abrir no MEGA|Pasta no MEGA:|Esta pasta também é usada por|dg055/)
  // Códigos em 12px, ainda em letra de máquina; aba ativa sem negrito.
  assert.match(htmlLinha, /class="rounded bg-muted px-1\.5 py-0\.5 font-mono text-xs">dg052</)
  assert.doesNotMatch(htmlLinha, /bg-background shadow-sm font-medium/)
  assert.equal(l.estado.urlArquivo('a.jpg'), `/api/pricing/mega/products/${LINHA}/midias/arquivo?nome=a.jpg`)
  await l.estado.enviar([arquivo('c.jpg')])
  assert.equal(l.chamadas.find((c) => c.metodo === 'POST').url, `/api/pricing/mega/products/${LINHA}/fotos/upload`)
  l.estado.aba = 'embalagens'
  assert.equal(l.estado.textoRecusados(['x.exe']), 'Não aceito aqui: x.exe. Embalagens aceita fotos, PDF, AI, PSD, EPS, CDR, SVG, Affinity (.af) e ZIP. Vídeo vai na aba Vídeos.')
  // M-137: aba Embalagens vazia mostra só a área de envio (com o "vão para"), sem texto de lista vazia.
  await esperar()
  assert.equal(l.chamadas.at(-1).url, `/api/pricing/mega/products/${LINHA}/midias?tipo=embalagens`)
  const htmlEmb = await l.html()
  assert.match(htmlEmb, /vão para <span[^>]*>\/Celular\/A17\/Embalagens</)
  assert.doesNotMatch(htmlEmb, /Nenhuma embalagem|Arraste as fotos da caixa/)
  // M-529 (06/12/2026): "MEGA não conectado" manda ao selo no menu Configuração de Estoque › Produtos
  // (a sub-aba Produtos da tela Vendas, com o selo no topo, sai; o cadastro do Produtos 2 nunca teve
  // selo no topo) e continua avisando quem abriu a janela (mega-desconectado).
  const antes = l.emitidos.length
  const desconectado = l.estado.mensagemErro({ statusCode: 502, data: { detail: { code: 'mega_sidecar', message: 'not logged in' } } })
  assert.equal(desconectado, 'Conta MEGA não conectada — conecte em Estoque › Produtos, menu Configuração › "MEGA desconectado — Conectar"')
  assert.doesNotMatch(desconectado, /topo|Bling/)
  assert.deepEqual(l.emitidos.slice(antes), [['mega-desconectado']])
  console.log('ok midias-produto-quadro')
})().catch((e) => { console.error(e); process.exit(1) })
