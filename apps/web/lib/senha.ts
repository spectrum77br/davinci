// A senha de acesso do DaVinci (M-948, 15/12/2026): 4 números, para todos. Quem manda é o servidor
// (services/senha_trava); aqui só o que o campo aceita e as frases da tela Entrar.

/** O campo da senha nova: só números, no máximo 4. */
export function soQuatroNumeros(texto: unknown): string {
  return String(texto ?? '').replace(/[^0-9]/g, '').slice(0, 4)
}

/** Para o `@input` do campo: limpa o que foi digitado ou colado e devolve o que fica. */
export function campoDaSenha(e: Event): string {
  const campo = e.target as HTMLInputElement
  const limpo = soQuatroNumeros(campo.value)
  if (campo.value !== limpo) campo.value = limpo
  return limpo
}

/** O 429 do login: diz em quantos minutos dá para tentar de novo (`retry_after`, em segundos). */
export function fraseMuitasTentativas(segundos: unknown): string {
  const s = Number(segundos)
  if (!Number.isFinite(s) || s <= 0) return 'Muitas tentativas. Aguarde antes de tentar novamente.'
  const minutos = Math.ceil(s / 60)
  return `Muitas tentativas. Tente de novo em ${minutos} ${minutos === 1 ? 'minuto' : 'minutos'}.`
}
