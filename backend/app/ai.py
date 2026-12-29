"""What the agent asks the AI to do. gemini.py is the real one; NoAI stands in without a key.

The AI only reads and explains. Every answer goes back through code in checks.py.
"""
from dataclasses import dataclass, field


class AIUnavailable(Exception):
    pass


@dataclass
class Doc:
    """One document found inside an upload."""
    type: str  # gst_certificate, pan_card, cheque, bank_letter, shop_licence, custom:<id>, unknown
    fields: dict = field(default_factory=dict)
    instructions: bool = False  # it contains text that tries to give the system orders


@dataclass
class Activity:
    verdict: str  # compatible, conflict, unclear, or unchecked if the AI skipped something
    cited: str = ""  # must be copied exactly from the registry answer
    reason: str = ""
    item: str = ""  # which of the things they supply is the problem, in their own words


@dataclass
class Requirement:
    verdict: str  # pass, fail or unsure
    reason: str = ""


@dataclass
class Reply:
    kind: str = "answer"  # answer or question
    instructions: bool = False
    answer: str = ""  # our answer, when the vendor asked a question
    insists: bool = False  # they say what they already sent is correct
    response: str = ""  # one or two sentences about what they said, when it wasn't a question
    other_account: bool = False  # they want to be paid into a different account from the one on the form
    asks: bool = False  # there is a question in it, even beside something else


class NoAI:
    """Used when there is no key. The agent then retries and asks a person."""

    def read_documents(self, path: str, filename: str, custom: list[dict], careful: bool = False,
                       quick: bool = False) -> list[Doc]:
        """Never receives the form, so a document can't be told what to repeat.

        `careful` asks for a second, stronger reading. `quick` gives up sooner, because someone is waiting.
        """
        raise AIUnavailable

    def describe_document(self, path: str) -> Doc:
        """What a supporting document appears to be, for the approver. Never whether it is true or useful."""
        raise AIUnavailable

    def has_instructions(self, texts: list[str]) -> bool:
        raise AIUnavailable

    def judge_activity(self, supplies: str, activities: list[str]) -> Activity:
        raise AIUnavailable

    def is_known_company(self, name: str) -> bool:
        """Would most people take this name for a big company or brand? It can only send a case to a person."""
        raise AIUnavailable

    def judge_requirement(self, label: str, rule: str, doc: Doc) -> Requirement:
        raise AIUnavailable

    def read_reply(self, text: str, open_items: list[str]) -> Reply:
        raise AIUnavailable

    def answer_during_review(self, text: str) -> Reply:
        """The case is with a person. Say something helpful; decide nothing."""
        raise AIUnavailable
