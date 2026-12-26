#!/usr/bin/env python3
import argparse
import concurrent.futures
import copy
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path


DEFAULT_STUFF = Path.home() / "repos/laputa-systems/stuff/fleet"
MIN_RATE_REMAINING = 600
MACOS_RUNNER_CLASSES = ("github_hosted_macos", "self_hosted_macos")
LINUX_RUNNER_CLASSES = ("github_hosted_linux_arm64", "github_hosted_linux_x86")
PLATFORM_DEPENDENCY_VALUES = (
    "build_only",
    "headless_runtime",
    "service",
    "filesystem_hardware_security",
    "unsupported_unknown",
)


class YamlError(Exception):
    pass


class JsonError(Exception):
    pass


class UnknownValue:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return "UnknownValue(%r)" % self.name

    def __hash__(self):
        return hash(("unknown", self.name))

    def __eq__(self, other):
        return isinstance(other, UnknownValue) and self.name == other.name


class ExprParser:
    def __init__(self, text, ctx):
        self.text = text
        self.ctx = ctx
        self.pos = 0

    def parse(self):
        value = self.parse_or()
        self.skip_ws()
        if self.pos < len(self.text):
            raise JsonError("expression trailing text: %r" % self.text[self.pos:])
        return value

    def skip_ws(self):
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def peek(self, s):
        return self.text.startswith(s, self.pos)

    def parse_or(self):
        left = self.parse_and()
        while True:
            self.skip_ws()
            if self.peek("||"):
                self.pos += 2
                right = self.parse_and()
                left = self.eval_or(left, right)
            else:
                return left

    def parse_and(self):
        left = self.parse_cmp()
        while True:
            self.skip_ws()
            if self.peek("&&"):
                self.pos += 2
                right = self.parse_cmp()
                left = self.eval_and(left, right)
            else:
                return left

    def parse_cmp(self):
        left = self.parse_unary()
        while True:
            self.skip_ws()
            op = None
            for candidate in ("==", "!=", "<=", ">=", "<", ">"):
                if self.text.startswith(candidate, self.pos):
                    op = candidate
                    break
            if op is None:
                return left
            self.pos += len(op)
            right = self.parse_unary()
            left = self.eval_cmp(op, left, right)

    def parse_unary(self):
        self.skip_ws()
        if self.peek("!"):
            self.pos += 1
            return self.eval_not(self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        self.skip_ws()
        if self.pos >= len(self.text):
            raise JsonError("unexpected end of expression")
        ch = self.text[self.pos]
        if ch == "(":
            self.pos += 1
            val = self.parse_or()
            self.skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != ")":
                raise JsonError("unclosed parenthesis in %r" % self.text)
            self.pos += 1
            return val
        if ch == "'":
            s = self.parse_single_quoted()
            return frozenset([s])
        if ch == '"':
            s = self.parse_double_quoted()
            return frozenset([s])
        if ch == "[":
            depth = 0
            start = self.pos
            while self.pos < len(self.text):
                c = self.text[self.pos]
                if c == "[":
                    depth += 1
                elif c == "]":
                    depth -= 1
                    if depth == 0:
                        self.pos += 1
                        break
                self.pos += 1
            return frozenset([UnknownValue(self.text[start:self.pos])])
        if ch.isdigit():
            start = self.pos
            while self.pos < len(self.text) and (self.text[self.pos].isdigit() or self.text[self.pos] == "."):
                self.pos += 1
            return frozenset([self.text[start:self.pos]])
        if ch.isalpha() or ch in "_-":
            start = self.pos
            while self.pos < len(self.text) and (self.text[self.pos].isalnum() or self.text[self.pos] in "_-"):
                self.pos += 1
            name = self.text[start:self.pos]
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == "(":
                self.pos += 1
                args = []
                self.skip_ws()
                if self.pos < len(self.text) and self.text[self.pos] == ")":
                    self.pos += 1
                else:
                    while True:
                        args.append(self.parse_or())
                        self.skip_ws()
                        if self.pos < len(self.text) and self.text[self.pos] == ",":
                            self.pos += 1
                            continue
                        if self.pos < len(self.text) and self.text[self.pos] == ")":
                            self.pos += 1
                            break
                        raise JsonError("bad function call in %r" % self.text)
                return self.eval_func(name.lower(), args)
            parts = [name]
            while True:
                if self.pos < len(self.text) and self.text[self.pos] == ".":
                    self.pos += 1
                    start = self.pos
                    while self.pos < len(self.text) and (self.text[self.pos].isalnum() or self.text[self.pos] in "_-"):
                        self.pos += 1
                    parts.append(self.text[start:self.pos])
                elif self.pos < len(self.text) and self.text[self.pos] == "[":
                    self.pos += 1
                    self.skip_ws()
                    if self.pos < len(self.text) and self.text[self.pos] in ("'", '"'):
                        key = self.parse_single_quoted() if self.text[self.pos] == "'" else self.parse_double_quoted()
                    else:
                        start = self.pos
                        while self.pos < len(self.text) and self.text[self.pos] != "]":
                            self.pos += 1
                        key = self.text[start:self.pos].strip()
                    self.skip_ws()
                    if self.pos >= len(self.text) or self.text[self.pos] != "]":
                        raise JsonError("bad bracket access in %r" % self.text)
                    self.pos += 1
                    parts.append(str(key))
                else:
                    break
            return self.resolve_path(parts)
        raise JsonError("unexpected char %r in %r" % (ch, self.text))

    def parse_single_quoted(self):
        self.pos += 1
        out = []
        while self.pos < len(self.text):
            c = self.text[self.pos]
            if c == "'":
                if self.pos + 1 < len(self.text) and self.text[self.pos + 1] == "'":
                    out.append("'")
                    self.pos += 2
                    continue
                self.pos += 1
                return "".join(out)
            out.append(c)
            self.pos += 1
        raise JsonError("unterminated single quote in %r" % self.text)

    def parse_double_quoted(self):
        self.pos += 1
        out = []
        while self.pos < len(self.text):
            c = self.text[self.pos]
            if c == "\\":
                self.pos += 1
                if self.pos >= len(self.text):
                    break
                esc = self.text[self.pos]
                mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/"}
                out.append(mapping.get(esc, esc))
                self.pos += 1
                continue
            if c == '"':
                self.pos += 1
                return "".join(out)
            out.append(c)
            self.pos += 1
        raise JsonError("unterminated double quote in %r" % self.text)

    def resolve_path(self, parts):
        name = parts[0]
        if name == "matrix":
            combo = self.ctx.get("matrix", {})
            if len(parts) == 1:
                return frozenset([combo])
            key = parts[1]
            if key in combo:
                val = combo[key]
                if isinstance(val, (str, int, float, bool)) or val is None:
                    return frozenset([val])
                return frozenset([UnknownValue(".".join(parts))])
            return frozenset([None])
        if name == "github":
            key = ".".join(parts[1:])
            github = self.ctx.get("github", {})
            if key in github:
                return frozenset([github[key]])
            return frozenset([UnknownValue("github." + key)])
        if name == "inputs":
            key = ".".join(parts[1:])
            inputs = self.ctx.get("inputs", {})
            if key in inputs and inputs[key] is not None:
                return frozenset([inputs[key]])
            return frozenset([UnknownValue("inputs." + key)])
        if name in ("true",):
            return frozenset([True])
        if name in ("false",):
            return frozenset([False])
        if name in ("null",):
            return frozenset([None])
        full = ".".join(parts)
        env = self.ctx.get("env", {})
        if name == "env" and len(parts) > 1:
            key = ".".join(parts[1:])
            if key in env:
                return frozenset([env[key]])
        return frozenset([UnknownValue(full)])

    @staticmethod
    def truth_values(value):
        if isinstance(value, UnknownValue):
            return (True, False)
        if isinstance(value, bool):
            return (value,)
        if value is None:
            return (False,)
        if isinstance(value, str):
            return (value != "",)
        if isinstance(value, (int, float)):
            return (value != 0,)
        return (True,)

    def eval_or(self, left, right):
        out = set()
        for a in left:
            tv = self.truth_values(a)
            if True in tv:
                out.add(a)
            if False in tv:
                out.update(right)
        return frozenset(out)

    def eval_and(self, left, right):
        out = set()
        for a in left:
            tv = self.truth_values(a)
            if False in tv:
                out.add(a)
            if True in tv:
                out.update(right)
        return frozenset(out)

    def eval_not(self, val):
        out = set()
        for a in val:
            if isinstance(a, UnknownValue):
                out.update([True, False])
            else:
                tv = self.truth_values(a)[0]
                out.add(not tv)
        return frozenset(out)

    def eval_cmp(self, op, left, right):
        out = set()
        for a in left:
            for b in right:
                if isinstance(a, UnknownValue) or isinstance(b, UnknownValue):
                    out.update([True, False])
                    continue
                if isinstance(a, str) and isinstance(b, str):
                    aa, bb = a.lower(), b.lower()
                else:
                    aa, bb = a, b
                try:
                    if op == "==":
                        out.add(aa == bb)
                    elif op == "!=":
                        out.add(aa != bb)
                    elif op == "<":
                        out.add(aa < bb)
                    elif op == "<=":
                        out.add(aa <= bb)
                    elif op == ">":
                        out.add(aa > bb)
                    elif op == ">=":
                        out.add(aa >= bb)
                except TypeError:
                    out.update([True, False])
        return frozenset(out)

    def eval_func(self, name, args):
        if name in ("always", "success", "failure", "cancelled"):
            return frozenset([UnknownValue(name + "()")])
        if name == "format":
            if not args:
                return frozenset([UnknownValue("format()")])
            fmts = args[0]
            out = set()
            for fmt in fmts:
                if isinstance(fmt, UnknownValue):
                    out.add(UnknownValue("format()"))
                    continue
                if any(isinstance(a, UnknownValue) for group in args[1:] for a in group):
                    out.add(UnknownValue("format()"))
                    continue
                try:
                    vals = [next(iter(group)) for group in args[1:]]
                    out.add(fmt.format(*vals))
                except Exception:
                    out.add(UnknownValue("format()"))
            return frozenset(out)
        if name == "fromjson":
            out = set()
            for arg in args[0] if args else []:
                if isinstance(arg, UnknownValue):
                    out.add(UnknownValue("fromJSON()"))
                    continue
                try:
                    parsed = json.loads(str(arg))
                except Exception:
                    out.add(UnknownValue("fromJSON()"))
                    continue
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, (str, int, float, bool)) or item is None:
                            out.add(item)
                        else:
                            out.add(UnknownValue("fromJSON()"))
                elif isinstance(parsed, (str, int, float, bool)) or parsed is None:
                    out.add(parsed)
                else:
                    out.add(UnknownValue("fromJSON()"))
            return frozenset(out) if out else frozenset([UnknownValue("fromJSON()")])
        if name == "contains" or name == "startswith" or name == "endswith":
            if len(args) != 2:
                return frozenset([UnknownValue(name + "()")])
            out = set()
            for a in args[0]:
                for b in args[1]:
                    if isinstance(a, UnknownValue) or isinstance(b, UnknownValue):
                        out.update([True, False])
                        continue
                    sa, sb = str(a).lower(), str(b).lower()
                    if name == "contains":
                        out.add(sb in sa)
                    elif name == "startswith":
                        out.add(sa.startswith(sb))
                    else:
                        out.add(sa.endswith(sb))
            return frozenset(out)
        return frozenset([UnknownValue(name + "()")])


def truthy(value):
    if isinstance(value, UnknownValue):
        return None
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, str):
        return value != ""
    if isinstance(value, (int, float)):
        return value != 0
    return True


def eval_expression(expr, ctx):
    try:
        return ExprParser(expr, ctx).parse()
    except Exception:
        return frozenset([UnknownValue(expr.strip())])


def substitute_expressions(text, ctx):
    if text is None:
        return ""
    text = str(text)
    pattern = re.compile(r"\$\{\{(.*?)\}\}", re.S)
    matches = list(pattern.finditer(text))
    if not matches:
        return text
    out = []
    last = 0
    for m in matches:
        out.append(text[last:m.start()])
        vals = eval_expression(m.group(1), ctx)
        concrete = [v for v in vals if not isinstance(v, UnknownValue)]
        strs = []
        for v in sorted(concrete, key=lambda x: (str(type(x)), str(x))):
            if isinstance(v, (str, int, float, bool)):
                strs.append(str(v))
            elif v is None:
                strs.append("")
        if len(strs) == 1:
            out.append(strs[0])
        elif len(strs) > 1:
            out.append("|".join(sorted(set(strs))))
        else:
            out.append(m.group(0))
        last = m.end()
    out.append(text[last:])
    return "".join(out)


def strip_plain_comment(s):
    in_single = False
    in_double = False
    depth = 0
    i = 0
    while i < len(s):
        c = s[i]
        if in_single:
            if c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_double = False
            i += 1
            continue
        if s.startswith("${{", i):
            depth += 1
            i += 3
            continue
        if depth > 0:
            if s.startswith("}}", i):
                depth -= 1
                i += 2
                continue
            if c == "'":
                in_single = True
            elif c == '"':
                in_double = True
            i += 1
            continue
        if c == "'":
            in_single = True
            i += 1
            continue
        if c == '"':
            in_double = True
            i += 1
            continue
        if c == "#" and (i == 0 or s[i - 1].isspace()):
            return s[:i].rstrip()
        i += 1
    return s.rstrip()


def parse_quoted_prefix(s):
    if not s:
        return None, s
    if s[0] == "'":
        out = []
        i = 1
        while i < len(s):
            c = s[i]
            if c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), s[i + 1:]
            out.append(c)
            i += 1
        raise YamlError("unterminated single quoted scalar")
    if s[0] == '"':
        out = []
        i = 1
        while i < len(s):
            c = s[i]
            if c == "\\":
                i += 1
                if i >= len(s):
                    raise YamlError("unterminated escape")
                esc = s[i]
                mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/"}
                if esc == "u" and i + 4 < len(s):
                    try:
                        out.append(chr(int(s[i + 1:i + 5], 16)))
                        i += 5
                        continue
                    except ValueError:
                        pass
                out.append(mapping.get(esc, esc))
                i += 1
                continue
            if c == '"':
                return "".join(out), s[i + 1:]
            out.append(c)
            i += 1
        raise YamlError("unterminated double quoted scalar")
    return None, s


