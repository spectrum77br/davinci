"""Testes do serviço do Mac que leva ao DaVinci os perfis novos do AdsPower.

Rodam com o Python do macOS, sem instalar nada:
    /usr/bin/python3 -m unittest -v test_adspower_servidores_sync

O AdsPower e o DaVinci são simulados: nenhum teste toca em perfil nem em cadastro de verdade.
"""

import http.client
import io
import json
import socket
import unittest
import urllib.error
from unittest import mock

import adspower_servidores_sync as s

PROXY = {"proxy_host": "179.1.2.3", "proxy_user": "usuario-secreto", "proxy_password": "senha-secreta"}


def bruto(uid, n, nome="Alto - ML", grupo="Lojas", criado="1796145794"):
    return {
        "user_id": uid,
        "serial_number": str(n),
        "name": nome,
        "group_name": grupo,
        "created_time": criado,
        "user_proxy_config": dict(PROXY),
        "ip": "179.1.2.3",
        "remark": "anotação qualquer",
    }


class AdsPowerFalso:
    """Lista em páginas, como a API local; registra cada chamada."""

    def __init__(self, perfis, recusas=0):
        self.perfis, self.recusas, self.chamadas = perfis, recusas, []

    def __call__(self, caminho):
        self.chamadas.append(caminho)
        if self.recusas:
            self.recusas -= 1
            raise s.Falha("o AdsPower está recusando por excesso de chamadas")
        q = dict(x.split("=") for x in caminho.split("?", 1)[1].split("&"))
        pagina, tam = int(q["page"]), int(q["page_size"])
        return {"list": self.perfis[(pagina - 1) * tam : pagina * tam]}


class Base(unittest.TestCase):
    def setUp(self):
        self.enviado = []
        self.resposta = {"criados": [], "conflitos": [], "simular": False}

        def davinci(corpo):
            self.enviado.append(json.loads(json.dumps(corpo)))
            if isinstance(self.resposta, Exception):
                raise self.resposta
            return self.resposta

        p = mock.patch.object(s, "davinci", side_effect=davinci)
        p.start()
        self.addCleanup(p.stop)
        self.log = io.StringIO()
        h = s.logging.StreamHandler(self.log)
        s.log.addHandler(h)
        s.log.setLevel("INFO")
        self.addCleanup(s.log.removeHandler, h)

    def usar(self, ads):
        p = mock.patch.object(s, "adspower", side_effect=ads)
        p.start()
        self.addCleanup(p.stop)
        return ads


class TestSoONecessario(Base):
    def test_nada_do_proxy_sai_do_mac(self):
        p = s.so_o_necessario(bruto("k1jmxe97", 219))
        self.assertEqual(
            p,
            {
                "user_id": "k1jmxe97",
                "profile_no": "219",
                "nome": "Alto - ML",
                "grupo": "Lojas",
                "criado_em": 1796145794,
            },
        )
        texto = json.dumps(p)
        for segredo in ("179.1.2.3", "usuario-secreto", "senha-secreta", "anotação"):
            self.assertNotIn(segredo, texto)

    def test_data_estranha_vira_sem_data(self):
        for criado in ("", None, "ontem", "-5", str(10**12)):
            self.assertIsNone(s.so_o_necessario(bruto("k1a", 1, criado=criado))["criado_em"])


