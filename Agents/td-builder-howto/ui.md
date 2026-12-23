# Panels and palette components

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

**Load a palette component from its `.tox`; never rebuild one by cloning its insides.** In an open project: `comp.loadTox(app.paletteFolder + '/UI/lister.tox')`; in an offline design: a `palette` field on the operator. A Lister rebuilt by cloning gets the children and the parameters but no extension: it does nothing, and no error says so (seen on 2025.33550 only).

**On a Lister, `Sortcols` and `Filtercols` take column numbers**, counted from 0, with spaces between them. A column name does nothing, and nothing says so (seen on 2025.33550 only).

To design a panel, or to choose its widgets, fetch the `ui_expert` first (`get_expert_prompt`).
