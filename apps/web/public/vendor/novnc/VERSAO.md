# noVNC 1.7.0 (copiado, sem npm)

Usado só pela tela Admin › Celulares (`components/CelularTela.vue`), que carrega
`/vendor/novnc/core/rfb.js` no navegador (`import()` fora do Vite).

- Origem: https://github.com/novnc/noVNC, tag `v1.7.0` (28/04/2026), commit
  `63107bd06d9e1f6136ff21aeda8cd62cbf0d433e`.
- Arquivo baixado: `https://codeload.github.com/novnc/noVNC/tar.gz/refs/tags/v1.7.0`,
  sha256 `b1003a11b6e6e8d8f7f5e5586daae7f8ca651d8aee0aa155ff9ac841c48f52c6`.
- Copiado sem nenhuma mudança: `core/` inteiro, `vendor/pako/` (sem o README),
  `LICENSE.txt`, `AUTHORS` e as licenças `docs/LICENSE.MPL-2.0`,
  `docs/LICENSE.BSD-2-Clause`, `docs/LICENSE.BSD-3-Clause`.
- Licenças: núcleo do noVNC = MPL-2.0 (o código-fonte é este mesmo, sem mudança);
  `vendor/pako` = MIT (`vendor/pako/LICENSE`); `core/crypto/des.js` = BSD (no cabeçalho).
- Não copiado: `app/` (a interface pronta do noVNC), `vnc.html`, fontes e imagens.

Para trocar de versão: apagar esta pasta inteira, copiar `core/` e `vendor/pako/` da
nova tag, atualizar este arquivo e `NOVNC_VERSAO` em `apps/web/lib/celulares.ts`, e
rodar `node tests/celulares-sfc.cjs` (confere que todo import do `core/` existe).
