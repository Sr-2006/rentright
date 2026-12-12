"""Auto-escaping HTML builder shared by the share sheet and print report."""
import html


def esc(value: object) -> str:
    """Escape text or attribute values for safe HTML output."""
    return html.escape("" if value is None else str(value), quote=True)


def attrs(mapping: dict[str, object] | None = None, **kwargs: object) -> str:
    """Render double-quoted HTML attributes with escaped values."""
    items = dict(mapping or {})
    items.update(kwargs)
    parts: list[str] = []
    for k, v in items.items():
        if v is None or v is False:
            continue
        name = "class" if k == "class_" else k.replace("_", "-")
        if v is True:
            parts.append(f'{name}=""')
        else:
            parts.append(f'{name}="{esc(v)}"')
    return (" " + " ".join(parts)) if parts else ""


def tag(tag_name: str, content: str = "", /, *, raw: bool = False, **kwargs: object) -> str:
    """Build an HTML element with escaped attributes and auto-escaped text content."""
    body = content if raw else esc(content)
    return f"<{tag_name}{attrs(**kwargs)}>{body}</{tag_name}>"


def void_tag(tag_name: str, /, **kwargs: object) -> str:
    """Build a void HTML element such as <meta> or <link>."""
    return f"<{tag_name}{attrs(**kwargs)}>"


def html_document(
    title: str,
    body: str,
    *,
    lang: str = "en",
    style: str = "",
    stylesheets: tuple[str, ...] = (),
    scripts: tuple[str, ...] = (),
) -> str:
    """Render a full HTML5 document with strict escaping on title and lang."""
    head_parts = [
        void_tag("meta", charset="utf-8"),
        void_tag("meta", name="viewport", content="width=device-width, initial-scale=1"),
        tag("title", title),
    ]
    for href in stylesheets:
        head_parts.append(void_tag("link", rel="stylesheet", href=href))
    if style:
        head_parts.append(f"<style>{style}</style>")
    script_tags = "".join(tag("script", "", src=src) for src in scripts)
    return (
        "<!doctype html>"
        f'<html lang="{esc(lang)}">'
        f"<head>{''.join(head_parts)}</head>"
        f"<body>{body}{script_tags}</body>"
        "</html>"
    )
