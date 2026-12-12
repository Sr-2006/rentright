"""Categorisation: TF-IDF + logistic regression (trained on the train split) vs the LLM, on the test split."""
import re

from .common import agreements, read_text
from .run_eval import macro_f1


def labelled_clauses(split):
    from pipeline.masking import mask
    from pipeline.splitter import split as split_clauses
    out = []
    for _, doc, labels in agreements(split):
        cats = labels.get("categories", {})
        for c in split_clauses(mask(read_text(doc)).text):
            if c.number in cats:
                out.append((c.text, cats[c.number]))
    return out


def main():
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
    except ImportError:
        print("Needs scikit-learn: pip install scikit-learn")
        return 1
    train, test = labelled_clauses("train"), labelled_clauses("test")
    if len({c for _, c in train}) < 2 or not test:
        print("Need labelled categories in both train and test agreements.")
        return 1
    model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2), min_df=1, preprocessor=lambda s: re.sub(r"\d", "0", s.lower())),
                          LogisticRegression(max_iter=2000, class_weight="balanced"))
    model.fit([t for t, _ in train], [c for _, c in train])
    pred = model.predict([t for t, _ in test])
    print(f"TF-IDF + logistic regression macro-F1 on test: {macro_f1(list(zip([c for _, c in test], pred)))}")
    print("Compare with 'Category macro-F1' from python -m eval.run_eval (the LLM).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
