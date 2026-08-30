#!/usr/bin/env python3
"""Learn the proper nouns *you* actually use, to bias Whisper's spelling.

Instead of watching your keystrokes, this reads text you have already
written -- your knowledge base, and any extra files/dirs you name -- and
finds the words that are NOT in the system dictionary. Those leftovers are
your proper nouns and jargon: names, project codenames, tools like `chezmoi`
and `mlx`, domains like `getbb.app`. The most frequent ones become
DICTATION_PROMPT so the transcriber spells them the way you do.

    ./harvest_nouns.py            # scan defaults, print the list (dry run)
    ./harvest_nouns.py --write    # also update ~/.config/dictation/config.env
    ./harvest_nouns.py --top 60 --min-count 3 ~/notes ~/code/project

Sources default to ~/Desktop/kb. Extra paths (files or dirs) are added on top.
"""

import argparse
import os
import re
import sys
from collections import Counter

DICT_PATH = "/usr/share/dict/words"
CONFIG = os.path.expanduser("~/.config/dictation/config.env")
# What to mine by default. Point DICTATION_CORPUS at your own notes -- a
# colon-separated list of files or directories. Sub-directories that are huge
# raw exports (Slack/Gmail dumps) are best left out; pass them explicitly when
# you want them, e.g. `harvest_nouns.py ~/notes/_raw`.
DEFAULT_SOURCES = [
    os.path.expanduser(p)
    for p in (os.environ.get("DICTATION_CORPUS")
              or "~/Desktop/kb:~/Documents/notes").split(":")
    if p
]
EXCLUDE_DIRS = {"_raw", "node_modules", ".git", "venv", "__pycache__"}
MAX_FILE_BYTES = 2_000_000  # skip pathological single files
TEXT_EXT = {".md", ".markdown", ".txt", ".org", ".rst"}
FILE_EXT = {"md", "markdown", "txt", "png", "jpg", "jpeg", "gif", "pdf",
            "csv", "json", "yaml", "yml", "html", "svg", "mp4", "mov", "zip"}
CHAR_BUDGET = 800  # Whisper's initial_prompt is ~224 tokens; stay well under.

