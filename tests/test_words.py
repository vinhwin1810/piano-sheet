"""Both languages say everything."""
import ast
import re
from pathlib import Path

from app import harmony, store, words

ROOT = Path(__file__).resolve().parent.parent


def holes(text):
    return set(re.findall(r"{\w+}", text))


def test_every_server_message_has_vietnamese():
    used = {store.INTERRUPTED}
    for file in (ROOT / "app").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "say":
                used |= {n.value for n in ast.walk(node.args[0]) if isinstance(n, ast.Constant) and len(n.value) > 5}
    assert used == set(words.VI)
    assert all(holes(en) == holes(vi) for en, vi in words.VI.items())


def test_every_label_has_both_languages():
    en, vi = (dict(re.findall(r'(\w+): "((?:[^"\\]|\\.)*)"', part)) for part in (ROOT / "public" / "words.js").read_text().split("\n  vi: {"))
    assert en.keys() == vi.keys()
    assert all(holes(en[key]) == holes(vi[key]) for key in en)
    script = (ROOT / "public" / "app.js").read_text()
    asked = set(re.findall(r'data-t(?:-\w+)?="(\w+)"', (ROOT / "public" / "index.html").read_text())) | set(re.findall(r'\bt\("(\w+)"', script))
    assert asked <= en.keys()
    either = set(re.findall(r'\bt\([^")]*\? "(\w+)" : "(\w+)"\)', script))
    steps = {f"step_{s}" for s in re.findall(r"(\w+): \[\d+, \d+\]", script)}
    assert len(steps) == 7 and steps | {word for pair in either for word in pair} <= en.keys()
    unused = en.keys() - asked - steps - {word for pair in either for word in pair} - {"botWait"}
    assert not unused, unused


def test_language_changes_the_words():
    key = {"tonic": 7, "minor": True}
    assert harmony.key_name(key) == "G minor"
    words.LANG.set("vi")
    assert harmony.key_name(key) == "G thứ" and words.say("This video is longer than {minutes} minutes.", minutes=20) == "Video dài hơn 20 phút."
