"""Redacción y contraseñas.  Uso:  python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymupdf  # noqa: E402

from pdfstudio import ops  # noqa: E402


def all_text(path: str) -> str:
    """Todo el contenido del archivo: objetos, flujos descomprimidos y texto visible."""
    out = []
    with pymupdf.open(path) as d:
        for x in range(1, d.xref_length()):
            out.append(d.xref_object(x))
            for k in d.xref_get_keys(x):
                out.append(d.xref_get_key(x, k)[1])
            if d.xref_is_stream(x):
                out.append((d.xref_stream(x) or b"").decode("latin-1"))
        out += [p.get_text() for p in d]
        out += [str(d.metadata), str(d.get_toc())]
    return "\n".join(out).lower()


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def path(self, name):
        return os.path.join(self.dir, name)


class Redaccion(Base):
    def make(self):
        d = pymupdf.open()
        p = d.new_page()
        p.insert_text((72, 72), "Cliente: Zutano Pérez")
        p.insert_text((72, 200), "Texto normal")
        d.new_page().insert_text((72, 72), "Otra")
        p = d[0]
        p.add_text_annot((300, 300), "llamar a zutano  pérez")
        p.add_freetext_annot(pymupdf.Rect(300, 400, 500, 430), "Zutano Pérez y más")
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 500, 200, 520),
                       "uri": "https://example.com/?q=Zutano Pérez"})
        for name, y, val in (("a", 600, "Zutano Pérez"), ("b", 640, "intacto")):
            w = pymupdf.Widget()
            w.field_name, w.field_type = name, pymupdf.PDF_WIDGET_TYPE_TEXT
            w.rect, w.field_value = pymupdf.Rect(72, y, 300, y + 20), val
            p.add_widget(w)
        d.set_metadata({"title": "Ficha de Zutano Pérez", "author": "Yo"})
        d.set_xml_metadata("<x>Zutano Pérez</x>")
        d.set_toc([[1, "Zutano Pérez", 1], [1, "Otra", 2]])
        return ops.from_snapshot(ops.snapshot(d))

    def check_clean(self, d):
        self.assertNotIn("zutano", str(d.metadata).lower())  # también en memoria
        self.assertNotIn("zutano", str(d.get_toc()).lower())
        ops.save_doc(d, self.path("r.pdf"))
        t = all_text(self.path("r.pdf"))
        self.assertNotIn("zutano", t)
        for keep in ("texto normal", "intacto"):
            self.assertIn(keep, t)
        with pymupdf.open(self.path("r.pdf")) as r:
            self.assertEqual(r.metadata["author"], "Yo")
            self.assertEqual([x[2] for x in r.get_toc()], [1, 2])
            self.assertEqual(r.get_toc()[1][1], "Otra")

    def test_por_texto(self):
        d = self.make()
        self.assertGreater(ops.mark_search_for_redaction(d, "zutano pérez"), 0)
        ops.apply_redactions(d)
        self.check_clean(d)

    def test_por_zona(self):
        d = self.make()
        r = d[0].search_for("Zutano Pérez")[0]
        ops.add_redaction(d[0], r + (-2, -2, 2, 2))
        ops.apply_redactions(d)
        self.check_clean(d)

    def test_marca_sobrevive_a_editar_texto_y_deshacer(self):
        d = self.make()
        ops.mark_search_for_redaction(d, "zutano pérez")
        ops.replace_text(d[0], ops.line_at(d[0], (80, 197)), "Texto normal 2")
        d = ops.from_snapshot(ops.snapshot(d))
        ops.apply_redactions(d)
        self.check_clean(d)

    def test_campo_tapado_se_elimina(self):
        d = self.make()
        ops.add_redaction(d[0], (70, 638, 302, 662))
        ops.apply_redactions(d)
        ops.save_doc(d, self.path("r.pdf"))
        self.assertNotIn("intacto", all_text(self.path("r.pdf")))
        with pymupdf.open(self.path("r.pdf")) as r:
            self.assertEqual([w.field_name for w in r[0].widgets()], ["a"])

    def test_zona_no_toca_palabras_que_la_contienen(self):
        d = pymupdf.open()
        d.new_page().insert_text((72, 72), "sol")
        d.set_metadata({"title": "solar y sol"})
        ops.add_redaction(d[0], d[0].search_for("sol")[0])
        ops.apply_redactions(d)
        self.assertEqual(d.metadata["title"], "solar y ***")

    def test_zona_vacia(self):
        d = self.make()
        ops.add_redaction(d[0], (400, 700, 450, 750))
        self.assertEqual(ops.apply_redactions(d), 1)
        self.assertIn("Zutano", d.metadata["title"])


class Contrasena(Base):
    PERM = pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_ACCESSIBILITY

    def make(self, user, owner="dueño"):
        d = pymupdf.open()
        d.new_page().insert_text((72, 72), "hola")
        p = self.path("p.pdf")
        d.save(p, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user, owner_pw=owner, permissions=self.PERM)
        return p

    def resave(self, path, pw):
        d, used = ops.open_pdf(path, pw)
        r = ops.get_restrictions(path, used)
        ops.save_doc(d, path, used, restrictions=r)
        return r

    def assert_restricted(self, d):
        self.assertTrue(d.metadata["encryption"])
        self.assertTrue(d.permissions & pymupdf.PDF_PERM_PRINT)
        self.assertFalse(d.permissions & pymupdf.PDF_PERM_COPY)
        self.assertFalse(d.permissions & pymupdf.PDF_PERM_MODIFY)

    def test_solo_permisos(self):
        p = self.make("")
        for _ in range(2):  # guardar dos veces
            self.assertIsNotNone(self.resave(p, None))
            with pymupdf.open(p) as d:
                self.assertFalse(d.needs_pass)
                self.assert_restricted(d)

    def test_abrir_y_permisos(self):
        p = self.make("abre")
        self.assertIsNotNone(self.resave(p, "abre"))
        with pymupdf.open(p) as d:
            self.assertTrue(d.needs_pass)
            self.assertEqual(d.authenticate("abre"), 2)
            self.assert_restricted(d)

    def test_abierto_como_propietario(self):
        p = self.make("abre")
        self.assertIsNone(self.resave(p, "dueño"))
        with self.assertRaises(ops.NeedsPassword):
            ops.open_pdf(p)
        ops.open_pdf(p, "dueño")

    def test_sin_proteccion(self):
        p = self.path("n.pdf")
        d = pymupdf.open()
        d.new_page()
        d.save(p)
        self.assertIsNone(self.resave(p, None))
        with pymupdf.open(p) as d:
            self.assertFalse(d.metadata["encryption"])

    def test_ventana(self):
        from unittest import mock
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from pdfstudio import window
        self.app = QApplication.instance() or QApplication([])
        ini = QSettings(self.path("s.ini"), QSettings.Format.IniFormat)
        with mock.patch.object(window, "QSettings", lambda *a: ini):  # no tocar los ajustes reales
            m = window.MainWindow([self.make("")])
        v = m.view()
        m.rotate_pages(90)
        v.undo()
        self.assertTrue(m.save())
        with pymupdf.open(v.path) as d:
            self.assert_restricted(d)
        self.assertTrue(m.a_unprotect.isEnabled())
        m.unprotect()
        self.assertFalse(m.a_unprotect.isEnabled())
        self.assertTrue(m.save())
        with pymupdf.open(v.path) as d:
            self.assertFalse(d.metadata["encryption"])
        m.close()

    def test_aviso_copias_sin_proteger(self):
        from unittest import mock
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication, QMessageBox
        from pdfstudio import window
        self.app = QApplication.instance() or QApplication([])
        ini = QSettings(self.path("s.ini"), QSettings.Format.IniFormat)
        plain = self.path("n.pdf")
        d = pymupdf.open()
        d.new_page()
        d.save(plain)
        prot, out = self.make(""), self.path("out.pdf")
        ok = window.dialogs.QDialog.DialogCode.Accepted
        B = QMessageBox.StandardButton

        def dialog(name, **values):
            m = mock.Mock(**{f"{k}.return_value": x for k, x in values.items()})
            m.exec.return_value = ok
            cls = mock.Mock(return_value=m, DialogCode=window.dialogs.QDialog.DialogCode)
            return mock.patch.object(window.dialogs, name, cls)

        def actions(src):
            return {
                "extract_pages": mock.patch.object(window.dialogs, "pick_save", return_value=out),
                "merge_pdfs": dialog("MergeDialog", items=[(plain, None), (src, None)], out_path=out, bookmarks=True),
                "split_pdf": dialog("SplitDialog", groups=[[0]], out_dir=self.dir, base_name="out"),
                "compress": dialog("CompressDialog", values=(0, out)),
                "ocr": dialog("OcrDialog", values=dict(out_path=out, lang="spa", dpi=72, skip=True)),
            }

        for src, answer, warned, runs in ((prot, B.Cancel, 1, 0), (prot, B.Yes, 1, 1), (plain, B.Yes, 0, 1)):
            with mock.patch.object(window, "QSettings", lambda *a: ini):
                m = window.MainWindow([src])
            for name, patch in actions(src).items():
                with self.subTest(accion=name, protegido=src == prot, respuesta=answer.name), patch, \
                        mock.patch.object(window.QMessageBox, "warning", return_value=answer) as warn, \
                        mock.patch.object(window.dialogs, "run_task", return_value=(False, None)) as task, \
                        mock.patch.object(window.ops, "extract_pages") as extract:
                    getattr(m, name)()
                    self.assertEqual(warn.call_count, warned)
                    self.assertEqual(task.call_count + extract.call_count, runs)
            m.close()


if __name__ == "__main__":
    unittest.main()