# A token: a letter-led run that may carry internal digits, and may be joined
# by a single . - ' / to the next run (captures getbb.app, large-v3, o'brien).
TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[.\-'/][A-Za-z0-9]+)*")

# Words the dictionary lacks but that are noise, not proper nouns.
STOPWORDS = {
    "http", "https", "www", "com", "org", "net", "html", "css", "js", "ts",
    "todo", "eg", "ie", "etc", "vs", "im", "id", "ok", "yeah", "gonna",
    "wanna", "dont", "cant", "wont", "didnt", "isnt", "hasnt", "wasnt",
    "youre", "theyre", "ive", "ill", "os", "un", "re",
    # calendar noise -- capitalized but useless for dictation
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept",
    "oct", "nov", "dec", "january", "february", "march", "april", "june",
    "july", "august", "september", "october", "november", "december",
    "mon", "tue", "wed", "thu", "fri", "sat", "sun",
    # German function words (the KB has German content; German capitalizes nouns)
    "und", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen",
    "einem", "einer", "mit", "fuer", "von", "ist", "nicht", "auch", "aber",
    "oder", "wenn", "wird", "sich", "auf", "aus", "bei", "war", "sind", "wie",
    "zum", "zur", "als", "noch", "nur", "schon", "hat", "wir", "ich", "sie",
}


def load_dictionary():
    words = set()
    try:
        with open(DICT_PATH, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                words.add(line.strip().lower())
    except OSError:
        pass
    return words


def iter_text_files(sources):
    for src in sources:
        if os.path.isfile(src):
            yield src
        elif os.path.isdir(src):
            for root, dirs, files in os.walk(src):
                dirs[:] = [d for d in dirs
                           if not d.startswith(".") and d not in EXCLUDE_DIRS]
                for name in files:
                    if os.path.splitext(name)[1].lower() in TEXT_EXT:
                        yield os.path.join(root, name)


def known_word(word, dictionary):
    """True if the word, or a plausibly de-inflected stem, is a dictionary word.
    /usr/share/dict/words holds base forms, so we strip common English endings
    to avoid flagging 'uses', 'wires', 'called', 'ignored' as proper nouns."""
    if word in dictionary:
        return True
    cand = set()
    if word.endswith("s") and len(word) > 3:
        cand.add(word[:-1])                     # uses -> use, words -> word
    if word.endswith("es") and len(word) > 4:
        cand.add(word[:-2])                     # boxes -> box
    if word.endswith("ies") and len(word) > 4:
        cand.add(word[:-3] + "y")               # parties -> party
    if word.endswith("ed") and len(word) > 4:
        cand.add(word[:-2]); cand.add(word[:-1])  # called->call, wired->wire
    if word.endswith("ied") and len(word) > 4:
        cand.add(word[:-3] + "y")               # tried -> try
    if word.endswith("ing") and len(word) > 5:
        cand.add(word[:-3]); cand.add(word[:-3] + "e")  # making->make, going->go
    if word.endswith("ly") and len(word) > 4:
        cand.add(word[:-2])                     # quickly -> quick
    if word.endswith("er") and len(word) > 4:
        cand.add(word[:-2]); cand.add(word[:-1])
    if len(word) > 4 and word[-1] == word[-2]:  # stopped stem before doubling
        cand.add(word[:-1])
    return any(c in dictionary for c in cand)


def looks_like_proper_noun(token, dictionary):
    if "/" in token:               # markdown link paths: people/Lars-Trieloff.md
        return None
    # kebab-case note-title slugs (Memory-Restructuring-Request, Home-in-Potsdam)
    # have 2+ hyphens and no digit; real jargon like large-v3-turbo keeps a digit.
    if token.count("-") >= 2 and not any(c.isdigit() for c in token):
        return None
    token = re.sub(r"['’]s$", "", token)   # drop a trailing possessive
    core = token.strip(".-'/")
    if len(core) < 3 or len(core) > 40:
        return None
    low = core.lower()
    if low in STOPWORDS:
        return None
    if low.rsplit(".", 1)[-1] in FILE_EXT:   # bare filenames: c1af.md, foo.png
        return None
    # Split compounds and require at least one part to be non-dictionary,
    # so "state-of-the-art" is ignored but "large-v3" and "getbb.app" survive.
    parts = re.split(r"[.\-'/]", low)
    if all(p == "" or known_word(p, dictionary) for p in parts):
        return None
    # Drop pure numbers-with-letters that are clearly not names (v3, 16k).
    if re.fullmatch(r"[a-z]?\d+[a-z]?", low):
        return None
    return core


def canonical_casing(variants):
    """Pick how to spell a noun: the most common form, preferring one with
    an uppercase letter (Trieloff over trieloff) when it is well attested."""
    best = variants.most_common(1)[0][0]
    cap = [(c, n) for c, n in variants.items() if c[:1].isupper()]
    if cap:
        cap_form, cap_n = max(cap, key=lambda x: x[1])
        if cap_n >= variants[best] * 0.5:
            return cap_form
    return best


def harvest(sources, dictionary, min_count):
    counts = Counter()          # lowercase key -> total occurrences
    casings = {}                # lowercase key -> Counter of exact spellings
    files = 0
    for path in iter_text_files(sources):
        try:
            if os.path.getsize(path) > MAX_FILE_BYTES:
                continue
            with open(path, encoding="utf-8", errors="ignore") as fh:
                text = fh.read()
        except OSError:
            continue
        files += 1
        for m in TOKEN.finditer(text):
            noun = looks_like_proper_noun(m.group(0), dictionary)
            if noun is None:
                continue
            key = noun.lower()
            counts[key] += 1
            casings.setdefault(key, Counter())[noun] += 1
    ranked = []
    for k, n in counts.most_common():
        if n < min_count:
            continue
        variants = casings[k]
        cap = sum(c for form, c in variants.items()
                  if any(ch.isupper() for ch in form))
        has_sep = any(ch in k for ch in ".-'/") or any(ch.isdigit() for ch in k)
        # A real proper noun is written capitalized most of the time. Pure
        # lowercase leftovers (has, using, email) are just words the sparse
        # dictionary misses -- keep them only if they look like jargon/IDs.
        if cap < n * 0.5 and not has_sep:
            continue
        ranked.append((canonical_casing(variants), n))
    return ranked, files


def fit_budget(ranked, top, budget):
    chosen = []
    used = 0
    for word, _ in ranked[:top]:
        add = len(word) + 2
        if used + add > budget:
            break
        chosen.append(word)
        used += add
    return chosen


def write_config(prompt):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    line = f'export DICTATION_PROMPT="{prompt}"'
    lines = []
    if os.path.exists(CONFIG):
        with open(CONFIG) as fh:
            lines = fh.read().splitlines()
    out, replaced = [], False
    for ln in lines:
        if re.match(r"\s*#?\s*export\s+DICTATION_PROMPT=", ln):
            out.append(line)
            replaced = True
        else:
            out.append(ln)
    if not replaced:
        out.append(line)
    with open(CONFIG, "w") as fh:
        fh.write("\n".join(out) + "\n")


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="*", help="extra files/dirs to scan")
    ap.add_argument("--top", type=int, default=80, help="max nouns to keep")
    ap.add_argument("--min-count", type=int, default=2,
                    help="ignore nouns seen fewer than this many times")
    ap.add_argument("--write", action="store_true",
                    help="update DICTATION_PROMPT in the config")
    args = ap.parse_args(argv)

    dictionary = load_dictionary()
    if not dictionary:
        print(f"warning: no dictionary at {DICT_PATH}; results will be noisy",
              file=sys.stderr)

    sources = [p for p in DEFAULT_SOURCES + args.sources if os.path.exists(p)]
    if not sources:
        print("no corpus found. Point DICTATION_CORPUS at your notes, or pass\n"
              "paths directly:  harvest_nouns.py ~/notes ~/src/project",
              file=sys.stderr)
        return 1
    ranked, files = harvest(sources, dictionary, args.min_count)
    chosen = fit_budget(ranked, args.top, CHAR_BUDGET)
    prompt = ", ".join(chosen)

    print(f"scanned {files} files from: {', '.join(sources)}", file=sys.stderr)
    print(f"found {len(ranked)} candidate proper nouns, kept {len(chosen)} "
          f"({len(prompt)} chars)", file=sys.stderr)
    for word, n in ranked[:args.top]:
        marker = " " if word in chosen else "x"
        print(f"  {marker} {n:5d}  {word}", file=sys.stderr)

    if args.write:
        write_config(prompt)
        print(f"\nwrote DICTATION_PROMPT to {CONFIG}", file=sys.stderr)
        print("takes effect on the next dictation -- no restart needed",
              file=sys.stderr)
    else:
        print(f"\nDICTATION_PROMPT would be:\n{prompt}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
