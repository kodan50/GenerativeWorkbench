"""From single words to phrases.

Every pair of 32,000 words is a billion prompts, so only the words this LoRA already reacts to are combined:
  0. the language model, if there is one, drops the scan's word fragments ("stown"), which join into nothing;
  1. every ordered pair of the best words, plus phrases a language model writes around them;
  2. the best two-word phrases, grown by one more word at either end;
  3. each leading phrase again with its words only listed ("oil, painting"), to see what joining them adds;
  4. the language model, if there is one, says which candidates are real phrases.
Each phrase is scored like a word: against the same comparison LoRAs, on the same scale.
"""
import json
import re
import urllib.request

PAIR_WORDS, ASK_WORDS, GROW, SHOW, JUDGE = 30, 60, 25, 25, 200
SIFT = 120          # best single words the model looks through for real ones
PER_WORD = 5        # rows of the report that one word, or a near copy of it, may appear in
HELPS = 0.15        # a smaller gain than this from joining words is not worth pointing at

WRITE = """These words describe what an image style add-on was trained on, strongest first:
{words}
Ignore the noise. Work out the scenes, subjects, styles and moods they point to. Then write 60 different short
captions of 2 to 4 words in natural English, the way a person would title a picture: an adjective or a material
with a thing, or one thing in relation to another, such as "stone bridge" or "reflection in water". Add describing
words of your own where they fit. One per line, all different."""

PICK = """You are a strict editor. For each line decide whether it is correct, natural English that a person would
write as a caption for one thing or scene. Many of these lines are machine-made word salad: reject those.
Good: "stone bridge", "bridge over river", "spiral staircase". Bad: "reflection mirrored bridge", "bridge shirt stairs".
Answer with one line per number, "N yes" or "N no".
{lines}"""


WORDS = """For each line decide whether it is a single, correctly spelled, everyday English word that you would
find in a dictionary. Fragments of words, misspellings, user names, hashtags and words run together are not.
Good: "cemetery", "streets", "hospital". Bad: "atories", "splace", "sville", "urbanart".
Answer with one line per number, "N yes" or "N no".
{lines}"""


def ask(url, prompt, tokens=1500, **settings):
    body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "max_tokens": tokens, **settings}
    request = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)["choices"][0]["message"]["content"]


def related(a, b):
    """Two forms of one word, near enough: stair and staircase, snow and snowing, bridge and sbridge."""
    n = min(len(a), len(b), 5)
    return (n >= 4 and a[:n] == b[:n]) or a == b or (min(len(a), len(b)) >= 5 and (a in b or b in a))


def distinct(phrase):
    """No word of the phrase is a near copy of another."""
    words = phrase.split()
    return not any(related(a, b) for i, a in enumerate(words) for b in words[i + 1:])


def varied(phrases, show=SHOW, per_word=PER_WORD):
    """The first of these that do not just repeat one another: no two from the same words, and no word in too many."""
    chosen = []
    for phrase in phrases:
        words = phrase.split()
        same = any(len(words) == len(o.split()) and all(any(related(w, x) for x in o.split()) for w in words)
                   for o in chosen)
        full = any(sum(any(related(w, x) for x in o.split()) for o in chosen) >= per_word for w in words)
        if not same and not full:
            chosen.append(phrase)
            if len(chosen) == show:
                break
    return chosen


def clean(line):
    line = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", line.strip().lower())
    line = " ".join(re.sub(r"[^a-z' -]", " ", line).split())
    return line if 2 <= len(line.split()) <= 4 and distinct(line) else ""


def real(url, candidates, question=PICK):
    """The candidates the model answers yes to."""
    kept = []
    for start in range(0, len(candidates), 20):
        group = candidates[start:start + 20]
        answer = ask(url, question.format(lines="\n".join(f"{n}. {p}" for n, p in enumerate(group, 1))), 300)
        yes = {int(n) for n, verdict in re.findall(r"(\d+)\W+(?:N\s+)?(yes|no)\b", answer, re.IGNORECASE)
               if verdict.lower() == "yes"}
        kept += [p for n, p in enumerate(group, 1) if n in yes]
    return kept


def pairs(words):
    return [f"{a} {b}" for a in words for b in words if not related(a, b)]


def grown(best, words):
    out = [p for phrase in best for w in words for p in (f"{phrase} {w}", f"{w} {phrase}") if distinct(p)]
    return list(dict.fromkeys(out))


def search(singles, score_of, url=None, say=print):
    """singles: words, best first. score_of(list) -> {text: score}, on one scale for everything it was ever
    given. Returns the rows to report, best first."""
    proposed = []
    if url:
        say("Asking the language model which of the best words are real words...")
        known = real(url, singles[:SIFT], WORDS)
        singles = known if len(known) >= 2 else singles
        say("Asking the language model for phrases...")
        proposed = [c for c in map(clean, ask(url, WRITE.format(words=", ".join(singles[:ASK_WORDS])), temperature=0.8,
                                              repeat_penalty=1.15).splitlines()) if c]
    top = singles[:PAIR_WORDS]
    first = list(dict.fromkeys(proposed + pairs(top)))
    say(f"Scoring {len(first)} phrases...")
    scores = score_of(first)
    best = sorted(pairs(top), key=scores.get, reverse=True)[:GROW]
    second = [p for p in grown(best, top) if p not in scores]
    say(f"Growing the best {len(best)} pairs into {len(second)} longer phrases...")
    scores = score_of(first + second)
    ranked = sorted(first + second, key=scores.get, reverse=True)
    candidates = list(dict.fromkeys(ranked[:JUDGE] + [p for p in ranked if p in set(proposed)][:JUDGE // 2]))
    checked = None
    if url:
        say(f"Asking which of the best {len(candidates)} are real phrases...")
        checked = set(real(url, candidates))
    chosen = varied([p for p in sorted(candidates, key=scores.get, reverse=True) if checked is None or p in checked])
    listed = {p: ", ".join(p.split()) for p in chosen}
    scores = score_of(first + second + list(listed.values()) + [w for p in chosen for w in p.split()])
    rows = [{"phrase": p, "score": round(float(scores[p]), 2),
             "best_word": round(float(max(scores[w] for w in p.split())), 2),
             "listed": round(float(scores[listed[p]]), 2), "written_by_model": p in set(proposed),
             "checked": checked is not None} for p in chosen]
    return sorted(rows, key=lambda r: r["score"], reverse=True)


def report(rows):
    if not rows:
        return "No phrase was found."
    note = "" if rows[0]["checked"] else (" No language model was running, so nothing has checked that these are\n"
                                          "   real phrases.")
    lines = [f"4. Phrases (score; best single word in it; same words only listed with commas).{note}\n"]
    lines += [f"{n:>2}. {r['phrase']:<36} {r['score']:5.2f}  word {r['best_word']:5.2f}  listed {r['listed']:5.2f}"
              + ("   joining helps" if r["score"] > max(r["best_word"], r["listed"]) + HELPS else "")
              + ("   (model's wording)" if r["written_by_model"] else "")
              for n, r in enumerate(rows, 1)]
    return "\n".join(lines)