class FlowParser:
    def __init__(self, text, anchors=None):
        self.text = text
        self.pos = 0
        self.anchors = anchors if anchors is not None else {}

    def skip_ws(self):
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def parse(self):
        self.skip_ws()
        val = self.parse_value()
        self.skip_ws()
        if self.pos != len(self.text):
            raise YamlError("trailing flow content: %r" % self.text[self.pos:])
        return val

    def parse_value(self, stop_chars=None):
        self.skip_ws()
        if self.pos >= len(self.text):
            return None
        c = self.text[self.pos]
        if c == "{":
            return self.parse_map()
        if c == "[":
            return self.parse_seq()
        if c == "'" or c == '"':
            val, rest = parse_quoted_prefix(self.text[self.pos:])
            consumed = len(self.text[self.pos:]) - len(rest)
            self.pos += consumed
            return val
        if c == "*":
            start = self.pos + 1
            self.pos += 1
            while self.pos < len(self.text) and (self.text[self.pos].isalnum() or self.text[self.pos] in "_-"):
                self.pos += 1
            name = self.text[start:self.pos]
            if name not in self.anchors:
                raise YamlError("unknown anchor %s" % name)
            return copy.deepcopy(self.anchors[name])
        start = self.pos
        depth = 0
        while self.pos < len(self.text):
            if self.text.startswith("${{", self.pos):
                depth += 1
                self.pos += 3
                continue
            if depth > 0:
                if self.text.startswith("}}", self.pos):
                    depth -= 1
                    self.pos += 2
                    continue
                self.pos += 1
                continue
            ch = self.text[self.pos]
            if stop_chars and ch in stop_chars:
                break
            if ch in ",]}":
                break
            if ch in "'\"":
                _val, rest = parse_quoted_prefix(self.text[self.pos:])
                self.pos += len(self.text[self.pos:]) - len(rest)
                continue
            self.pos += 1
        token = self.text[start:self.pos].strip()
        return strip_plain_comment(token)

    def parse_seq(self):
        self.pos += 1
        out = []
        while True:
            self.skip_ws()
            if self.pos >= len(self.text):
                raise YamlError("unclosed flow sequence")
            if self.text[self.pos] == "]":
                self.pos += 1
                return out
            out.append(self.parse_value(stop_chars=","))
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1
                continue
            if self.pos < len(self.text) and self.text[self.pos] == "]":
                self.pos += 1
                return out
            raise YamlError("bad flow sequence near %r" % self.text[self.pos:])

    def parse_map(self):
        self.pos += 1
        out = {}
        while True:
            self.skip_ws()
            if self.pos >= len(self.text):
                raise YamlError("unclosed flow mapping")
            if self.text[self.pos] == "}":
                self.pos += 1
                return out
            self.skip_ws()
            if self.text[self.pos] in "'\"":
                key, rest = parse_quoted_prefix(self.text[self.pos:])
                self.pos += len(self.text[self.pos:]) - len(rest)
            else:
                start = self.pos
                depth = 0
                while self.pos < len(self.text):
                    if self.text.startswith("${{", self.pos):
                        depth += 1
                        self.pos += 3
                        continue
                    if depth > 0:
                        if self.text.startswith("}}", self.pos):
                            depth -= 1
                            self.pos += 2
                            continue
                        self.pos += 1
                        continue
                    ch = self.text[self.pos]
                    if ch == ":" or ch in ",}":
                        break
                    self.pos += 1
                key = self.text[start:self.pos].strip()
            self.skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != ":":
                raise YamlError("flow map key without colon: %r" % key)
            self.pos += 1
            val = self.parse_value(stop_chars=",")
            out[str(key)] = val
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1
                continue
            if self.pos < len(self.text) and self.text[self.pos] == "}":
                self.pos += 1
                return out
            raise YamlError("bad flow mapping near %r" % self.text[self.pos:])


class YamlParser:
    def __init__(self, text):
        if text.startswith("\ufeff"):
            text = text[1:]
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        self.raw = text.split("\n")
        self.n = len(self.raw)
        self.indents = []
        for line in self.raw:
            self.indents.append(len(line) - len(line.lstrip(" ")))
        self.anchors = {}

    def ignorable(self, idx):
        s = self.raw[idx].strip()
        return s == "" or s.startswith("#")

    def skip_ignorable(self, idx):
        while idx < self.n and self.ignorable(idx):
            idx += 1
        return idx

    def line_at(self, idx):
        ind = self.indents[idx]
        return self.raw[idx][ind:]

    def looks_like_mapping_line(self, stripped):
        if not stripped or stripped.startswith("${{"):
            return False
        if stripped.startswith("- ") or stripped == "-":
            return False
        if stripped.startswith("[") or stripped.startswith("{"):
            return False
        key, rest, ok = split_key_value(stripped)
        return ok

    def parse(self):
        idx = self.skip_ignorable(0)
        while idx < self.n and (self.raw[idx].strip() == "---" or self.raw[idx].strip() == "..." or self.raw[idx].strip().startswith("%YAML")):
            idx = self.skip_ignorable(idx + 1)
        if idx >= self.n:
            return None
        val, idx = self.parse_node(idx, None)
        idx = self.skip_ignorable(idx)
        if idx < self.n:
            tail = self.raw[idx].strip()
            if tail not in ("...", "---"):
                raise YamlError("unparsed YAML at line %d: %r" % (idx + 1, tail))
        return val

    def parse_node(self, idx, indent):
        idx = self.skip_ignorable(idx)
        if idx >= self.n:
            return None, idx
        actual = self.indents[idx]
        if indent is None:
            indent = actual
        if actual < indent:
            return None, idx
        stripped = self.raw[idx][actual:]
        if stripped == "-" or stripped.startswith("- "):
            return self.parse_sequence(idx, actual)
        if self.looks_like_mapping_line(stripped):
            return self.parse_mapping(idx, actual)
        return self.parse_scalar_lines(idx, actual)

    def extract_anchor(self, s):
        s = s.strip()
        if s.startswith("&"):
            m = re.match(r"^&([A-Za-z0-9_-]+)(?:\s+(.*))?$", s, re.S)
            if m:
                return m.group(1), (m.group(2) or "").strip()
        return None, s

    def parse_sequence(self, idx, indent):
        out = []
        while True:
            idx = self.skip_ignorable(idx)
            if idx >= self.n:
                break
            if self.indents[idx] != indent:
                break
            stripped = self.raw[idx][indent:]
            if not (stripped == "-" or stripped.startswith("- ")):
                break
            after = stripped[1:]
            if after.startswith(" "):
                spaces = len(after) - len(after.lstrip(" "))
                rest = after[spaces:]
                content_indent = indent + 1 + spaces
            else:
                rest = after
                content_indent = indent + 1
            rest = rest.rstrip()
            if rest == "" or rest.startswith("#"):
                nxt = self.skip_ignorable(idx + 1)
                if nxt < self.n and self.indents[nxt] > indent:
                    val, ni = self.parse_node(nxt, None)
                    out.append(val)
                    idx = ni
                else:
                    out.append(None)
                    idx += 1
                continue
            anchor, rest2 = self.extract_anchor(rest)
            if rest2 == "":
                nxt = self.skip_ignorable(idx + 1)
                if nxt < self.n and self.indents[nxt] > indent:
                    val, ni = self.parse_node(nxt, None)
                else:
                    val, ni = None, idx + 1
                if anchor:
                    self.anchors[anchor] = val
                out.append(val)
                idx = ni
                continue
            if rest2.startswith("*"):
                name = rest2[1:].strip()
                if name not in self.anchors:
                    raise YamlError("unknown alias %s at line %d" % (name, idx + 1))
                val = copy.deepcopy(self.anchors[name])
                if anchor:
                    self.anchors[anchor] = val
                out.append(val)
                idx += 1
                continue
            if self.looks_like_mapping_line(rest2):
                val, ni = self.parse_mapping(idx, content_indent, first_rest=rest2)
                if anchor:
                    self.anchors[anchor] = val
                out.append(val)
                idx = ni
                continue
            if re.match(r"^[|>][0-9+-]*\s*(?:#.*)?$", rest2):
                val, ni = self.parse_block_scalar(idx + 1, rest2, indent)
                if anchor:
                    self.anchors[anchor] = val
                out.append(val)
                idx = ni
                continue
            val, ni = self.parse_inline_value(idx, rest2, indent, content_indent)
            if anchor:
                self.anchors[anchor] = val
            out.append(val)
            idx = ni
        return out, idx

    def parse_inline_value(self, line_idx, rest, parent_indent, content_indent):
        rest = rest.strip()
        anchor, rest2 = self.extract_anchor(rest)
        if anchor:
            rest = rest2
        if rest.startswith("*"):
            name = rest[1:].strip()
            if name not in self.anchors:
                raise YamlError("unknown alias %s" % name)
            val = copy.deepcopy(self.anchors[name])
            if anchor:
                self.anchors[anchor] = val
            return val, line_idx + 1
        if rest.startswith("{") or rest.startswith("["):
            flow_str, ni = self.collect_flow(rest, line_idx + 1, parent_indent)
            val = FlowParser(flow_str, self.anchors).parse()
            if anchor:
                self.anchors[anchor] = val
            return val, ni
        if rest.startswith("'") or rest.startswith('"'):
            val, tail = parse_quoted_prefix(rest)
            val, ni = self.finish_scalar(val, tail, line_idx, parent_indent)
            if anchor:
                self.anchors[anchor] = val
            return val, ni
        val = strip_plain_comment(rest)
        ni = line_idx + 1
        parts = [val]
        while True:
            nxt = self.skip_ignorable(ni)
            if nxt < self.n and self.indents[nxt] > parent_indent:
                line = self.raw[nxt]
                if line.strip().startswith("${{"):
                    parts.append(line.strip())
                else:
                    parts.append(line.strip())
                ni = nxt + 1
                continue
            break
        val = " ".join(p for p in parts if p != "")
        if anchor:
            self.anchors[anchor] = val
        return val, ni

    def finish_scalar(self, val, tail, line_idx, parent_indent):
        tail = tail.strip()
        if tail and not tail.startswith("#"):
            raise YamlError("trailing content after quoted scalar at line %d: %r" % (line_idx + 1, tail))
        return val, line_idx + 1

    def parse_mapping(self, idx, indent, first_rest=None):
        out = {}
        first = first_rest is not None
        while True:
            if first:
                stripped = first_rest
                line_idx = idx
                first = False
                content_indent = indent
            else:
                idx = self.skip_ignorable(idx)
                if idx >= self.n:
                    break
                if self.indents[idx] != indent:
                    break
                stripped = self.raw[idx][indent:]
                if stripped == "-" or stripped.startswith("- "):
                    break
                line_idx = idx
                content_indent = indent
            key, rest, ok = split_key_value(stripped)
            if not ok:
                if first_rest is not None and line_idx == idx:
                    raise YamlError("bad mapping entry at line %d: %r" % (line_idx + 1, stripped))
                break
            key = unquote_simple(key)
            rest = rest.strip()
            anchor, rest_after_anchor = self.extract_anchor(rest)
            rest = rest_after_anchor
            val = None
            ni = line_idx + 1
            if rest == "" or rest.startswith("#"):
                nxt = self.skip_ignorable(ni)
                if nxt < self.n and (
                    self.indents[nxt] > content_indent
                    or (self.indents[nxt] == content_indent and (self.raw[nxt][content_indent:] == "-" or self.raw[nxt][content_indent:].startswith("- ")))
                ):
                    val, ni = self.parse_node(nxt, None)
                else:
                    val = None
                    ni = line_idx + 1
            elif rest.startswith("*"):
                name = rest[1:].strip()
                if name not in self.anchors:
                    raise YamlError("unknown alias %s at line %d" % (name, line_idx + 1))
                val = copy.deepcopy(self.anchors[name])
                ni = line_idx + 1
            elif rest.startswith("|") or rest.startswith(">"):
                if not re.match(r"^[|>][0-9+-]*\s*(?:#.*)?$", rest):
                    raise YamlError("bad block scalar header at line %d: %r" % (line_idx + 1, rest))
                val, ni = self.parse_block_scalar(line_idx + 1, rest, content_indent)
            elif rest.startswith("{") or rest.startswith("["):
                flow_str, ni = self.collect_flow(rest, line_idx + 1, content_indent)
                val = FlowParser(flow_str, self.anchors).parse()
            elif rest.startswith("'") or rest.startswith('"'):
                val, tail = parse_quoted_prefix(rest)
                val, ni = self.finish_scalar(val, tail, line_idx, content_indent)
            else:
                val = strip_plain_comment(rest)
                ni = line_idx + 1
                parts = [val]
                while True:
                    nxt = self.skip_ignorable(ni)
                    if nxt < self.n and self.indents[nxt] > content_indent:
                        parts.append(self.raw[nxt].strip())
                        ni = nxt + 1
                        continue
                    break
                val = " ".join(p for p in parts if p != "")
            if anchor:
                self.anchors[anchor] = val
            if key == "<<":
                if isinstance(val, dict):
                    for k, v in val.items():
                        if k not in out:
                            out[k] = copy.deepcopy(v)
                elif isinstance(val, list):
                    for item in val:
                        if isinstance(item, dict):
                            for k, v in item.items():
                                if k not in out:
                                    out[k] = copy.deepcopy(v)
            else:
                out[key] = val
            idx = ni
        return out, idx

    def parse_scalar_lines(self, idx, indent):
        idx = self.skip_ignorable(idx)
        if idx >= self.n:
            return None, idx
        stripped = self.raw[idx][indent:].strip()
        if stripped.startswith("{") or stripped.startswith("["):
            flow_str, ni = self.collect_flow(stripped, idx + 1, indent)
            for _ in range(0):
                pass
            val = FlowParser(flow_str, self.anchors).parse()
            return val, ni
        if stripped.startswith("'") or stripped.startswith('"'):
            val, tail = parse_quoted_prefix(stripped)
            val, ni = self.finish_scalar(val, tail, idx, indent)
            return val, ni
        return strip_plain_comment(stripped), idx + 1

    def collect_flow(self, first, start_idx, parent_indent):
        text = first.strip()
        depth = 0
        in_single = False
        in_double = False
        i = 0

        def scan(s, depth, in_single, in_double):
            j = 0
            while j < len(s):
                c = s[j]
                if in_single:
                    if c == "'":
                        if j + 1 < len(s) and s[j + 1] == "'":
                            j += 2
                            continue
                        in_single = False
                    j += 1
                    continue
                if in_double:
                    if c == "\\":
                        j += 2
                        continue
                    if c == '"':
                        in_double = False
                    j += 1
                    continue
                if c == "'":
                    in_single = True
                elif c == '"':
                    in_double = True
                elif c in "[{":
                    depth += 1
                elif c in "]}":
                    depth -= 1
                j += 1
            return depth, in_single, in_double

        depth, in_single, in_double = scan(text, depth, in_single, in_double)
        idx = start_idx
        while (depth > 0 or in_single or in_double) and idx < self.n:
            line = self.raw[idx]
            s = line.strip()
            if s == "" or s.startswith("#"):
                idx += 1
                continue
            text += " " + s
            depth, in_single, in_double = scan(s, depth, in_single, in_double)
            idx += 1
        if depth != 0 or in_single or in_double:
            raise YamlError("unclosed flow collection near line %d" % start_idx)
        return text, idx

    def parse_block_scalar(self, start_idx, header, parent_indent):
        m = re.match(r"^([|>])([0-9]*)([+-]?)\s*(?:#.*)?$", header)
        if not m:
            m = re.match(r"^([|>])([+-]?)([0-9]*)\s*(?:#.*)?$", header)
            if not m:
                raise YamlError("bad block scalar header %r" % header)
            style, chomp, digit = m.group(1), m.group(2), m.group(3)
        else:
            style, digit, chomp = m.group(1), m.group(2), m.group(3)
        explicit = int(digit) if digit else None
        idx = start_idx
        base = None
        if explicit is not None:
            base = parent_indent + explicit
        else:
            probe = idx
            while probe < self.n and self.raw[probe].strip() == "":
                probe += 1
            if probe < self.n:
                ind = self.indents[probe]
                if ind > parent_indent:
                    base = ind
                else:
                    base = parent_indent + 1
            else:
                base = parent_indent + 1
        lines = []
        while idx < self.n:
            rawline = self.raw[idx]
            if rawline.strip() == "":
                lines.append("")
                idx += 1
                continue
            ind = self.indents[idx]
            if ind < base:
                break
            lines.append(rawline[base:] if len(rawline) >= base else "")
            idx += 1
        while lines and lines[-1] == "" and idx <= self.n:
            if chomp == "+":
                break
            lines.pop()
        if style == "|":
            content = "\n".join(lines)
        else:
            content = self.fold_lines(lines)
        if chomp == "-":
            content = content.rstrip("\n")
        elif chomp == "+":
            if content and not content.endswith("\n"):
                content += "\n"
        else:
            content = content.rstrip("\n")
            if content:
                content += "\n"
        return content, idx

    @staticmethod
    def fold_lines(lines):
        out = ""
        for i, line in enumerate(lines):
            if line == "":
                out += "\n"
                continue
            more = line.startswith(" ") or line.startswith("\t")
            if i > 0:
                prev = lines[i - 1]
                if prev == "":
                    pass
                elif more or prev.startswith(" ") or prev.startswith("\t"):
                    out += "\n"
                else:
                    out += " "
            out += line
        return out


