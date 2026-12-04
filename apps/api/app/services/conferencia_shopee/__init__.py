"""Conferência Shopee: relatório de marketing por loja (Mala · Celular · Eletro), 06/10/2026.

Doc para a equipe: `docs/conferencia-shopee.md`. Substitui o `conferencia.js`
(COMO-MONTA-O-RELATORIO.md). O pacote é dividido por RESPONSABILIDADE, e as
peças de cálculo são PURAS (sem banco, sem relógio), testadas sozinhas:

  periodos      — as 4 semanas de uma rodada (segunda e quarta = semana fechada
                  domingo–sábado; parcial só no manual) e os prazos (espera dos afiliados, corte,
                  prazo do varredor), no fuso de Brasília.
  classificacao — o que é Eletro, item a item: vínculo do DaVinci (a única
                  função com banco), senão categoria da Shopee, senão título.
  calculo       — o relatório (versao 1) a partir das coletas: linhas por
                  grupo, totais, Geral, saldo das semanas anteriores, notas; e
                  a regra das variações (▲/▼, novo, =, —, p.p.) e da média.
  saida         — os arquivos do relatório: Excel, CSV, Markdown, JSON e HTML
                  (o Resumo no desenho da planilha do dono, 07/10/2026).
  centros       — que centro de custo a Conferência aceita (M-433).
  historico     — os números de cada dia, por conta, centro e canal (M-433).
  contas_lidas  — quando cada conta foi lida e por que falhou (M-426).
  resumo        — as 10 linhas nos 4 últimos períodos fechados (M-426).

Mercado Livre e Amazon (07/10/2026) usam as mesmas peças:
  plataformas   — o perfil de cada marketplace (rótulo, estados das células
                  sem número, seções esperadas, notas).
  dados         — a forma do ColetaDados v1 (executor do Mac e coletores).
  coletores/    — a interface dos coletores do servidor (ML e Amazon).
  servidor      — o job do worker que coleta as lojas do ML/Amazon e fecha a
                  rodada (a Shopee segue no executor do Mac).

  atualizar     — o botão Atualizar (M-424): põe a rodada de uma plataforma, ou
                  de todas, com o Tipo decidido sozinho.
"""
