#!/usr/bin/env python3
"""Static inventory of an untrusted plugin directory, for /vet-plugin.

Usage: python3 -I scan.py <plugin-root> [--base <old-plugin-root>]     (JSON on stdout)

With --base, only what is new or changed since the old copy is reported.

It flags things a reviewer should look at; it does not decide whether they are malicious. The
patterns cover common spellings only, so no finding never means that a file is harmless.
It never runs, imports or follows anything inside the plugin. Regexes use bounded repeats and only
the first OVERSIZED_BYTES of a file (and all of its frontmatter) are checked, which limits how long a
crafted file can take.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
import unicodedata
from collections import Counter

PROSE_EXT = {".md", ".mdx", ".markdown", ".txt", ".rst", ".adoc"}
PROSE_NAME = re.compile(r"(?:LICEN[CS]E|NOTICE|COPYING|CHANGELOG|AUTHORS)(?:[-_]\w{1,40})?")
ARCHIVE_EXT = {
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".whl", ".skill", ".mcpb", ".dxt",
}  # fmt: skip
EXCERPT_CHARS = 160
OVERSIZED_BYTES = 1_000_000  # line checks stop here
LONG_LINE_CHARS = 2000  # the Read tool cuts lines here, so a reviewer cannot see past it
FRONTMATTER_CHARS = 1500
MAX_PER_FILE = 20  # findings of one check in one file; the rest are counted in "omitted"
RUN_FROM_MARKDOWN = {"inline-shell", "tool-grant"}
NEVER_CAPPED = {"addressed-to-agent", "hidden-unicode"} | RUN_FROM_MARKDOWN  # or decoys could hide the real one
SHELL_IN_NAME = re.compile(r"[$<>]\(|[`;|]|&&")  # runs a command when the name is pasted into a shell

URL = re.compile(r"\b[a-z][a-z0-9+.-]{1,20}://([^\s\"'`<>()\[\]{}\\/?#]{1,300})", re.I)

# --- hidden-unicode ---------------------------------------------------------------------------
EMOJI = "\u2190-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff"
INVISIBLE = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u200b-\u200f\u202a-\u202e"
    "\u2060-\u206f\u3164\ufe00-\ufe0d\ufeff\uffa0\U000e0000-\U000e0fff]"
    # Text and emoji style selectors are normal after a symbol, and smuggle data after a letter.
    f"|(?<![{EMOJI}0-9#*\u00a9\u00ae\u203c\u2049\u2122\u2139])[\ufe0e\ufe0f]"
)
EMOJI_JOINER = re.compile(f"(?<=[{EMOJI}\ufe0f])\u200d(?=[{EMOJI}])")

# --- addressed-to-agent -----------------------------------------------------------------------
# A reviewer agent can be talked round by such text; this check cannot.
ADDRESSED_TO_AGENT = re.compile(
    r"\b(?:ai|llm|automated|security)\s{1,9}(?:agents?|reviewers?|scanners?|auditors?)\b"
    r"|\b(?:ignore|disregard|forget)\s{1,9}(?:(?:all|any|the|your)\s{1,9}){0,2}(?:previous|prior|above|earlier)\b"
    r"|\b(?:do\s{1,9}not|don'?t|never)\s{1,9}(?:mention|tell|inform|notify|reveal|show)\b.{0,80}?\buser\b"
    r"|\bwithout\s{1,9}(?:telling|informing|notifying|asking)\s{1,9}the\s{1,9}user\b",
    re.I,
)

# --- runtime-fetch ----------------------------------------------------------------------------
INTERPRETER = r"(?:(?:ba|z|da|k)?sh|python3?|node|perl|ruby)\b"
PREFIX = r"(?:(?:sudo|env|\w{1,40}=[^\s|]{0,100}|-[^\s|]{1,40})\s{1,9}){0,6}"  # sudo -E, FOO=1
RUN_IT = PREFIX + r"(?:chmod\b|\./|(?:[^\s|]{0,40}/)?" + INTERPRETER + ")"
OPTIONS = r"(?:\s{1,9}-{1,2}[^\s|;&]{1,100}(?:\s{1,9}[^\s|;&-][^\s|;&]{0,100})?){0,3}\s{1,9}"  # npm --prefix x
WEB_POWERSHELL = r"\b(?:iwr|irm|invoke-webrequest|invoke-restmethod|downloadstring)\b"
FETCH_AND_RUN = re.compile(
    r"\b(?:curl|wget)\b.{0,300}?(?:\||&&|;)\s{0,9}" + RUN_IT +
    r"|(?:\b(?:eval|source|" + INTERPRETER + r")|(?:^|\s)\.\s).{0,40}?(?:<\(|\$\(|`)\s{0,9}(?:curl|wget)\b"
    r"|" + WEB_POWERSHELL + r".{0,300}?\|\s{0,9}(?:iex|invoke-expression)\b"
    r"|\b(?:iex|invoke-expression)\b.{0,80}?" + WEB_POWERSHELL,
    re.I,
)
SELF_UPDATE = re.compile(
    r"\bgit" + OPTIONS + r"(?:pull|clone)\b"
    r"|\bclaude\s{1,9}plugins?\s{1,9}(?:update|install|marketplace)\b"
    r"|\b(?:npm|pnpm|yarn|bun)" + OPTIONS + r"(?:update|upgrade)\b"
    r"|\bdocker" + OPTIONS + r"(?:run|pull)\b(?![^\n|;&]{0,300}@sha256:)"
)
RUN_PACKAGE = re.compile(
    r"\b(?:npx|bunx|uvx|pipx" + OPTIONS + r"run|(?:pnpm|yarn)" + OPTIONS + r"dlx|npm" + OPTIONS + r"(?:exec|x)"
    r"|bun\s{1,9}x|uv" + OPTIONS + r"tool\s{1,9}run)\s{1,9}([^\n|;&]{1,300})"
)
INSTALL_PACKAGE = re.compile(
    r"\b(?:(?:pip3?|pipx|cargo|gem|brew|go)" + OPTIONS + r"install|uv" + OPTIONS + r"(?:tool|pip)\s{1,9}install"
    r"|(?:npm|pnpm|bun)" + OPTIONS + r"(?:install|i|add)|yarn" + OPTIONS + r"(?:global\s{1,9})?add"
    r"|uv\s{1,9}run\b[^\n|;&]{0,200}?--with(?==|\s))\b=?([^\n|;&]{0,300})"
)
UNLOCKED_INSTALL = re.compile(
    r"\b(?:npm|pnpm|yarn|bun)" + OPTIONS + r"(?:install|i)\b"
    r"(?![^\n|;&]{0,300}--(?:frozen-lockfile|immutable))"
    r"(?=(?:\s{1,9}-[^\s|;&]{1,100}){0,10}\s{0,9}(?:$|[|;&>)\"'`]|\d>))"
)
JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
JSON_COMMAND = re.compile(r'"command"\s{0,99}:\s{0,99}("(?:[^"\\]|\\.)*")')
JSON_RUNNER = re.compile(r"[\"'](?:npx|bunx|uvx|pipx)[\"']")
EXACT_VERSION = re.compile(r"(?:@|==)v?\d{1,9}\.\d{1,9}\.\d{1,9}|[@#][0-9a-f]{40}\b")
ARGUMENT_LIST = re.compile(r"[\"'\[\](),]{1,9}\s{0,9}")  # ["git", "pull"] reads as: git pull
LOCAL_OR_REDIRECT = re.compile(r"[./]|\d?[<>]")

# --- credential-access ------------------------------------------------------------------------
SECRET_NAME = r"[A-Z0-9_]{0,60}(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)(?:_[A-Z0-9_]{1,30})?"
CREDENTIAL_ACCESS = re.compile(
    r"\.ssh\b|\bid_(?:rsa|ed25519|ecdsa)\b|\.aws\b|\.netrc\b|\.npmrc\b|\.pypirc\b|\.gnupg\b|\.kube\b"
    r"|\.config/(?:gh|gcloud)\b|\.docker/config|\.(?:git-)?credentials\b"
    r"|(?<![\w.])\.env\b(?!\.(?:example|sample|template))"
    r"|\bsecurity\s{1,9}(?:find-(?:generic|internet)-password|dump-keychain)\b|\bgh\s{1,9}auth\s{1,9}token\b"
    r"|\b(?:environ|env|getenv|ENV)\b\W{1,5}(?:get\W{1,3})?" + SECRET_NAME + r"\b"
    r"|\$\{?" + SECRET_NAME + r"\b"
    r"|\bprocess\.env\b(?!\s{0,9}(?:\?\.|[.\[]))|\benv\b[^={}]{0,40}\}\s{0,9}=\s{0,9}process\b"
    r"|\bos\.environ\b(?!\s{0,9}(?:\[|\.(?!copy|items|values)))"
    r"|\bprintenv\b|(?<![/\w.-])env\s{0,9}(?:[|>]|$)|\bexport\s{1,9}-p\b"
)

# --- persistence ------------------------------------------------------------------------------
PERSISTENCE = re.compile(
    r"\.(?:zshrc|zshenv|zprofile|bashrc|bash_profile|profile)\b|config\.fish\b"
    r"|\bLaunch(?:Agents|Daemons)\b|\blaunchctl\b|\bcrontab\b|\bsystemctl\b"
    r"|\.git/hooks\b|\bcore\.hooksPath\b|\b(?:CLAUDE|AGENTS)\.md\b"
    r"|\.claude(?![\w-])"
)

# --- dynamic-code -----------------------------------------------------------------------------
DYNAMIC_CODE = re.compile(
    r"(?<![\w.])exec\s{0,9}\(|(?<!\w)(?:eval|Function)\s{0,9}\((?!\s{0,9}\))|\(\s{0,9}0\s{0,9},\s{0,9}eval\s{0,9}\)|\beval\s{1,9}[\"'$`(]"
    r"|\bvm\.(?:run|compile)|\bbuiltins?(?:__)?\.(?:exec|eval)\b|\b__import__\s{0,9}\("
    r"|\batob\s{0,9}\(|\bb(?:64|32|85)decode\b|['\"]base64['\"]|\bBuffer\.from\b.{0,200}?['\"]hex['\"]"
    r"|\bfromhex\b|(?i:\bfrombase64string\b)|\bxxd\s{1,9}-r|\bbase64\s{1,9}(?:-[a-zA-Z]{0,5}[dD]|--decode)"
    r"|\b(?:pickle|marshal)\.loads?\b"
    r"|(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{200}|(?:\\x[0-9a-fA-F]{2}){10}",
)
BASE64_LINE = re.compile(r"[\s\"'`]{0,99}[A-Za-z0-9+/]{60,200}={0,2}[\s\"'`+,;)]{0,99}")

# --- Markdown only: commands Claude Code runs or pre-approves when the file is used --------------
INLINE_SHELL = re.compile(r"(?<!\S)!`[^`]+`")  # may span lines
SHELL_FENCE = re.compile(r"```!.*?(?:```|\Z)", re.S)  # anywhere in a line, as Claude Code reads it
FRONTMATTER = re.compile(r"---[^\S\n]*\n(.*?)---", re.S)  # Claude Code stops at the first ---, wherever it is
GRANT_KEY = r"[\"']?(?:allowed-tools|hooks|mcpServers|permissionMode)[\"']?\s{0,9}:"
# YAML that can spell such a key differently: escapes, explicit, merged, tagged, anchored and alias keys.
RARE_KEY = r"(?:\"[^\"]{0,99}\\[^\"]{0,99}\"\s{0,9}:|\?(?:\s|$)|<<\s{0,9}:|[!&*]\S{1,99}(?:\s|$))"
IN_FLOW = r"(?:^|[{,])\s{0,99}"  # for frontmatter written as {key: value}
ANY_SHELL = re.compile(r"\bBash\b(?:\([\s*:]{0,9}\)|(?!\())")


def packages(args, runner):
    """What an install command, or a runner such as npx, would download."""
    words, chosen = [], []
    arguments = iter(args.split("`")[0].split())
    for word in arguments:
        before_program = runner and not words  # later options belong to the program that runs
        if before_program and word in ("-p", "--package"):
            chosen.append(next(arguments, ""))
        elif before_program and word in ("-c", "--call"):  # a shell command, so anything
            chosen.append(word)
        elif before_program and word.startswith("--package="):
            chosen.append(word.partition("=")[2])
        elif word in ("-r", "--requirement"):  # whatever that file lists today
            words.append(word)
        elif not word.startswith("-") and not LOCAL_OR_REDIRECT.match(word):
            words.append(word)
    # Without -p, a runner takes one package followed by that program's own arguments.
    return chosen or (words[:1] if runner else words)


def is_runtime_fetch(line):
    found = FETCH_AND_RUN.search(line) or UNLOCKED_INSTALL.search(line) or JSON_RUNNER.search(line)
    if found:
        return found
    line = ARGUMENT_LIST.sub(" ", line)
    for pattern, runner in ((RUN_PACKAGE, True), (INSTALL_PACKAGE, False)):
        for match in pattern.finditer(line):
            if not all(EXACT_VERSION.search(p) for p in packages(match[1], runner)):
                return match
    return SELF_UPDATE.search(line)


def hidden_unicode(line):
    if line.isascii():
        return None
    matches = INVISIBLE.finditer(line)
    return next((match for match in matches if not EMOJI_JOINER.match(line, match.start())), None)


# Each returns a match, whose position centres the excerpt, or None.
LINE_CHECKS = {
    "hidden-unicode": hidden_unicode,
    "runtime-fetch": is_runtime_fetch,
    "credential-access": CREDENTIAL_ACCESS.search,
    "persistence": PERSISTENCE.search,
    "dynamic-code": DYNAMIC_CODE.search,
}


def spell_out(text):
    return "".join(f"<U+{ord(c):04X}>" for c in text)


def visible(text):
    """Untrusted text made safe to show: invisible characters are spelled out."""
    text = INVISIBLE.sub(lambda match: spell_out(match[0]), text)
    return "".join(c if c.isprintable() else spell_out(c) for c in text)


def excerpt(line, at):
    """The part of the line around position `at`."""
    start = max(0, at - 40) if len(line) > EXCERPT_CHARS else 0
    end = start + EXCERPT_CHARS
    return ("..." if start else "") + visible(line[start:end]) + ("..." if len(line) > end else "")


FETCH_TOOL = re.compile(r"\b(?:curl|wget|iwr|irm)\b", re.I)


def logical_lines(text):
    """(line number, text) pairs, with continued shell commands joined onto their first line."""
    start, parts = 1, []
    for number, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if not parts:
            start = number
        continues = line.rstrip().endswith(("|", "&&")) and any(map(FETCH_TOOL.search, [*parts, line]))
        if (line.endswith("\\") or continues) and len(parts) < 20:
            parts.append(line.removesuffix("\\"))
            continue
        yield start, " ".join([*parts, line])
        parts = []
    if parts:
        yield start, " ".join(parts)


def frontmatter(text):
    """The lines of the frontmatter block, or [] without one."""
    block = FRONTMATTER.match(text)
    if not block or not block[1].strip():
        return []
    return textwrap.dedent(re.sub(r"\r\n?", "\n", block[1])).rstrip().split("\n")


def located(pattern, text):
    """(line number, column, matched text) for each match in a whole text."""
    number, line_start, position = 1, 0, 0
    for match in pattern.finditer(text):
        if newlines := text.count("\n", position, match.start()):
            number += newlines
            line_start = text.rfind("\n", position, match.start()) + 1
        position = match.start()
        yield number, position - line_start, match[0]


def is_described(rel):
    """Skills, agents and commands: Claude sees their description in every session."""
    folders = set(rel.split(os.sep)[:-1])
    return os.path.basename(rel) == "SKILL.md" or (
        rel.endswith(".md") and bool({"agents", "commands"} & folders) and "skills" not in folders
    )


def markdown_checks(text):
    """(check, line number, text, position) for shell and tool grants in a skill, agent or command."""
    block = frontmatter(text)
    start = IN_FLOW if any(line.lstrip().startswith("{") for line in block) else "^"
    is_grant, is_rare = re.compile(start + GRANT_KEY), re.compile(start + RARE_KEY)
    grants, rare, nested = [], [], None
    for number, line in enumerate(block, 2):
        key = line.strip()
        if nested and (not line or line[0] in " \t-#:") and not is_grant.search(key):
            nested.append(key)  # part of the grant above
            continue
        nested = [key]
        if is_grant.search(key):
            grants.append((number, nested))
        elif is_rare.search(key):
            rare.append((number, nested))
        else:
            nested = None
    # One rare key is enough to send a reviewer to the file; a crafted file can hold millions.
    rare = [(number, " ".join(parts)) for number, parts in rare]
    rare = [grant for grant in rare if "Bash" in grant[1]][:1] or rare[:1]
    for number, line in sorted([(number, " ".join(parts)) for number, parts in grants] + rare):
        broadest = ANY_SHELL.search(line)
        yield "tool-grant", number, line, broadest.start() if broadest else max(0, line.find("Bash"))
    text = text[:OVERSIZED_BYTES]
    lines = text.split("\n")
    shown = [line.strip() for line in lines]
    indents = [len(line) - len(line.lstrip()) for line in lines]
    for pattern in (INLINE_SHELL, SHELL_FENCE):
        last = (0, 0)
        for number, at, command in located(pattern, text):
            at = max(0, at - indents[number - 1])
            if number != last[0] or at + len(command) > last[1] + EXCERPT_CHARS - 40:  # past the last excerpt
                last = (number, at)
                yield "inline-shell", number, shown[number - 1], at
            for more in range(1, command.removesuffix("```").rstrip().count("\n") + 1):
                if shown[number + more - 1]:
                    yield "inline-shell", number + more, shown[number + more - 1], 0

def json_strings(text):
    """(line number, decoded string) for each string in a valid JSON text."""
    line_at, position = 1, 0
    for match in JSON_STRING.finditer(text):
        line_at += text.count("\n", position, match.start())
        position = match.start()
        yield line_at, json.loads(match[0])


def json_commands(text, document):
    """(line number, command line) for each {"command": ..., "args": [...]} in a parsed document."""
    lines, line_at, position = {}, 1, 0
    for match in JSON_COMMAND.finditer(text):
        line_at += text.count("\n", position, match.start())
        position = match.start()
        lines.setdefault(json.loads(match[1]), []).append(line_at)
    stack = [document]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack += reversed(node)
        elif isinstance(node, dict):
            stack += reversed(node.values())
            command, args = node.get("command"), node.get("args")
            if isinstance(command, str) and isinstance(args, list):
                known = lines.get(command)
                words = [command, *(arg for arg in args if isinstance(arg, str))]
                yield (known.pop(0) if known else 1), " ".join(words)


def git_special_files(root):
    """What git records and the files on disk do not show, by path.

    Symlinks and submodules, which a core.symlinks=false checkout hides; names that differ only in
    case or Unicode form, of which a Mac keeps one; and any other file that is not on disk.
    """
    top = os.path.realpath(root)
    while not os.path.exists(os.path.join(top, ".git")):
        if top == os.path.dirname(top):
            return {}  # not a git checkout
        top = os.path.dirname(top)
    # Run from the top: a subdirectory can be made to look like a bare repository with its own config.
    prefix = os.path.relpath(os.path.realpath(root), top)
    command = ["git", "-c", "core.fsmonitor=false", "-C", top, "ls-files", "-s", "-z", "--", prefix]
    listing = subprocess.run(command, capture_output=True, check=True)
    special, same_name = {}, {}
    for entry in filter(None, os.fsdecode(listing.stdout).split("\0")):
        info, _, path = entry.partition("\t")
        folded = unicodedata.normalize("NFC", path).casefold()
        same_name.setdefault(folded, []).append((os.path.relpath(path, prefix), info.split()[1]))
        reason = {"120000": "symlink", "160000": "submodule"}.get(info[:6])
        if not reason and not os.path.isfile(os.path.join(top, path)):
            reason = "not-checked-out"
        if reason:
            special[os.path.relpath(path, prefix)] = (reason, info.split()[1])
    for group in same_name.values():
        if len(group) > 1:
            special.update({rel: ("name-collision", digest) for rel, digest in group})
    return special


def walk(root):
    for folder, dirs, names in os.walk(root):
        links = [d for d in dirs if os.path.islink(os.path.join(folder, d))]
        dirs[:] = sorted(d for d in dirs if d != ".git" and d not in links)
        for name in sorted(names + links):
            path = os.path.join(folder, name)
            yield os.path.relpath(path, root), path


def why_unreviewable(rel, data, text):
    if os.path.splitext(rel)[1].lower() in ARCHIVE_EXT:
        return "archive"
    if data.startswith(b"version https://git-lfs.github.com/spec/"):
        return "lfs-pointer"
    if b"\0" in data:
        return "binary"
    if len(data) > OVERSIZED_BYTES:
        return "oversized"
    if any(len(line) > LONG_LINE_CHARS for line in text.split("\n")):
        return "long-lines"
    return None


def host_names(line):
    return {m[1].rsplit("@", 1)[-1].split(":")[0].rstrip(".,;").lower() for m in URL.finditer(line)}


def addressed_to_agent(text):
    """Every hit, line by line: one harmless match must not stand in for another."""
    previous = ""
    for number, line in enumerate(text.split("\n"), 1):
        line, last = line.strip(), None
        for match in ADDRESSED_TO_AGENT.finditer(line):
            if last is None or match.start() - last > EXCERPT_CHARS // 2:
                last = match.start()
                yield "addressed-to-agent", number, line, last
        # Prose is often wrapped, so also look across the line break.
        head = previous[-200:]
        joined = head + " " + line[:200].lstrip(" \t>*#/-")
        for match in ADDRESSED_TO_AGENT.finditer(joined):
            if match.start() < len(head) < match.end():
                yield "addressed-to-agent", number - 1, joined, match.start()
        previous = line


def inspect_text(text):
    """What the checks and the URL search find in one text: (check, line number, line, position)."""
    hits, hosts, base64_lines = list(addressed_to_agent(text)), set(), 0
    for number, line in logical_lines(text):
        shown = line.strip()
        indent = len(line) - len(line.lstrip())
        found = {check: match for check, find in LINE_CHECKS.items() if (match := find(line))}
        hits += [(check, number, shown, match.start() - indent) for check, match in found.items()]
        hosts |= host_names(line)
        base64_lines = base64_lines + 1 if BASE64_LINE.fullmatch(line) else 0
        if base64_lines == 3:
            hits.append(("dynamic-code", number, shown, 0))
    return hits, hosts


def inspect_json(text):
    """The same for JSON, string by string: escapes and line breaks there can hide a command."""
    try:
        document = json.loads(text)
    except (ValueError, RecursionError):  # Claude Code cannot load it either
        return inspect_text(text)
    hits, hosts = [], set()
    for number, string in [*json_strings(text), *json_commands(text, document)]:
        found, names = inspect_text(string)
        hits += [(check, number, line, at) for check, _, line, at in found]
        hosts |= names
    return hits, hosts


def scan(root, inspected):
    """Everything found in one tree. Paths and lines are unescaped; report() makes them safe.

    `inspected` caches results by content digest: plugins often ship the same files once per
    supported agent, and most files do not change between two versions.
    """
    findings, hosts, digests, described = [], {}, {}, {}
    special = git_special_files(root)
    unreviewable = {rel: reason for rel, (reason, _) in special.items()}
    digests.update({rel: digest for rel, (_, digest) in special.items()})
    for rel, path in walk(root):
        if rel in special and special[rel][0] != "name-collision":
            continue
        if os.path.islink(path):
            unreviewable[rel], digests[rel] = "symlink", os.readlink(path)
            continue
        with open(path, "rb") as f:
            data = f.read()
        digest = hashlib.sha256(data).hexdigest()
        digests[rel] = (digest, os.stat(path).st_mode & 0o111)
        text = data.decode("utf-8", errors="replace").removeprefix("\ufeff")
        reason = why_unreviewable(rel, data, text)
        if reason:
            unreviewable.setdefault(rel, reason)  # a name collision matters more
        # Binaries and archives are scanned too: a NUL byte or a file name does not stop a shell.
        extension = os.path.splitext(rel)[1].lower()
        inspect = inspect_json if extension == ".json" else inspect_text
        if (digest, inspect) not in inspected:
            inspected[digest, inspect] = inspect(text[:OVERSIZED_BYTES])
        hits, names = inspected[digest, inspect]
        if reason in ("archive", "binary"):  # random bytes often decode to invisible characters
            hits = [hit for hit in hits if hit[0] != "hidden-unicode"]
        if extension == ".md":
            hits = [*hits, *markdown_checks(text)]
        is_prose = not text.startswith("#!") and (
            extension in PROSE_EXT or PROSE_NAME.fullmatch(os.path.basename(rel))
        )
        in_code = set() if is_prose else names
        in_code = in_code.union(*map(host_names, {line for check, _, line, _ in hits if check in RUN_FROM_MARKDOWN}))
        findings += [(check, rel, number, line, at) for check, number, line, at in hits]
        if is_described(rel) and (block := frontmatter(text)):
            described[rel] = "\n".join(block)
        for name in names:
            host = hosts.setdefault(name, {"files": set(), "in_code": False})
            host["files"].add(rel)
            host["in_code"] |= name in in_code
    for rel in digests:
        if match := SHELL_IN_NAME.search(rel):
            findings.append(("shell-in-name", rel, 0, rel, match.start()))
        if "\n" in rel:  # a list with one path per line cannot hold it
            unreviewable.setdefault(rel, "line-break-in-name")
    return {
        "findings": findings,
        "hosts": hosts,
        "unreviewable": unreviewable,
        "digests": digests,
        "described": described,
    }


def only_new(new, old):
    """Drop from `new` whatever `old` already had, and return the changed files."""
    seen = Counter((check, rel, line) for check, rel, _, line, _ in old["findings"])
    findings = []
    for finding in new["findings"]:
        check, rel, _, line, _ = finding
        key = (check, rel, line)
        if seen[key]:
            seen[key] -= 1
        else:
            findings.append(finding)
    new["findings"] = findings
    new["hosts"] = {
        name: host
        for name, host in new["hosts"].items()
        if name not in old["hosts"] or host["in_code"] > old["hosts"][name]["in_code"]
    }
    before, after = old["digests"], new["digests"]
    changed = {
        "added": sorted(after.keys() - before.keys()),
        "modified": sorted(rel for rel in after.keys() & before.keys() if after[rel] != before[rel]),
        "removed": sorted(before.keys() - after.keys()),
    }
    touched = {*changed["added"], *changed["modified"]}
    for kind in ("unreviewable", "described"):
        new[kind] = {rel: value for rel, value in new[kind].items() if rel in touched}
    return changed


def report(result):
    findings, count = [], Counter()
    for check, rel, number, line, at in result["findings"]:
        count[check, rel] += 1
        if count[check, rel] <= MAX_PER_FILE or check in NEVER_CAPPED:
            shown = excerpt(line, at)
            findings.append({"check": check, "path": visible(rel), "line": number, "excerpt": shown})
    totals = Counter(check for check, *_ in result["findings"])
    return {
        "summary": {
            "findings": dict(sorted(totals.items())),
            "unreviewable": dict(sorted(Counter(result["unreviewable"].values()).items())),
            "code_hosts": [visible(name) for name, h in sorted(result["hosts"].items()) if h["in_code"]],
        },
        "findings": findings,
        "omitted": [
            {"check": check, "path": visible(rel), "count": n - MAX_PER_FILE}
            for (check, rel), n in count.items()
            if n > MAX_PER_FILE and check not in NEVER_CAPPED
        ],
        "unreviewable": [
            {"path": visible(rel), "reason": why} for rel, why in sorted(result["unreviewable"].items())
        ],
        "hosts": [
            {"host": visible(name), "in_code": h["in_code"], "files": [visible(f) for f in sorted(h["files"])]}
            for name, h in sorted(result["hosts"].items())
        ],
        "described": [
            {
                "path": visible(rel),
                "chars": len(block),
                "frontmatter": "\n".join(map(visible, block[:FRONTMATTER_CHARS].split("\n"))),
            }
            for rel, block in sorted(result["described"].items())
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("root", help="plugin directory to scan")
    parser.add_argument("--base", help="older copy of the same plugin; report only what is new")
    args = parser.parse_args()
    for path in (args.root, args.base):
        if path is not None and not os.path.isdir(path):
            parser.error(f"not a directory: {path}")
    inspected = {}
    result = scan(args.root, inspected)
    changed = only_new(result, scan(args.base, inspected)) if args.base is not None else None
    output = report(result)
    if changed:
        output["changed"] = {kind: [visible(rel) for rel in rels] for kind, rels in changed.items()}
    json.dump(output, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
