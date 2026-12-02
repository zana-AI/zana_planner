from io import BytesIO

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, TextStringObject

from services.pdf_metadata import read_pdf_metadata


def _pdf(text="", language=None):
    writer = PdfWriter()
    writer.add_blank_page(450, 600)
    if language:
        writer.root_object[NameObject("/Lang")] = TextStringObject(language)
    if text:
        page = writer.add_blank_page(450, 600)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        contents = DecodedStreamObject()
        contents.set_data(f"BT /F1 12 Tf 30 380 Td ({text}) Tj ET".encode("latin-1"))
        page.replace_contents(contents)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_extractable_text_classifies_after_a_blank_cover():
    text = (
        "Cette histoire raconte les voyages d'une famille qui traverse plusieurs villages. "
        "Chaque jour, les enfants rencontrent des personnes qui leur enseignent de nouvelles choses. "
        "Ils prennent le temps de discuter et de comprendre les coutumes de la region."
    )
    assert read_pdf_metadata(_pdf(text, language="en-US")) == (2, "fr")


def test_pdf_language_tag_is_a_fallback_and_empty_scans_stay_unknown():
    assert read_pdf_metadata(_pdf(language="fa-IR")) == (1, "fa")
    assert read_pdf_metadata(_pdf()) == (1, None)
    assert read_pdf_metadata(b"not a pdf") == (None, None)
