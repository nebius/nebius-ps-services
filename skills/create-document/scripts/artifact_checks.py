"""Shared bounded checks for local authoring artifacts, not a hostile-file sandbox."""

from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from resolve_options import safe_output


def inspect_office(path):
    kind = path.suffix.lower()
    if kind not in {".docx", ".pptx"}:
        raise ValueError("expected DOCX or PPTX")
    try:
        with zipfile.ZipFile(path) as package:
            names = set(package.namelist())
            required = (
                "word/document.xml" if kind == ".docx" else "ppt/presentation.xml"
            )
            if required not in names or "[Content_Types].xml" not in names:
                raise ValueError("invalid Office package structure")
            counts = _scan(package, [250 * 1024 * 1024, 5000])
            return {
                "format": kind[1:],
                **counts,
                "slides": sum(
                    x.startswith("ppt/slides/slide") and x.endswith(".xml")
                    for x in names
                ),
                "charts": sum(
                    x.startswith("ppt/charts/chart") and x.endswith(".xml")
                    for x in names
                ),
            }
    except (zipfile.BadZipFile, ET.ParseError, UnicodeError) as exc:
        raise ValueError("corrupt Office ZIP/XML or unsupported XML encoding") from exc


def _scan(package, budget, nested=False):
    members = package.infolist()
    budget[0] -= sum(x.file_size for x in members)
    budget[1] -= len(members)
    if min(budget) < 0:
        raise ValueError("Office package exceeds shared inspection limits")
    if len({x.filename for x in members}) != len(members):
        raise ValueError("duplicate Office package entries")
    text_count = paragraph_count = 0
    for entry in members:
        name = entry.filename.lower()
        if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
            raise ValueError("unsafe Office package path")
        if "vbaproject" in name or "/activex/" in name:
            raise ValueError("macros and embedded objects are not accepted")
        if "/embeddings/" in name:
            if (
                nested
                or not name.startswith("ppt/embeddings/")
                or not name.endswith(".xlsx")
            ):
                raise ValueError(
                    "only validated native chart workbooks may be embedded"
                )
            with zipfile.ZipFile(BytesIO(package.read(entry))) as workbook:
                if not {"[Content_Types].xml", "xl/workbook.xml"} <= set(
                    workbook.namelist()
                ):
                    raise ValueError("invalid chart workbook")
                _scan(workbook, budget, nested=True)
            continue
        if not name.endswith((".xml", ".rels")):
            continue
        if entry.file_size > 10 * 1024 * 1024:
            raise ValueError("Office XML exceeds inspection limit")
        data = package.read(entry).decode("utf-8-sig")
        if "\x00" in data or "<!DOCTYPE" in data.upper() or "<!ENTITY" in data.upper():
            raise ValueError("only UTF-8 XML without DTDs/entities is accepted")
        tree = ET.fromstring(data)
        for item in tree.iter():
            content_type = item.get("ContentType", "").lower()
            relation = item.get("Type", "").lower()
            if any(
                word in content_type
                for word in ("macroenabled", "vbaproject", "activex", "oleobject")
            ) or any(
                relation.endswith("/" + word)
                for word in ("vbaproject", "oleobject", "control")
            ):
                raise ValueError("active Office content is not accepted")
            if (
                item.tag.rsplit("}", 1)[-1] == "Relationship"
                and item.get("TargetMode") == "External"
            ):
                rel = item.get("Type", "")
                target = item.get("Target", "").lower()
                if not rel.endswith("/hyperlink") or not target.startswith(
                    ("https://", "http://", "mailto:")
                ):
                    raise ValueError("automatic/unsafe external Office relationship")
            if item.tag.endswith("}t") and item.text:
                text_count += len(item.text)
            if item.tag.endswith("}p"):
                paragraph_count += 1
    return {"text_characters": text_count, "paragraphs": paragraph_count}


@contextmanager
def staged_output(destination):
    """Publish the complete file atomically without replacing another output."""
    destination = safe_output(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="document-export-", dir=destination.parent
    ) as temporary:
        staged = Path(temporary) / destination.name
        yield staged
        safe_output(destination)
        if not staged.is_file() or staged.stat().st_size == 0:
            raise ValueError("renderer did not produce a nonempty output")
        # The staging directory shares the destination filesystem. A hard link
        # publishes complete bytes exclusively, with no partial destination or
        # failure cleanup that could unlink a concurrent writer's replacement.
        destination.hardlink_to(staged)
