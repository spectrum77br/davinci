// A senha de acesso do DaVinci (M-948, 15/12/2026): 4 números. Quem manda é o servidor
// (services/senha_trava); aqui só o que o campo aceita e as frases da tela Entrar.
//
// `longa` é o `senha_longa` do /api/auth/me: o administrador com a senha de 8 letras ou mais.

/** O campo da senha nova: só números, no máximo 4. */
export function soQuatroNumeros(texto: unknown): string {
  return String(texto ?? '').replace(/[^0-9]/g, '').slice(0, 4)
}

/** O teclado e o tamanho do campo da senha nova. */
export function campoDeSenhaNova(longa: boolean) {
  return longa ? { maxlength: 128 } : { inputmode: 'numeric' as const, maxlength: 4 }
}

/** O que falta na senha nova, ou '' se está inteira. */
export function faltaNaSenha(senha: string, longa: boolean): string {
  if (longa) return senha.length >= 8 ? '' : 'A senha de administrador tem 8 letras ou mais.'
  return senha.length === 4 ? '' : 'A senha tem 4 números.'
}

/** Para o `@input` do campo: limpa o que foi digitado ou colado e devolve o que fica. */
export function campoDaSenha(e: Event, longa = false): string {
  const campo = e.target as HTMLInputElement
  if (longa) return campo.value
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
