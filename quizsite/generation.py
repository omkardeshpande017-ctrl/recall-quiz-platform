import os
import random
import re
from functools import lru_cache
from threading import Lock

from nltk.stem import SnowballStemmer
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

from .nlp import anchor_terms, passages, sentences

STEMMER = SnowballStemmer("english")

INFERENCE_LOCK = Lock()


@lru_cache(maxsize=1)
def load_model():
    if os.getenv("VERCEL"):
        os.environ.setdefault("HF_HUB_CACHE", "/tmp/recall-model-cache")
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    name = os.getenv("QUIZ_MODEL", "google/flan-t5-small")
    revision = os.getenv("QUIZ_MODEL_REVISION", "main")
    tokenizer = AutoTokenizer.from_pretrained(name, revision=revision)
    model = AutoModelForSeq2SeqLM.from_pretrained(name, revision=revision, use_safetensors=True).eval()
    return tokenizer, model


def ask(context, answer, difficulty):
    return infer(
        f"Write one clear question answered by '{answer}'. "
        f"Do not include the answer in the question. Return only the question. Passage: {context}"
        + (f" Requested difficulty: {difficulty}." if difficulty != "Medium" else "")
    )


def answer_question(context, question):
    return infer(f"Answer the question using an exact word from the passage. Passage: {context} Question: {question}")


def infer(prompt):
    import torch

    tokenizer, model = load_model()
    inputs = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=512)
    with torch.inference_mode():
        output = model.generate(**inputs, max_new_tokens=64, num_beams=3)
    return tokenizer.decode(output[0], skip_special_tokens=True).strip()


def includes(text, answer):
    return bool(re.search(r"(?<!\w)" + re.escape(answer) + r"(?!\w)", text, re.I))


def transformer_questions(ranked, corpus_terms, difficulty, count):
    questions, seen = [], set()
    attempts = 0
    # Limit inference work per request and bound concurrent model memory.
    with INFERENCE_LOCK:
        for page, passage in ranked[:6]:
            for answer in anchor_terms(passage)[:8]:
                evidence = next((s for s in sentences(passage) if includes(s, answer)), "")
                alternatives = [term for term in corpus_terms if term != answer and not includes(evidence, term)]
                if len(alternatives) < 3 or not evidence:
                    continue
                attempts += 1
                prompt = ask(evidence, answer, difficulty)
                normalized = re.sub(r"\W+", " ", prompt.lower()).strip()
                if (6 <= len(prompt.split()) <= 48 and prompt.endswith("?") and
                        prompt.count("?") == 1 and not includes(prompt, answer) and normalized not in seen and
                        set(anchor_terms(prompt)) & set(anchor_terms(evidence))):
                    distractors = [term for term in alternatives if not includes(prompt, term)]
                    if len(distractors) >= 3 and answer_question(evidence, prompt).lower().strip(" .!?") == answer:
                        options = [answer, *random.sample(distractors, 3)]
                        random.shuffle(options)
                        questions.append({
                            "prompt": prompt, "options": options, "correct": options.index(answer),
                            "explanation": evidence, "source": evidence, "page": page, "method": "transformer",
                        })
                        seen.add(normalized)
                if len(questions) == count or attempts >= min(30, max(8, count * 5)):
                    return questions
    return questions


def topic_passages(ranked, topic):
    if not topic:
        return ranked
    topic_terms = {STEMMER.stem(term) for term in re.findall(r"[a-z]+", topic.lower())
                   if term not in ENGLISH_STOP_WORDS}
    return [
        (page, passage) for page, passage in ranked
        if topic_terms.intersection(STEMMER.stem(word) for word in re.findall(r"[a-z]+", passage.lower()))
    ]


def source_questions(ranked, corpus_terms, count, used_sources):
    """Build fill-in-the-blank questions with a recoverable source answer."""
    questions = []
    seen = {re.sub(r"\W+", " ", source.casefold()).strip() for source in used_sources}
    for page, passage in ranked[:12]:
        # Chunks can start or end mid-sentence. Interior sentences come first.
        fragments = sentences(passage)
        for evidence in fragments[1:-1] + fragments[:1] + (fragments[-1:] if len(fragments) > 1 else []):
            evidence = re.sub(r"^\d+\.\s+", "", evidence).strip()
            key = re.sub(r"\W+", " ", evidence.casefold()).strip()
            if (key in seen or not re.fullmatch(r"[^?<>={}]+[.!]", evidence) or not evidence[0].isalpha()
                    or evidence.isupper() or re.search(r"\b\d+\.$", evidence)):
                continue
            if not 7 <= len(evidence.split()) <= 32:
                continue
            for answer in anchor_terms(evidence):
                if answer in {"means", "allows", "enables", "provides", "contains", "supports", "determined"}:
                    continue
                pattern = re.compile(r"(?<!\w)" + re.escape(answer) + r"(?!\w)", re.I)
                masked, occurrences = pattern.subn("____", evidence)
                if occurrences != 1 or masked.startswith("____") or "____" in evidence:
                    continue
                alternatives = {}
                answer_stem = STEMMER.stem(answer)
                for term in corpus_terms:
                    stem = STEMMER.stem(term)
                    if stem != answer_stem and not includes(evidence, term):
                        alternatives.setdefault(stem, term)
                if len(alternatives) < 3:
                    continue
                options = [answer, *random.sample(list(alternatives.values()), 3)]
                random.shuffle(options)
                questions.append({
                    "prompt": "Complete the source sentence: " + masked,
                    "options": options, "correct": options.index(answer),
                    "explanation": evidence, "source": evidence, "page": page,
                    "method": "source_completion",
                })
                seen.add(key)
                break
            if len(questions) == count:
                return questions
    return questions


def generate(pages, topic, difficulty, count):
    ranked = passages(pages, topic)
    corpus_terms = list(dict.fromkeys(term for _, text in ranked[:20] for term in anchor_terms(text)))
    relevant = topic_passages(ranked, topic)
    # The Free Render instance runs source-based generation without loading PyTorch.
    transformer_enabled = os.getenv("QUIZ_ENABLE_TRANSFORMER", "0" if os.getenv("RENDER") else "1") == "1"
    questions = transformer_questions(relevant, corpus_terms, difficulty, count) if transformer_enabled else []
    if len(questions) < count:
        used_sources = {question["source"] for question in questions}
        questions.extend(source_questions(relevant, corpus_terms, count - len(questions), used_sources))
    return questions
