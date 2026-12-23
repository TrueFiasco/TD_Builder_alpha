"""What ``menus_digest`` hashes, written out. Both copies of the function are held to it:
``kb_build/corrections.py``, which writes the digest into a KB, and
``MCP/engine/core/menu_index.py``, which computes it again and cannot import the other.

FROZEN. Do not adapt an example to a changed function: every KB built before the change would
lose its mark, and its menu lists would count as not compared with TouchDesigner. A new example
may join. Its text is written by hand and its hash taken with sha256sum over that one line,
without a line end, never with either function.
"""

# name: (the operators, the text that is hashed, its sha256)
EXAMPLES = {
    # The order of the four fields and of the lists, no spaces, ASCII escapes, a missing list
    # as [], a parameter without words left out.
    "the shape": (
        [{"name": "Lamp TOP", "parameters": [
            {"code": "mode", "menuNames": ["soft", "\u00e9"], "menuLabels": ["Soft", "\u00c9"]},
            {"code": "text"}, {"code": "bare", "menuNames": ["a"]},
            {"code": "empty", "menuNames": [], "menuLabels": []}]},
         {"name": "Plain DAT"},
         {"name": "Old DAT", "parameters": [{"code": "mode", "menuLabels": ["Up"]}]}],
        r'[["Lamp TOP","mode",["soft","\u00e9"],["Soft","\u00c9"]],'
        r'["Lamp TOP","bare",["a"],[]],["Old DAT","mode",[],["Up"]]]',
        "ee0edd5b1313cb75edd8ea1c236ea30c61ac295065fa6fec710c162a3a0c7b1a"),
    # Every entry goes in as it is: a space at an end, a tab, a repeat, no sorted order, a number
    # and the same as text, / < > & " \, a character that takes two escapes, an accent apart from
    # its letter.
    "the entries": (
        [{"name": "Lamp TOP", "parameters": [
            {"code": "mode",
             "menuNames": ["soft ", " hard", "a\tb", "b", "a", "b", 10, "10"],
             "menuLabels": ["Near / Far", "<a> & b", '"b" \\ c', "\U0001d11e", "e\u0301",
                            "Up", "Up", "Down"]}]}],
        r'[["Lamp TOP","mode",["soft "," hard","a\tb","b","a","b",10,"10"],'
        r'["Near / Far","<a> & b","\"b\" \\ c","\ud834\udd1e","e\u0301","Up","Up","Down"]]]',
        "51e3af2d013c95cb25a0e2480f64ab0f679a24420da0b9b3c3330dd5acd71532"),
}
