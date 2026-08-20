import re

_EMPTY_VERUS_BLOCK_RE = re.compile(
    r"verus!\s*\{\s*\}\s*(//\s*verus!\s*)?",
    re.MULTILINE,
)
_EMPTY_IMPL_BLOCK_RE = re.compile(
    r"(?ms)^[ \t]*(?:#\[[^\]]+\]\s*\n\s*)*impl\b[^{]*\{\s*"
    r"(?:"
    r"(?:[ \t]*//[^\n]*\n)|"
    r"(?:[ \t]*/\*.*?\*/\s*)|"
    r"(?:[ \t]*#\[[^\]]+\]\s*\n)|"
    r"(?:[ \t]*\n)"
    r")*"
    r"\}\s*"
)


def strip_empty_verus_blocks(content: str) -> str:
    if not content:
        return content
    return _EMPTY_VERUS_BLOCK_RE.sub("", content)


def strip_empty_impl_blocks(content: str) -> str:
    if not content:
        return content
    return _EMPTY_IMPL_BLOCK_RE.sub("", content)


def strip_cfg_false(code: str) -> str:
    lines = code.splitlines()
    filtered_lines = [
        line for line in lines if not line.strip().startswith("#[cfg(FALSE)]")
    ]
    return "\n".join(filtered_lines)


def strip_cfg_false_and_doc_comments(code: str) -> str:
    lines = code.splitlines()
    filtered_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#[cfg(FALSE)]"):
            continue
        if stripped.startswith("///"):
            continue
        filtered_lines.append(line)
    return "\n".join(filtered_lines)


def compress_blank_lines(code: str) -> str:
    compressed_lines = []
    prev_empty = False
    for line in code.splitlines():
        is_empty = not line.strip()
        if is_empty:
            if not prev_empty:
                compressed_lines.append(line)
            prev_empty = True
        else:
            compressed_lines.append(line)
            prev_empty = False
    return "\n".join(compressed_lines)

