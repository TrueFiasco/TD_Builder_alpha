# Controls, panels and palette components

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

**A speed control goes through a Speed CHOP.** `time * speed`, in an expression or in a shader, makes the animation jump whenever the control moves, and nothing reports it: all the time that has passed is multiplied by the new value. Feed the control into a Speed CHOP, which adds up its input (an input of 1 rises by 1 a second), and use its output in place of the product. The control then changes only the rate.

**Try every control before you say a piece is done.** Set each one that has a range to its minimum, then to its maximum, look for a clear change in the output, and put back the value you read. If nothing changes, look for a uniform the shader never uses, a uniform not set on the GLSL operator's parameter page, or an expression that does not point at the control.

**Load a palette component from its `.tox`; never rebuild one by cloning its insides.** In an open project: `comp.loadTox(app.paletteFolder + '/UI/lister.tox')`; in an offline design: a `palette` field on the operator. A Lister rebuilt by cloning gets the children and the parameters but no extension: it does nothing, and no error says so (seen on 2025.33550 only).

**On a Lister, `Sortcols` and `Filtercols` take column numbers**, counted from 0, with spaces between them. A column name does nothing, and nothing says so (seen on 2025.33550 only).

To design a panel, or to choose its widgets, fetch the `ui_expert` first (`get_expert_prompt`).
