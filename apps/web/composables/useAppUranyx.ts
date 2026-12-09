// Chamadas do módulo App Uranyx: tudo passa por /api/app-uranyx/* (a API do
// DaVinci repassa para /admin/* da API do app com o token da equipe, que
// nunca chega ao navegador). Ver lib/appUranyx.ts.
//
// `indisponivel` é a faixa comum das telas: quando a API do app está fora do
// ar ou o DaVinci está sem a configuração (503 app_uranyx_indisponivel) numa
// LEITURA (GET), a tela troca o conteúdo pelo aviso; a próxima chamada que der
// certo limpa. Numa alteração (POST/PATCH/PUT/DELETE) a tela fica: o erro
// aparece na própria ação, com a frase da API do DaVinci. Tempo esgotado numa
// alteração não quer dizer "nada foi alterado" (ela pode ter sido feita).
import {
  comprimirFoto, erroAppUranyx, FOTO_MAQUINA_LADO_REDUZIDO, FOTO_MAQUINA_MAX_BYTES, FOTO_MAQUINA_QUALIDADE_REDUZIDA,
  normalizarRelatorio, precisaReduzirFotoMaquina,
  type ArquivoEnviado, type FotoMaquinaEnviada, type ReceitaMaquina, type RelatorioSync, type RelatorioSyncApi,
} from '~/lib/appUranyx'

export function useAppUranyx() {
  const { api } = useApi()
  const indisponivel = useState<string | null>('app-uranyx:indisponivel', () => null)

  async function chamar<T>(caminho: string, opts: Record<string, any> = {}): Promise<T> {
    const leitura = ['GET', 'HEAD'].includes(String(opts.method || 'GET').toUpperCase())
    try {
      const r = await api<T>(`/api/app-uranyx/${caminho.replace(/^\/+/, '')}`, opts)
      indisponivel.value = null
      return r
    } catch (e: any) {
      const er = erroAppUranyx(e)
      // A frase da API do DaVinci (em `texto`) diz o porquê: fora do ar, sem
      // configuração ou sem resposta a tempo.
      if (er.indisponivel && leitura) indisponivel.value = er.texto
      throw e
    }
  }

  // POST /admin/arquivos (multipart `arquivo`, `nome` opcional) → {id, url, mime, tamanho, nome}.
  function subirArquivo(arquivo: File, nome?: string): Promise<ArquivoEnviado> {
    const fd = new FormData()
    fd.append('arquivo', arquivo, arquivo.name)
    if (nome) fd.append('nome', nome)
    return chamar<ArquivoEnviado>('arquivos', { method: 'POST', body: fd })
  }

  // POST /admin/maquina/fotos (multipart `arquivo`) → {caminho, largura, altura,
  // tamanho, sha256, ja_existia}: a foto da receita da máquina (Smart Cooking,
  // contrato 2, seção 6.5). A API do app recorta 3:2 e grava JPEG 1200×800: a
  // foto vai como está, sem o `comprimirFoto` de 1600 px. Só acima de 15 MB (o
  // teto dela) o navegador reduz para 3000 px antes. O erro de reduzir (no
  // navegador) vem com `local: true` e a frase pronta.
  async function subirFotoMaquina(arquivo: File): Promise<FotoMaquinaEnviada> {
    let final = arquivo
    if (precisaReduzirFotoMaquina(arquivo)) {
      try {
        final = await comprimirFoto(arquivo, FOTO_MAQUINA_LADO_REDUZIDO, FOTO_MAQUINA_QUALIDADE_REDUZIDA)
      } catch (e: any) {
        throw Object.assign(new Error(e?.message || 'Não deu para reduzir a foto.'), { local: true })
      }
      if (final.size > FOTO_MAQUINA_MAX_BYTES) {
        throw Object.assign(new Error('Mesmo reduzida, a foto passa de 15 MB. Escolha outra.'), { local: true })
      }
    }
    const fd = new FormData()
    fd.append('arquivo', final, final.name)
    return chamar<FotoMaquinaEnviada>('maquina/fotos', { method: 'POST', body: fd })
  }

  // PUT /admin/maquina/receitas/{id}/foto?idioma= (seção 6.16): troca a foto
  // principal de uma receita do fornecedor (ou de uma tradução) pela foto já
  // enviada; `null` volta à original. Responde a receita no formato do GET.
  function trocarFotoMaquina(id: number, idioma: string, foto: string | null, revisao: number): Promise<ReceitaMaquina> {
    return chamar<ReceitaMaquina>(`maquina/receitas/${id}/foto`, { method: 'PUT', query: { idioma }, body: { foto, revisao } })
  }

  // GET /admin/catalogo/sincronizacao: o relatório da última cópia do site.
  // `null` quando a cópia nunca rodou (a API responde 404 ou vazio).
  async function ultimoRelatorio(): Promise<RelatorioSync | null> {
    try {
      return normalizarRelatorio(await chamar<RelatorioSyncApi | null>('catalogo/sincronizacao'))
    } catch (e: any) {
      if (erroAppUranyx(e).status === 404) return null
      throw e
    }
  }

  return { chamar, subirArquivo, subirFotoMaquina, trocarFotoMaquina, ultimoRelatorio, indisponivel }
}
