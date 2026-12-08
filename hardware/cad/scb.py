"""Small helpers that write SolidCraft command scripts ({"commands": [...]})."""
import json
from pathlib import Path


class Script:
    def __init__(self):
        self.commands = []
        self._names = set()

    def _claim(self, name):
        if name is None:
            return
        if name in self._names:
            raise ValueError(f"name used twice: {name}")
        self._names.add(name)

    def cmd(self, command, **params):
        self.commands.append({"command": command, "params": params})
        return self

    def param(self, name, expr, comment=""):
        self._claim("param:" + name)
        p = {"name": name, "expression": str(expr)}
        if comment:
            p["comment"] = comment
        return self.cmd("parameters.add", **p)

    def _feature(self, command, name, body_name=None, **params):
        self._claim(name)
        if body_name is not None:
            self._claim("body:" + body_name)
            params["body_name"] = body_name
        params.setdefault("operation", "new" if body_name else "join")
        return self.cmd(command, name=name, **params)

    def box(self, name, **params):
        """solid.box: length, width, height, center|corner, operation, body_name, targets."""
        return self._feature("solid.box", name, **params)

    def cylinder(self, name, **params):
        """solid.cylinder: radius|diameter, height, base, axis, operation, body_name, targets."""
        return self._feature("solid.cylinder", name, **params)

    def cone_axis(self, name, base, axis, r0, r1, length, op, **params):
        """Cone from radius r0 at base to radius r1 at base + length * axis."""
        return self._feature("solid.cone", name, radius=r0, top_radius=r1, height=length,
                             base=list(base), axis=list(axis), operation=op, **params)

    def save(self, path):
        Path(path).write_text(json.dumps({"commands": self.commands}, indent=1) + "\n")
