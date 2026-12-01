import io, json, os, sys, tempfile, threading, unittest, urllib.error
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import ai, server, sources as S

COMPOSE = """name: demo
services:
  demo:
    image: nginx
    privileged: true
    environment: {PUID: $PUID, X: $$PUID}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - /DATA/AppData/$AppID:/c
    x-casaos: {envs: []}
x-casaos:
  title: {en_US: Demo}
  category: Media
  repo: https://github.com/a/demo
"""
AW = [("demo.yml", b"name: Demo\ndescription: Test\nsource_code_url: https://github.com/a/demo\ntags: [Photo Galleries]\nupdated_at: '2026-11-01'\nplatforms: [Docker]\n")]


class Bronnen(unittest.TestCase):
    def test_samenvoegen(self):
        st = S.lees_store_app(S.STORES[0], "Demo", COMPOSE)
        apps = S.samenvoegen(S.lees_awesome(AW), [st])
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["stores"][0]["id"], "zimaos")
        self.assertEqual(apps[0]["categorieen"], ["Foto's"])

    def test_zelfde_repo_andere_app(self):
        st = S.lees_store_app(S.STORES[0], "Iets", COMPOSE.replace("en_US: Demo", "en_US: Heel iets anders"))
        self.assertEqual(len(S.samenvoegen(S.lees_awesome(AW), [st])), 2)

    def test_standaard_en_waarschuwingen(self):
        t = S.standaard_compose(COMPOSE, "demo")
        self.assertNotIn("x-casaos", t)
        self.assertIn("/DATA/AppData/demo", t)
        self.assertIn("$$PUID", t)
        w = " ".join(S.waarschuwingen(t))
        self.assertIn("privileged", w)
        self.assertIn("docker.sock", w)

    def test_readme(self):
        md = "![build](https://img.shields.io/x.png)\n![Overzicht](docs/shot.png)\n```yaml\nservices:\n  a:\n    image: x\n```\n"
        self.assertEqual(S.screenshots_uit_readme(md, "a/b"), ["https://raw.githubusercontent.com/a/b/HEAD/docs/shot.png"])
        self.assertIn("image: x", S.compose_uit_readme(md))
        self.assertEqual(S.compose_uit_readme("```bash\nls\n```"), "")

    def test_status(self):
        self.assertEqual(S.status({"bijgewerkt": "2026-11-01"}, date(2026, 12, 1)), "actief")
        self.assertEqual(S.status({"bijgewerkt": "2025-01-01"}, date(2026, 12, 1)), "stil")


def antwoord(_k, _b):
    return {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps({"kort": "k", "wat": "w", "functies": ["f"]})}],
            "usage": {"input_tokens": 3000, "output_tokens": 600}, "stop_reason": "end_turn"}


class Uitleg(unittest.TestCase):
    def test_kosten_en_ontleden(self):
        r, prijs, fout = ai.uitleg("k", "Demo", "Test", "tekst", antwoord)
        self.assertEqual((r["wat"], fout), ("w", ""))
        self.assertAlmostEqual(prijs, 0.0006)

    def test_effort_terugval_en_stop(self):
        gezien = []

        def v(k, b):
            gezien.append("output_config" in b)
            if "output_config" in b:
                raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error":{"message":"output_config unsupported"}}'))
            return antwoord(k, b)

        self.assertTrue(ai.uitleg("k", "D", "", "", v)[0])
        self.assertEqual(gezien, [True, False])

        def fout(k, b):
            raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error":{"message":"Your credit balance is too low"}}'))

        with self.assertRaises(ai.Stop):
            ai.uitleg("k", "D", "", "", fout)

    def test_budget_en_goedkeuring(self):
        g = server.Gids()
        g.apps = {a["id"]: a for a in S.samenvoegen(S.lees_awesome(AW), [])}
        g.inst["sleutel"] = "sk-ant-test"
        self.assertIn("test", g.start("alles"))
        g.extra = lambda a: {"readme": ""}
        g.inst["budget"] = 0.001
        g.taak = {"bezig": True, "klaar": 0, "totaal": 1, "kosten": 0.0, "melding": "", "fouten": 0}
        g.werk(list(g.apps.values()), antwoord)
        self.assertIn("Budget", g.taak["melding"])
        g.inst["budget"] = 1
        g.werk(list(g.apps.values()), antwoord)
        self.assertEqual(g.overzicht()["met_uitleg"], 1)


class Extra(unittest.TestCase):
    def gids(self):
        map_ = Path(tempfile.mkdtemp())
        oud, server.DATA = server.DATA, map_
        self.addCleanup(setattr, server, "DATA", oud)
        g = server.Gids()
        g.apps = {a["id"]: a for a in S.samenvoegen(S.lees_awesome(AW), [])}
        g.inst.update(sleutel="sk-ant-test", goedgekeurd=True)
        g.extra = lambda a: {"readme": ""}
        g.bijhouden()
        return g

    def test_zoeken_en_alternatieven(self):
        a = {"naam": "X", "bron": "", "en": "Gallery (alternative to Google Photos, iCloud).", "categorieen": ["Foto's"]}
        self.assertEqual(server.alternatieven(a, {"alternatief": "google photos en Flickr"}), ["Google Photos", "iCloud", "Flickr"])
        g = self.gids()
        z = g.zoektekst({**a, "lang": "Maakt een Back-up"})
        self.assertIn("backup", z)
        self.assertIn(server.plat("foto's"), z)

    def test_nieuw_en_markeren(self):
        g = self.gids()
        a = next(iter(g.apps.values()))
        self.assertFalse(g.kaart(a)["nieuw"])
        g.apps["x"] = {**a, "id": "x", "naam": "Anders"}
        g.bijhouden()
        self.assertTrue(g.kaart(g.apps["x"])["nieuw"])
        self.assertEqual(g.merk("x", "heb", True), ["heb"])
        self.assertEqual(server.Gids().merken[g.tkey(g.apps["x"])], ["heb"])
        self.assertEqual(g.merk("x", "heb", False), [])
        self.assertIsNone(g.merk("x", "fout", True))

    def test_gewijzigd(self):
        g = self.gids()
        g.werk(list(g.apps.values()), antwoord)
        self.assertEqual(g.overzicht()["updates"]["gewijzigd"], 0)
        next(iter(g.apps.values()))["en"] = "Nieuwe omschrijving"
        u = g.overzicht()["updates"]
        self.assertEqual((u["zonder"], u["gewijzigd"]), (0, 1))
        self.assertAlmostEqual(u["schatting"], 0.0006)

    def test_hervatten(self):
        g = self.gids()
        a = next(iter(g.apps.values()))
        g.taak = {"soort": "alles", "totaal": 5, "kosten": 0.5, "fouten": 0}
        g.bewaar_taak([a])
        gestart = threading.Event()
        g.werk = lambda werk: gestart.set()
        g.hervat()
        self.assertTrue(gestart.wait(2))
        self.assertEqual((g.taak["klaar"], g.taak["totaal"], g.taak["kosten"]), (4, 5, 0.5))
        del g.werk
        g.werk([a], antwoord)
        self.assertFalse((server.DATA / "taak.json").exists())


if __name__ == "__main__":
    unittest.main()
