"""The key assignments, macros and per-key colours, kept on disk.

The keyboard cannot report these back, so this file is the only record of them.
"""
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "zeb-ninja" / "profile.json"


@dataclass
class Profile:
    base: dict = field(default_factory=dict)     # key index (str) -> action
    fn: dict = field(default_factory=dict)
    macros: dict = field(default_factory=dict)   # name -> [[pressed, usage, delay_ms], ...]
    colors: dict = field(default_factory=dict)   # key index (str) -> [r, g, b]

    @property
    def layers(self):
        return self.base, self.fn

    @classmethod
    def load(cls, path=None):
        path = Path(path or PATH)
        if not path.exists():
            return cls()
        data = json.loads(path.read_text())
        return cls(**{k: data.get(k, {}) for k in cls.__dataclass_fields__})

    def save(self, path=None):
        path = Path(path or PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False))
        tmp.replace(path)

    def macro_users(self, name):
        return [(layer, index) for layer in self.layers for index, a in layer.items()
                if a["type"] == "macro" and a["name"] == name]