def split_key_value(s):
    if not s:
        return None, "", False
    if s.startswith("'") or s.startswith('"'):
        try:
            key, rest = parse_quoted_prefix(s)
        except YamlError:
            return None, "", False
        rest = rest.lstrip()
        if rest.startswith(":"):
            return key, rest[1:].lstrip(), True
        return None, "", False
    in_single = False
    in_double = False
    depth = 0
    i = 0
    while i < len(s):
        c = s[i]
        if in_single:
            if c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_double = False
            i += 1
            continue
        if s.startswith("${{", i):
            depth += 1
            i += 3
            continue
        if depth > 0:
            if s.startswith("}}", i):
                depth -= 1
                i += 2
                continue
            if c == "'":
                in_single = True
            elif c == '"':
                in_double = True
            i += 1
            continue
        if c == "'":
            in_single = True
            i += 1
            continue
        if c == '"':
            in_double = True
            i += 1
            continue
        if c == ":" and (i + 1 == len(s) or s[i + 1].isspace()):
            key = s[:i].strip()
            rest = s[i + 1:].lstrip()
            if key == "":
                return None, "", False
            return key, rest, True
        i += 1
    return None, "", False


def unquote_simple(s):
    if s and s[0] in ("'", '"'):
        try:
            val, rest = parse_quoted_prefix(s)
            if rest.strip() == "":
                return val
        except YamlError:
            pass
    return s


def parse_yaml(text):
    return YamlParser(text).parse()


def classify_labels(labels):
    labels = [str(x).strip() for x in labels if str(x).strip() != ""]
    lower = [x.lower() for x in labels]
    if not labels:
        return "other"
    if any(x.startswith("blacksmith-") or x.startswith("namespace-profile-") for x in lower):
        return "other"
    if any(x.startswith("macos-") or x == "macos-latest" or x.startswith("macos-latest") for x in lower):
        return "github_hosted_macos"
    if any("self-hosted" in x for x in lower):
        if any(("macos" in x or "xcode" in x or "darwin" in x or "apple" in x or "osx" in x) for x in lower):
            return "self_hosted_macos"
        return "other"
    if any(("xcode-" in x or x.startswith("smol-macos") or "macos-arm" in x or x.startswith("macos")) for x in lower):
        return "self_hosted_macos"
    if any("macos" in x or "darwin" in x or "apple" in x or "osx" in x for x in lower):
        return "other"
    if any(x.startswith("ubuntu") or x.startswith("linux") or "ubuntu-" in x for x in lower):
        if any("arm" in x or "aarch64" in x for x in lower):
            return "github_hosted_linux_arm64"
        return "github_hosted_linux_x86"
    return "other"


def is_macos_label(labels):
    for lab in labels:
        l = str(lab).strip().lower()
        if l.startswith("macos") or "macos" in l or "xcode" in l or "darwin" in l or "apple" in l or "osx" in l:
            return True
    return False


def is_macos_runner_class(cls):
    return cls in MACOS_RUNNER_CLASSES


def runner_label_alternatives(raw_value, ctx, github_ctx):
    evaluation_ctx = dict(ctx)
    evaluation_ctx["github"] = github_ctx
    if raw_value is None:
        return [], True
    if isinstance(raw_value, dict):
        if "labels" in raw_value:
            raw_value = raw_value["labels"]
        elif "group" in raw_value:
            group = substitute_expressions(str(raw_value.get("group", "")), evaluation_ctx)
            return [group], False
        else:
            return ["<unresolved:runs-on-dict>"], False
    if isinstance(raw_value, str):
        items = [raw_value]
    elif isinstance(raw_value, list):
        items = raw_value
    else:
        return [str(raw_value)], False
    combos = [[]]
    unresolved = False
    for item in items:
        s = str(item).strip()
        if "${{" in s:
            resolved = resolve_expression_label(s, evaluation_ctx)
        else:
            resolved = [s]
        if not resolved:
            resolved = [s]
            unresolved = True
        new_combos = []
        for base in combos:
            for alt in resolved:
                new_combos.append(base + [alt])
        combos = new_combos
    labels = [" + ".join(c) for c in combos if c]
    dedup = []
    for x in labels:
        if x and x not in dedup:
            dedup.append(x)
    return dedup, unresolved


def resolve_expression_label(s, ctx):
    pattern = re.compile(r"\$\{\{(.*?)\}\}", re.S)
    matches = list(pattern.finditer(s))
    if not matches:
        return [s]
    if len(matches) == 1 and matches[0].start() == 0 and matches[0].end() == len(s.strip()) and s.strip() == matches[0].group(0):
        expr = matches[0].group(1)
        vals = eval_expression(expr, ctx)
        out = []
        unknown = False
        for v in vals:
            if isinstance(v, UnknownValue):
                unknown = True
                continue
            if isinstance(v, bool) or v is None:
                continue
            sv = str(v).strip()
            if sv and sv not in out:
                out.append(sv)
        if unknown:
            if not out:
                return ["<unresolved:${{%s}}>" % expr.strip()]
        return sorted(out) if out else ["<unresolved:${{%s}}>" % expr.strip()]
    groups = []
    for m in matches:
        vals = eval_expression(m.group(1), ctx)
        strs = []
        for v in vals:
            if isinstance(v, UnknownValue) or isinstance(v, bool) or v is None:
                continue
            sv = str(v)
            if sv not in strs:
                strs.append(sv)
        if not strs:
            return ["<unresolved:%s>" % s.strip()]
        groups.append(strs)
    combos = [s]
    for m, strs in zip(matches, groups):
        tmp = []
        for base in combos:
            for sv in strs:
                tmp.append(base.replace(m.group(0), sv, 1))
        combos = tmp
    return sorted(set(combos))


def serialize_matrix_tuple(combo):
    if not combo:
        return "-"
    parts = []
    for k in sorted(combo.keys(), key=str):
        v = combo[k]
        if isinstance(v, (dict, list)):
            sv = json.dumps(v, sort_keys=True, separators=(",", ":"))
        elif v is None:
            sv = ""
        else:
            sv = str(v)
        sv = sv.replace("\t", " ").replace("\r", " ").replace("\n", "\\n")
        parts.append("%s=%s" % (k, sv))
    return ";".join(parts)


def matrix_value_alternatives(value, ctx):
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("${{") and stripped.endswith("}}"):
            expr = stripped[3:-2]
            vals = eval_expression(expr, ctx)
            out = []
            for v in vals:
                if isinstance(v, UnknownValue) or isinstance(v, bool) or v is None:
                    continue
                sv = str(v)
                if sv not in out:
                    out.append(sv)
            if out:
                return out, True
            return [stripped], False
    return [value], True


def expand_matrix(matrix, ctx=None):
    if ctx is None:
        ctx = {}
    if matrix is None:
        return [{}]
    if isinstance(matrix, str) and "${{" in matrix:
        expr = matrix.strip()[3:-2] if matrix.strip().startswith("${{") else matrix
        vals = eval_expression(expr, ctx)
        out = []
        for v in vals:
            if isinstance(v, UnknownValue) or isinstance(v, bool) or v is None:
                continue
            sv = str(v)
            if sv not in out:
                out.append(sv)
        if out:
            return [{"__matrix_expression__": sv} for sv in out]
        return [{"__matrix_expression__": matrix}]
    if not isinstance(matrix, dict):
        return [{"__matrix_expression__": str(matrix)}]
    base_keys = []
    dimensions = {}
    includes = []
    excludes = []
    for k, v in matrix.items():
        if k == "include":
            includes = v if isinstance(v, list) else []
        elif k == "exclude":
            excludes = v if isinstance(v, list) else []
        else:
            base_keys.append(k)
            if isinstance(v, list):
                vals = []
                for item in v:
                    alts, _ok = matrix_value_alternatives(item, ctx)
                    vals.extend(alts)
                dimensions[k] = vals if vals else [v]
            else:
                alts, _ok = matrix_value_alternatives(v, ctx)
                dimensions[k] = alts if alts else [v]
    if base_keys:
        combos = [{}]
        for k in base_keys:
            new = []
            for c in combos:
                for val in dimensions[k]:
                    d = dict(c)
                    d[k] = val
                    new.append(d)
            combos = new
        for inc in includes:
            if not isinstance(inc, dict):
                continue
            added = False
            for c in combos:
                if all(k not in c or c[k] == v for k, v in inc.items()):
                    c.update(inc)
                    added = True
            if not added:
                combos.append(dict(inc))
    else:
        combos = [dict(inc) for inc in includes if isinstance(inc, dict)]
    if not combos:
        combos = [{}]
    if excludes:
        filtered = []
        for c in combos:
            drop = False
            for ex in excludes:
                if isinstance(ex, dict) and all(k in c and c[k] == v for k, v in ex.items()):
                    drop = True
                    break
            if not drop:
                filtered.append(c)
        combos = filtered
    return combos if combos else [{}]


def workflow_events(on_value):
    if on_value is None:
        return ""
    if isinstance(on_value, str):
        return on_value.strip()
    if isinstance(on_value, list):
        return ",".join(str(x).strip() for x in on_value if str(x).strip() != "")
    if isinstance(on_value, dict):
        keys = [str(k).strip() for k in on_value.keys() if str(k).strip() != ""]
        return ",".join(keys)
    return str(on_value)


def input_defaults(workflow):
    out = {}
    on = workflow.get("on") if isinstance(workflow, dict) else None
    if not isinstance(on, dict):
        return out
    for event_name in ("workflow_call", "workflow_dispatch"):
        ev = on.get(event_name)
        if not isinstance(ev, dict):
            continue
        inputs = ev.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for name, spec in inputs.items():
            if isinstance(spec, dict) and "default" in spec:
                val = spec.get("default")
                if isinstance(val, bool):
                    out[str(name)] = val
                elif isinstance(val, (str, int, float)) or val is None:
                    out[str(name)] = "" if val is None else str(val)
    return out


def collect_step_info(job, combo, ctx):
    steps = job.get("steps") if isinstance(job, dict) else None
    if not isinstance(steps, list):
        steps = []
    evaluation_ctx = dict(ctx)
    evaluation_ctx["matrix"] = combo
    commands = []
    uses_list = []
    artifacts = []
    test_cmds = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        condition = step.get("if")
        if condition is not None and str(condition).strip() != "":
            ctext = str(condition).strip()
            mcond = re.fullmatch(r"\$\{\{(.*)\}\}", ctext, re.S)
            expr = mcond.group(1) if mcond else ctext
            cond_vals = eval_expression(expr, evaluation_ctx)
            concrete = [truthy(v) for v in cond_vals if not isinstance(v, UnknownValue)]
            if concrete and len(concrete) == len(cond_vals) and all(v is False for v in concrete):
                continue
        if "uses" in step and step.get("uses") is not None:
            uses_val = substitute_expressions(str(step.get("uses")), evaluation_ctx)
            if uses_val:
                uses_list.append(uses_val)
                commands.append("uses=" + uses_val)
            with_val = step.get("with")
            if isinstance(with_val, dict) and ("upload-artifact" in uses_val or "download-artifact" in uses_val):
                if "upload-artifact" in uses_val:
                    nm = with_val.get("name")
                    pa = with_val.get("path")
                    nm_s = substitute_expressions(str(nm), evaluation_ctx) if nm is not None else ""
                    pa_s = substitute_expressions(str(pa), evaluation_ctx) if pa is not None else ""
                    pa_s = " ; ".join(line.strip() for line in pa_s.splitlines() if line.strip())
                    if nm_s or pa_s:
                        artifacts.append("name=%s path=%s" % (nm_s, pa_s))
        if "run" in step and step.get("run") is not None:
            run_text = substitute_expressions(str(step.get("run")), evaluation_ctx)
            lines = []
            for rawline in run_text.splitlines():
                line = rawline.strip()
                if not line:
                    continue
                if line.startswith("#"):
                    continue
                lines.append(line)
            if lines:
                joined = " ; ".join(lines)
                commands.append(joined)
                for line in lines:
                    if re.search(r"(?i)\b(test|tests|test-runner|test-release|spec|verify|smoke|check|lint|bench|pytest|xtest|xsht)\b", line):
                        test_cmds.append(line)
    return {
        "commands": " ;; ".join(commands),
        "uses_actions": "; ".join(dict.fromkeys(uses_list)),
        "artifacts": "; ".join(artifacts),
        "test_selectors": " ; ".join(test_cmds),
    }


