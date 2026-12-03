import unicodedata


def _norm(s: str) -> str:
    """全角半角・大文字小文字・前後の空白の違いを吸収する"""
    return unicodedata.normalize("NFKC", s).strip().casefold()


def find_one(query, items, name_of=lambda x: x["name"]):
    """
    (一意に決まった要素 or None, 候補リスト) を返す。

    1. 完全一致が1件ならそれを採用
    2. 完全一致がなければ部分一致を探し、1件ならそれを採用
    3. 複数ヒットなら (None, 候補リスト)、0件なら (None, [])
    """
    q = _norm(query)

    if not q:
        return None, []

    exact = [i for i in items if _norm(name_of(i)) == q]

    if len(exact) == 1:
        return exact[0], []

    if len(exact) > 1:
        return None, exact

    partial = [i for i in items if q in _norm(name_of(i))]

    if len(partial) == 1:
        return partial[0], []

    return None, partial
