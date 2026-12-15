"""Tiny text KV3 / KeyValues helpers for Source 2 files.

The addon only needs to read the bundled ``model.vmdl`` template, patch a few
values and write it back.  That template is plain-text KV3, so instead of
depending on the third-party ``keyvalues3`` package (which pulls in compiled
wheels such as lz4/zstandard) a minimal parser/writer lives here.

Supported syntax: comments, strings, numbers, booleans, null, arrays and
objects in ``key = value`` / ``{ ... }`` / ``[ ... ]`` forms.  Binary KV3 is
intentionally not supported.
"""
from __future__ import annotations

import json
import re

__all__ = ["KV3TextError", "load", "loads", "dumps", "dump", "dumps_vmat"]


class KV3TextError(ValueError):
    pass


_HEADER_RE = re.compile(r"\A\s*(<!--.*?-->)", re.S)
_TOKEN_RE = re.compile(
    r"(?P<ws>\s+)"
    r"|(?P<comment>//[^\n]*|/\*.*?\*/)"
    r'|(?P<string>"(?:\\.|[^"\\])*")'
    r"|(?P<number>[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_.:]*)"
    r"|(?P<punct>[{}\[\]=,])",
    re.S,
)


def _tokenize(text):
    tokens = []
    pos = 0
    length = len(text)
    while pos < length:
        match = _TOKEN_RE.match(text, pos)
        if match is None:
            raise KV3TextError("无法识别的 KV3 文本片段: %r" % text[pos:pos + 30])
        pos = match.end()
        kind = match.lastgroup
        if kind in ("ws", "comment"):
            continue
        tokens.append((kind, match.group()))
    return tokens


def _string_value(token):
    try:
        return json.loads(token)
    except ValueError as exc:
        raise KV3TextError("无法解析字符串: %s" % token) from exc


def _number_value(token):
    if any(ch in token for ch in ".eE"):
        return float(token)
    return int(token)


class _Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return (None, None)

    def take(self):
        kind, token = self.peek()
        self.pos += 1
        return kind, token

    def expect(self, token):
        kind, value = self.take()
        if value != token:
            raise KV3TextError("期望 %r，实际 %r" % (token, value))

    def parse_value(self):
        kind, token = self.take()
        if kind is None:
            raise KV3TextError("KV3 文本意外结束")
        if kind == "string":
            return _string_value(token)
        if kind == "number":
            return _number_value(token)
        if kind == "ident":
            if token == "true":
                return True
            if token == "false":
                return False
            if token == "null":
                return None
            return token
        if token == "{":
            return self.parse_object()
        if token == "[":
            return self.parse_array()
        raise KV3TextError("无法解析的值: %r" % token)

    def parse_object(self):
        result = {}
        while True:
            kind, token = self.peek()
            if kind is None:
                raise KV3TextError("对象缺少 '}'")
            if token == "}":
                self.take()
                return result
            if token == ",":
                self.take()
                continue
            if kind == "string":
                key = _string_value(token)
            elif kind == "ident":
                key = token
            else:
                raise KV3TextError("对象的键无效: %r" % token)
            self.take()
            self.expect("=")
            result[key] = self.parse_value()

    def parse_array(self):
        items = []
        while True:
            kind, token = self.peek()
            if kind is None:
                raise KV3TextError("数组缺少 ']'")
            if token == "]":
                self.take()
                return items
            if token == ",":
                self.take()
                continue
            items.append(self.parse_value())


def loads(text):
    """Parse text KV3 and return ``(value, header_comment_or_None)``."""
    header = None
    match = _HEADER_RE.match(text)
    if match is not None:
        header = match.group(1)
        text = text[match.end():]
    parser = _Parser(_tokenize(text))
    value = parser.parse_value()
    if parser.pos != len(parser.tokens):
        raise KV3TextError("KV3 文本末尾有多余内容")
    return value, header


def load(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return loads(handle.read())


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _format_key(key):
    return key if _IDENT_RE.match(key) else json.dumps(key, ensure_ascii=False)


def _format_scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    raise KV3TextError("不支持的值类型: %r" % (value,))


def _format_value(value, level, indent):
    pad = indent * level
    if isinstance(value, dict):
        lines = [pad + "{"]
        child_pad = pad + indent
        for key, item in value.items():
            key_text = _format_key(str(key))
            if isinstance(item, (dict, list, tuple)):
                lines.append(child_pad + key_text + " = ")
                lines.append(_format_value(item, level + 1, indent))
            else:
                lines.append(child_pad + key_text + " = " + _format_scalar(item))
        lines.append(pad + "}")
        return "\n".join(lines)
    if isinstance(value, (list, tuple)):
        if not value:
            return pad + "[ ]"
        if all(not isinstance(item, (dict, list, tuple)) for item in value):
            return pad + "[ " + ", ".join(_format_scalar(item) for item in value) + " ]"
        lines = [pad + "["]
        for item in value:
            lines.append(_format_value(item, level + 1, indent) + ",")
        lines.append(pad + "]")
        return "\n".join(lines)
    return pad + _format_scalar(value)


def dumps(data, header=None, indent="\t"):
    body = _format_value(data, 0, indent)
    if header:
        return header + "\n" + body + "\n"
    return body + "\n"


def dump(data, path, header=None):
    text = dumps(data, header=header)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def dumps_vmat(data, indent=0):
    """Serialize the ``Layer0 { key "value" }`` text format used by .vmat."""
    pad = " " * indent
    lines = []
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append("%s%s {\n" % (pad, key))
            lines.append(dumps_vmat(value, indent + 4))
            lines.append("%s}\n" % pad)
        elif isinstance(value, (list, tuple)):
            joined = " ".join(str(item) for item in value)
            lines.append('%s%s "[%s]"\n' % (pad, key, joined))
        else:
            text = str(value).replace("\\", "\\\\").replace('"', '\\"')
            lines.append('%s%s "%s"\n' % (pad, key, text))
    return "".join(lines)
