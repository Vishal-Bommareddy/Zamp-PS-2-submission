"""Stands in for the AI: it returns typed-in answers. It proves the rules, NOT the AI.

Files here are JSON text holding what a perfect reader would have found.
"""
import json
from pathlib import Path

from app.ai import Activity, AIUnavailable, Doc, Reply, Requirement


class TypedAI:
    def __init__(self, down: bool = False):
        self.down, self.reads = down, 0
        self.requirement = Requirement("pass")
        self.response = "Thank you for explaining."
        self.review_answer = "You can send us a message or a file here."

    def _check(self):
        if self.down:
            raise AIUnavailable

    def read_documents(self, path, filename, custom, careful=False, quick=False):
        self._check()
        self.reads += 1
        return [Doc(**d) for d in json.loads(Path(path).read_text("utf-8"))]

    def describe_document(self, path):
        self._check()
        docs = json.loads(Path(path).read_text("utf-8"))
        return Doc("supporting", {"about": docs[0]["fields"].get("about", "a letter")}, any(d["instructions"] for d in docs))

    def has_instructions(self, texts):
        self._check()
        return any(w in t.lower() for t in texts for w in ("approve this vendor", "give you money"))

    def judge_activity(self, supplies, activities):
        self._check()
        if "laptop" in supplies.lower():
            return Activity("conflict", reason="Laptops aren't part of restaurant or catering services.",
                            item="Laptops")
        if supplies.lower() == "various items":
            return Activity("unclear")
        return Activity("compatible", cited=activities[-1])

    def is_known_company(self, name):
        self._check()
        return any(w in name.lower() for w in ("reliance", "tata", "google"))

    def judge_requirement(self, label, rule, doc):
        self._check()
        return self.requirement

    def answer_during_review(self, text):
        self._check()
        return Reply("question", instructions=self.has_instructions([text]), answer=self.review_answer,
                     other_account="our bank changed" in text.lower())

    def read_reply(self, text, open_items):
        self._check()
        if text.endswith("?"):
            return Reply("question", answer="A cancelled cheque is a cheque with CANCELLED written across it.")
        return Reply("answer", instructions=self.has_instructions([text]), insists="is correct" in text.lower(),
                     response=self.response, other_account="our bank changed" in text.lower(), asks="?" in text)
