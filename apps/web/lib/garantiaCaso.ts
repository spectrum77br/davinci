// O que o meio (M-904) e o resumo (M-905) do caso da aba Garantia usam juntos: as rotas do caso, a
// frase do erro e o PDF numa aba nova. Nada aqui guarda estado.
import { erroDaApi } from '~/components/AtendimentoPlataforma.vue'
import { ERROS as ERROS_DA_GARANTIA } from '~/lib/garantias'

type Api = <T>(url: string, opts?: any) => Promise<T>

export type PartesDoPdf = 'historico' | 'laudo' | 'tudo'
export function rotaDoCaso(id: number, resto: string): string {
  return `/api/garantias/sac/${id}/${resto}`
}
export function rotaDoPdf(id: number, partes: PartesDoPdf): string {
  return rotaDoCaso(id, `pdf?partes=${partes}`)
}
export function nomeDoPdf(protocolo: string, partes: PartesDoPdf): string {
  return `garantia_${protocolo}_${partes}.pdf`
}

// As recusas das rotas novas do caso que ainda não tinham frase na tela.
export const ERROS_DO_CASO: Record<string, string> = {
  sem_laudo: 'Este caso ainda não tem laudo salvo.',
  email_nao_encontrado: 'E-mail não encontrado neste caso.',
}
// O erro da API numa frase só. O código sem frase nossa usa a do servidor; sem ela, a `padrao`
// (nunca o código cru).
export function fraseDoErro(e: any, padrao: string): string {
  const d = e?.data?.detail
  const code = typeof d === 'string' ? d : (typeof d?.code === 'string' ? d.code : '')
  const nossa = ERROS_DO_CASO[code] || ERROS_DA_GARANTIA[code]
  if (nossa) return nossa
  const { texto, motivos } = erroDaApi(e, padrao)
  return [code && texto === code ? padrao : texto, ...motivos].join(': ')
}

// A rota que devolve arquivo (responseType blob) manda o erro também como Blob: lê o JSON numa
// cópia, porque o `data` do FetchError é só leitura.
export async function erroLegivel(e: any): Promise<{ data: any; status: number | undefined }> {
  let data = e?.data
  if (data instanceof Blob) {
    try { data = JSON.parse(await data.text()) } catch { data = null }
  }
  return { data, status: e?.status ?? e?.statusCode ?? e?.response?.status }
}

// O PDF do caso (M-901) numa aba nova. A aba abre JÁ no clique: depois de esperar o servidor, o
// navegador a bloquearia sem aviso. Devolve a frase do que deu errado, ou null.
export async function abrirPdfDoCaso(api: Api, caso: { id: number; protocolo: string }, partes: PartesDoPdf): Promise<string | null> {
  const aba = window.open('', '_blank')
  if (aba) {
    aba.opener = null
    try {
      aba.document.title = `Garantia ${caso.protocolo}`
      aba.document.body.textContent = 'Carregando o PDF…'
    } catch {
      // aba de outro jeito (extensão, política do navegador): segue sem o aviso
    }
  }
  try {
    const pdf = await api<Blob>(rotaDoPdf(caso.id, partes), { responseType: 'blob' })
    const url = URL.createObjectURL(pdf)
    if (!aba) {
      // Bloqueador de janelas: baixa o PDF.
      const a = document.createElement('a')
      a.href = url
      a.download = nomeDoPdf(caso.protocolo, partes)
      document.body.appendChild(a)
      a.click()
      a.remove()
    } else if (!aba.closed) {
      aba.location.href = url
    }
    // O leitor já carregou; depois de 1 minuto o link some da memória.
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
    return null
  } catch (e) {
    aba?.close()
    return fraseDoErro(await erroLegivel(e), 'Não deu para abrir o PDF')
  }
}
