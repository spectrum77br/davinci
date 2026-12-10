"""Celulares de prontidão (09/12/2026).

Dono: os celulares da empresa ficam na casa dos titulares, na tomada e no
Wi-Fi. De qualquer lugar, o admin abre a tela "Celulares" do DaVinci, clica em
"Abrir" (com o segundo código), vê e mexe na tela do celular no navegador para
ligar o IP da loja e entrar no Mercado Livre, e clica em "Encerrar" antes da
facial (a transmissão para). Plano: relatorios/celulares_prontidao/plano.md.

Caminho de uma sessão:

    navegador (noVNC) ⇄ WebSocket /api/celulares/{id}/tela (esta api)
      ⇄ TCP celulares_tunel:15900+id (rede `celulares_net`, só api e túnel)
      ⇄ túnel SSH reverso aberto PELO celular (porta pública 2222)
      ⇄ droidVNC-NG no celular, só em 127.0.0.1:5900, com senha.

O controle (ligar/desligar a captura) vai pela porta 16900+id até um ouvinte
do Termux no celular (127.0.0.1:5901) que entende "start", "stop" e "status".

Módulos:
- `acesso`: quem pode (o dono e os admins de CELULARES_USUARIOS, por id).
- `chaves`: confere a chave SSH colada e escreve o authorized_keys do túnel.
- `controle`: as portas e a conversa com o controle do celular.
- `sessao`: o ticket de uso único e a trava de uma sessão por celular (Redis).
- `ponte`: a sessão em si (WebSocket ⇄ TCP), com tempo máximo e sem uso.
- `historico`: o que fica no Histórico (abrir, encerrar, falhas, fim da sessão).
- `alertas`: os avisos da vigia do túnel (chave do celular usada em dois lugares).
- `pendentes`: o "stop" que não chegou ao celular (10/12/2026): marca no Redis
  e uma vigia manda de novo quando ele voltar.
- `sp`: a ponte de São Paulo (10/12/2026): os bytes da tela passam navegador ⇄
  SP ⇄ celular (tudo no Brasil); a regra continua aqui (rotas /api/celulares-sp).
- `vpn`: a causa provável do "sem sinal" (10/12/2026): o repasse do IP da loja
  avisou que um celular tentou abrir o túnel pela VPN do Hiddify.

O IP da loja no celular (app/ip_celular, porta 21080) não muda em nada.
"""
