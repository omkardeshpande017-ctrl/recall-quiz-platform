import io
import re
from collections import Counter

from nltk.tokenize import PunktSentenceTokenizer
from pypdf import PdfReader
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

MAX_UPLOAD = 5 * 1024 * 1024
MAX_CHARS = 100_000


def extract(upload, pasted):
    if upload:
        filename = upload.filename.replace("\\", "/").rsplit("/", 1)[-1][:255]
        data = upload.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise ValueError("The upload exceeds 5 MB.")
        if filename.lower().endswith(".txt"):
            try:
                pages = [data.decode("utf-8-sig")]
            except UnicodeError as exc:
                raise ValueError("Save your text file as UTF-8.") from exc
        elif filename.lower().endswith(".pdf") and data.startswith(b"%PDF-"):
            try:
                pdf = PdfReader(io.BytesIO(data))
                if pdf.is_encrypted or len(pdf.pages) > 80:
                    raise ValueError("Use an unlocked PDF with at most 80 pages.")
                pages = []
                total = 0
                for page in pdf.pages:
                    content = page.extract_text() or ""
                    total += len(content)
                    if total > MAX_CHARS:
                        raise ValueError("Extracted text exceeds 100,000 characters.")
                    pages.append(content)
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError("The PDF could not be read.") from exc
        else:
            raise ValueError("Upload a PDF or UTF-8 TXT file.")
    else:
        filename, pages = "Pasted notes", [pasted]
    pages = [re.sub(r"\s+", " ", page).strip() for page in pages]
    length = sum(map(len, pages))
    if length < 80 or length > MAX_CHARS:
        raise ValueError("Provide 80–100,000 characters of text. Scanned PDFs require OCR first.")
    return filename, pages


def topics_for(pages):
    try:
        vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=3000)
        documents = [part for page in pages for part in sentences(page)]
        weights = vectorizer.fit_transform(documents).sum(axis=0).A1
    except ValueError:
        return []
    return [str(vectorizer.get_feature_names_out()[index]) for index in weights.argsort()[::-1][:10]]


def sentences(text):
    return PunktSentenceTokenizer().tokenize(text)


def passages(pages, topic):
    chunks = []
    for page_number, page in enumerate(pages, 1):
        for start in range(0, len(page), 900):
            excerpt = page[max(0, start - 120):start + 900].strip()
            if len(excerpt) >= 80:
                chunks.append((page_number, excerpt))
    if not chunks:
        return []
    try:
        vectorizer = TfidfVectorizer(stop_words="english")
        matrix = vectorizer.fit_transform([chunk[1] for chunk in chunks])
        scores = (matrix @ vectorizer.transform([topic]).T).toarray().ravel()
        return [chunks[index] for index in scores.argsort(kind="stable")[::-1]]
    except ValueError:
        return chunks


def anchor_terms(passage):
    terms = re.findall(r"\b[a-zA-Z][a-zA-Z-]{4,}\b", passage)
    return [word for word, _ in Counter(term.lower() for term in terms
            if term.lower() not in ENGLISH_STOP_WORDS).most_common(20)]