def instantiate_jobs(workflow_path, raw_text, workflow, ctx, head_sha):
    if not isinstance(workflow, dict):
        return []
    wf_name = workflow.get("name")
    if not isinstance(wf_name, str) or not wf_name.strip():
        wf_name = Path(workflow_path).stem
    events = workflow_events(workflow.get("on"))
    inputs = input_defaults(workflow)
    github_ctx = ctx.get("github", {})
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return []
    rows = []
    workflow_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_id = str(job_id)
        matrix = None
        strategy = job.get("strategy")
        if isinstance(strategy, dict):
            matrix = strategy.get("matrix")
        combos = expand_matrix(matrix, ctx)
        job_uses = job.get("uses")
        for combo in combos:
            job_ctx = dict(ctx)
            job_ctx["matrix"] = combo
            job_ctx["inputs"] = inputs
            if "github" not in job_ctx:
                job_ctx["github"] = github_ctx
            raw_name = job.get("name")
            if raw_name is None:
                job_name = job_id
            else:
                job_name = substitute_expressions(str(raw_name), job_ctx)
                if not job_name.strip():
                    job_name = job_id
            needs_val = job.get("needs")
            if isinstance(needs_val, list):
                needs = ",".join(str(x) for x in needs_val)
            elif needs_val is None:
                needs = ""
            else:
                needs = str(needs_val)
            timeout_val = job.get("timeout-minutes")
            timeout = "" if timeout_val is None else substitute_expressions(str(timeout_val), job_ctx)
            if_cond = job.get("if")
            if_cond = "" if if_cond is None else str(if_cond)
            runs_on = job.get("runs-on")
            if runs_on is None and job_uses is not None:
                label_alternatives = ["reusable:" + substitute_expressions(str(job_uses), job_ctx)]
                unresolved_labels = False
                runner_class = "other"
            else:
                label_alternatives, unresolved_labels = runner_label_alternatives(runs_on, job_ctx, github_ctx)
                if not label_alternatives:
                    label_alternatives = ["<none>"]
                classes = []
                for alt in label_alternatives:
                    parts = [p.strip() for p in alt.split(" + ")]
                    if any(p.startswith("<unresolved:") for p in parts):
                        classes.append("other")
                    else:
                        classes.append(classify_labels(parts))
                uniq_classes = set(classes)
                if len(uniq_classes) == 1:
                    runner_class = classes[0]
                elif any(c in MACOS_RUNNER_CLASSES for c in uniq_classes):
                    runner_class = "other"
                elif any(c in LINUX_RUNNER_CLASSES for c in uniq_classes):
                    runner_class = "other"
                else:
                    runner_class = "other"
            runner_os = UnknownValue("runner.os")
            if job_uses is None:
                os_options = set()
                for alt in label_alternatives:
                    parts = [p.strip() for p in alt.split(" + ")]
                    if any(p.startswith("<unresolved:") or p.startswith("<none>") for p in parts):
                        os_options.add("unknown")
                        continue
                    cls = classify_labels(parts)
                    if cls in MACOS_RUNNER_CLASSES:
                        os_options.add("macOS")
                    elif cls in LINUX_RUNNER_CLASSES:
                        os_options.add("Linux")
                    elif any("windows" in p.lower() for p in parts):
                        os_options.add("Windows")
                    elif any(tok in " ".join(parts).lower() for tok in ("macos", "xcode", "darwin", "apple")):
                        os_options.add("macOS")
                    elif any(tok in " ".join(parts).lower() for tok in ("ubuntu", "linux", "smol", "blacksmith-", "namespace-profile-")):
                        os_options.add("Linux")
                    else:
                        os_options.add("unknown")
                if len(os_options) == 1:
                    only = next(iter(os_options))
                    if only != "unknown":
                        runner_os = only
            job_ctx["runner"] = {"os": runner_os, "arch": "ARM64" if runner_os == "macOS" else UnknownValue("runner.arch")}
            step_info = collect_step_info(job, combo, job_ctx)
            if job_uses is not None:
                u = substitute_expressions(str(job_uses), job_ctx)
                if u:
                    step_info["uses_actions"] = (u + "; " + step_info["uses_actions"]).strip("; ")
                    if not step_info["commands"]:
                        step_info["commands"] = "uses=" + u
            rows.append({
                "workflow_path": workflow_path,
                "workflow_name": wf_name,
                "events": events,
                "job_id": job_id,
                "job_name": job_name,
                "matrix_tuple": serialize_matrix_tuple(combo),
                "combo": combo,
                "runner_label": " | ".join(label_alternatives),
                "runner_class": runner_class,
                "if_condition": if_cond,
                "needs": needs,
                "timeout_minutes": timeout,
                "uses_actions": step_info["uses_actions"],
                "build_or_test_commands": step_info["commands"],
                "artifacts": step_info["artifacts"],
                "test_ids_or_selectors": step_info["test_selectors"],
                "source_workflow_sha256": workflow_sha,
                "head_sha": head_sha,
                "unresolved_labels": unresolved_labels,
            })
    return rows


class RateState:
    def __init__(self):
        self.lock = threading.Lock()
        self.remaining = None
        self.stop = False

    def update(self, remaining):
        if remaining is None:
            return
        with self.lock:
            if self.remaining is None or remaining < self.remaining:
                self.remaining = remaining
            if self.remaining < MIN_RATE_REMAINING:
                self.stop = True

    def can_call(self):
        with self.lock:
            return not self.stop and (self.remaining is None or self.remaining >= MIN_RATE_REMAINING)


