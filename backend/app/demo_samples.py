"""Ready-made vendors for people trying Arka. Only used when the demo is on.

The simulated registry can't know a company someone makes up, so visitors pick one it does know.
"""
import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "data" / "demo"


class DemoSamples:
    def __init__(self, on: bool, folder: Path = FOLDER):
        self.folder, index = folder, folder / "index.json"
        found = json.loads(index.read_text("utf-8")) if on and index.is_file() else {"stories": [], "vendors": []}
        self.stories, self.vendors = found["stories"], found["vendors"]

    def offer(self, used: set[str]) -> list[dict]:
        """One company for each story, and an unused one if there is any left. The second use is a duplicate."""
        out = []
        for story in self.stories:
            companies = [v for v in self.vendors if v["story"] == story["id"]]
            pick = next((v for v in companies if v["form"]["gstin"] not in used), companies[0])
            out.append(story | {k: pick[k] for k in ("form", "files")} | {
                "vendor": pick["id"], "used": pick["form"]["gstin"] in used})
        return out

    def note(self, view: dict, lookups) -> dict | None:
        """What to add to a vendor's own page: is this company in our registry, and is there a ready-made correction?"""
        gstin = view["form"].get("gstin")
        if not self.vendors or view["busy"]:
            return None
        mine = next((v for v in self.vendors if v["form"]["gstin"] == gstin), None)
        fix = mine and view["can_edit"] and mine["fix"]
        if fix and not any(fix["when"] in ask for ask in view["to_do"]):
            fix = None
        foreign = view["form"].get("country") not in (None, "", "India")
        return {"known": foreign or not gstin or bool(lookups.gst(gstin)),
                "fix": {k: fix[k] for k in ("label", "form", "files")} | {"vendor": mine["id"]} if fix else None}

    def file(self, vendor: str, name: str) -> Path | None:
        """Only a file named in the index, so a made-up address can't reach anything else."""
        mine = next((v for v in self.vendors if v["id"] == vendor), None)
        names = {*mine["files"].values(), *((mine["fix"] or {}).get("files", {}).values())} if mine else set()
        return self.folder / vendor / name if name in names else None