class TestPassada(Base):
    def test_le_todas_as_paginas_e_manda_tudo_ao_davinci(self):
        ads = self.usar(AdsPowerFalso([bruto(f"k1p{i:04d}", i) for i in range(1, 162)]))
        self.assertEqual(s.passada(simular=False), 0)
        self.assertEqual(len(ads.chamadas), 2)  # 100 + 61: a 2ª página veio incompleta, para
        [corpo] = self.enviado
        self.assertEqual(len(corpo["perfis"]), 161)
        self.assertIs(corpo["simular"], False)
        self.assertNotIn("senha-secreta", json.dumps(corpo))

    def test_pagina_cheia_exata_pede_a_seguinte_e_para_na_vazia(self):
        ads = self.usar(AdsPowerFalso([bruto(f"k1p{i:04d}", i) for i in range(1, 101)]))
        s.passada(simular=False)
        self.assertEqual(len(ads.chamadas), 2)
        self.assertEqual(len(self.enviado[0]["perfis"]), 100)

    def test_repetido_e_estranho_ficam_de_fora(self):
        self.usar(
            AdsPowerFalso(
                [bruto("k1jmxe97", 219), bruto("k1jmxe97", 219), bruto("K1;DROP", 5), bruto("k1semno", "")]
            )
        )
        s.passada(simular=False)
        self.assertEqual([p["user_id"] for p in self.enviado[0]["perfis"]], ["k1jmxe97"])
        self.assertIn("ficaram de fora", self.log.getvalue())

    def test_simular_vai_junto(self):
        self.usar(AdsPowerFalso([bruto("k1jmxe97", 219)]))
        self.resposta = {"criados": [{"codigo": "219", "user_id": "k1jmxe97", "nome": "Alto - ML"}],
                         "conflitos": [], "simular": True}
        s.passada(simular=True)
        self.assertIs(self.enviado[0]["simular"], True)
        self.assertIn("ENTRARIA servidor 219", self.log.getvalue())

    def test_log_conta_o_que_entrou_e_o_conflito(self):
        self.usar(AdsPowerFalso([bruto("k1novo01", 224, "Alto - Magalu")]))
        self.resposta = {
            "criados": [{"codigo": "224", "user_id": "k1novo01", "nome": "Alto - Magalu"}],
            "conflitos": [{"codigo": "225", "user_id": "k1x", "nome": "B", "motivo": "o número já está"}],
        }
        self.assertEqual(s.passada(simular=False), 0)
        self.assertIn("CADASTRADO servidor 224 (k1novo01) Alto - Magalu", self.log.getvalue())
        self.assertIn("NÃO cadastrado 225", self.log.getvalue())

    def test_adspower_fechado_nao_manda_nada(self):
        def fora(_c):
            raise s.Falha("o AdsPower deste Mac não respondeu (está aberto?)")

        self.usar(fora)
        self.assertEqual(s.passada(simular=False), 1)
        self.assertEqual(self.enviado, [])

    def test_lista_vazia_nao_manda_nada(self):
        self.usar(AdsPowerFalso([]))
        self.assertEqual(s.passada(simular=False), 1)
        self.assertEqual(self.enviado, [])

    def test_davinci_fora_do_ar_ou_recusando_nao_derruba(self):
        self.usar(AdsPowerFalso([bruto("k1jmxe97", 219)]))
        for erro in (
            urllib.error.URLError("sem rede"),
            urllib.error.HTTPError(s.DAVINCI, 401, "x", {}, None),
            urllib.error.HTTPError(s.DAVINCI, 404, "x", {}, None),
            TimeoutError(),
            socket.timeout("timed out"),  # leitura lenta no Python 3.9 (não é TimeoutError)
            http.client.IncompleteRead(b""),
            ValueError("json ruim"),
        ):
            self.resposta = erro
            self.assertEqual(s.passada(simular=False), 1)
        self.assertIn("token?", self.log.getvalue())


class TestAdsPowerDeVerdade(unittest.TestCase):
    """A função `adspower` com a API simulada no nível do HTTP."""

    def _resposta(self, corpo):
        r = mock.MagicMock()
        r.read.return_value = json.dumps(corpo).encode()
        r.__enter__.return_value = r
        return r

    def test_tenta_de_novo_quando_recusa_por_excesso(self):
        respostas = [
            self._resposta({"code": -1, "msg": "Too many request per second"}),
            self._resposta({"code": 0, "data": {"list": []}}),
        ]
        with mock.patch.object(s._ABRIR, "open", side_effect=respostas), mock.patch.object(s.time, "sleep"):
            self.assertEqual(s.adspower("/api/v1/user/list?page=1"), {"list": []})

    def test_leitura_lenta_tenta_de_novo_e_vira_falha_explicada(self):
        ok = self._resposta({"code": 0, "data": {"list": []}})
        with mock.patch.object(s._ABRIR, "open", side_effect=[socket.timeout("timed out")] * 3 + [ok]), \
                mock.patch.object(s.time, "sleep"):
            self.assertEqual(s.adspower("/api/v1/user/list?page=1"), {"list": []})
        with mock.patch.object(s._ABRIR, "open", side_effect=socket.timeout("timed out")), \
                mock.patch.object(s.time, "sleep"):
            with self.assertRaises(s.Falha):
                s.adspower("/api/v1/user/list?page=1")

    def test_outra_recusa_e_falha_explicada(self):
        with mock.patch.object(s._ABRIR, "open", return_value=self._resposta({"code": -1, "msg": "login"})), \
                mock.patch.object(s.time, "sleep"):
            with self.assertRaises(s.Falha):
                s.adspower("/api/v1/user/list?page=1")

    def test_so_usa_get(self):
        with mock.patch.object(s._ABRIR, "open", return_value=self._resposta({"code": 0, "data": {}})) as o, \
                mock.patch.object(s.time, "sleep"):
            s.adspower("/api/v1/user/list?page=1")
        self.assertEqual(o.call_args[0][0].get_method(), "GET")


if __name__ == "__main__":
    unittest.main()
