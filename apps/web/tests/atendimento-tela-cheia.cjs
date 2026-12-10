// node tests/atendimento-tela-cheia.cjs — a TELA CHEIA do Atendimento SAIU (M-729, Prévia 138,
// 10/12/2026). O dono: "excluir as informações dos 4 quadros em vermelho e opção tela cheia". A
// tela cheia (03/11/2026) tirava o menu lateral, a barra do topo e o título, e as abas viravam uma
// barra de ícones com os contadores; entrava pelo botão "Tela cheia" ou por Ctrl+Shift+F e o
// navegador lembrava. Agora:
//  - o cabeçalho tem só o título "Atendimento" e o atualizar (sem "Tela cheia" e sem o botão da
//    tela inteira do navegador);
//  - nada da página liga o `useTelaCheia` (o layout segue lendo, sempre desligado) nem lê a escolha
//    guardada (`davinci.atendimento.telaCheia`); sem o atalho e sem a barra de ícones;
//  - a Caixa continua indo até o fim da janela (a altura medida abaixo do topo).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const semComentarios = (texto) => texto.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')

const pagina = web('pages/atendimento.vue')
const { descriptor, errors } = parse(pagina, { filename: 'atendimento.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
assert.deepEqual(compileTemplate({ source: tpl, filename: 'atendimento.vue', id: 'atendimento', compilerOptions: { isTS: true } }).errors, [], 'o template compila')
const setup = semComentarios(descriptor.scriptSetup.content)
const template = semComentarios(tpl)

// ------------------------------------------------ o cabeçalho: só o título e o atualizar
{
  const cabecalho = (/<PageHeader[\s\S]*?<\/PageHeader>/.exec(template) || [''])[0]
  assert.ok(cabecalho, 'o cabeçalho está na página')
  assert.match(cabecalho, /<PageHeader title="Atendimento">/, 'só o título, sem o subtítulo')
  assert.doesNotMatch(cabecalho, /description=|subtitle=/)
  const botoes = [...cabecalho.matchAll(/<Button\b/g)]
  assert.equal(botoes.length, 1, 'um botão só: o atualizar')
  assert.match(cabecalho, /<RotateCcw\b/)
  assert.doesNotMatch(cabecalho, /Tela cheia|Maximize|Minimize|Expand|Shrink/)
}

// ------------------------------------------------ nada da tela cheia na página
{
  assert.doesNotMatch(setup, /useTelaCheia|telaCheia|requestFullscreen|exitFullscreen|fullscreenElement/)
  assert.doesNotMatch(setup, /davinci\.atendimento\.telaCheia/, 'a escolha guardada não é mais lida')
  assert.doesNotMatch(setup, /shiftKey[\s\S]{0,80}['"]f['"]|key === 'F'/, 'sem o atalho Ctrl+Shift+F')
  assert.doesNotMatch(template, /telaCheia|data-barra-icones|data-tela-cheia/)
  assert.doesNotMatch(template, /Tela cheia/)
  // O aviso de que saiu fica no código (o marcador que os outros testes usam).
  assert.match(pagina, /\/\/ ─── tela cheia: SAIU \(M-729, 10\/12\/2026\)/)
}

// ------------------------------------------------ o layout segue lendo, sempre desligado
{
  const layout = web('layouts/default.vue')
  assert.match(layout, /const telaCheia = useTelaCheia\(\)/)
  assert.match(web('composables/useTelaCheia.ts'), /useState<boolean>\('app:telaCheia', \(\) => false\)/)
  // Ninguém mais liga a tela cheia: nenhuma página nem componente escreve nela.
  const pastas = ['pages', 'components', 'layouts']
  const arquivos = []
  const andar = (d) => {
    for (const e of fs.readdirSync(path.resolve(__dirname, '..', d), { withFileTypes: true })) {
      const rel = `${d}/${e.name}`
      if (e.isDirectory()) andar(rel)
      else if (/\.(vue|ts)$/.test(e.name)) arquivos.push(rel)
    }
  }
  pastas.forEach(andar)
  for (const rel of arquivos) {
    assert.doesNotMatch(web(rel), /telaCheia\.value\s*=|useTelaCheia\(\)\.value\s*=/, rel)
  }
}

// ------------------------------------------------ a Caixa até o fim da janela
{
  assert.match(template, /<div ref="topoEl" class="space-y-3">/, 'o bloco medido acima da Caixa')
  assert.match(template, /:style="\{ height: alturaCaixa \}"/)
  assert.match(setup, /if \(!el \|\| !naCaixa\.value\) return/)
}
console.log('ok — atendimento-tela-cheia')