class ApiClient:
    def __init__(self, cache_dir, rate_state):
        self.cache_dir = Path(cache_dir)
        self.raw_dir = self.cache_dir / "raw"
        self.meta_dir = self.cache_dir / "meta"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.rate = rate_state
        self.used_raw = set()
        self.used_lock = threading.Lock()
        self.error_lock = threading.Lock()
        self.errors = []

    def record_error(self, endpoint, status, message):
        with self.error_lock:
            self.errors.append({"endpoint": endpoint, "status": status, "message": message})

    def _paths(self, endpoint, accept):
        digest = hashlib.sha256((endpoint + "\n" + accept).encode("utf-8")).hexdigest()[:16]
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", endpoint).strip("_")[:110]
        ext = ".raw" if accept == "application/vnd.github.raw" else ".json"
        base = "%s-%s" % (slug, digest)
        raw_path = self.raw_dir / (base + ext)
        meta_path = self.meta_dir / (base + ".json")
        return raw_path, meta_path, "raw/" + raw_path.name

    def _load_cached(self, endpoint, accept):
        raw_path, meta_path, raw_rel = self._paths(endpoint, accept)
        if not meta_path.exists() or not raw_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if meta.get("endpoint") != endpoint or meta.get("accept") != accept:
            return None
        body = raw_path.read_bytes()
        meta["body"] = body
        meta["cached"] = True
        meta["rate_limited"] = False
        with self.used_lock:
            self.used_raw.add(raw_rel)
        return meta

    def get(self, endpoint, accept="application/vnd.github+json"):
        cached = self._load_cached(endpoint, accept)
        if cached is not None:
            return cached
        if not self.rate.can_call():
            return {
                "endpoint": endpoint,
                "accept": accept,
                "status": None,
                "body": b"",
                "cached": False,
                "rate_limited": True,
                "remaining": self.rate.remaining,
            }
        args = ["gh", "api", "-i", "-H", "Accept: " + accept, endpoint]
        last_status = 0
        last_body = b""
        last_meta = {}
        for attempt in range(2):
            try:
                proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            except Exception as exc:
                last_status = 0
                last_body = str(exc).encode("utf-8")
                last_meta = {"status": 0, "status_line": "", "remaining": None}
                if attempt == 0:
                    time.sleep(1)
                    continue
                break
            stdout = proc.stdout
            sep = b"\r\n\r\n"
            if sep in stdout:
                head, body = stdout.split(sep, 1)
            elif b"\n\n" in stdout:
                head, body = stdout.split(b"\n\n", 1)
            else:
                head, body = b"", stdout
            head_text = head.decode("latin-1", errors="replace")
            lines = head_text.splitlines()
            status = 0
            status_line = lines[0] if lines else ""
            m = re.match(r"HTTP/\S+\s+(\d+)", status_line)
            if m:
                status = int(m.group(1))
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            remaining = None
            if "x-ratelimit-remaining" in headers:
                try:
                    remaining = int(headers["x-ratelimit-remaining"])
                except ValueError:
                    remaining = None
            reset = headers.get("x-ratelimit-reset")
            self.rate.update(remaining)
            last_status = status
            last_body = body
            last_meta = {
                "status": status,
                "status_line": status_line,
                "remaining": remaining,
                "reset": reset,
                "stderr": proc.stderr.decode("utf-8", errors="replace")[:1000] if proc.stderr else "",
            }
            if status == 0 or status >= 500:
                if attempt == 0:
                    time.sleep(1)
                    continue
            break
        if last_status in (0,) or last_status >= 500:
            self.record_error(endpoint, last_status, last_meta.get("stderr", "") or last_meta.get("status_line", ""))
            return {
                "endpoint": endpoint,
                "accept": accept,
                "status": last_status,
                "body": last_body,
                "cached": False,
                "rate_limited": False,
                "remaining": last_meta.get("remaining"),
                "error": last_meta.get("stderr", ""),
            }
        raw_path, meta_path, raw_rel = self._paths(endpoint, accept)
        tmp = raw_path.with_name(raw_path.name + ".tmp.%d.%d" % (os.getpid(), threading.get_ident()))
        tmp.write_bytes(last_body)
        os.replace(tmp, raw_path)
        meta = {
            "endpoint": endpoint,
            "accept": accept,
            "status": last_status,
            "status_line": last_meta.get("status_line", ""),
            "remaining": last_meta.get("remaining"),
            "reset": last_meta.get("reset"),
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "bytes": len(last_body),
            "sha256": hashlib.sha256(last_body).hexdigest(),
        }
        tmp_meta = meta_path.with_name(meta_path.name + ".tmp.%d.%d" % (os.getpid(), threading.get_ident()))
        tmp_meta.write_text(json.dumps(meta, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_meta, meta_path)
        with self.used_lock:
            self.used_raw.add(raw_rel)
        meta["body"] = last_body
        meta["cached"] = False
        meta["rate_limited"] = False
        return meta

    def get_json(self, endpoint):
        info = self.get(endpoint, "application/vnd.github+json")
        status = info.get("status")
        data = None
        if status == 200:
            try:
                data = json.loads(info["body"].decode("utf-8"))
            except Exception as exc:
                self.record_error(endpoint, status, "json parse error: %s" % exc)
                data = None
        return data, info

    def get_raw(self, endpoint):
        return self.get(endpoint, "application/vnd.github.raw")


def path_relative_to_home(path):
    try:
        p = Path(path).resolve()
        h = Path.home().resolve()
        return "~/" + str(p.relative_to(h))
    except Exception:
        return str(path)


def detect_git_commit(path):
    d = Path(path).resolve()
    if d.is_file():
        d = d.parent
    for candidate in [d] + list(d.parents):
        if (candidate / ".git").exists():
            try:
                out = subprocess.run(["git", "-C", str(candidate), "rev-parse", "HEAD"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
                if out.returncode == 0:
                    return out.stdout.decode().strip()
            except Exception:
                return "unknown"
            break
    return "unknown"


def parse_catalog(catalog_path):
    text = Path(catalog_path).read_text(encoding="utf-8")
    lines = text.splitlines()
    repos = {}
    current = None
    for line in lines:
        m = re.match(r'^\[policy\."([^"]+)"\]\s*$', line.strip())
        if m:
            current = m.group(1)
            repos.setdefault(current, {"tier": "", "standing": ""})
            continue
        if line.strip().startswith("["):
            current = None
            continue
        if current is not None:
            m2 = re.match(r'^(tier|standing)\s*=\s*"([^"]*)"\s*$', line.strip())
            if m2:
                repos[current][m2.group(1)] = m2.group(2)
    return repos


def slugify_repo(repo):
    return repo.replace("/", "__")


def github_url_quote(s, safe=""):
    return urllib.parse.quote(str(s), safe=safe)


def list_policy_union(catalog_repos, ci_index_data):
    ci_repos = set((ci_index_data.get("repositories") or {}).keys())
    return sorted(set(catalog_repos.keys()) | ci_repos), ci_repos


def fetch_required_checks(client, repo, branch):
    rows = []
    statuses = {}
    rules_endpoint = "repos/%s/rules/branches/%s" % (repo, github_url_quote(branch))
    rules_data, rules_info = client.get_json(rules_endpoint)
    rules_status = rules_info.get("status")
    rules_ok = False
    if rules_status == 200 and isinstance(rules_data, list):
        rules_ok = True
        for rule in rules_data:
            if not isinstance(rule, dict):
                continue
            if rule.get("type") != "required_status_checks":
                continue
            params = rule.get("parameters") or {}
            checks = params.get("required_status_checks") or []
            ruleset_id = rule.get("ruleset_id")
            source_type = rule.get("ruleset_source_type") or ""
            source_name = rule.get("ruleset_source") or ""
            for ch in checks:
                if not isinstance(ch, dict):
                    continue
                context = ch.get("context")
                integration_id = ch.get("integration_id")
                if context is None:
                    continue
                rows.append({
                    "repo": repo,
                    "branch": branch,
                    "context_name": str(context),
                    "integration_id": "" if integration_id is None else str(integration_id),
                    "reporting_app": "GitHub Actions" if str(integration_id) == "15368" else ("integration:%s" % integration_id if integration_id is not None else "unknown"),
                    "source": "ruleset:%s" % (ruleset_id if ruleset_id is not None else "unknown"),
                    "ruleset_id": "" if ruleset_id is None else str(ruleset_id),
                    "readable_status": "readable",
                    "http_status": str(rules_status),
                    "notes": "rule=required_status_checks source_type=%s source=%s" % (source_type, source_name),
                })
        if not rows:
            rows.append({
                "repo": repo,
                "branch": branch,
                "context_name": "-",
                "integration_id": "",
                "reporting_app": "",
                "source": "rulesets",
                "ruleset_id": "",
                "readable_status": "readable_no_required_checks",
                "http_status": str(rules_status),
                "notes": "rules_branches=200 no required_status_checks",
            })
    else:
        statuses["rulesets"] = rules_status
        rows.append({
            "repo": repo,
            "branch": branch,
            "context_name": "-",
            "integration_id": "",
            "reporting_app": "",
            "source": "rulesets",
            "ruleset_id": "",
            "readable_status": "unreadable_%s" % (rules_status if rules_status is not None else "rate_limit"),
            "http_status": "" if rules_status is None else str(rules_status),
            "notes": "rules_branches_unreadable",
        })
    classic_endpoint = "repos/%s/branches/%s/protection/required_status_checks" % (repo, github_url_quote(branch))
    classic_data, classic_info = client.get_json(classic_endpoint)
    classic_status = classic_info.get("status")
    classic_ok = False
    if classic_status == 200 and isinstance(classic_data, dict):
        classic_ok = True
        checks = classic_data.get("checks") if isinstance(classic_data.get("checks"), list) else []
        contexts = classic_data.get("contexts") if isinstance(classic_data.get("contexts"), list) else []
        seen = set()
        for ch in checks:
            if not isinstance(ch, dict):
                continue
            context = ch.get("context")
            app_id = ch.get("app_id")
            if context is None:
                continue
            seen.add(str(context))
            rows.append({
                "repo": repo,
                "branch": branch,
                "context_name": str(context),
                "integration_id": "" if app_id is None else str(app_id),
                "reporting_app": "GitHub Actions" if str(app_id) == "15368" else ("integration:%s" % app_id if app_id is not None else "unknown"),
                "source": "classic_protection",
                "ruleset_id": "",
                "readable_status": "readable",
                "http_status": str(classic_status),
                "notes": "classic required_status_checks.checks",
            })
        for context in contexts:
            if str(context) in seen:
                continue
            rows.append({
                "repo": repo,
                "branch": branch,
                "context_name": str(context),
                "integration_id": "",
                "reporting_app": "unknown_classic_context",
                "source": "classic_protection",
                "ruleset_id": "",
                "readable_status": "readable",
                "http_status": str(classic_status),
                "notes": "classic required_status_checks.contexts",
            })
        if not checks and not contexts:
            rows.append({
                "repo": repo,
                "branch": branch,
                "context_name": "-",
                "integration_id": "",
                "reporting_app": "",
                "source": "classic_protection",
                "ruleset_id": "",
                "readable_status": "readable_no_required_checks",
                "http_status": str(classic_status),
                "notes": "classic required_status_checks empty",
            })
    elif classic_status == 404:
        rows.append({
            "repo": repo,
            "branch": branch,
            "context_name": "-",
            "integration_id": "",
            "reporting_app": "",
            "source": "classic_protection",
            "ruleset_id": "",
            "readable_status": "not_protected",
            "http_status": "404",
            "notes": "classic branch protection 404 not protected",
        })
    else:
        statuses["classic"] = classic_status
        rows.append({
            "repo": repo,
            "branch": branch,
            "context_name": "-",
            "integration_id": "",
            "reporting_app": "",
            "source": "classic_protection",
            "ruleset_id": "",
            "readable_status": "unreadable_%s" % (classic_status if classic_status is not None else "rate_limit"),
            "http_status": "" if classic_status is None else str(classic_status),
            "notes": "classic protection unreadable",
        })
    rate_limited = bool(rules_info.get("rate_limited")) or bool(classic_info.get("rate_limited"))
    readable_flags = [rules_ok, classic_ok or classic_status == 404]
    if all(readable_flags):
        readable = "yes"
    elif any(readable_flags):
        readable = "partial"
    else:
        readable = "no"
    return rows, readable, statuses, rules_status, classic_status, rate_limited


def iso_parse(s):
    if not s:
        return None
    s = str(s).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.datetime.fromisoformat(s)
    except Exception:
        return None


def seconds_between(a, b):
    if a is None or b is None:
        return None
    return (b - a).total_seconds()


def fmt_num(value, places=3):
    if value is None:
        return ""
    try:
        q = round(float(value), places)
    except Exception:
        return ""
    s = ("%." + str(places) + "f") % q
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def instance_macosish(row):
    if row.get("runner_class") in MACOS_RUNNER_CLASSES:
        return True
    if str(row.get("runner_label", "")).startswith("reusable:"):
        return False
    for alt in str(row.get("runner_label", "")).split(" | "):
        for part in alt.split(" + "):
            p = part.strip()
            if not p or p.startswith("<unresolved:") or p.startswith("<none>"):
                continue
            if is_macos_label([p]):
                return True
    return False


def instance_other_macos(row):
    if row.get("runner_class") in MACOS_RUNNER_CLASSES:
        return False
    if instance_macosish(row):
        return True
    return False


DARWIN_RE = re.compile(r"(?i)(\bdarwin\b|\bmacos\b|\bosx\b|\bapple\b|\bmacho\b|\bmach-o\b|\bxcode\b|\.dmg\b|\.app\b|info\.plist|\bcodesign\b|\blipo\b|\bnotari[sz]e?\b)")


def instance_builds_darwin(row, has_macos_sibling=False):
    strict_text = " ".join([
        str(row.get("job_name", "")),
        str(row.get("matrix_tuple", "")),
        str(row.get("artifacts", "")),
        str(row.get("uses_actions", "")),
    ])
    if DARWIN_RE.search(strict_text):
        return True
    if has_macos_sibling:
        return False
    full_text = strict_text + " " + str(row.get("build_or_test_commands", ""))
    return bool(DARWIN_RE.search(full_text))


def runner_is_linuxish(row):
    if row.get("runner_class") in LINUX_RUNNER_CLASSES:
        return True
    if row.get("runner_class") in MACOS_RUNNER_CLASSES:
        return False
    if instance_macosish(row):
        return False
    label = str(row.get("runner_label", "")).lower()
    if "macos" in label or "xcode" in label or "darwin" in label or "apple" in label:
        return False
    if any(tok in label for tok in ("ubuntu", "linux", "debian", "nixos", "smol")):
        return True
    if "blacksmith-" in label or "namespace-profile-" in label:
        if "macos" in label or "darwin" in label or "apple" in label:
            return False
        return True
    return False


def workflow_is_release_like(rows):
    if not rows:
        return False
    workflow_name = rows[0].get("workflow_name", "")
    workflow_path = rows[0].get("workflow_path", "")
    text = (str(workflow_name) + " " + str(workflow_path)).lower()
    if re.search(r"(^|[/_.-])(release|publish|deploy)([/_.-]|$)", text):
        return True
    job_names = {}
    for row in rows:
        jid = row.get("job_id", "")
        if jid not in job_names:
            job_names[jid] = (str(row.get("job_name", "")) + " " + str(jid)).lower()
    for name in job_names.values():
        if re.search(r"(^|[-_ /])(release|publish|deploy|promote)([-_ /]|$)", name):
            return True
    for row in rows:
        cmd = (str(row.get("build_or_test_commands", "")) + " " + str(row.get("uses_actions", ""))).lower()
        if "gh release" in cmd or "action-gh-release" in cmd or "create-release" in cmd or "upload-release" in cmd:
            return True
    return False


def workflow_release_job_ids(rows):
    out = set()
    for row in rows:
        jid = str(row.get("job_id", ""))
        jname = str(row.get("job_name", ""))
        cmd = (str(row.get("build_or_test_commands", "")) + " " + str(row.get("uses_actions", ""))).lower()
        if re.search(r"(^|[-_ /])(release|publish|deploy|promote)([-_ /]|$)", (jid + " " + jname).lower()):
            out.add(jid)
        elif "gh release" in cmd or "action-gh-release" in cmd or "create-release" in cmd or "upload-release" in cmd:
            out.add(jid)
    return out


def select_relevant_jobs(all_rows):
    by_workflow = {}
    for row in all_rows:
        key = (row["repo"], row["workflow_path"])
        by_workflow.setdefault(key, []).append(row)
    selected = []
    for key, rows in by_workflow.items():
        has_macos = any(instance_macosish(r) for r in rows)
        if not has_macos:
            continue
        release_like = workflow_is_release_like(rows)
        macos_job_ids = set(str(r.get("job_id", "")) for r in rows if instance_macosish(r))
        release_job_ids = workflow_release_job_ids(rows) if release_like else set()
        needs_map = {}
        for r in rows:
            jid = str(r.get("job_id", ""))
            if jid in needs_map:
                continue
            needs_raw = str(r.get("needs", "") or "")
            deps = []
            for tok in needs_raw.split(","):
                tok = tok.strip()
                if tok and "${{" not in tok:
                    deps.append(tok)
            needs_map[jid] = deps
        forward = set()
        todo = list(macos_job_ids | release_job_ids)
        while todo:
            j = todo.pop()
            for d in needs_map.get(j, []):
                if d not in forward:
                    forward.add(d)
                    todo.append(d)
        reverse = set()
        changed = True
        start_rev = set(macos_job_ids | release_job_ids)
        rev = set(start_rev)
        while changed:
            changed = False
            for jid, deps in needs_map.items():
                if jid not in rev and any(d in rev for d in deps):
                    rev.add(jid)
                    changed = True
        release_support_ids = forward | (rev - start_rev) if release_like else set()
        for r in rows:
            label = str(r.get("runner_label", ""))
            if label.startswith("reusable:"):
                continue
            jid = str(r.get("job_id", ""))
            has_sibling = jid in macos_job_ids
            builds_darwin = instance_builds_darwin(r, has_macos_sibling=has_sibling)
            if instance_macosish(r):
                selected.append(r)
            elif release_like and runner_is_linuxish(r) and (jid in release_support_ids or builds_darwin):
                selected.append(r)
            elif runner_is_linuxish(r) and builds_darwin:
                selected.append(r)
            elif builds_darwin and not instance_macosish(r) and not runner_is_linuxish(r):
                selected.append(r)
    return selected


def heuristic_classification(row):
    if row.get("runner_class") in LINUX_RUNNER_CLASSES or runner_is_linuxish(row):
        return "build_only", "build_only", "none"
    text = " ".join([
        str(row.get("job_name", "")),
        str(row.get("build_or_test_commands", "")),
        str(row.get("test_ids_or_selectors", "")),
        str(row.get("artifacts", "")),
    ]).lower()
    if re.search(r"(appkit|metal|gpu|keychain|security|notari[sz]|launchd|launchctl|xpc|virtualiz|\bvm\b|apfs|diskutil|hdiutil|\.dmg\b|xcodebuild|codesign|\.app\b)", text):
        return "filesystem_hardware_security", "filesystem_hardware_security", "requires native Apple GUI/hardware/security/filesystem behavior or Apple-only packaging tooling"
    if re.search(r"(test|smoke|verify|check|bench|playwright|pytest|xsht|swift test|cargo test|make test|test-runner)", text):
        return "headless_runtime", "headless_runtime", ""
    if re.search(r"(build|package|dist|archive|compile|lint|check|swift build|zig build|cargo build)", text):
        return "build_only", "build_only", ""
    return "unsupported_unknown", "unsupported_unknown", "classification requires review"


def load_classifications(path):
    out = {}
    p = Path(path)
    if not p.exists():
        return out
    lines = p.read_text(encoding="utf-8").splitlines()
    if not lines:
        return out
    header = lines[0].split("\t")
    for line in lines[1:]:
        if not line.strip():
            continue
        vals = line.split("\t")
        if len(vals) < len(header):
            vals += [""] * (len(header) - len(vals))
        rec = dict(zip(header, vals))
        key = (rec.get("repo", ""), rec.get("workflow_path", ""), rec.get("job_id", ""), rec.get("matrix_tuple", ""))
        out[key] = rec
    return out


def apply_classification(row, reviews):
    key = (row["repo"], row["workflow_path"], row["job_id"], row["matrix_tuple"])
    rec = reviews.get(key)
    if rec:
        dep = rec.get("platform_dependency") or rec.get("classification") or "unsupported_unknown"
        cls = rec.get("classification") or dep
        reason = rec.get("native_only_residual_reason", "")
        note = rec.get("review_notes", "")
        source = "review"
    else:
        dep, cls, reason = heuristic_classification(row)
        note = ""
        source = "heuristic"
    if dep not in PLATFORM_DEPENDENCY_VALUES:
        dep = "unsupported_unknown"
    if cls not in PLATFORM_DEPENDENCY_VALUES:
        cls = "unsupported_unknown"
    return dep, cls, reason, note, source


def classify_required_context(row, repo_required_rows, repo_readable):
    candidates = set()
    wf = str(row.get("workflow_name", "")).strip()
    jn = str(row.get("job_name", "")).strip()
    jid = str(row.get("job_id", "")).strip()

    def add_candidate(x):
        x = re.sub(r"\s+", " ", str(x)).strip()
        if x:
            candidates.add(x)

    for v in (jn, jid):
        if "|" in v:
            for part in v.split("|"):
                add_candidate(part)
        else:
            add_candidate(v)
    add_candidate("%s / %s" % (wf, jn))
    add_candidate("%s / %s" % (wf, jid))
    matrix_tuple = str(row.get("matrix_tuple") or "")
    if matrix_tuple not in ("", "-"):
        add_candidate("%s (%s)" % (jid, matrix_tuple))
        add_candidate("%s (%s)" % (jn, matrix_tuple))
        pairs = []
        for part in matrix_tuple.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                pairs.append((k, v))
        if pairs:
            values_sorted = ", ".join(v for k, v in sorted(pairs))
            values_original = ", ".join(v for k, v in pairs)
            for vals in (values_sorted, values_original):
                add_candidate("%s (%s)" % (jd if False else jid, vals))
                add_candidate("%s (%s)" % (jn, vals))
    matched = []
    matched_apps = []
    for req in repo_required_rows:
        if req.get("context_name") in ("-", ""):
            continue
        ctx = re.sub(r"\s+", " ", str(req.get("context_name", ""))).strip()
        if ctx in candidates:
            if ctx not in matched:
                matched.append(ctx)
            app = req.get("reporting_app") or ""
            if app and app not in matched_apps:
                matched_apps.append(app)
    if matched:
        return "yes", "; ".join(matched), "; ".join(matched_apps) if matched_apps else "15368 (GitHub Actions)"
    if repo_readable == "yes":
        return "no", "", "15368 (GitHub Actions)"
    return "unknown", "", "15368 (GitHub Actions)"


def critical_path_role(row, ci_entry):
    if not ci_entry:
        return "unknown"
    cj = ci_entry.get("critical_job")
    if not isinstance(cj, dict):
        return "unknown"
    name = re.sub(r"\s+", " ", str(cj.get("name") or "")).strip()
    if not name:
        return "unknown"
    wf = str(row.get("workflow_name", "")).strip()
    jn = str(row.get("job_name", "")).strip()
    jid = str(row.get("job_id", "")).strip()
    cands = set()
    for v in (jn, jid):
        cands.add(re.sub(r"\s+", " ", v).strip())
        if "|" in v:
            for part in v.split("|"):
                cands.add(re.sub(r"\s+", " ", part).strip())
    cands.add(re.sub(r"\s+", " ", "%s / %s" % (wf, jn)).strip())
    cands.add(re.sub(r"\s+", " ", "%s / %s" % (wf, jid)).strip())
    if name in cands:
        return "critical"
    return "non_critical"


def scan_repository(client, repo, catalog_entry, ci_entry, github_login):
    result = {
        "repo": repo,
        "default_branch": "",
        "head_sha": "",
        "archived": "",
        "private": "",
        "workflow_files_count": "",
        "workflows": [],
        "workflow_parse_errors": [],
        "workflow_unreadable": [],
        "notes": [],
        "required_rows": [],
        "required_checks_readable": "no",
        "rules_status": None,
        "classic_status": None,
        "rulesets_statuses": {},
        "all_jobs": [],
        "scan_status": "complete",
        "repo_ok": False,
        "head_ok": False,
        "workflows_list_ok": False,
        "runs_rows": [],
        "runs_status": "not_applicable_no_macos_jobs",
        "runs_total_count": None,
        "rate_limited": False,
    }
    meta_data, meta_info = client.get_json("repos/%s" % repo)
    status = meta_info.get("status")
    if meta_info.get("rate_limited"):
        result["scan_status"] = "partial_rate_limit"
        result["rate_limited"] = True
        result["notes"].append("rate_limit_stop")
        return result
    if status != 200 or not isinstance(meta_data, dict):
        result["scan_status"] = "repo_unreadable_%s" % (status if status is not None else "error")
        result["notes"].append("repo_metadata_http_%s" % status)
        result["required_rows"].append({
            "repo": repo,
            "branch": "",
            "context_name": "-",
            "integration_id": "",
            "reporting_app": "",
            "source": "none",
            "ruleset_id": "",
            "readable_status": "unreadable_repo_%s" % status,
            "http_status": str(status),
            "notes": "repository metadata unreadable",
        })
        return result
    result["repo_ok"] = True
    result["default_branch"] = str(meta_data.get("default_branch") or "")
    result["archived"] = "true" if meta_data.get("archived") else "false"
    result["private"] = "true" if meta_data.get("private") else "false"
    if meta_data.get("archived"):
        result["notes"].append("archived")
    branch = result["default_branch"] or "HEAD"
    ref_endpoint = "repos/%s/git/ref/heads/%s" % (repo, github_url_quote(branch, safe="/"))
    ref_data, ref_info = client.get_json(ref_endpoint)
    ref_status = ref_info.get("status")
    if ref_info.get("rate_limited"):
        result["scan_status"] = "partial_rate_limit"
        result["rate_limited"] = True
        result["notes"].append("rate_limit_stop")
        return result
    if ref_status == 200 and isinstance(ref_data, dict):
        obj = ref_data.get("object") or {}
        result["head_sha"] = str(obj.get("sha") or "")
        result["head_ok"] = bool(result["head_sha"])
    else:
        result["notes"].append("default_branch_head_unreadable_%s" % ref_status)
    head_sha = result["head_sha"]
    if not head_sha:
        result["scan_status"] = "repo_head_unreadable_%s" % ref_status
        result["notes"].append("cannot_scan_without_head_sha")
        return result
    wf_list_endpoint = "repos/%s/contents/.github/workflows?ref=%s" % (repo, head_sha)
    wf_list, wf_list_info = client.get_json(wf_list_endpoint)
    wf_status = wf_list_info.get("status")
    if wf_list_info.get("rate_limited"):
        result["scan_status"] = "partial_rate_limit"
        result["rate_limited"] = True
        result["notes"].append("rate_limit_stop")
        return result
    files = []
    if wf_status == 200 and isinstance(wf_list, list):
        result["workflows_list_ok"] = True
        for ent in wf_list:
            if not isinstance(ent, dict):
                continue
            name = str(ent.get("name") or "")
            typ = ent.get("type") or "file"
            if typ == "file" and (name.endswith(".yml") or name.endswith(".yaml")):
                files.append((name, str(ent.get("path") or (".github/workflows/" + name))))
        files.sort(key=lambda x: x[0])
        result["workflow_files_count"] = str(len(files))
    elif wf_status == 404:
        result["workflows_list_ok"] = True
        result["workflow_files_count"] = "0"
        result["notes"].append("no_workflows_dir_404")
    else:
        result["notes"].append("workflows_dir_unreadable_%s" % wf_status)
        result["scan_status"] = "partial_errors"
    for name, path in files:
        endpoint = "repos/%s/contents/%s?ref=%s" % (repo, github_url_quote(path, safe="/"), head_sha)
        raw_info = client.get_raw(endpoint)
        rstatus = raw_info.get("status")
        if raw_info.get("rate_limited"):
            result["scan_status"] = "partial_rate_limit"
            result["rate_limited"] = True
            result["notes"].append("rate_limit_stop")
            break
        if rstatus != 200:
            result["workflow_unreadable"].append("%s:%s" % (path, rstatus))
            result["notes"].append("workflow_unreadable_%s_%s" % (path, rstatus))
            result["scan_status"] = "partial_errors"
            continue
        raw_bytes = raw_info.get("body", b"")
        raw_sha = hashlib.sha256(raw_bytes).hexdigest()
        text = raw_bytes.decode("utf-8", errors="replace")
        parsed = None
        parse_error = None
        try:
            parsed = parse_yaml(text)
        except Exception as exc:
            parse_error = str(exc)
            result["workflow_parse_errors"].append("%s:%s" % (path, parse_error))
            result["notes"].append("workflow_parse_error_%s" % path)
            result["scan_status"] = "partial_errors"
        wf_entry = {
            "path": path,
            "name": name,
            "raw_sha256": raw_sha,
            "bytes": len(raw_bytes),
            "parse_error": parse_error,
            "workflow": parsed,
        }
        result["workflows"].append(wf_entry)
        if parsed is not None:
            ctx = {"github": {"repository": repo, "repository_owner": repo.split("/")[0], "event": {"repository": {"default_branch": branch}}}}
            rows = instantiate_jobs(path, text, parsed, ctx, head_sha)
            for r in rows:
                r["repo"] = repo
                r["head_sha"] = head_sha
                r["workflow_raw_sha256"] = raw_sha
                r["source_workflow_sha256"] = raw_sha
            result["all_jobs"].extend(rows)
    if result["scan_status"] == "partial_rate_limit":
        return result
    req_rows, readable, statuses, rstatus, cstatus, req_rate_limited = fetch_required_checks(client, repo, branch)
    result["required_rows"] = req_rows
    result["required_checks_readable"] = readable
    result["rules_status"] = rstatus
    result["classic_status"] = cstatus
    if rstatus not in (200,):
        result["notes"].append("rules_branches_%s" % rstatus)
    if cstatus not in (200, 404):
        result["notes"].append("classic_protection_%s" % cstatus)
    if req_rate_limited:
        result["scan_status"] = "partial_rate_limit"
        result["rate_limited"] = True
        result["notes"].append("rate_limit_stop")
    return result


def fetch_runs_for_repo(client, repo, result):
    endpoint = "repos/%s/actions/runs?status=completed&per_page=20" % repo
    data, info = client.get_json(endpoint)
    status = info.get("status")
    if info.get("rate_limited"):
        result["runs_status"] = "partial_rate_limit"
        result["rate_limited"] = True
        result["notes"].append("runs_rate_limit_stop")
        return
    if status != 200 or not isinstance(data, dict):
        result["runs_status"] = "unreadable_%s" % (status if status is not None else "error")
        result["notes"].append("runs_unreadable_%s" % status)
        return
    runs = data.get("workflow_runs")
    if not isinstance(runs, list):
        runs = []
    result["runs_total_count"] = data.get("total_count")
    partial = False
    for run in runs:
        if not isinstance(run, dict):
            continue
        run_id = run.get("id")
        if run_id is None:
            continue
        run_attempt = run.get("run_attempt")
        page = 1
        jobs_collected = []
        while True:
            jobs_endpoint = "repos/%s/actions/runs/%s/jobs?per_page=100&page=%d" % (repo, run_id, page)
            jdata, jinfo = client.get_json(jobs_endpoint)
            jstatus = jinfo.get("status")
            if jinfo.get("rate_limited"):
                partial = True
                result["rate_limited"] = True
                result["notes"].append("jobs_rate_limit_stop")
                break
            if jstatus != 200 or not isinstance(jdata, dict):
                partial = True
                result["notes"].append("run_%s_jobs_unreadable_%s" % (run_id, jstatus))
                break
            jlist = jdata.get("jobs") if isinstance(jdata.get("jobs"), list) else []
            jobs_collected.extend(jlist)
            total = jdata.get("total_count")
            if isinstance(total, int) and len(jobs_collected) < total and jlist:
                page += 1
                if page > 20:
                    partial = True
                    result["notes"].append("run_%s_jobs_pagination_limit" % run_id)
                    break
                continue
            break
        if result.get("rate_limited"):
            break
        for job in jobs_collected:
            if not isinstance(job, dict):
                continue
            labels = job.get("labels") if isinstance(job.get("labels"), list) else []
            labels = [str(x) for x in labels]
            runner_class = classify_labels(labels) if labels else "other"
            macos_job = classify_labels(labels) in MACOS_RUNNER_CLASSES or is_macos_label(labels)
            started_raw = job.get("started_at")
            completed_raw = job.get("completed_at")
            started_dt = iso_parse(started_raw)
            completed_dt = iso_parse(completed_raw)
            run_created_dt = iso_parse(run.get("created_at"))
            queue_seconds = seconds_between(run_created_dt, started_dt)
            execution_seconds = seconds_between(started_dt, completed_dt)
            runner_minutes = None if execution_seconds is None else execution_seconds / 60.0
            row = {
                "repo": repo,
                "run_id": str(run_id),
                "run_attempt": "" if run_attempt is None else str(run_attempt),
                "event": str(run.get("event") or job.get("event") or ""),
                "workflow_name": str(job.get("workflow_name") or run.get("name") or ""),
                "workflow_path": str(run.get("path") or ""),
                "workflow_id": "" if run.get("workflow_id") is None else str(run.get("workflow_id")),
                "head_sha": str(run.get("head_sha") or job.get("head_sha") or ""),
                "run_created_at": str(run.get("created_at") or ""),
                "run_started_at": str(run.get("run_started_at") or ""),
                "job_id": "" if job.get("id") is None else str(job.get("id")),
                "job_name": str(job.get("name") or ""),
                "runner_name": str(job.get("runner_name") or ""),
                "runner_group_name": str(job.get("runner_group_name") or ""),
                "labels": ",".join(labels),
                "runner_class": runner_class,
                "is_macos_job": "yes" if macos_job else "no",
                "started_at": str(started_raw or ""),
                "completed_at": str(completed_raw or ""),
                "conclusion": str(job.get("conclusion") or job.get("status") or ""),
                "queue_seconds": fmt_num(queue_seconds),
                "execution_seconds": fmt_num(execution_seconds),
                "runner_minutes": fmt_num(runner_minutes, 4),
                "source": "github-actions-api",
            }
            result["runs_rows"].append(row)
    result["runs_status"] = "partial_rate_limit" if result.get("rate_limited") else ("partial_errors" if partial else "complete")


def build_raw_manifest(client, out_dir):
    rows = []
    with client.used_lock:
        used = sorted(client.used_raw)
    for rel in used:
        raw_path = client.cache_dir / rel
        if not raw_path.exists():
            continue
        body = raw_path.read_bytes()
        meta_path = client.meta_dir / (raw_path.stem + ".json")
        meta = {}
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        endpoint = meta.get("endpoint", "")
        accept = meta.get("accept", "")
        status = meta.get("status", "")
        if accept == "application/vnd.github.raw":
            refetch = "gh api -i -H 'Accept: application/vnd.github.raw' '%s'" % endpoint.replace("'", "'\\''")
        else:
            refetch = "gh api -i -H 'Accept: application/vnd.github+json' '%s'" % endpoint.replace("'", "'\\''")
        rows.append({
            "path": rel,
            "bytes": str(len(body)),
            "sha256": hashlib.sha256(body).hexdigest(),
            "http_status": str(status),
            "accept": accept,
            "endpoint": endpoint,
            "refetch_command": refetch,
        })
    return rows


def write_tsv(path, header, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(header)]
    for row in rows:
        if isinstance(row, dict):
            vals = [row.get(h, "") for h in header]
        else:
            vals = list(row)
        if len(vals) != len(header):
            raise ValueError("row column count mismatch for %s: %d != %d" % (path.name, len(vals), len(header)))
        cleaned = []
        for idx, v in enumerate(vals):
            s = "" if v is None else str(v)
            s = s.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n").replace("\t", "\\t")
            s = s.rstrip(" ")
            cleaned.append(s)
        if cleaned[-1] == "":
            cleaned[-1] = "-"
        line = "\t".join(cleaned)
        lines.append(line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_tsv(path):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines:
        return [], []
    header = lines[0].split("\t")
    rows = []
    for line in lines[1:]:
        vals = line.split("\t")
        if len(vals) < len(header):
            vals += [""] * (len(header) - len(vals))
        rows.append(dict(zip(header, vals)))
    return header, rows


JOB_HEADER = [
    "repo", "head_sha", "workflow_path", "workflow_name", "events", "job_id",
    "job_name", "matrix_tuple", "runner_label", "runner_class", "if_condition",
    "needs", "timeout_minutes", "uses_actions", "build_or_test_commands",
    "artifacts", "test_ids_or_selectors", "platform_dependency", "classification",
    "native_only_residual_reason", "owner_approval", "required_context",
    "required_context_names", "reporting_app", "critical_path_role", "notes",
    "source_workflow_sha256",
]

REPO_HEADER = [
    "repo", "default_branch", "head_sha", "archived", "private",
    "workflow_files_count", "macos_candidate_jobs", "github_hosted_macos_jobs",
    "self_hosted_macos_jobs", "other_macos_jobs", "darwin_cross_jobs",
    "other_jobs", "jobs_rows_total", "required_checks_readable",
    "runs_receipt_status", "runs_total_count", "source_registry",
    "catalog_tier", "catalog_standing", "ci_index_present", "critical_job_name",
    "critical_job_labels", "scan_status", "notes",
]

REQUIRED_HEADER = [
    "repo", "branch", "context_name", "integration_id", "reporting_app",
    "source", "ruleset_id", "readable_status", "http_status", "notes",
]

MINUTES_HEADER = [
    "repo", "window_since", "window_until", "window_days", "runner_minutes",
    "queue_p90_seconds", "critical_job_name", "critical_job_labels",
    "critical_job_p90_seconds", "critical_job_macosish",
    "critical_job_runner_class", "fleet_sufficient", "source",
]

RUNS_HEADER = [
    "repo", "run_id", "run_attempt", "event", "workflow_name", "workflow_path",
    "workflow_id", "head_sha", "run_created_at", "run_started_at", "job_id",
    "job_name", "runner_name", "runner_group_name", "labels", "runner_class",
    "is_macos_job", "started_at", "completed_at", "conclusion",
    "queue_seconds", "execution_seconds", "runner_minutes", "source",
]

RAW_HEADER = [
    "path", "bytes", "sha256", "http_status", "accept", "endpoint",
    "refetch_command",
]

PINS_HEADER = ["source", "path", "commit", "sha256", "detail"]

OUTPUT_MANIFEST_HEADER = ["path", "bytes", "sha256", "rows", "kind"]


def default_cache_dir():
    repo_root = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--git-common-dir"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
        )
        if out.returncode == 0:
            common = Path(out.stdout.decode().strip())
            if not common.is_absolute():
                common = (repo_root / common).resolve()
            main_root = common.parent if common.name == ".git" else repo_root
            return main_root / ".work/tmp/f0-01-cache"
    except Exception:
        pass
    return repo_root / ".work/tmp/f0-01-cache"


def probe_rate_remaining():
    try:
        out = subprocess.run(
            ["gh", "api", "rate_limit", "--jq", ".resources.core.remaining"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
        if out.returncode == 0:
            return int(out.stdout.decode().strip())
    except Exception:
        return None
    return None


def join_notes(notes):
    seen = []
    for n in notes:
        n = str(n).strip()
        if not n:
            continue
        if n not in seen:
            seen.append(n)
    return "; ".join(seen) if seen else "ok"


def build_job_output_rows(selected, results_by_repo, ci_repos_data, reviews):
    rows = []
    for r in sorted(selected, key=lambda x: (x["repo"], x["workflow_path"], x["job_id"], x["matrix_tuple"], x["job_name"])):
        result = results_by_repo[r["repo"]]
        dep, cls, reason, review_note, source = apply_classification(r, reviews)
        req_ctx, req_names, reporting_app = classify_required_context(r, result.get("required_rows", []), result.get("required_checks_readable", "no"))
        if result.get("scan_status") == "partial_rate_limit" and result.get("required_checks_readable") in ("no", "unknown"):
            if req_ctx != "yes":
                req_ctx = "unknown"
        ci_entry = ci_repos_data.get(r["repo"])
        crit = critical_path_role(r, ci_entry)
        note_parts = []
        if r.get("runner_class") == "github_hosted_macos":
            note_parts.append("github_hosted_macos")
        elif r.get("runner_class") == "self_hosted_macos":
            note_parts.append("self_hosted_apple_label")
        elif instance_other_macos(r):
            note_parts.append("third_party_or_other_macos_runner")
        elif runner_is_linuxish(r):
            if r.get("runner_class") in LINUX_RUNNER_CLASSES:
                note_parts.append("linux_release_or_cross_support")
            else:
                note_parts.append("third_party_linux_release_or_cross_support")
        elif r.get("runner_label", "").startswith("reusable:"):
            note_parts.append("reusable_workflow_caller_job")
        if r.get("unresolved_labels"):
            note_parts.append("unresolved_runner_label_expression")
        if source == "heuristic":
            note_parts.append("classification_heuristic")
        else:
            note_parts.append("classification=review")
        if review_note:
            note_parts.append(review_note)
        rows.append({
            "repo": r["repo"],
            "head_sha": r.get("head_sha", ""),
            "workflow_path": r["workflow_path"],
            "workflow_name": r["workflow_name"],
            "events": r["events"],
            "job_id": r["job_id"],
            "job_name": r["job_name"],
            "matrix_tuple": r["matrix_tuple"],
            "runner_label": r["runner_label"],
            "runner_class": r["runner_class"],
            "if_condition": r.get("if_condition", ""),
            "needs": r.get("needs", ""),
            "timeout_minutes": r.get("timeout_minutes", ""),
            "uses_actions": r.get("uses_actions", ""),
            "build_or_test_commands": r.get("build_or_test_commands", ""),
            "artifacts": r.get("artifacts", ""),
            "test_ids_or_selectors": r.get("test_ids_or_selectors", ""),
            "platform_dependency": dep,
            "classification": cls,
            "native_only_residual_reason": reason,
            "owner_approval": "pending",
            "required_context": req_ctx,
            "required_context_names": req_names,
            "reporting_app": reporting_app,
            "critical_path_role": crit,
            "notes": join_notes(note_parts),
            "source_workflow_sha256": r.get("workflow_raw_sha256") or r.get("source_workflow_sha256", ""),
        })
    return rows


def build_required_output_rows(results_by_repo, repo_order):
    rows = []
    for repo in repo_order:
        res = results_by_repo[repo]
        rrows = res.get("required_rows") or []
        if not rrows:
            branch = res.get("default_branch", "")
            if res.get("rate_limited") or res.get("scan_status") == "partial_rate_limit":
                status = "unreadable_rate_limit"
                note = "required_checks_not_scanned_rate_limit"
            elif res.get("scan_status") == "repo_unreadable":
                status = "unreadable_repo"
                note = "repository metadata unreadable"
            else:
                status = "not_scanned"
                note = "required checks not scanned"
            rows.append({
                "repo": repo,
                "branch": branch,
                "context_name": "-",
                "integration_id": "",
                "reporting_app": "",
                "source": "none",
                "ruleset_id": "",
                "readable_status": status,
                "http_status": "",
                "notes": note,
            })
        else:
            for rr in rrows:
                rows.append(dict(rr))
    rows.sort(key=lambda x: (x.get("repo", ""), x.get("branch", ""), x.get("source", ""), x.get("context_name", ""), x.get("readable_status", "")))
    return rows


def build_minutes_rows(ci_index_data):
    repos = ci_index_data.get("repositories") or {}
    window = ci_index_data.get("window") or {}
    since = window.get("since", "")
    until = window.get("until", "")
    rows = []
    for repo in sorted(repos.keys()):
        entry = repos.get(repo) or {}
        cj = entry.get("critical_job")
        if not isinstance(cj, dict):
            cj = {}
        labels = cj.get("labels") if isinstance(cj.get("labels"), list) else []
        label_list = [str(x) for x in labels]
        macosish = "yes" if any(is_macos_label([x]) for x in label_list) else "no"
        cls = classify_labels(label_list) if label_list else "none"
        rows.append({
            "repo": repo,
            "window_since": since,
            "window_until": until,
            "window_days": "" if entry.get("window_days") is None else str(entry.get("window_days")),
            "runner_minutes": "" if entry.get("runner_minutes") is None else str(entry.get("runner_minutes")),
            "queue_p90_seconds": "" if entry.get("queue_p90_seconds") is None else str(entry.get("queue_p90_seconds")),
            "critical_job_name": "" if cj.get("name") is None else str(cj.get("name")),
            "critical_job_labels": " + ".join(label_list),
            "critical_job_p90_seconds": "" if cj.get("p90_seconds") is None else str(cj.get("p90_seconds")),
            "critical_job_macosish": macosish,
            "critical_job_runner_class": cls,
            "fleet_sufficient": "" if entry.get("sufficient") is None else ("yes" if entry.get("sufficient") else "no"),
            "source": "stuff-fleet-ci-index-v3",
        })
    return rows


def build_repository_rows(repo_order, results_by_repo, catalog_repos, ci_repos_data, ci_repos, final_jobs_rows, repos_with_jobs):
    jobs_by_repo = {}
    for j in final_jobs_rows:
        jobs_by_repo.setdefault(j["repo"], []).append(j)
    rows = []
    for repo in repo_order:
        res = results_by_repo[repo]
        jrows = jobs_by_repo.get(repo, [])
        gh_macos = sum(1 for j in jrows if j["runner_class"] == "github_hosted_macos")
        sh_macos = sum(1 for j in jrows if j["runner_class"] == "self_hosted_macos")
        other_macos = 0
        darwin_cross = 0
        other_jobs = 0
        for j in jrows:
            if j["runner_class"] in MACOS_RUNNER_CLASSES:
                continue
            if instance_other_macos(j):
                other_macos += 1
            elif runner_is_linuxish(j):
                darwin_cross += 1
            else:
                other_jobs += 1
        macos_candidate = gh_macos + sh_macos + other_macos
        total = len(jrows)
        if total != macos_candidate + darwin_cross + other_jobs:
            other_jobs = total - macos_candidate - darwin_cross
        cat_entry = catalog_repos.get(repo)
        ci_entry = ci_repos_data.get(repo)
        cj = (ci_entry or {}).get("critical_job") if isinstance(ci_entry, dict) else None
        if not isinstance(cj, dict):
            cj = {}
        cj_labels = cj.get("labels") if isinstance(cj.get("labels"), list) else []
        reg = []
        if cat_entry is not None:
            reg.append("catalog")
        if repo in ci_repos:
            reg.append("ci-index")
        req_readable = res.get("required_checks_readable", "no")
        if res.get("scan_status") == "partial_rate_limit" and not res.get("required_rows"):
            req_readable = "unknown"
        if res.get("scan_status") == "repo_unreadable":
            req_readable = "no"
        runs_status = res.get("runs_status", "not_applicable_no_macos_jobs")
        if repo not in repos_with_jobs:
            runs_status = "not_applicable_no_macos_jobs"
        notes = list(res.get("notes", []))
        if repo in repos_with_jobs:
            notes.append("runs_receipt_status=%s" % runs_status)
            if res.get("runs_total_count") is not None:
                notes.append("latest_completed_runs_total_count=%s" % res.get("runs_total_count"))
        if other_macos:
            notes.append("other_macos_runner_jobs=%d" % other_macos)
        if other_jobs:
            notes.append("other_jobs=%d" % other_jobs)
        rows.append({
            "repo": repo,
            "default_branch": res.get("default_branch", ""),
            "head_sha": res.get("head_sha", ""),
            "archived": res.get("archived", ""),
            "private": res.get("private", ""),
            "workflow_files_count": res.get("workflow_files_count", ""),
            "macos_candidate_jobs": str(macos_candidate),
            "github_hosted_macos_jobs": str(gh_macos),
            "self_hosted_macos_jobs": str(sh_macos),
            "other_macos_jobs": str(other_macos),
            "darwin_cross_jobs": str(darwin_cross),
            "other_jobs": str(other_jobs),
            "jobs_rows_total": str(total),
            "required_checks_readable": req_readable,
            "runs_receipt_status": runs_status,
            "runs_total_count": "" if res.get("runs_total_count") is None else str(res.get("runs_total_count")),
            "source_registry": "+".join(reg) if reg else "unknown",
            "catalog_tier": "" if cat_entry is None else cat_entry.get("tier", ""),
            "catalog_standing": "" if cat_entry is None else cat_entry.get("standing", ""),
            "ci_index_present": "yes" if repo in ci_repos else "no",
            "critical_job_name": "" if cj.get("name") is None else str(cj.get("name")),
            "critical_job_labels": " + ".join(str(x) for x in cj_labels),
            "scan_status": res.get("scan_status", "unknown"),
            "notes": join_notes(notes),
        })
    return rows


def build_runs_output_rows(results_by_repo):
    rows = []
    for repo in sorted(results_by_repo.keys()):
        for r in results_by_repo[repo].get("runs_rows", []):
            rows.append({h: r.get(h, "") for h in RUNS_HEADER})
    def sort_key(r):
        rid = r.get("run_id", "")
        jid = r.get("job_id", "")
        try:
            ri = int(rid)
        except Exception:
            ri = 0
        try:
            ji = int(jid)
        except Exception:
            ji = 0
        return (r.get("repo", ""), ri, ji, r.get("job_name", ""))
    rows.sort(key=sort_key)
    return rows


def build_pins_rows(args, catalog_repos, ci_index_data, out_dir, reviews):
    catalog_path = Path(args.catalog).expanduser().resolve()
    ci_path = Path(args.ci_index).expanduser().resolve()
    catalog_sha = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    ci_sha = hashlib.sha256(ci_path.read_bytes()).hexdigest()
    catalog_commit = detect_git_commit(catalog_path)
    ci_commit = detect_git_commit(ci_path)
    window = ci_index_data.get("window") or {}
    repos = ci_index_data.get("repositories") or {}
    fleet = ci_index_data.get("fleet") or {}
    rows = [
        {
            "source": "stuff-catalog",
            "path": path_relative_to_home(catalog_path),
            "commit": catalog_commit,
            "sha256": catalog_sha,
            "detail": "fleet/catalog.toml policy_repos=%d" % len(catalog_repos),
        },
        {
            "source": "stuff-ci-index",
            "path": path_relative_to_home(ci_path),
            "commit": ci_commit,
            "sha256": ci_sha,
            "detail": "fleet/ci/v1/index.json schema=%s window=%s..%s repositories_map=%d fleet_summary_repositories=%s" % (
                ci_index_data.get("schema", ""),
                window.get("since", ""),
                window.get("until", ""),
                len(repos),
                fleet.get("repositories", ""),
            ),
        },
        {
            "source": "github-account",
            "path": "-",
            "commit": "-",
            "sha256": "-",
            "detail": "account=joshuarli auth=gh-api",
        },
        {
            "source": "cache-root",
            "path": str(Path(args.cache_dir).expanduser().resolve()),
            "commit": "-",
            "sha256": "-",
            "detail": "raw-manifest.tsv paths are relative to this cache directory",
        },
    ]
    cls_path = Path(out_dir) / "classifications.tsv"
    if cls_path.exists():
        rows.append({
            "source": "classification-review",
            "path": "campaign/inventory/classifications.tsv",
            "commit": "-",
            "sha256": hashlib.sha256(cls_path.read_bytes()).hexdigest(),
            "detail": "manually reviewed platform_dependency/classification overrides in jobs.tsv (matched=%d)" % len(reviews),
        })
    return rows


def write_output_manifest(out_dir, names):
    rows = []
    for name in sorted(names):
        p = Path(out_dir) / name
        if not p.exists():
            continue
        data = p.read_bytes()
        text = data.decode("utf-8", errors="replace")
        lines = text.splitlines()
        rows_n = max(0, len(lines) - 1) if name.endswith(".tsv") else ""
        rows.append({
            "path": name,
            "bytes": str(len(data)),
            "sha256": hashlib.sha256(data).hexdigest(),
            "rows": str(rows_n),
            "kind": "review_input" if name == "classifications.tsv" else "generated",
        })
    write_tsv(Path(out_dir) / "output-manifest.tsv", OUTPUT_MANIFEST_HEADER, rows)
    return rows


def scan_main(args):
    catalog_path = Path(args.catalog).expanduser()
    ci_path = Path(args.ci_index).expanduser()
    out_dir = Path(args.out_dir).expanduser().resolve()
    cache_dir = Path(args.cache_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    catalog_repos = parse_catalog(catalog_path)
    ci_index_data = json.loads(ci_path.read_text(encoding="utf-8"))
    ci_repos_data = ci_index_data.get("repositories") or {}
    repo_order, ci_repos = list_policy_union(catalog_repos, ci_index_data)
    print("inventory: catalog_repos=%d ci_index_repos=%d union=%d" % (len(catalog_repos), len(ci_repos), len(repo_order)))
    rate = RateState()
    if args.cache_only:
        rate.stop = True
        print("inventory: cache_only=true no_uncached_api_calls=true")
    else:
        initial = probe_rate_remaining()
        if initial is not None:
            rate.update(initial)
            print("inventory: core_rate_remaining_at_start=%s" % initial)
    client = ApiClient(cache_dir, rate)
    account_login = ""
    user_data, user_info = client.get_json("user")
    if user_info.get("status") == 200 and isinstance(user_data, dict):
        account_login = str(user_data.get("login") or "")
    if account_login and account_login != "joshuarli":
        raise SystemExit("expected gh account joshuarli, got %s" % account_login)
    if rate.stop:
        print("inventory: rate_limit_remaining_below_threshold=%d; stopping API calls" % MIN_RATE_REMAINING)

    results_by_repo = {}

    def scan_one(repo):
        try:
            return repo, scan_repository(client, repo, catalog_repos.get(repo), ci_repos_data.get(repo), account_login)
        except Exception as exc:
            print("inventory: scan exception for %s: %s" % (repo, exc), file=sys.stderr)
            return repo, {
                "repo": repo,
                "default_branch": "",
                "head_sha": "",
                "archived": "",
                "private": "",
                "workflow_files_count": "",
                "workflows": [],
                "workflow_parse_errors": [],
                "workflow_unreadable": [],
                "notes": ["scan_exception:%s" % exc],
                "required_rows": [],
                "required_checks_readable": "no",
                "rules_status": None,
                "classic_status": None,
                "rulesets_statuses": {},
                "all_jobs": [],
                "scan_status": "scan_exception",
                "repo_ok": False,
                "head_ok": False,
                "workflows_list_ok": False,
                "runs_rows": [],
                "runs_status": "not_applicable_no_macos_jobs",
                "runs_total_count": None,
                "rate_limited": False,
            }

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futures = [ex.submit(scan_one, repo) for repo in repo_order]
        done = 0
        for fut in concurrent.futures.as_completed(futures):
            repo, res = fut.result()
            results_by_repo[repo] = res
            done += 1
            if done % 25 == 0:
                print("inventory: scanned_repos=%d/%d" % (done, len(repo_order)))
    print("inventory: repo_scan_complete rate_remaining=%s rate_stop=%s" % (rate.remaining, rate.stop))
    all_rows = []
    for repo in repo_order:
        all_rows.extend(results_by_repo[repo].get("all_jobs", []))
    selected = select_relevant_jobs(all_rows)
    repos_with_jobs = sorted(set(r["repo"] for r in selected))
    print("inventory: instantiated_jobs=%d selected_relevant_jobs=%d repos_with_jobs=%d" % (len(all_rows), len(selected), len(repos_with_jobs)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futures = []
        for repo in repos_with_jobs:
            res = results_by_repo[repo]
            futures.append(ex.submit(fetch_runs_for_repo, client, repo, res))
        for fut in concurrent.futures.as_completed(futures):
            fut.result()
    print("inventory: runs_fetch_complete rate_remaining=%s rate_stop=%s" % (rate.remaining, rate.stop))
    reviews = load_classifications(out_dir / "classifications.tsv")
    final_jobs_rows = build_job_output_rows(selected, results_by_repo, ci_repos_data, reviews)
    required_rows = build_required_output_rows(results_by_repo, repo_order)
    minutes_rows = build_minutes_rows(ci_index_data)
    runs_rows = build_runs_output_rows(results_by_repo)
    repo_rows = build_repository_rows(repo_order, results_by_repo, catalog_repos, ci_repos_data, ci_repos, final_jobs_rows, set(repos_with_jobs))
    raw_rows = build_raw_manifest(client, out_dir)
    pins_rows = build_pins_rows(args, catalog_repos, ci_index_data, out_dir, reviews)
    write_tsv(out_dir / "repositories.tsv", REPO_HEADER, repo_rows)
    write_tsv(out_dir / "jobs.tsv", JOB_HEADER, final_jobs_rows)
    write_tsv(out_dir / "required-checks.tsv", REQUIRED_HEADER, required_rows)
    write_tsv(out_dir / "macos-minutes.tsv", MINUTES_HEADER, minutes_rows)
    write_tsv(out_dir / "macos-runs.tsv", RUNS_HEADER, runs_rows)
    write_tsv(out_dir / "raw-manifest.tsv", RAW_HEADER, raw_rows)
    write_tsv(out_dir / "pins.tsv", PINS_HEADER, pins_rows)
    manifest_names = [
        "repositories.tsv", "jobs.tsv", "required-checks.tsv", "macos-minutes.tsv",
        "macos-runs.tsv", "raw-manifest.tsv", "pins.tsv",
    ]
    if (out_dir / "classifications.tsv").exists():
        manifest_names.append("classifications.tsv")
    write_output_manifest(out_dir, manifest_names)
    summary = {
        "repositories": len(repo_rows),
        "jobs_rows": len(final_jobs_rows),
        "github_hosted_macos_jobs": sum(1 for r in repo_rows if r["github_hosted_macos_jobs"] != "0"),
        "macos_candidate_jobs": sum(int(r["macos_candidate_jobs"]) for r in repo_rows),
        "github_hosted_macos_jobs_total": sum(int(r["github_hosted_macos_jobs"]) for r in repo_rows),
        "self_hosted_macos_jobs_total": sum(int(r["self_hosted_macos_jobs"]) for r in repo_rows),
        "other_macos_jobs_total": sum(int(r["other_macos_jobs"]) for r in repo_rows),
        "darwin_cross_jobs_total": sum(int(r["darwin_cross_jobs"]) for r in repo_rows),
        "required_check_rows": len(required_rows),
        "macos_minutes_rows": len(minutes_rows),
        "macos_runs_rows": len(runs_rows),
        "raw_manifest_entries": len(raw_rows),
        "rate_remaining_end": rate.remaining,
        "rate_stop": rate.stop,
    }
    print("inventory: " + json.dumps(summary, sort_keys=True))
    return 0


def verify_main(args):
    out_dir = Path(args.out_dir).expanduser().resolve()
    cache_dir = Path(args.cache_dir).expanduser().resolve()
    errors = []
    om_path = out_dir / "output-manifest.tsv"
    if not om_path.exists():
        print("verify: missing output-manifest.tsv", file=sys.stderr)
        return 1
    header, om_rows = read_tsv(om_path)
    for req in OUTPUT_MANIFEST_HEADER:
        if req not in header:
            errors.append("output-manifest missing column %s" % req)
    for row in om_rows:
        p = out_dir / row["path"]
        if not p.exists():
            errors.append("missing output %s" % row["path"])
            continue
        data = p.read_bytes()
        if str(len(data)) != row.get("bytes"):
            errors.append("bytes mismatch %s: %s != %s" % (row["path"], len(data), row.get("bytes")))
        sha = hashlib.sha256(data).hexdigest()
        if sha != row.get("sha256"):
            errors.append("sha256 mismatch %s" % row["path"])
        if row["path"].endswith(".tsv") and row.get("rows", "") != "":
            lines = data.decode("utf-8", errors="replace").splitlines()
            if str(max(0, len(lines) - 1)) != row.get("rows"):
                errors.append("row count mismatch %s: %d != %s" % (row["path"], max(0, len(lines) - 1), row.get("rows")))
    required_headers = {
        "repositories.tsv": REPO_HEADER,
        "jobs.tsv": JOB_HEADER,
        "required-checks.tsv": REQUIRED_HEADER,
        "macos-minutes.tsv": MINUTES_HEADER,
        "macos-runs.tsv": RUNS_HEADER,
        "raw-manifest.tsv": RAW_HEADER,
        "pins.tsv": PINS_HEADER,
    }
    loaded = {}
    for fname, req_cols in required_headers.items():
        p = out_dir / fname
        if not p.exists():
            errors.append("missing %s" % fname)
            continue
        h, rows = read_tsv(p)
        loaded[fname] = (h, rows)
        missing = [c for c in req_cols if c not in h]
        if missing:
            errors.append("%s missing columns: %s" % (fname, ",".join(missing)))
    if errors:
        for e in errors:
            print("verify: ERROR " + e, file=sys.stderr)
        return 1
    repo_h, repo_rows = loaded["repositories.tsv"]
    jobs_h, jobs_rows = loaded["jobs.tsv"]
    req_h, req_rows = loaded["required-checks.tsv"]
    min_h, min_rows = loaded["macos-minutes.tsv"]
    runs_h, runs_rows = loaded["macos-runs.tsv"]
    raw_h, raw_rows = loaded["raw-manifest.tsv"]
    pins_h, pins_rows = loaded["pins.tsv"]
    catalog_repos = parse_catalog(Path(args.catalog).expanduser())
    ci_data = json.loads(Path(args.ci_index).expanduser().read_text(encoding="utf-8"))
    union_repos, ci_repos = list_policy_union(catalog_repos, ci_data)
    repo_names = [r["repo"] for r in repo_rows]
    if len(repo_names) != len(set(repo_names)):
        errors.append("duplicate repo rows in repositories.tsv")
    if sorted(repo_names) != union_repos:
        missing = sorted(set(union_repos) - set(repo_names))
        extra = sorted(set(repo_names) - set(union_repos))
        errors.append("repositories.tsv repo set mismatch missing=%s extra=%s" % (missing[:5], extra[:5]))
    if len(min_rows) != len(ci_data.get("repositories") or {}):
        errors.append("macos-minutes row count %d != ci index repos %d" % (len(min_rows), len(ci_data.get("repositories") or {})))
    window = ci_data.get("window") or {}
    for r in min_rows:
        if r.get("window_since") != str(window.get("since", "")) or r.get("window_until") != str(window.get("until", "")):
            errors.append("macos-minutes window mismatch for %s" % r.get("repo"))
            break
    jobs_by_repo = {}
    for j in jobs_rows:
        jobs_by_repo.setdefault(j["repo"], []).append(j)
        if j.get("owner_approval") != "pending":
            errors.append("owner_approval not pending for %s %s" % (j.get("repo"), j.get("job_id")))
        if j.get("platform_dependency") not in PLATFORM_DEPENDENCY_VALUES:
            errors.append("bad platform_dependency for %s %s" % (j.get("repo"), j.get("job_id")))
        if j.get("classification") not in PLATFORM_DEPENDENCY_VALUES:
            errors.append("bad classification for %s %s" % (j.get("repo"), j.get("job_id")))
    for r in repo_rows:
        repo = r["repo"]
        jrows = jobs_by_repo.get(repo, [])
        if str(len(jrows)) != r.get("jobs_rows_total"):
            errors.append("jobs_rows_total mismatch for %s: %d != %s" % (repo, len(jrows), r.get("jobs_rows_total")))
        gh = sum(1 for j in jrows if j["runner_class"] == "github_hosted_macos")
        sh = sum(1 for j in jrows if j["runner_class"] == "self_hosted_macos")
        if str(gh) != r.get("github_hosted_macos_jobs"):
            errors.append("github_hosted_macos_jobs mismatch for %s" % repo)
        if str(sh) != r.get("self_hosted_macos_jobs"):
            errors.append("self_hosted_macos_jobs mismatch for %s" % repo)
        if len(jrows) == 0 and r.get("macos_candidate_jobs") != "0":
            errors.append("zero-job repo has nonzero macos_candidate_jobs for %s" % repo)
    raw_by_content = {}
    raw_paths = set()
    for r in raw_rows:
        rel = r["path"]
        if rel in raw_paths:
            errors.append("duplicate raw manifest path %s" % rel)
        raw_paths.add(rel)
        endpoint = r.get("endpoint", "")
        m = re.match(r"^repos/([^/]+/[^/]+)/contents/(.+?)\?ref=([0-9a-f]{40})$", endpoint)
        if m and r.get("accept") == "application/vnd.github.raw":
            repo = m.group(1)
            path = urllib.parse.unquote(m.group(2))
            ref = m.group(3)
            raw_by_content[(repo, path, ref)] = r["sha256"]
    jobs_hashes_checked = 0
    for j in jobs_rows:
        key = (j["repo"], j["workflow_path"], j["head_sha"])
        expected = raw_by_content.get(key)
        if expected is None:
            errors.append("no raw workflow manifest entry for %s %s %s" % key)
        elif expected != j.get("source_workflow_sha256"):
            errors.append("workflow sha mismatch for %s %s" % (j["repo"], j["workflow_path"]))
        else:
            jobs_hashes_checked += 1
    raw_checked = 0
    raw_cache_present = cache_dir.exists()
    if raw_cache_present:
        for r in raw_rows:
            p = cache_dir / r["path"]
            if not p.exists():
                errors.append("raw cache missing %s" % r["path"])
                continue
            data = p.read_bytes()
            if str(len(data)) != r.get("bytes"):
                errors.append("raw bytes mismatch %s" % r["path"])
            if hashlib.sha256(data).hexdigest() != r.get("sha256"):
                errors.append("raw sha256 mismatch %s" % r["path"])
            raw_checked += 1
    if errors:
        for e in errors:
            print("verify: ERROR " + e, file=sys.stderr)
        return 1
    gh_total = sum(1 for j in jobs_rows if j["runner_class"] == "github_hosted_macos")
    sh_total = sum(1 for j in jobs_rows if j["runner_class"] == "self_hosted_macos")
    other_total = sum(int(r.get("other_macos_jobs") or 0) for r in repo_rows)
    cross_total = sum(1 for j in jobs_rows if runner_is_linuxish(j) and not instance_macosish(j))
    print("verify: outputs_digests_ok=true repositories=%d jobs=%d github_hosted_macos=%d self_hosted_macos=%d other_macos=%d darwin_cross=%d required_check_rows=%d macos_minutes_rows=%d macos_runs_rows=%d raw_manifest_entries=%d raw_cache_present=%s raw_cache_checked=%d source_workflow_hashes_checked=%d" % (
        len(repo_rows), len(jobs_rows), gh_total, sh_total, other_total, cross_total,
        len(req_rows), len(min_rows), len(runs_rows), len(raw_rows),
        "true" if raw_cache_present else "false", raw_checked, jobs_hashes_checked,
    ))
    print("verify: ok")
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Fleet workflow and required-context inventory")
    parser.add_argument("--catalog", default=str(DEFAULT_STUFF / "catalog.toml"))
    parser.add_argument("--ci-index", default=str(DEFAULT_STUFF / "ci/v1/index.json"))
    parser.add_argument("--out-dir", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--cache-dir", default=str(default_cache_dir()))
    parser.add_argument("--cache-only", action="store_true")
    parser.add_argument("--verify", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.verify:
        return verify_main(args)
    return scan_main(args)


if __name__ == "__main__":
    sys.exit(main())
